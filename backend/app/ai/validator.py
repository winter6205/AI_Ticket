"""Deterministic JSON extraction, output validation, and fact reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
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
_CLAUSE_BOUNDARY_PATTERN = re.compile(
    r"[。！？!?；;，,\n]|\.(?=\s|$)|但是|但|不过|然而|而是|并且|并|且|同时|另外|此外"
    r"|\b(?:but|however)\b",
    re.IGNORECASE,
)
_NEGATION_PATTERN = re.compile(
    r"(?:未|没有|尚未|并非|不是|不会|不能|不可|不得|切勿|请勿|不要|勿|禁止|严禁|避免|无需|无须|是否"
    r"|\b(?:not|never|no|without|don't|do not|cannot|can't|must not|should not|avoid|whether)\b)",
    re.IGNORECASE,
)
_ATTRIBUTION_SCOPE_BOUNDARY_PATTERN = re.compile(
    r"[。！？!?；;\n]|\.(?=\s|$)|但是|但|不过|然而|而是|\b(?:but|however)\b"
    r"|经核实|核实后|实际|事实上|查询显示|查询结果|系统显示|后台显示|工具显示|经查|确认后",
    re.IGNORECASE,
)
_ATTRIBUTION_PATTERN = re.compile(
    r"(?:客户|顾客|用户|买家|消费者|customer|buyer|user)[^。！？!?；;\n]{0,16}?"
    r"(?:称|表示|反馈|反映|声称|投诉|询问|问|说|提到|claim|claims|said|says|reported|reports|states|asked)",
    re.IGNORECASE,
)
_SHIPMENT_CLAIM_PATTERN = re.compile(r"(已发货|待发货)")
_CHINESE_DIGITS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}
_CHINESE_NUMERALS = {**_CHINESE_DIGITS, "十": 10}
_PAYMENT_COUNT_PATTERN = re.compile(
    r"(?P<count_before>\d+|[一二两三四五六七八九十]+)\s*(?:笔|次)\s*(?:成功)?\s*"
    r"(?:支付|付款|扣款|扣费|交易)"
    r"|(?:支付|付款|扣款|扣费|扣了|charged|charges?|payments?|transactions?)\s*(?:了)?\s*"
    r"(?P<count_after>\d+|[一二两三四五六七八九十]+)\s*(?:笔|次|times?)"
    r"|(?P<count_en>\d+)\s*(?:payments?|charges?|times?)",
    re.IGNORECASE,
)
_TOTAL_AMOUNT_PATTERN = re.compile(
    r"(?:合计|总计|共计|总额|累计|一共|共|total|totaling)\s*(?:为|是|达|约|达到)?\s*"
    r"(?P<symbol>[¥￥$]|CNY|RMB|USD|CAD|人民币|美元|加元)?\s*"
    r"(?P<amount>(?>\d[\d,]*(?:\.\d{1,2})?))\s*"
    r"(?P<unit>元|CNY|RMB|USD|CAD|人民币|美元|加元)?"
    r"(?!\s*(?:笔|次|条|个|件|payments?|times?))",
    re.IGNORECASE,
)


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


def _diagnostic_snippet(text: str, start: int, end: int, max_len: int = 120) -> str:
    """Collapse whitespace and extract a bounded diagnostic snippet around a match."""
    if max_len <= 0:
        return ""
    collapsed_full = " ".join(text.split())
    if len(collapsed_full) <= max_len:
        return collapsed_full

    start = max(0, min(start, len(text)))
    end = max(start, min(end, len(text)))
    inner_budget = max(1, max_len - 6) if max_len > 6 else max_len
    span = end - start
    if span >= inner_budget:
        collapsed_match = " ".join(text[start:end].split())
        if len(collapsed_match) <= max_len:
            return collapsed_match
        if max_len > 3:
            return f"{collapsed_match[: max_len - 3]}..."
        return collapsed_match[:max_len]

    half = (inner_budget - span) // 2
    win_start = max(0, start - half)
    win_end = min(len(text), win_start + inner_budget)
    win_start = max(0, win_end - inner_budget)

    snippet = " ".join(text[win_start:win_end].split())
    prefix = "..." if win_start > 0 else ""
    suffix = "..." if win_end < len(text) else ""
    return f"{prefix}{snippet}{suffix}"[:max_len]


def _claim_scope(text: str, start: int) -> tuple[str, str]:
    """Return the negation clause and attribution scope preceding a claim match."""
    prefix = text[:start]
    negation_clause = _CLAUSE_BOUNDARY_PATTERN.split(prefix)[-1]
    attribution_scope = _ATTRIBUTION_SCOPE_BOUNDARY_PATTERN.split(prefix)[-1]
    return negation_clause, attribution_scope


def _claim_is_qualified_out(text: str, start: int) -> bool:
    """Whether a claim is negated or reported as the customer's own statement."""
    negation_clause, attribution_scope = _claim_scope(text, start)
    return bool(_NEGATION_PATTERN.search(negation_clause)) or bool(
        _ATTRIBUTION_PATTERN.search(attribution_scope)
    )


