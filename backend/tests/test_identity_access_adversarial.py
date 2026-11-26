"""Adversarial coverage for concurrent confirmation and staff audit provenance."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import uuid

from fastapi.testclient import TestClient

from app.engine import TicketEngine
from app.schemas import TicketCreateRequest
from app.seams import AnalysisOutcome, DeliveryOutcome
from tests.conftest import (
    FakeAnalyzerAdapter,
    FakeMailer,
    StubNotifierAdapter,
    TEST_PUBLIC_ORIGIN,
    complete_login,
    count_rows,
    make_enterprise_settings,
    query_all,
    query_one,
    verification_token_from_mail,
)

DEFAULT_EMAIL = "lin@example.test"
_CONFIRMATION_THREADS = 4
_MANUAL_EVENT_TYPES = {
    "STATUS_CHANGED",
    "PUBLIC_REPLY_UPDATED",
    "NOTIFICATION_RETRY_REQUESTED",
}
_AUTOMATIC_EVENT_TYPES = {
    "TICKET_CREATED",
    "ANALYSIS_SUCCEEDED",
    "EMAIL_VERIFICATION_SENT",
    "NOTIFICATION_FAILED",
    "NOTIFICATION_SENT",
}


def test_concurrent_confirmations_bind_the_mailbox_once(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> None:
    settings = make_enterprise_settings(tmp_path, oidc_issuer)
    engine = TicketEngine(
        settings.database_path,
        fake_analyzer,
        stub_notifier,
        settings,
        mailer=fake_mailer,
    )
    receipt, _ = engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Lin",
            customer_email=DEFAULT_EMAIL,
            description="请检查订单 A1002 的扣款记录",
            order_id="A1002",
        )
    )
    token = verification_token_from_mail(fake_mailer.messages[0])
    ticket = query_one(
        settings, "SELECT id FROM tickets WHERE ticket_no = ?", (receipt.ticket_no,)
    )
    ticket_id = int(ticket["id"])
    runs_before = count_rows(
        settings,
        "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?",
        (ticket_id,),
    )
    requests_before = len(fake_analyzer.requests)
    barrier = Barrier(_CONFIRMATION_THREADS)

    def confirm() -> str:
        barrier.wait(timeout=5.0)
        return engine.verify_email(token)

    with ThreadPoolExecutor(max_workers=_CONFIRMATION_THREADS) as pool:
        futures = [pool.submit(confirm) for _ in range(_CONFIRMATION_THREADS)]
        outcomes = [future.result(timeout=10.0) for future in futures]

    assert outcomes.count("verified") == 1
    assert outcomes.count("already_verified") == _CONFIRMATION_THREADS - 1

    bound = query_one(
        settings,
        "SELECT verified_email, email_verified_at FROM tickets WHERE id = ?",
        (ticket_id,),
    )
    assert bound["verified_email"] == DEFAULT_EMAIL
    assert bound["email_verified_at"] is not None

    verified_events = query_all(
        settings,
        "SELECT * FROM ticket_events WHERE ticket_id = ? AND event_type = 'EMAIL_VERIFIED'",
        (ticket_id,),
    )
    assert len(verified_events) == 1
    assert verified_events[0]["actor"] == "customer"
    assert token not in verified_events[0]["payload_json"]

    verification = query_one(
        settings,
        "SELECT consumed_at FROM ticket_email_verifications WHERE ticket_id = ?",
        (ticket_id,),
    )
    assert verification["consumed_at"] is not None
    assert (
        count_rows(
            settings,
            "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?",
            (ticket_id,),
        )
        == runs_before
    )
    assert len(fake_analyzer.requests) == requests_before


def test_operator_mutations_record_issuer_subject_and_automatic_events_stay_system(
    enterprise_client: TestClient,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    oidc_issuer,
) -> None:
    fake_analyzer.queue_outcome(
        AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="支付与退款",
            priority="高",
            summary="订单 A1002 存在两笔成功扣款",
            suggestion="核实重复扣款并联系客户处理。",
        )
    )
    stub_notifier.queue_outcome(
        DeliveryOutcome(status="FAILED", http_status=500, error_message="mock failure")
    )
    created = enterprise_client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": DEFAULT_EMAIL,
            "description": "请检查订单 A1002 的扣款记录",
            "order_id": "A1002",
        },
    )
    assert created.status_code == 201
    ticket_no = created.json()["ticket_no"]

    login = complete_login(enterprise_client, oidc_issuer)
    assert login.status_code == 303
    operator_actor = f"{oidc_issuer.issuer}#{oidc_issuer.identity.subject}"
    same_origin = {"Origin": TEST_PUBLIC_ORIGIN}

    patched = enterprise_client.patch(
        f"/api/admin/tickets/{ticket_no}",
        json={"status": "处理中", "public_reply": "已收到您的反馈"},
        headers=same_origin,
    )
    assert patched.status_code == 200

    retried = enterprise_client.post(
        f"/api/admin/tickets/{ticket_no}/notifications/retry",
        headers=same_origin,
    )
    assert retried.status_code == 200
    assert retried.json()["notification_status"] == "SENT"

    events = retried.json()["ticket_events"]
    seen_types = {event["event_type"] for event in events}
    assert _MANUAL_EVENT_TYPES <= seen_types
    assert _AUTOMATIC_EVENT_TYPES <= seen_types
    for event in events:
        if event["event_type"] in _MANUAL_EVENT_TYPES:
            assert event["actor"] == operator_actor, event
        if event["event_type"] in _AUTOMATIC_EVENT_TYPES:
            assert event["actor"] == "system", event
    assert all(event["actor"] != "demo_admin" for event in events)
