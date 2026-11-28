"""Tests for live progress hooks and additive SSE reanalysis streaming."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
import pytest

from app.ai.analyzer import LangGraphAnalyzerAdapter
from app.main import create_app
from app.schemas import AdminTicketDetail
from app.seams import AnalysisOutcome, AnalysisUsage, DeliveryOutcome, ToolCallRecord
from tests.conftest import (
    FakeAnalyzerAdapter,
    StubNotifierAdapter,
    TEST_PUBLIC_ORIGIN,
    TEST_STAFF_GROUP,
    complete_login,
    make_enterprise_settings,
    make_settings,
)


class _ScriptedFakeModel:
    """Minimal deterministic chat model stub for LangGraphAnalyzerAdapter tests."""

    def __init__(self, steps: list[Any]) -> None:
        self._steps = list(steps)

    def bind_tools(self, tools: list[Any]) -> _ScriptedFakeModel:
        return self

    def invoke(self, messages: list[Any]) -> Any:
        step = self._steps.pop(0)
        if callable(step):
            return step(messages)
        if isinstance(step, Exception):
            raise step
        return step


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse raw SSE response text into ordered (event_name, json_data) pairs."""
    events: list[tuple[str, dict[str, Any]]] = []
    for raw_block in body.strip().split("\n\n"):
        block = raw_block.strip()
        if not block:
            continue
        event_name: str | None = None
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        assert event_name is not None, f"Missing event name in SSE block: {block!r}"
        assert data_lines, f"Missing data payload in SSE block: {block!r}"
        events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def _seed_ticket(
    client: TestClient,
    *,
    description: str = "订单 A1002 被扣款两次，请紧急核实",
    order_id: str | None = "A1002",
) -> str:
    response = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": description,
            "order_id": order_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["ticket_no"]


def test_sse_reanalyze_streams_ordered_events_through_langgraph_and_reconciles_detail(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    stub_notifier = StubNotifierAdapter()
    initial_model = _ScriptedFakeModel(
        [
            AIMessage(
                content=json.dumps(
                    {
                        "category": "其他",
                        "priority": "中",
                        "summary": "初始分析待进一步核实。",
                        "suggestion": "请客服人工跟进。",
                    },
                    ensure_ascii=False,
                )
            )
        ]
    )
    reanalyze_model = _ScriptedFakeModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "call_1", "name": "query_order", "args": {"order_id": "A1002"}},
                    {"id": "call_2", "name": "query_payment", "args": {"order_id": "A1002"}},
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "category": "支付与退款",
                        "priority": "高",
                        "high_priority_reason": "duplicate_charge",
                        "summary": "订单 A1002 存在 2 笔成功支付，合计 598.00 元。",
                        "suggestion": "请核实重复扣款并联系客户处理退款，未承诺已退款。",
                    },
                    ensure_ascii=False,
                ),
                usage_metadata={"input_tokens": 120, "output_tokens": 60, "total_tokens": 180},
            ),
        ]
    )
    active_model = {"current": initial_model}
    adapter = LangGraphAnalyzerAdapter(
        settings=settings,
        db_path=settings.database_path,
        llm_factory=lambda _timeout: active_model["current"],
    )
    app = create_app(settings=settings, analyzer=adapter, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client)
        active_model["current"] = reanalyze_model
        response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache, no-transform"
        assert response.headers["x-accel-buffering"] == "no"

        events = _parse_sse_events(response.text)
        names = [name for name, _ in events]
        assert names == [
            "order_resolved",
            "llm_started",
            "tool_called",
            "tool_called",
            "llm_started",
            "validation_completed",
            "routing_applied",
            "notification_evaluated",
            "completed",
        ]

        order_ev = events[0][1]
        assert order_ev["effective_order_id"] == "A1002"
        assert order_ev["order_source"] == "FIELD"
        assert order_ev["order_candidates"] == ["A1002"]
        assert order_ev["status"] == "resolved"

        llm_ev_1 = events[1][1]
        assert llm_ev_1["iteration"] == 1
        assert llm_ev_1["model_name"] == settings.model_name

        tool_order_ev = events[2][1]
        assert tool_order_ev["tool_name"] == "query_order"
        assert tool_order_ev["arguments"] == {"order_id": "A1002"}
        assert tool_order_ev["status"] == "ok"
        assert isinstance(tool_order_ev["latency_ms"], int)
        assert tool_order_ev["result"]["exists"] is True
        assert "A1002" in tool_order_ev["summary"]

        tool_pay_ev = events[3][1]
        assert tool_pay_ev["tool_name"] == "query_payment"
        assert tool_pay_ev["arguments"] == {"order_id": "A1002"}
        assert tool_pay_ev["status"] == "ok"
        assert tool_pay_ev["result"]["successful_payment_count"] == 2

        llm_ev_2 = events[4][1]
        assert llm_ev_2["iteration"] == 2

        val_ev = events[5][1]
        assert val_ev["valid"] is True
        assert val_ev["issues"] == []
        assert "598.00" in val_ev["summary"]

        route_ev = events[6][1]
        assert route_ev["priority"] == "高"
        assert route_ev["category"] == "支付与退款"
        assert route_ev["assigned_department"] == "售后组"
        assert route_ev["assigned_owner"] == "林悦"

        notif_ev = events[7][1]
        assert notif_ev["notification_status"] == "SENT"
        assert notif_ev["attempted"] is True

        completed_ev = events[8][1]
        detail = AdminTicketDetail.model_validate(completed_ev["detail"])
        assert detail.ticket_no == ticket_no
        assert detail.analysis_status == "SUCCEEDED"
        assert detail.ai_priority == "高"
        assert detail.ai_category == "支付与退款"
        assert detail.notification_status == "SENT"
        assert len(detail.analysis_runs) == 2
        assert detail.analysis_runs[1].status == "SUCCEEDED"
        assert len(detail.analysis_runs[1].tool_calls) == 2


