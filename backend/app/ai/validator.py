"""Deterministic JSON extraction, output validation, and fact reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from app.constants import AI_CATEGORIES, AI_PRIORITIES
from app.seams import AnalysisRequest, ToolCallRecord

_FENCE_PATTERN = re.compile(r"```(?:json)?\s*\n?([\s\S]*?)\n?\s*```", re.IGNORECASE)
_DUPLICATE_CHARGE_PATTERN = re.compile(
    r"重复扣款|扣款两次|扣了两次|扣款2次|多扣|charged twice|double charge|duplicate charge",
    re.IGNORECASE,
)
_COMPLETED_REFUND_PATTERN = re.compile(
    r"(已完成退款|已为您退款|退款已完成|已原路退回|已退回(?:您的)?账户|已全额退款|已经退款"
    r"|refund completed|already refunded|refund has been issued|refund has been processed)",
    re.IGNORECASE,
)
_REFUND_NEGATION_PATTERN = re.compile(
    r"(?:未|没有|并非|不是|不会|not\s+|never\s+|no\s+|"
    r"(?:请勿|不要|禁止|严禁|切勿)(?:(?:向(?:客户|用户|您))?(?:告知|告诉|承诺|宣称)(?:客户|用户|您)?)(?:已退款或)?)\s*$",
    re.IGNORECASE,
)
_SHIPMENT_CLAIM_PATTERN = re.compile(r"(已发货|待发货)")
_MISSING_ORDER_NEGATIONS = ("未", "没", "并非", "不是", "不存在", "无", "cannot ", "not ")


class AnalysisOutputError(Exception):
    """Raised when model output is malformed, incomplete, or violates factual policy."""


@dataclass(frozen=True)
class ValidatedAnalysis:
    """Validated and fact-reconciled analysis output fields."""

    category: str
    priority: str
    summary: str
    suggestion: str


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    """Extract a single JSON object from bare JSON or a single fenced code block."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise AnalysisOutputError("Model returned empty output")

    text = raw_text.strip()
    if "```" in text:
        if text.count("```") != 2:
            raise AnalysisOutputError("Model output must contain at most one JSON code fence")
        match = _FENCE_PATTERN.search(text)
        if match is None:
            raise AnalysisOutputError("Malformed JSON code fence in model output")
        candidate = match.group(1).strip()
    else:
        candidate = text

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise AnalysisOutputError(f"Malformed JSON output: {exc.msg}") from exc

    if not isinstance(parsed, dict):
        raise AnalysisOutputError("Model JSON output must be an object")
    return parsed


def _check_no_completed_refund_claim(text: str) -> None:
    for match in _COMPLETED_REFUND_PATTERN.finditer(text):
        prefix = text[:match.start()]
        if not _REFUND_NEGATION_PATTERN.search(prefix):
            raise AnalysisOutputError("Model output claims an unsupported completed refund")


def _check_no_fabricated_shipment(text: str) -> None:
    for match in _SHIPMENT_CLAIM_PATTERN.finditer(text):
        prefix = text[max(0, match.start() - 6) : match.start()].lower()
        if not any(token in prefix for token in _MISSING_ORDER_NEGATIONS):
            raise AnalysisOutputError("Model output claims shipment status for a non-existent order")


