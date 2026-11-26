"""Notification idempotency, Feishu adapter semantics, concurrency, and recovery tests."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.channels.feishu import FeishuWebhookAdapter, sanitize_destination_id
from app.db import init_db, open_connection, write_transaction
from app.engine import TicketEngine
from app.errors import BadRequestError, ConflictError
from app.main import create_app
from app.schemas import TicketCreateRequest, TicketPatchRequest
from app.seams import AnalysisOutcome, AnalysisUsage, DeliveryOutcome
from tests.conftest import FakeAnalyzerAdapter, StubNotifierAdapter, make_settings


def _high_priority_outcome(summary: str = "订单 A1002 存在两笔成功支付") -> AnalysisOutcome:
    return AnalysisOutcome(
        succeeded=True,
        model_name="deepseek-flash",
        category="支付与退款",
        priority="高",
        summary=summary,
        suggestion="核实重复扣款并联系客户处理。",
        usage=AnalysisUsage(100, 50, 150),
    )


def test_feishu_adapter_classifies_sent_mock_fail_generic_500_timeout_and_sanitizes() -> None:
    safe_dest = sanitize_destination_id(
        "https://user:pass@open.feishu.cn/open-apis/bot/v2/hook/secret-tok-99?sign=abc"
    )
    assert safe_dest == "https://open.feishu.cn/open-apis/bot/v2/hook/[REDACTED]"
    assert sanitize_destination_id("http://feishu-mock:9000/webhook") == (
        "http://feishu-mock:9000/webhook"
    )

    mock_fail_adapter = FeishuWebhookAdapter(
        webhook_url="http://feishu-mock:9000/webhook",
        trusted_mock_url="http://feishu-mock:9000/webhook",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(500, json={"code": 500, "msg": "mock failure"})
        ),
    )
    assert mock_fail_adapter.send_text("hello").status == "FAILED"

    generic_500_adapter = FeishuWebhookAdapter(
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/secret-tok-99",
        trusted_mock_url="http://feishu-mock:9000/webhook",
        secrets=("secret-tok-99",),
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                500, json={"code": 500, "msg": "mock failure secret-tok-99"}
            )
        ),
    )
    generic_outcome = generic_500_adapter.send_text("hello")
    assert generic_outcome.status == "UNKNOWN"
    assert "secret-tok-99" not in (generic_outcome.error_message or "")

    timeout_calls = 0

    def raise_timeout(req: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("timed out after 6s", request=req)

    timeout_adapter = FeishuWebhookAdapter(
        webhook_url="http://feishu-mock:9000/webhook",
        trusted_mock_url="http://feishu-mock:9000/webhook",
        transport=httpx.MockTransport(raise_timeout),
    )
    timeout_outcome = timeout_adapter.send_text("hello")
    assert timeout_outcome.status == "UNKNOWN"
    assert timeout_calls == 1


def test_sent_notification_is_permanent_and_includes_all_five_elements(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    fake_analyzer.queue_outcome(_high_priority_outcome())
    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Lin",
            customer_email="lin@example.test",
            description="订单 A1002 扣款两次",
            order_id="A1002",
        )
    )
    assert len(stub_notifier.sent_texts) == 1
    sent_text = stub_notifier.sent_texts[0]
    for required in (receipt.ticket_no, "订单 A1002 存在两笔成功支付", "高", "售后组", "林悦"):
        assert required in sent_text

    fake_analyzer.queue_outcome(_high_priority_outcome("重新分析高优摘要"))
    detail = engine.reanalyze_ticket(receipt.ticket_no)
    assert detail.notification_status == "SENT"
    assert len(stub_notifier.sent_texts) == 1

    with pytest.raises(ConflictError):
        engine.retry_notification(receipt.ticket_no)
    assert len(stub_notifier.sent_texts) == 1


def test_failed_notification_retries_with_updated_routing_and_rejects_raced_retry(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    fake_analyzer.queue_outcome(_high_priority_outcome())
    stub_notifier.queue_outcome(
        DeliveryOutcome(status="FAILED", http_status=500, error_message="mock failure")
    )
    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Lin",
            customer_email="lin@example.test",
            description="订单 A1002 扣款两次",
            order_id="A1002",
        )
    )
    detail = engine.get_admin_ticket(receipt.ticket_no)
    assert detail.notification_status == "FAILED"
    assert len(stub_notifier.sent_texts) == 1

    engine.update_ticket(
        receipt.ticket_no,
        TicketPatchRequest(department_id="tech", assignee_name="陈工"),
    )

    send_started = Event()
    release_send = Event()

    def slow_send(text: str) -> DeliveryOutcome:
        send_started.set()
        release_send.wait(timeout=3.0)
        return DeliveryOutcome(status="SENT", http_status=200, latency_ms=15)

    stub_notifier.set_handler(slow_send)
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(engine.retry_notification, receipt.ticket_no)
        assert send_started.wait(timeout=2.0)
        with pytest.raises(ConflictError):
            engine.retry_notification(receipt.ticket_no)
        release_send.set()
        retried = fut.result(timeout=3.0)

    assert retried.notification_status == "SENT"
    assert len(retried.notification_attempts) == 2
    assert len(stub_notifier.sent_texts) == 2
    assert "技术组" in stub_notifier.sent_texts[1]
    assert "陈工" in stub_notifier.sent_texts[1]


def test_unrelated_ticket_write_succeeds_while_notification_send_is_blocked(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    send_started = Event()
    release_send = Event()

    def blocked_send(text: str) -> DeliveryOutcome:
        send_started.set()
        release_send.wait(timeout=3.0)
        return DeliveryOutcome(status="SENT", http_status=200)

    stub_notifier.set_handler(blocked_send)
    fake_analyzer.queue_outcome(_high_priority_outcome())

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(
            engine.submit_ticket,
            TicketCreateRequest(
                submission_id=uuid.uuid4(),
                customer_name="First",
                customer_email="first@example.test",
                description="订单 A1002 重复扣款",
                order_id="A1002",
            ),
        )
        assert send_started.wait(timeout=2.0)

        fake_analyzer.queue_outcome(
            AnalysisOutcome(
                succeeded=True,
                model_name="deepseek-flash",
                category="其他",
                priority="低",
                summary="普通咨询",
                suggestion="人工回复。",
            )
        )
        second_receipt, created = engine.submit_ticket(
            TicketCreateRequest(
                submission_id=uuid.uuid4(),
                customer_name="Second",
                customer_email="second@example.test",
                description="批量采购有优惠吗？",
            )
        )
        assert created is True
        assert second_receipt.ticket_no != ""

        release_send.set()
        first_receipt, _ = fut.result(timeout=3.0)
        assert engine.get_admin_ticket(first_receipt.ticket_no).notification_status == "SENT"


def test_unknown_retry_requires_confirmation_and_current_attempt_id(
    engine: TicketEngine,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    fake_analyzer.queue_outcome(_high_priority_outcome())
    stub_notifier.queue_outcome(
        DeliveryOutcome(status="UNKNOWN", http_status=None, error_message="timeout")
    )
    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Lin",
            customer_email="lin@example.test",
            description="订单 A1002 扣款两次",
            order_id="A1002",
        )
    )
    detail = engine.get_admin_ticket(receipt.ticket_no)
    assert detail.notification_status == "UNKNOWN"
    attempt_id = detail.notification_attempts[0].id
    assert detail.current_notification_attempt_id == attempt_id

    with pytest.raises(BadRequestError):
        engine.retry_notification(receipt.ticket_no)
    with pytest.raises(BadRequestError):
        engine.retry_notification(
            receipt.ticket_no, confirm_unknown=True, expected_attempt_id=None
        )
    with pytest.raises(ConflictError):
        engine.retry_notification(
            receipt.ticket_no, confirm_unknown=True, expected_attempt_id=attempt_id + 99
        )

    retried = engine.retry_notification(
        receipt.ticket_no, confirm_unknown=True, expected_attempt_id=attempt_id
    )
    assert retried.notification_status == "SENT"
    assert retried.current_notification_attempt_id == retried.notification_attempts[-1].id
    assert retried.current_notification_attempt_id != attempt_id
    assert len(stub_notifier.sent_texts) == 2

    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="其他",
            priority="低",
            summary="普通咨询",
            suggestion="人工回复。",
        )
    )
    low_receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Low",
            customer_email="low@example.test",
            description="批量采购有优惠吗？",
        )
    )
    assert engine.get_admin_ticket(low_receipt.ticket_no).current_notification_attempt_id is None
    with pytest.raises(BadRequestError):
        engine.retry_notification(low_receipt.ticket_no)


def test_startup_recovery_marks_abandoned_sending_unknown_and_pending_analysis_failed(
    tmp_path: Path,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    settings = make_settings(tmp_path)
    init_db(settings.database_path)

    with closing(open_connection(settings.database_path)) as conn:
        with write_transaction(conn):
            c1 = conn.execute(
                """
                INSERT INTO tickets (
                    ticket_no, submission_id, submission_fingerprint,
                    customer_name, customer_email, submitted_order_id,
                    effective_order_id, order_source, order_candidates_json,
                    original_receipt_json, description, status,
                    ai_category, ai_priority, ai_summary, ai_suggestion,
                    analysis_status, notification_status, department_id,
                    assignee_name, assignee_overridden, created_at, updated_at
                ) VALUES (
                    'TKT-20261126-0001', ?, 'fp1',
                    'Lin', 'lin@example.test', 'A1002',
                    'A1002', 'FIELD', '["A1002"]',
                    '{}', '订单 A1002 扣款两次', '待处理',
                    '支付与退款', '高', '摘要', '建议',
                    'SUCCEEDED', 'SENDING', 'after_sales',
                    '林悦', 0, '2026-11-26T09:00:00Z', '2026-11-26T09:00:00Z'
                )
                """,
                (str(uuid.uuid4()),),
            )
            t1_id = int(c1.lastrowid)
            conn.execute(
                """
                INSERT INTO notification_attempts (
                    ticket_id, event_type, trigger_type, destination_id,
                    payload_text, status, created_at
                ) VALUES (?, 'HIGH_PRIORITY_ALERT', 'AUTO', 'http://feishu-mock:9000/webhook', 'payload', 'SENDING', '2026-11-26T09:00:00Z')
                """,
                (t1_id,),
            )

            c2 = conn.execute(
                """
                INSERT INTO tickets (
                    ticket_no, submission_id, submission_fingerprint,
                    customer_name, customer_email, submitted_order_id,
                    effective_order_id, order_source, order_candidates_json,
                    original_receipt_json, description, status,
                    analysis_status, notification_status,
                    assignee_overridden, created_at, updated_at
                ) VALUES (
                    'TKT-20261126-0002', ?, 'fp2',
                    'Bob', 'bob@example.test', NULL,
                    NULL, 'NONE', '[]',
                    '{}', '页面一直报错', '待处理',
                    'PENDING', 'NONE',
                    0, '2026-11-26T09:01:00Z', '2026-11-26T09:01:00Z'
                )
                """,
                (str(uuid.uuid4()),),
            )
            t2_id = int(c2.lastrowid)
            conn.execute(
                """
                INSERT INTO analysis_runs (
                    ticket_id, run_no, trigger_type, status, model_name, created_at
                ) VALUES (?, 1, 'AUTO', 'PENDING', 'deepseek-flash', '2026-11-26T09:01:00Z')
                """,
                (t2_id,),
            )

    app = create_app(
        settings=settings, analyzer=fake_analyzer, notifier=stub_notifier
    )
    with TestClient(app) as client:
        assert len(stub_notifier.sent_texts) == 0
        assert len(fake_analyzer.requests) == 0

        d1 = client.get("/api/admin/tickets/TKT-20261126-0001").json()
        assert d1["notification_status"] == "UNKNOWN"
        assert d1["notification_attempts"][0]["status"] == "UNKNOWN"
        assert any(
            e["actor"] == "system" and e["event_type"] == "NOTIFICATION_UNKNOWN"
            for e in d1["ticket_events"]
        )

        d2 = client.get("/api/admin/tickets/TKT-20261126-0002").json()
        assert d2["analysis_status"] == "FAILED"
        assert d2["analysis_runs"][0]["status"] == "FAILED"
        assert any(
            e["actor"] == "system" and e["event_type"] == "ANALYSIS_FAILED"
            for e in d2["ticket_events"]
        )
