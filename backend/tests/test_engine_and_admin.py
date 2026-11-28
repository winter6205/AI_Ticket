"""TicketEngine, reanalysis recovery, manual routing, and KPI tests."""

from contextlib import closing
from pathlib import Path
from threading import Event
from concurrent.futures import ThreadPoolExecutor
import time
import uuid

import pytest

from app.db import open_connection
from app.engine import TicketEngine
from app.errors import ConflictError
from app.schemas import TicketCreateRequest, TicketPatchRequest
from app.seams import AnalysisOutcome, AnalysisUsage, ToolCallRecord
from tests.conftest import FakeAnalyzerAdapter, StubNotifierAdapter, make_settings


def test_model_failure_preserves_ticket_and_partial_trace_then_reanalysis_recovers(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
) -> None:
    def failing_with_partial_trace(req):
        if req.on_tool_call is not None:
            req.on_tool_call(
                ToolCallRecord(
                    seq_no=1,
                    tool_name="query_order",
                    arguments={"order_id": "A1001"},
                    result={"exists": True, "order_id": "A1001", "status": "已发货"},
                    latency_ms=8,
                )
            )
        return AnalysisOutcome(
            succeeded=False,
            model_name="deepseek-flash",
            error_message="Upstream error using sk-test-secret-key",
            usage=AnalysisUsage(prompt_tokens=40, completion_tokens=None, total_tokens=None),
            latency_ms=30,
        )

    fake_analyzer.set_handler(failing_with_partial_trace)
    receipt, created = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Alice",
            customer_email="alice@example.test",
            description="订单 A1001 什么时候到？",
            order_id="A1001",
        )
    )
    assert created is True

    detail_fail = engine.get_admin_ticket(receipt.ticket_no)
    assert detail_fail.analysis_status == "FAILED"
    assert "sk-test-secret-key" not in (detail_fail.analysis_error or "")
    assert "[REDACTED]" in (detail_fail.analysis_error or "")
    assert len(detail_fail.analysis_runs) == 1
    assert detail_fail.analysis_runs[0].run_no == 1
    assert detail_fail.analysis_runs[0].status == "FAILED"
    assert len(detail_fail.analysis_runs[0].tool_calls) == 1
    assert detail_fail.analysis_runs[0].tool_calls[0].tool_name == "query_order"

    fake_analyzer.set_handler(None)
    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="其他",
            priority="中",
            summary="客户咨询订单 A1001 物流进度",
            suggestion="订单已发货，请提供物流单号给客户。",
            usage=AnalysisUsage(prompt_tokens=120, completion_tokens=60, total_tokens=180),
            tool_calls=[
                ToolCallRecord(
                    seq_no=1,
                    tool_name="query_order",
                    arguments={"order_id": "A1001"},
                    result={"exists": True, "order_id": "A1001", "status": "已发货"},
                    latency_ms=5,
                )
            ],
            latency_ms=45,
        )
    )
    detail_ok = engine.reanalyze_ticket(receipt.ticket_no)
    assert detail_ok.analysis_status == "SUCCEEDED"
    assert detail_ok.ai_category == "其他"
    assert detail_ok.ai_priority == "中"
    assert detail_ok.department_id == "support"
    assert detail_ok.assignee_name == "周明"
    assert len(detail_ok.analysis_runs) == 2
    assert detail_ok.analysis_runs[1].run_no == 2
    assert detail_ok.analysis_runs[1].trigger_type == "MANUAL"

    fake_analyzer.queue_outcome(RuntimeError("Timeout during run 3"))
    detail_later_fail = engine.reanalyze_ticket(receipt.ticket_no)
    assert detail_later_fail.analysis_status == "FAILED"
    assert detail_later_fail.ai_category == "其他"
    assert detail_later_fail.ai_priority == "中"
    assert detail_later_fail.ai_summary == "客户咨询订单 A1001 物流进度"
    assert detail_later_fail.department_id == "support"
    assert detail_later_fail.assignee_name == "周明"
    assert len(detail_later_fail.analysis_runs) == 3
    assert detail_later_fail.analysis_runs[2].status == "FAILED"


def test_manual_routing_override_survives_reanalysis_and_preserves_ai_category(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="支付与退款",
            priority="高",
            summary="订单 A1002 存在两笔成功扣款",
            suggestion="请核实重复扣款并联系客户处理退款。",
            usage=AnalysisUsage(200, 100, 300),
        )
    )
    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Bob",
            customer_email="bob@example.test",
            description="订单 A1002 被扣款两次，请核实",
            order_id="A1002",
        )
    )
    assert len(stub_notifier.sent_texts) == 1

    patched = engine.update_ticket(
        receipt.ticket_no,
        TicketPatchRequest(
            status="处理中",
            department_id="tech",
            assignee_name="张工",
        ),
    )
    assert patched.ai_category == "支付与退款"
    assert patched.department_id == "tech"
    assert patched.assignee_name == "张工"
    assert patched.assignee_overridden is True
    assert len(stub_notifier.sent_texts) == 1
    assert any(
        ev.event_type == "ASSIGNEE_CHANGED" and ev.actor == "demo_admin"
        for ev in patched.ticket_events
    )

    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="技术问题",
            priority="高",
            summary="支付接口报错导致重复扣款",
            suggestion="技术排查支付回调幂等性。",
            usage=AnalysisUsage(180, 90, 270),
        )
    )
    reanalyzed = engine.reanalyze_ticket(receipt.ticket_no)
    assert reanalyzed.ai_category == "技术问题"
    assert reanalyzed.department_id == "tech"
    assert reanalyzed.assignee_name == "张工"
    assert len(stub_notifier.sent_texts) == 1