def test_sse_reanalyze_failed_run_redacts_secrets_and_preserves_prior_snapshot(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    stub_notifier = StubNotifierAdapter()
    models: list[_ScriptedFakeModel] = [
        _ScriptedFakeModel(
            [
                AIMessage(
                    content=json.dumps(
                        {
                            "category": "其他",
                            "priority": "中",
                            "summary": "已保留的首次有效分析摘要。",
                            "suggestion": "首次有效建议。",
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        ),
        _ScriptedFakeModel(
            [
                RuntimeError(
                    "Upstream error with sk-test-secret-key and Bearer tok-secret-999"
                )
            ]
        ),
    ]
    adapter = LangGraphAnalyzerAdapter(
        settings=settings,
        db_path=settings.database_path,
        llm_factory=lambda _timeout: models.pop(0),
    )
    app = create_app(settings=settings, analyzer=adapter, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="订单 A1001 咨询", order_id="A1001")
        response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")

        assert response.status_code == 200
        assert "sk-test-secret-key" not in response.text
        assert "tok-secret-999" not in response.text

        events = _parse_sse_events(response.text)
        names = [name for name, _ in events]
        assert names == ["order_resolved", "llm_started", "failed"]

        failed_ev = events[-1][1]
        assert "sk-test-secret-key" not in failed_ev["error_message"]
        assert "tok-secret-999" not in failed_ev["error_message"]
        assert "[REDACTED]" in failed_ev["error_message"]

        detail = AdminTicketDetail.model_validate(failed_ev["detail"])
        assert detail.analysis_status == "FAILED"
        assert detail.ai_category == "其他"
        assert detail.ai_priority == "中"
        assert detail.ai_summary == "已保留的首次有效分析摘要。"
        assert detail.department_id == "support"
        assert detail.assignee_name == "周明"
        assert len(detail.analysis_runs) == 2
        assert detail.analysis_runs[1].status == "FAILED"


def test_sse_reanalyze_denied_tool_and_skipped_notification_payloads(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="订单 A1001 普通物流咨询", order_id="A1001")

        def run_with_denied_tool(req):
            if req.on_tool_call is not None:
                req.on_tool_call(
                    ToolCallRecord(
                        seq_no=1,
                        tool_name="query_order",
                        arguments={"order_id": "A1001"},
                        result={"denied": True, "reason": "Order access denied"},
                        latency_ms=4,
                    )
                )
            return AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="其他",
                priority="中",
                summary="订单归属受限，建议人工核查。",
                suggestion="请引导客户先完成邮箱验证。",
                usage=AnalysisUsage(50, 25, 75),
                latency_ms=15,
            )

        analyzer.set_handler(run_with_denied_tool)
        response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")
        assert response.status_code == 200

        events = _parse_sse_events(response.text)
        by_name = {name: payload for name, payload in events}
        assert by_name["tool_called"]["status"] == "denied"
        assert "denied" in by_name["tool_called"]["summary"].lower()
        assert by_name["notification_evaluated"]["notification_status"] == "NONE"
        assert by_name["notification_evaluated"]["attempted"] is False
        assert by_name["notification_evaluated"]["reason"] == "priority_not_high"
        assert AdminTicketDetail.model_validate(by_name["completed"]["detail"]).ai_priority == "中"


def test_sse_reanalyze_pre_stream_http_errors_404_and_409(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        missing = client.post("/api/admin/tickets/TKT-00000000-9999/reanalyze/stream")
        assert missing.status_code == 404
        assert missing.headers["content-type"].startswith("application/json")
        assert missing.json()["detail"] == "Ticket not found"

        ticket_no = _seed_ticket(client, description="普通问题咨询", order_id=None)

        started = threading.Event()
        release = threading.Event()

        def blocking_handler(req):
            started.set()
            release.wait(timeout=3.0)
            return AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="技术问题",
                priority="中",
                summary="阻塞测试完成",
                suggestion="人工跟进。",
            )

        analyzer.set_handler(blocking_handler)
        result_holder: dict[str, int] = {}

        def run_first() -> None:
            resp = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze")
            result_holder["status_code"] = resp.status_code

        thread = threading.Thread(target=run_first, daemon=True)
        thread.start()
        try:
            assert started.wait(timeout=2.0)
            conflict = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")
            assert conflict.status_code == 409
            assert conflict.headers["content-type"].startswith("application/json")
            assert "in progress" in conflict.json()["detail"]
        finally:
            release.set()
            thread.join(timeout=3.0)

        assert result_holder["status_code"] == 200


def test_sse_reanalyze_enterprise_auth_and_same_origin_enforced_before_stream(
    tmp_path: Path,
    oidc_issuer,
) -> None:
    settings = make_enterprise_settings(tmp_path, oidc_issuer)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="企业模式工单", order_id="A1001")
        stream_path = f"/api/admin/tickets/{ticket_no}/reanalyze/stream"

        anon_resp = client.post(stream_path, headers={"Origin": TEST_PUBLIC_ORIGIN})
        assert anon_resp.status_code == 401
        assert anon_resp.headers["content-type"].startswith("application/json")

        login_customer = complete_login(client, oidc_issuer, groups=["unrelated-group"])
        assert login_customer.status_code == 303
        customer_resp = client.post(stream_path, headers={"Origin": TEST_PUBLIC_ORIGIN})
        assert customer_resp.status_code == 403
        assert customer_resp.headers["content-type"].startswith("application/json")

        login_operator = complete_login(client, oidc_issuer, groups=[TEST_STAFF_GROUP])
        assert login_operator.status_code == 303
        cross_origin_resp = client.post(
            stream_path, headers={"Origin": "https://evil.example"}
        )
        assert cross_origin_resp.status_code == 403
        assert cross_origin_resp.headers["content-type"].startswith("application/json")

        ok_resp = client.post(stream_path, headers={"Origin": TEST_PUBLIC_ORIGIN})
        assert ok_resp.status_code == 200
        assert ok_resp.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse_events(ok_resp.text)
        assert events[-1][0] == "completed"


def test_sse_reanalyze_client_disconnect_mid_stream_finalizes_run_without_deadlock(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="断流恢复测试", order_id="A1001")

        tool_emitted = threading.Event()
        allow_finish = threading.Event()
        worker_finished = threading.Event()

        def slow_handler(req):
            if req.on_tool_call is not None:
                req.on_tool_call(
                    ToolCallRecord(
                        seq_no=1,
                        tool_name="query_order",
                        arguments={"order_id": "A1001"},
                        result={"exists": True, "order_id": "A1001", "status": "已发货"},
                        latency_ms=3,
                    )
                )
            tool_emitted.set()
            allow_finish.wait(timeout=3.0)
            worker_finished.set()
            return AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="其他",
                priority="中",
                summary="断流后后台依然完成落库。",
                suggestion="继续跟进。",
                usage=AnalysisUsage(40, 20, 60),
                latency_ms=25,
            )

        analyzer.set_handler(slow_handler)

        with client.stream(
            "POST", f"/api/admin/tickets/{ticket_no}/reanalyze/stream"
        ) as stream_resp:
            assert stream_resp.status_code == 200
            for line in stream_resp.iter_lines():
                if line.startswith("event: order_resolved"):
                    break
            assert tool_emitted.wait(timeout=2.0)

        # Client has disconnected while analyzer is still running; now let it finish.
        allow_finish.set()
        assert worker_finished.wait(timeout=2.0)

        deadline = time.monotonic() + 2.0
        detail_json: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            detail_resp = client.get(f"/api/admin/tickets/{ticket_no}")
            assert detail_resp.status_code == 200
            candidate = detail_resp.json()
            if candidate["analysis_status"] != "PENDING":
                detail_json = candidate
                break
            time.sleep(0.02)

        assert detail_json is not None, "Run remained stuck in PENDING after disconnect"
        assert detail_json["analysis_status"] == "SUCCEEDED"
        assert detail_json["ai_summary"] == "断流后后台依然完成落库。"
        assert all(run["status"] != "PENDING" for run in detail_json["analysis_runs"])


def test_sync_reanalyze_endpoint_remains_unchanged(
    client: TestClient,
    fake_analyzer: FakeAnalyzerAdapter,
) -> None:
    ticket_no = _seed_ticket(client, description="同步重析回归测试", order_id="A1001")
    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="技术问题",
            priority="中",
            summary="同步接口返回完整 JSON。",
            suggestion="请技术核查。",
            usage=AnalysisUsage(90, 45, 135),
            latency_ms=20,
        )
    )
    response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    detail = AdminTicketDetail.model_validate(response.json())
    assert detail.analysis_status == "SUCCEEDED"
    assert detail.ai_category == "技术问题"
    assert detail.ai_summary == "同步接口返回完整 JSON。"
    assert len(detail.analysis_runs) == 2