def _parse_claim_count(raw: str, snippet: str) -> int:
    """Parse an Arabic digit or Chinese numeral count up to 99, rejecting malformed forms."""
    if raw.isdigit():
        return int(raw)
    if raw in _CHINESE_NUMERALS:
        return _CHINESE_NUMERALS[raw]
    tens, separator, ones = raw.partition("十")
    if separator and len(tens) <= 1 and len(ones) <= 1:
        tens_value = 1 if tens == "" else _CHINESE_DIGITS.get(tens)
        ones_value = 0 if ones == "" else _CHINESE_DIGITS.get(ones)
        if tens_value is not None and ones_value is not None:
            return tens_value * 10 + ones_value
    raise AnalysisOutputError(
        f"Model output contains an unparseable payment count: {snippet}"
    )


def _normalize_currency_marker(marker: str | None) -> str | None:
    if not marker:
        return None
    token = marker.strip().lower()
    if token in {"¥", "￥", "cny", "rmb", "人民币", "元"}:
        return "CNY"
    if token in {"$", "usd", "美元"}:
        return "USD"
    return "CAD"


def _parse_amount_cents(raw: str) -> int:
    return int((Decimal(raw.replace(",", "")) * 100).to_integral_value())


def _check_no_completed_refund_claim(text: str) -> None:
    for match in _COMPLETED_REFUND_PATTERN.finditer(text):
        prefix = text[: match.start()]
        clause_prefix = _CLAUSE_BOUNDARY_PATTERN.split(prefix)[-1]
        if not _NEGATION_PATTERN.search(clause_prefix):
            snippet = _diagnostic_snippet(text, match.start(), match.end())
            raise AnalysisOutputError(
                f"Model output claims an unsupported completed refund: {snippet}"
            )


def _check_payment_claims(text: str, verified_payment: dict[str, Any]) -> None:
    """Reject explicit payment counts and totals contradicted by same-order evidence."""
    success_count = int(verified_payment.get("successful_payment_count", 0) or 0)
    raw_records = verified_payment.get("records")
    records = raw_records if isinstance(raw_records, list) else []
    success_total = int(verified_payment.get("total_success_amount_cents", 0) or 0)
    records_total = sum(
        int(record.get("amount_cents", 0) or 0)
        for record in records
        if isinstance(record, dict)
    )
    currency = str(verified_payment.get("currency") or "CNY").upper()

    for match in _PAYMENT_COUNT_PATTERN.finditer(text):
        if _claim_is_qualified_out(text, match.start()):
            continue
        snippet = _diagnostic_snippet(text, match.start(), match.end())
        count = _parse_claim_count(
            match.group("count_before") or match.group("count_after") or match.group("count_en"),
            snippet,
        )
        clause, _ = _claim_scope(text, match.start())
        claim_phrase = f"{clause}{match.group(0)}"
        success_context = "成功" in claim_phrase or "success" in claim_phrase.lower()
        acceptable = {success_count} if success_context else {success_count, len(records)}
        if count not in acceptable:
            raise AnalysisOutputError(
                f"Model output claims an unsupported payment count: {snippet}"
            )

    for match in _TOTAL_AMOUNT_PATTERN.finditer(text):
        if _claim_is_qualified_out(text, match.start()):
            continue
        cents = _parse_amount_cents(match.group("amount"))
        clause, _ = _claim_scope(text, match.start())
        failure_context = any(
            token in clause.lower() for token in ("失败", "failed", "尝试", "attempt")
        )
        acceptable = {success_total}
        if failure_context:
            acceptable.add(records_total)
        claimed_currency = _normalize_currency_marker(
            match.group("symbol") or match.group("unit")
        )
        if claimed_currency is None:
            continue
        if claimed_currency != currency or cents not in acceptable:
            snippet = _diagnostic_snippet(text, match.start(), match.end())
            raise AnalysisOutputError(
                f"Model output claims an unsupported payment total: {snippet}"
            )


def _check_shipment_claims(
    text: str,
    effective_order_id: str | None,
    verified_order: dict[str, Any] | None,
) -> None:
    """Reject shipment claims that contradict same-run order evidence or lack any order."""
    if not effective_order_id:
        return
    order_known = verified_order is not None and verified_order.get("exists") is True
    verified_status = str(verified_order.get("status") or "") if order_known else ""
    for match in _SHIPMENT_CLAIM_PATTERN.finditer(text):
        if _claim_is_qualified_out(text, match.start()):
            continue
        snippet = _diagnostic_snippet(text, match.start(), match.end())
        if not order_known:
            raise AnalysisOutputError(
                f"Model output claims shipment status for a non-existent order: {snippet}"
            )
        if verified_status in ("已发货", "待发货") and match.group(0) != verified_status:
            raise AnalysisOutputError(
                f"Model output contradicts verified order status: {snippet}"
            )


def collect_same_order_evidence(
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
    combined_text = f"{summary}\n{suggestion}"
    if request.effective_order_id:
        _check_shipment_claims(combined_text, request.effective_order_id, verified_order)
    if verified_payment is not None:
        _check_payment_claims(combined_text, verified_payment)

    order_missing = verified_order is not None and verified_order.get("exists") is False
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
    verified_order, verified_payment = collect_same_order_evidence(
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