def test_competing_reanalysis_returns_conflict(
    tmp_path: Path,
    stub_notifier: StubNotifierAdapter,
) -> None:
    started = Event()
    release = Event()
    settings = make_settings(tmp_path)
    analyzer = FakeAnalyzerAdapter()
    engine = TicketEngine(settings.database_path, analyzer, stub_notifier, settings)

    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Carol",
            customer_email="carol@example.test",
            description="请帮忙检查页面报错问题",
        )
    )

    def blocking_handler(req):
        started.set()
        release.wait(timeout=3.0)
        return AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="技术问题",
            priority="中",
            summary="页面报错",
            suggestion="技术核查前端日志。",
        )

    analyzer.set_handler(blocking_handler)
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(engine.reanalyze_ticket, receipt.ticket_no)
        assert started.wait(timeout=2.0)
        with pytest.raises(ConflictError):
            engine.reanalyze_ticket(receipt.ticket_no)
        release.set()
        detail = fut.result(timeout=3.0)
        assert detail.analysis_status == "SUCCEEDED"


def test_kpi_tracks_unknown_usage_and_cost_alongside_filters_and_sandbox_seeds(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    settings,
) -> None:
    with closing(open_connection(settings.database_path)) as conn:
        orders = {
            row["order_id"]: row["status"]
            for row in conn.execute("SELECT order_id, status FROM mock_orders").fetchall()
        }
        assert orders == {
            "A1001": "已发货",
            "A1002": "待发货",
            "A1003": "已发货",
            "A1004": "待发货",
            "A1005": "已发货",
            "A1006": "已发货",
            "A1007": "待发货",
            "A1008": "已发货",
            "A1009": "待发货",
            "A1010": "已发货",
            "A1011": "已发货",
            "A1012": "待发货",
        }
        payments = conn.execute(
            "SELECT order_id, amount_cents, currency, status FROM mock_payments ORDER BY id"
        ).fetchall()
        assert [(p["order_id"], p["amount_cents"], p["currency"], p["status"]) for p in payments] == [
            ("A1001", 19900, "CNY", "SUCCESS"),
            ("A1002", 29900, "CNY", "SUCCESS"),
            ("A1002", 29900, "CNY", "SUCCESS"),
            ("A1003", 45900, "CNY", "SUCCESS"),
            ("A1004", 12900, "CNY", "SUCCESS"),
            ("A1005", 68900, "CNY", "SUCCESS"),
            ("A1006", 25900, "CNY", "SUCCESS"),
            ("A1007", 32800, "CNY", "SUCCESS"),
            ("A1008", 7999, "USD", "SUCCESS"),
            ("A1009", 5450, "CAD", "SUCCESS"),
            ("A1010", 12000, "USD", "SUCCESS"),
            ("A1011", 6999, "USD", "FAILED"),
            ("A1011", 6999, "USD", "SUCCESS"),
            ("A1012", 88900, "CNY", "FAILED"),
            ("A1012", 88900, "CNY", "SUCCESS"),
        ]

    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="技术问题",
            priority="高",
            summary="系统大面积宕机",
            suggestion="立即响应。",
            usage=AnalysisUsage(prompt_tokens=1000, completion_tokens=2000, total_tokens=3000),
        )
    )
    t1, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="User1",
            customer_email="u1@example.test",
            description="全站无法登录报错 502",
        )
    )

    time.sleep(0.01)
    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="custom-local-ollama",
            category="其他",
            priority="低",
            summary="普通咨询",
            suggestion="客服回复。",
            usage=AnalysisUsage(prompt_tokens=None, completion_tokens=None, total_tokens=None),
        )
    )
    t2, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="User2",
            customer_email="u2@example.test",
            description="批量采购有折扣吗？",
        )
    )

    filtered = engine.list_admin_tickets(priority="高", q="502")
    assert len(filtered.items) == 1
    assert filtered.items[0].ticket_no == t1.ticket_no
    assert filtered.kpi.total == 2
    assert filtered.kpi.pending == 2
    assert filtered.kpi.high_priority == 1
    assert filtered.kpi.total_tokens == 3000
    assert filtered.kpi.estimated_cost == pytest.approx(0.0007)
    assert filtered.kpi.unknown_usage_runs == 1
    assert filtered.kpi.unknown_cost_runs == 1

    all_list = engine.list_admin_tickets()
    assert [item.ticket_no for item in all_list.items] == [t2.ticket_no, t1.ticket_no]