def test_sse_reanalyze_validation_failure_emits_invalid_validation_before_failed(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    stub_notifier = StubNotifierAdapter()
    initial_model = _ScriptedFakeModel(
        [
            AIMessage(
                content=json.dumps(
                    {
                        "category": "其他",
                        "priority": "中",
                        "summary": "保留的初始摘要。",
                        "suggestion": "请人工处理。",
                    },
                    ensure_ascii=False,
                )
            )
        ]
    )
    bad_validation_model = _ScriptedFakeModel(
        [
            AIMessage(content="not-json-output-with-sk-test-secret-key"),
            AIMessage(content="still-not-json-output-with-sk-test-secret-key"),
        ]
    )
    active_model = {"current": initial_model}
    adapter = LangGraphAnalyzerAdapter(
        settings=settings,
        db_path=settings.database_path,
        llm_factory=lambda _timeout: active_model["current"],
    )
    app = create_app(settings=settings, analyzer=adapter, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="订单 A1001 咨询", order_id="A1001")
        active_model["current"] = bad_validation_model
        response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")

        assert response.status_code == 200
        assert "sk-test-secret-key" not in response.text

        events = _parse_sse_events(response.text)
        assert [name for name, _ in events] == [
            "order_resolved",
            "llm_started",
            "validation_completed",
            "failed",
        ]
        val_ev = events[2][1]
        assert val_ev["valid"] is False
        assert len(val_ev["issues"]) == 1
        detail = AdminTicketDetail.model_validate(events[3][1]["detail"])
        assert detail.analysis_status == "FAILED"
        assert detail.ai_summary == "保留的初始摘要。"


def test_sse_reanalyze_notification_failed_and_unknown_outcomes(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        t_fail = _seed_ticket(client, description="高优告警失败测试", order_id="A1002")
        analyzer.queue_outcome(
            AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="技术问题",
                priority="高",
                summary="核心服务异常",
                suggestion="立即排查。",
            )
        )
        stub_notifier.queue_outcome(
            DeliveryOutcome(
                status="FAILED",
                http_status=500,
                error_message="mock failure with sk-test-secret-key",
                latency_ms=11,
            )
        )
        resp_fail = client.post(f"/api/admin/tickets/{t_fail}/reanalyze/stream")
        assert resp_fail.status_code == 200
        assert "sk-test-secret-key" not in resp_fail.text
        fail_events = {name: payload for name, payload in _parse_sse_events(resp_fail.text)}
        assert fail_events["notification_evaluated"]["notification_status"] == "FAILED"
        assert fail_events["notification_evaluated"]["attempted"] is True
        assert fail_events["notification_evaluated"]["http_status"] == 500
        assert "[REDACTED]" in fail_events["notification_evaluated"]["error_message"]
        assert (
            AdminTicketDetail.model_validate(fail_events["completed"]["detail"]).notification_status
            == "FAILED"
        )

        t_unknown = _seed_ticket(client, description="高优告警超时测试", order_id="A1002")
        analyzer.queue_outcome(
            AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="技术问题",
                priority="高",
                summary="核心服务超时",
                suggestion="立即排查。",
            )
        )
        stub_notifier.queue_outcome(
            DeliveryOutcome(
                status="UNKNOWN",
                http_status=None,
                error_message="Request timed out",
                latency_ms=2000,
            )
        )
        resp_unknown = client.post(f"/api/admin/tickets/{t_unknown}/reanalyze/stream")
        assert resp_unknown.status_code == 200
        unknown_events = {
            name: payload for name, payload in _parse_sse_events(resp_unknown.text)
        }
        assert unknown_events["notification_evaluated"]["notification_status"] == "UNKNOWN"
        assert unknown_events["notification_evaluated"]["attempted"] is True
        assert (
            AdminTicketDetail.model_validate(unknown_events["completed"]["detail"]).notification_status
            == "UNKNOWN"
        )