def _collect_same_order_evidence(
    tool_calls: list[ToolCallRecord],
    effective_order_id: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not effective_order_id:
        return None, None

    resolved_id = effective_order_id.strip().upper()
    verified_order: dict[str, Any] | None = None
    verified_payment: dict[str, Any] | None = None

    for record in tool_calls:
        result = record.result
        if not isinstance(result, dict) or result.get("denied"):
            continue
        arg_id = str(record.arguments.get("order_id", "")).strip().upper()
        if arg_id != resolved_id:
            continue
        if record.tool_name == "query_order":
            verified_order = result
        elif record.tool_name == "query_payment":
            verified_payment = result

    return verified_order, verified_payment


def _format_amount(total_cents: int, currency: str) -> str:
    if currency.upper() == "CNY":
        return f"¥{total_cents / 100:.2f}"
    return f"{currency.upper()} {total_cents / 100:.2f}"


def _ensure_manual_verification_note(suggestion: str) -> str:
    lowered = suggestion.lower()
    has_manual = "人工" in suggestion or "manual" in lowered
    has_verify = "核实" in suggestion or "核对" in suggestion or "verify" in lowered or "check" in lowered
    if has_manual and has_verify:
        return suggestion
    return f"{suggestion.rstrip('。.')}。建议人工进一步核实支付流水与订单号。"


def _ensure_order_clarification_note(suggestion: str) -> str:
    lowered = suggestion.lower()
    has_clarify = any(k in suggestion or k in lowered for k in ("确认", "核对", "澄清", "confirm", "clarify"))
    has_order = any(k in suggestion or k in lowered for k in ("订单", "单号", "order"))
    if has_clarify and has_order:
        return suggestion
    return f"{suggestion.rstrip('。.')}。请先与客户确认具体的订单号后再进一步核查。"


def _ensure_payment_facts_in_summary(
    summary: str,
    suggestion: str,
    order_id: str,
    count: int,
    total_cents: int,
    currency: str,
) -> str:
    combined = f"{summary} {suggestion}"
    has_count = str(count) in combined or (count == 2 and "两笔" in combined)
    amount_exact = f"{total_cents / 100:.2f}"
    amount_whole = str(total_cents // 100) if total_cents % 100 == 0 else amount_exact
    has_amount = amount_exact in combined or amount_whole in combined
    if has_count and has_amount:
        return summary
    formatted = _format_amount(total_cents, currency)
    return f"{summary.rstrip('。.')}（已核实订单 {order_id} 存在 {count} 笔成功支付，合计 {formatted}。）"


def _parse_validated_fields(raw_text: str) -> tuple[str, str, str, str, Any]:
    """Extract and validate required fields and refund policy from raw model text."""
    payload = extract_json_payload(raw_text)

    category = payload.get("category")
    priority = payload.get("priority")
    summary = payload.get("summary")
    suggestion = payload.get("suggestion")

    if not isinstance(category, str) or category not in AI_CATEGORIES:
        raise AnalysisOutputError(f"Invalid category: {category!r}")
    if not isinstance(priority, str) or priority not in AI_PRIORITIES:
        raise AnalysisOutputError(f"Invalid priority: {priority!r}")
    if not isinstance(summary, str) or not summary.strip():
        raise AnalysisOutputError("Summary must be a non-empty string")
    if not isinstance(suggestion, str) or not suggestion.strip():
        raise AnalysisOutputError("Suggestion must be a non-empty string")

    clean_summary = summary.strip()
    clean_suggestion = suggestion.strip()
    _check_no_completed_refund_claim(f"{clean_summary}\n{clean_suggestion}")
    return category, priority, clean_summary, clean_suggestion, payload.get("high_priority_reason")


def _has_verified_duplicate_payment(verified_payment: dict[str, Any] | None) -> bool:
    return (
        verified_payment is not None
        and verified_payment.get("exists") is True
        and int(verified_payment.get("successful_payment_count", 0)) >= 2
    )


def _reconcile_duplicate_charge(
    category: str,
    summary: str,
    suggestion: str,
    request: AnalysisRequest,
    verified_payment: dict[str, Any] | None,
) -> tuple[str, str, str, str]:
    if not _has_verified_duplicate_payment(verified_payment):
        return category, "中", summary, _ensure_manual_verification_note(suggestion)

    assert verified_payment is not None
    enriched_summary = _ensure_payment_facts_in_summary(
        summary=summary,
        suggestion=suggestion,
        order_id=(request.effective_order_id or "").strip().upper(),
        count=int(verified_payment["successful_payment_count"]),
        total_cents=int(verified_payment.get("total_success_amount_cents", 0)),
        currency=str(verified_payment.get("currency") or "CNY"),
    )
    return "支付与退款", "高", enriched_summary, suggestion


def _is_duplicate_charge_complaint(
    high_reason: Any,
    description: str,
    summary: str,
) -> bool:
    return (
        high_reason == "duplicate_charge"
        or bool(_DUPLICATE_CHARGE_PATTERN.search(description))
        or bool(_DUPLICATE_CHARGE_PATTERN.search(summary))
    )


def _reconcile_priority_and_facts(
    category: str,
    priority: str,
    summary: str,
    suggestion: str,
    high_reason: Any,
    request: AnalysisRequest,
    verified_order: dict[str, Any] | None,
    verified_payment: dict[str, Any] | None,
) -> ValidatedAnalysis:
    order_missing = verified_order is not None and verified_order.get("exists") is False
    if request.effective_order_id and (verified_order is None or order_missing):
        _check_no_fabricated_shipment(f"{summary}\n{suggestion}")
    if order_missing and priority == "高":
        priority = "中"

    if request.order_source == "AMBIGUOUS":
        return ValidatedAnalysis(
            category=category,
            priority="中",
            summary=summary,
            suggestion=_ensure_order_clarification_note(suggestion),
        )

    if _is_duplicate_charge_complaint(high_reason, request.description, summary):
        category, priority, summary, suggestion = _reconcile_duplicate_charge(
            category=category,
            summary=summary,
            suggestion=suggestion,
            request=request,
            verified_payment=verified_payment,
        )
    elif priority == "高":
        allow_high = category == "技术问题" or (
            category == "支付与退款" and _has_verified_duplicate_payment(verified_payment)
        )
        if not allow_high:
            priority = "中"
            suggestion = _ensure_manual_verification_note(suggestion)

    return ValidatedAnalysis(
        category=category,
        priority=priority,
        summary=summary,
        suggestion=suggestion,
    )


def validate_and_reconcile(
    raw_text: str,
    request: AnalysisRequest,
    tool_calls: list[ToolCallRecord],
) -> ValidatedAnalysis:
    """Validate JSON fields and reconcile priority/facts against same-run, same-order evidence."""
    category, priority, summary, suggestion, high_reason = _parse_validated_fields(raw_text)
    verified_order, verified_payment = _collect_same_order_evidence(
        tool_calls=tool_calls,
        effective_order_id=request.effective_order_id,
    )
    return _reconcile_priority_and_facts(
        category=category,
        priority=priority,
        summary=summary,
        suggestion=suggestion,
        high_reason=high_reason,
        request=request,
        verified_order=verified_order,
        verified_payment=verified_payment,
    )
