"""LangGraph-based AnalyzerSeam adapter with strict wall-clock and tool budgets."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import json
import logging
import threading
import time
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from app.ai.prompt import build_system_prompt, build_user_message
from app.ai.tools import RunToolExecutor, ToolExecutionContext
from app.ai.validator import (
    AnalysisOutputError,
    ValidatedAnalysis,
    collect_same_order_evidence,
    validate_and_reconcile,
)
from app.config import Settings, redact_secrets
from app.seams import (
    AnalysisOutcome,
    AnalysisProgressEvent,
    AnalysisRequest,
    AnalysisUsage,
    ToolCallRecord,
)

_GRAPH_RECURSION_LIMIT = 8
logger = logging.getLogger(__name__)


class AnalysisDeadlineError(Exception):
    """Raised when synchronous model or tool execution exceeds the wall-clock deadline."""


class _GraphState(TypedDict):
    messages: list[Any]
    final_text: str | None
    validated: ValidatedAnalysis | None
    tool_budget_exhausted: bool


def _extract_message_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content or "")


def _extract_token_counts(message: Any) -> tuple[int | None, int | None, int | None]:
    usage_meta = getattr(message, "usage_metadata", None)
    if isinstance(usage_meta, dict):
        p = usage_meta.get("input_tokens", usage_meta.get("prompt_tokens"))
        c = usage_meta.get("output_tokens", usage_meta.get("completion_tokens"))
        t = usage_meta.get("total_tokens")
        return _to_int_or_none(p), _to_int_or_none(c), _to_int_or_none(t)

    resp_meta = getattr(message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(token_usage, dict):
            p = token_usage.get("prompt_tokens", token_usage.get("input_tokens"))
            c = token_usage.get("completion_tokens", token_usage.get("output_tokens"))
            t = token_usage.get("total_tokens")
            return _to_int_or_none(p), _to_int_or_none(c), _to_int_or_none(t)

    return None, None, None


def _to_int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        # EXIT: non-numeric provider usage metadata is treated as unavailable
        return None


def _accumulate_usage(usage_state: dict[str, int | None], message: Any) -> None:
    p, c, t = _extract_token_counts(message)
    if t is None and p is not None and c is not None:
        t = p + c
    for key, delta in (("prompt_tokens", p), ("completion_tokens", c), ("total_tokens", t)):
        if delta is not None:
            current = usage_state[key]
            usage_state[key] = delta if current is None else current + delta


def _snapshot_usage(usage_state: dict[str, int | None]) -> AnalysisUsage:
    return AnalysisUsage(
        prompt_tokens=usage_state["prompt_tokens"],
        completion_tokens=usage_state["completion_tokens"],
        total_tokens=usage_state["total_tokens"],
    )


def _remaining_seconds(deadline: float, cancelled: threading.Event) -> float:
    remaining = deadline - time.monotonic()
    if cancelled.is_set() or remaining <= 0:
        raise AnalysisDeadlineError("Analysis deadline exceeded")
    return remaining


def _build_correction_feedback(
    issue: str,
    request: AnalysisRequest,
    tool_calls: list[ToolCallRecord],
) -> str:
    """Build one repair message carrying the concrete issue and same-order tool evidence."""
    verified_order, verified_payment = collect_same_order_evidence(
        tool_calls, request.effective_order_id
    )
    evidence: list[dict[str, Any]] = []
    if verified_order is not None:
        evidence.append({"tool": "query_order", "result": verified_order})
    if verified_payment is not None:
        evidence.append({"tool": "query_payment", "result": verified_payment})
    evidence_text = (
        json.dumps(evidence, ensure_ascii=False)
        if evidence
        else "本次分析未取得同订单工具证据。"
    )
    return (
        "上一版 JSON 输出未通过确定性事实校验，必须基于本次分析已获取的同订单只读工具证据修正。\n"
        f"校验失败原因：{issue}\n"
        f"effective_order_id：{request.effective_order_id or 'NONE'}\n"
        f"同订单工具证据（JSON）：{evidence_text}\n"
        "请只输出修正后的单个 JSON 对象，字段与格式要求与之前完全一致；"
        "不得编造证据之外的订单状态、支付笔数或金额，也不得声称已完成退款。"
    )


class LangGraphAnalyzerAdapter:
    """AnalyzerSeam implementation orchestrating ChatOpenAI and sandbox tools via LangGraph."""

    def __init__(
        self,
        settings: Settings,
        db_path: str,
        llm_factory: Callable[[float], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._db_path = db_path
        self._llm_factory = llm_factory or self._default_llm_factory

    def _default_llm_factory(self, remaining_seconds: float) -> Any:
        return ChatOpenAI(
            base_url=self._settings.model_base_url,
            api_key=self._settings.model_api_key.get_secret_value() or "not-required",
            model=self._settings.model_name,
            max_retries=0,
            timeout=remaining_seconds,
            temperature=0,
        )

    def analyze(self, request: AnalysisRequest) -> AnalysisOutcome:
        """Analyze a ticket within request.deadline_seconds and return a pure AnalysisOutcome."""
        started = time.monotonic()
        budget_seconds = float(request.deadline_seconds)
        deadline = started + budget_seconds
        cancelled = threading.Event()
        state_lock = threading.Lock()
        usage_state: dict[str, int | None] = {
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
        }

        def _safe_on_tool_call(record: ToolCallRecord) -> None:
            if request.on_tool_call is None:
                return
            with state_lock:
                if cancelled.is_set() or time.monotonic() >= deadline:
                    return
                request.on_tool_call(record)

        def _emit_progress(event: str, data: dict[str, Any]) -> None:
            if request.on_progress is None:
                return
            with state_lock:
                if cancelled.is_set() or time.monotonic() >= deadline:
                    return
                callback = request.on_progress
            try:
                callback(AnalysisProgressEvent(event=event, data=data))
            except Exception:
                # EXIT: progress callback failures must never abort analysis execution.
                return

        context = ToolExecutionContext(
            ticket_id=request.ticket_id,
            ticket_no=request.ticket_no,
            customer_email=request.customer_email,
            enforce_ownership=request.enforce_order_ownership,
            effective_order_id=request.effective_order_id,
            verified_owner_email=request.verified_owner_email,
        )
        executor = RunToolExecutor(
            db_path=self._db_path,
            context=context,
            on_tool_call=_safe_on_tool_call,
        )

        partial_snapshot: tuple[list[ToolCallRecord], AnalysisUsage] | None = None

        try:
            _remaining_seconds(deadline, cancelled)
            compiled_graph = self._build_graph(
                request=request,
                executor=executor,
                deadline=deadline,
                cancelled=cancelled,
                state_lock=state_lock,
                usage_state=usage_state,
                emit_progress=_emit_progress,
            )
            initial_state: _GraphState = {
                "messages": [
                    SystemMessage(content=build_system_prompt()),
                    HumanMessage(content=build_user_message(request)),
                ],
                "final_text": None,
                "validated": None,
                "tool_budget_exhausted": False,
            }

            pool = ThreadPoolExecutor(max_workers=1)
            future = pool.submit(
                compiled_graph.invoke,
                initial_state,
                {"recursion_limit": _GRAPH_RECURSION_LIMIT},
            )
            try:
                remaining = _remaining_seconds(deadline, cancelled)
                final_state = future.result(timeout=remaining)
            except FuturesTimeoutError as exc:
                with state_lock:
                    cancelled.set()
                    partial_snapshot = (executor.records, _snapshot_usage(usage_state))
                raise AnalysisDeadlineError("Analysis deadline exceeded") from exc
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

            validated = final_state.get("validated")
            if validated is None:
                raise RuntimeError("Graph completed without validated analysis result")

            with state_lock:
                calls = executor.records
                usage = _snapshot_usage(usage_state)

            latency_ms = max(0, int((time.monotonic() - started) * 1000))
            return AnalysisOutcome(
                succeeded=True,
                model_name=self._settings.model_name,
                category=validated.category,
                priority=validated.priority,
                summary=validated.summary,
                suggestion=validated.suggestion,
                error_message=None,
                usage=usage,
                tool_calls=calls,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            with state_lock:
                cancelled.set()
                if partial_snapshot is not None:
                    calls, usage = partial_snapshot
                else:
                    calls = executor.records
                    usage = _snapshot_usage(usage_state)
            latency_ms = max(0, int((time.monotonic() - started) * 1000))
            raw_error = f"{type(exc).__name__}: {exc}"
            safe_error = redact_secrets(raw_error, self._settings.known_secrets())
            log_message = (
                f"Ticket analysis failed ticket_no={request.ticket_no} "
                f"error={' '.join(safe_error.split())}"
            )
            if len(log_message) > 500:
                log_message = f"{log_message[:497]}..."
            logger.warning("%s", log_message)
            return AnalysisOutcome(
                succeeded=False,
                model_name=self._settings.model_name,
                error_message=safe_error,
                usage=usage,
                tool_calls=calls,
                latency_ms=latency_ms,
            )

    def _build_graph(
        self,
        *,
        request: AnalysisRequest,
        executor: RunToolExecutor,
        deadline: float,
        cancelled: threading.Event,
        state_lock: threading.Lock,
        usage_state: dict[str, int | None],
        emit_progress: Callable[[str, dict[str, Any]], None],
    ) -> Any:
        @tool
        def query_order(order_id: str) -> dict[str, Any]:
            """Query read-only sandbox order status by order_id."""
            return executor.query_order(order_id)

        @tool
        def query_payment(order_id: str) -> dict[str, Any]:
            """Query read-only sandbox payment records by order_id."""
            return executor.query_payment(order_id)

        bound_tools = [query_order, query_payment]
        llm_iteration = 0

        def agent_node(state: _GraphState) -> dict[str, Any]:
            nonlocal llm_iteration
            remaining = _remaining_seconds(deadline, cancelled)
            llm_iteration += 1
            emit_progress(
                "llm_started",
                {
                    "iteration": llm_iteration,
                    "model_name": self._settings.model_name,
                },
            )
            model = self._llm_factory(remaining)
            bound_model = model.bind_tools(bound_tools)
            response = bound_model.invoke(state["messages"])
            _remaining_seconds(deadline, cancelled)
            with state_lock:
                _accumulate_usage(usage_state, response)
            return {"messages": [*state["messages"], response]}

        def tool_node(state: _GraphState) -> dict[str, Any]:
            last_message = state["messages"][-1]
            tool_calls = getattr(last_message, "tool_calls", None) or []
            new_messages: list[Any] = []
            for tc in tool_calls:
                _remaining_seconds(deadline, cancelled)
                tool_name = str(tc.get("name", ""))
                args = tc.get("args")
                order_id = args.get("order_id") if isinstance(args, dict) else None
                result = executor.execute(tool_name, order_id)
                call_id = str(tc.get("id") or f"call_{executor.call_count}")
                new_messages.append(
                    ToolMessage(
                        content=json.dumps(result, ensure_ascii=False),
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )
            _remaining_seconds(deadline, cancelled)
            return {
                "messages": [*state["messages"], *new_messages],
                "tool_budget_exhausted": executor.budget_exhausted,
            }

        def _revise_output_once(state: _GraphState, issue: Exception) -> str:
            remaining = _remaining_seconds(deadline, cancelled)
            safe_issue = redact_secrets(str(issue), self._settings.known_secrets())
            feedback = HumanMessage(
                content=_build_correction_feedback(safe_issue, request, executor.records)
            )
            model = self._llm_factory(remaining)
            response = model.invoke([*state["messages"], feedback])
            _remaining_seconds(deadline, cancelled)
            with state_lock:
                _accumulate_usage(usage_state, response)
            return _extract_message_text(response)

        def finalize_node(state: _GraphState) -> dict[str, Any]:
            _remaining_seconds(deadline, cancelled)
            last_message = state["messages"][-1]
            raw_text = _extract_message_text(last_message)
            try:
                try:
                    validated = validate_and_reconcile(raw_text, request, executor.records)
                except AnalysisOutputError as first_issue:
                    raw_text = _revise_output_once(state, first_issue)
                    validated = validate_and_reconcile(raw_text, request, executor.records)
            except Exception as exc:
                safe_issue = redact_secrets(str(exc), self._settings.known_secrets())
                emit_progress(
                    "validation_completed",
                    {
                        "valid": False,
                        "issues": [safe_issue],
                        "summary": f"校验未通过：{safe_issue}",
                    },
                )
                raise
            safe_summary = redact_secrets(
                validated.summary, self._settings.known_secrets()
            )
            emit_progress(
                "validation_completed",
                {
                    "valid": True,
                    "issues": [],
                    "category": validated.category,
                    "priority": validated.priority,
                    "summary": safe_summary,
                },
            )
            return {"final_text": raw_text, "validated": validated}

        def route_after_agent(state: _GraphState) -> str:
            last_message = state["messages"][-1]
            tool_calls = getattr(last_message, "tool_calls", None) or []
            if tool_calls and not executor.budget_exhausted:
                return "tool_node"
            return "finalize_node"

        graph = StateGraph(_GraphState)
        graph.add_node("agent_node", agent_node)
        graph.add_node("tool_node", tool_node)
        graph.add_node("finalize_node", finalize_node)
        graph.add_edge(START, "agent_node")
        graph.add_conditional_edges(
            "agent_node",
            route_after_agent,
            {"tool_node": "tool_node", "finalize_node": "finalize_node"},
        )
        graph.add_edge("tool_node", "agent_node")
        graph.add_edge("finalize_node", END)
        return graph.compile()