def test_sse_reanalyze_ambiguous_order_and_deadline_timeout(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, analysis_deadline_seconds=0.15)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(
            client,
            description="我的订单 A1001 和 A1002 都有问题",
            order_id=None,
        )

        release = threading.Event()

        def hanging_handler(req):
            release.wait(timeout=2.5)
            return AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="其他",
                priority="中",
                summary="late",
                suggestion="late",
            )

        analyzer.set_handler(hanging_handler)
        try:
            resp = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")
        finally:
            release.set()
        assert resp.status_code == 200
        events = _parse_sse_events(resp.text)
        assert [name for name, _ in events] == ["order_resolved", "failed"]
        assert events[0][1]["order_source"] == "AMBIGUOUS"
        assert events[0][1]["order_candidates"] == ["A1001", "A1002"]
        assert events[0][1]["effective_order_id"] is None
        assert events[0][1]["status"] == "ambiguous"
        assert "deadline" in events[1][1]["error_message"].lower()
        detail = AdminTicketDetail.model_validate(events[1][1]["detail"])
        assert detail.analysis_status == "FAILED"


def test_sse_reanalyze_worker_fallback_emits_failed_even_if_snapshot_read_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    stub_notifier = StubNotifierAdapter()
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)

    with TestClient(app) as client:
        ticket_no = _seed_ticket(client, description="故障兜底测试", order_id="A1001")
        engine = app.state.engine

        def failing_execute(*_args, **_kwargs):
            raise RuntimeError("Worker crash with sk-test-secret-key")

        def failing_snapshot(_ticket_no: str):
            raise RuntimeError("Transient SQLite read error")

        monkeypatch.setattr(engine, "execute_reserved_reanalysis", failing_execute)
        monkeypatch.setattr(engine, "get_admin_ticket", failing_snapshot)

        response = client.post(f"/api/admin/tickets/{ticket_no}/reanalyze/stream")
        assert response.status_code == 200
        assert "sk-test-secret-key" not in response.text
        events = _parse_sse_events(response.text)
        assert [name for name, _ in events] == ["failed"]
        assert "[REDACTED]" in events[0][1]["error_message"]
        assert events[0][1]["detail"] is None
