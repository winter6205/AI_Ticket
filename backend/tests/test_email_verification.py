"""Customer mailbox verification, resend lifecycle, and enterprise startup wiring."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import uuid

from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError
import pytest

from app.ai.sandbox_ownership import SandboxOwnershipConfigError
from app.channels.mail import OutboxMailer, build_mailer
from app.config import Settings
from app.constants import PUBLIC_TICKET_FIELDS
from app.db import open_connection
from app.engine import TicketEngine
from app.main import create_app
from app.schemas import TicketCreateRequest
from app.seams import DeliveryOutcome, MailMessage
from app.verification import hash_verification_token
from tests.conftest import (
    FakeAnalyzerAdapter,
    FakeMailer,
    StubNotifierAdapter,
    TEST_PUBLIC_ORIGIN,
    complete_login,
    make_enterprise_settings,
    make_settings,
)

DEFAULT_EMAIL = "lin@example.test"
LOOKUP_NOT_FOUND = "未找到匹配的工单，请核对工单编号与邮箱"
_TOKEN_PATTERN = re.compile(r"[?&]token=([A-Za-z0-9_\-]+)")

VERIFY_URL = "/api/public/tickets/verify-email"
RESEND_URL = "/api/public/tickets/verification/resend"


def _submission_body(
    *, submission_id: str | None = None, email: str = DEFAULT_EMAIL
) -> dict[str, str]:
    return {
        "submission_id": submission_id or str(uuid.uuid4()),
        "customer_name": "Lin",
        "customer_email": email,
        "description": "请检查订单 A1002 的扣款记录",
        "order_id": "A1002",
    }


def _submit(client: TestClient, **overrides: str) -> tuple[dict, dict]:
    body = _submission_body(**overrides)
    response = client.post("/api/public/tickets", json=body)
    assert response.status_code == 201, response.text
    return response.json(), body


def _fetchone(
    settings: Settings, sql: str, params: tuple = ()
) -> sqlite3.Row:
    with closing(open_connection(settings.database_path)) as conn:
        row = conn.execute(sql, params).fetchone()
    assert row is not None
    return row


def _fetchall(
    settings: Settings, sql: str, params: tuple = ()
) -> list[sqlite3.Row]:
    with closing(open_connection(settings.database_path)) as conn:
        return conn.execute(sql, params).fetchall()


def _count(settings: Settings, sql: str, params: tuple = ()) -> int:
    return int(_fetchone(settings, sql, params)[0])


def _table_exists(settings: Settings, table_name: str) -> bool:
    with closing(open_connection(settings.database_path)) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
    return row is not None


def _token_from_message(message: MailMessage) -> str:
    match = _TOKEN_PATTERN.search(message.body)
    assert match is not None, "verification link missing from mail body"
    return match.group(1)


def _ticket_row(settings: Settings, ticket_no: str) -> sqlite3.Row:
    return _fetchone(
        settings, "SELECT * FROM tickets WHERE ticket_no = ?", (ticket_no,)
    )


def _ticket_events(
    settings: Settings, ticket_id: int, event_type: str
) -> list[sqlite3.Row]:
    return _fetchall(
        settings,
        "SELECT * FROM ticket_events WHERE ticket_id = ? AND event_type = ? ORDER BY id",
        (ticket_id, event_type),
    )


def _reanalyze(client: TestClient, ticket_no: str):
    return client.post(
        f"/api/admin/tickets/{ticket_no}/reanalyze",
        headers={"Origin": TEST_PUBLIC_ORIGIN},
    )


def test_enterprise_submission_creates_unverified_ticket_and_one_verification_mail(
    enterprise_client: TestClient,
    enterprise_settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    fake_mailer: FakeMailer,
) -> None:
    receipt, body = _submit(enterprise_client)

    assert set(receipt) == set(PUBLIC_TICKET_FIELDS)
    ticket = _ticket_row(enterprise_settings, receipt["ticket_no"])
    assert ticket["customer_email"] == DEFAULT_EMAIL
    assert ticket["verified_email"] is None
    assert ticket["email_verified_at"] is None

    verification = _fetchone(
        enterprise_settings,
        "SELECT * FROM ticket_email_verifications WHERE ticket_id = ?",
        (ticket["id"],),
    )
    assert verification["email"] == DEFAULT_EMAIL
    assert verification["consumed_at"] is None

    assert len(fake_mailer.messages) == 1
    message = fake_mailer.messages[0]
    assert message.recipient == DEFAULT_EMAIL
    assert receipt["ticket_no"] in message.body
    assert f"{TEST_PUBLIC_ORIGIN}/verify-email?token=" in message.body
    token = _token_from_message(message)
    assert verification["token_hash"] == hash_verification_token(token)
    assert verification["token_hash"] != token

    assert len(fake_analyzer.requests) == 1
    analysis_request = fake_analyzer.requests[0]
    assert analysis_request.enforce_order_ownership is True
    assert analysis_request.verified_owner_email is None

    sent_events = _ticket_events(
        enterprise_settings, int(ticket["id"]), "EMAIL_VERIFICATION_SENT"
    )
    assert len(sent_events) == 1
    assert sent_events[0]["actor"] == "system"
    assert token not in sent_events[0]["payload_json"]

    replay = enterprise_client.post("/api/public/tickets", json=body)
    assert replay.status_code == 200
    assert replay.json() == receipt
    assert len(fake_mailer.messages) == 1
    assert len(fake_analyzer.requests) == 1


def test_verification_binds_mailbox_without_analysis_and_reanalysis_uses_it(
    enterprise_client: TestClient,
    enterprise_settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    fake_mailer: FakeMailer,
    oidc_issuer,
) -> None:
    receipt, _ = _submit(enterprise_client)
    token = _token_from_message(fake_mailer.messages[0])
    ticket = _ticket_row(enterprise_settings, receipt["ticket_no"])
    runs_before = _count(
        enterprise_settings,
        "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?",
        (ticket["id"],),
    )
    requests_before = len(fake_analyzer.requests)

    verified = enterprise_client.post(VERIFY_URL, json={"token": token})
    assert verified.status_code == 200
    assert verified.json() == {"status": "verified"}

    bound = _ticket_row(enterprise_settings, receipt["ticket_no"])
    assert bound["verified_email"] == DEFAULT_EMAIL
    assert bound["email_verified_at"] is not None
    verified_events = _ticket_events(
        enterprise_settings, int(ticket["id"]), "EMAIL_VERIFIED"
    )
    assert len(verified_events) == 1
    assert verified_events[0]["actor"] == "customer"
    assert (
        _count(
            enterprise_settings,
            "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?",
            (ticket["id"],),
        )
        == runs_before
    )
    assert len(fake_analyzer.requests) == requests_before

    repeated = enterprise_client.post(VERIFY_URL, json={"token": token})
    assert repeated.status_code == 200
    assert repeated.json() == {"status": "already_verified"}
    assert (
        len(_ticket_events(enterprise_settings, int(ticket["id"]), "EMAIL_VERIFIED"))
        == 1
    )
    assert len(fake_analyzer.requests) == requests_before

    login = complete_login(enterprise_client, oidc_issuer)
    assert login.status_code == 303
    reanalyzed = _reanalyze(enterprise_client, receipt["ticket_no"])
    assert reanalyzed.status_code == 200

    analysis_request = fake_analyzer.requests[-1]
    assert analysis_request.enforce_order_ownership is True
    assert analysis_request.verified_owner_email == DEFAULT_EMAIL
    detail = reanalyzed.json()
    assert detail["verified_email"] == DEFAULT_EMAIL
    assert detail["email_verified_at"] is not None
    requested_events = [
        event
        for event in detail["ticket_events"]
        if event["event_type"] == "ANALYSIS_REQUESTED"
    ]
    assert requested_events[-1]["actor"] == (
        f"{oidc_issuer.issuer}#{oidc_issuer.identity.subject}"
    )
    assert any(
        event["event_type"] == "ANALYSIS_SUCCEEDED" and event["actor"] == "system"
        for event in detail["ticket_events"]
    )


def test_expired_token_is_gone_and_resend_rotates_the_link(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> None:
    settings = make_enterprise_settings(
        tmp_path, oidc_issuer, email_verification_resend_seconds=0
    )
    app = create_app(
        settings=settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    with TestClient(app) as client:
        receipt, _ = _submit(client)
        old_token = _token_from_message(fake_mailer.messages[0])

        with closing(open_connection(settings.database_path)) as conn:
            conn.execute(
                "UPDATE ticket_email_verifications SET expires_at = '2000-01-01T00:00:00Z'"
            )

        expired = client.post(VERIFY_URL, json={"token": old_token})
        assert expired.status_code == 410
        assert _ticket_row(settings, receipt["ticket_no"])["verified_email"] is None

        resend = client.post(
            RESEND_URL,
            json={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
        )
        assert resend.status_code == 202
        assert resend.json() == {"status": "sent"}
        assert len(fake_mailer.messages) == 2
        new_token = _token_from_message(fake_mailer.messages[1])
        assert new_token != old_token
        rotated = _fetchone(
            settings,
            "SELECT token_hash, expires_at FROM ticket_email_verifications",
        )
        assert rotated["token_hash"] == hash_verification_token(new_token)
        assert rotated["expires_at"] > "2000-01-01T00:00:00Z"

        assert client.post(VERIFY_URL, json={"token": old_token}).status_code == 404
        verified = client.post(VERIFY_URL, json={"token": new_token})
        assert verified.status_code == 200
        assert verified.json() == {"status": "verified"}


def test_resend_within_cooldown_is_rejected(
    enterprise_client: TestClient, fake_mailer: FakeMailer
) -> None:
    receipt, _ = _submit(enterprise_client)

    rejected = enterprise_client.post(
        RESEND_URL,
        json={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
    )
    assert rejected.status_code == 429
    assert len(fake_mailer.messages) == 1


def test_resend_requires_the_lookup_pair_and_stops_after_verification(
    enterprise_client: TestClient,
    fake_mailer: FakeMailer,
) -> None:
    receipt, _ = _submit(enterprise_client)
    lookup_wrong = enterprise_client.get(
        "/api/public/tickets/lookup",
        params={"ticket_no": receipt["ticket_no"], "email": "other@example.test"},
    )
    assert lookup_wrong.status_code == 404
    assert lookup_wrong.json()["detail"] == LOOKUP_NOT_FOUND

    wrong_email = enterprise_client.post(
        RESEND_URL,
        json={"ticket_no": receipt["ticket_no"], "email": "other@example.test"},
    )
    wrong_number = enterprise_client.post(
        RESEND_URL,
        json={"ticket_no": "TKT-20260101-9999", "email": DEFAULT_EMAIL},
    )
    assert wrong_email.status_code == 404
    assert wrong_email.json() == lookup_wrong.json()
    assert wrong_number.json() == lookup_wrong.json()
    assert len(fake_mailer.messages) == 1

    token = _token_from_message(fake_mailer.messages[0])
    assert (
        enterprise_client.post(VERIFY_URL, json={"token": token}).status_code == 200
    )
    after = enterprise_client.post(
        RESEND_URL,
        json={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
    )
    assert after.status_code == 200
    assert after.json() == {"status": "already_verified"}
    assert len(fake_mailer.messages) == 1


def test_lookup_and_staff_session_are_not_ownership_proof(
    enterprise_client: TestClient,
    enterprise_settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    oidc_issuer,
) -> None:
    receipt, _ = _submit(enterprise_client)
    lookup = enterprise_client.get(
        "/api/public/tickets/lookup",
        params={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
    )
    assert lookup.status_code == 200
    assert set(lookup.json()) == set(PUBLIC_TICKET_FIELDS)

    login = complete_login(enterprise_client, oidc_issuer)
    assert login.status_code == 303
    reanalyzed = _reanalyze(enterprise_client, receipt["ticket_no"])
    assert reanalyzed.status_code == 200

    analysis_request = fake_analyzer.requests[-1]
    assert analysis_request.enforce_order_ownership is True
    assert analysis_request.verified_owner_email is None
    assert _ticket_row(enterprise_settings, receipt["ticket_no"])["verified_email"] is None
    assert reanalyzed.json()["verified_email"] is None


def test_enterprise_upgrade_preserves_legacy_ticket_and_binds_after_resend(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> None:
    demo_settings = make_settings(tmp_path)
    demo_engine = TicketEngine(
        demo_settings.database_path, fake_analyzer, stub_notifier, demo_settings
    )
    legacy_receipt, _ = demo_engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Legacy",
            customer_email=DEFAULT_EMAIL,
            description="历史工单在升级后仍可查询",
        )
    )
    legacy_ticket = _ticket_row(demo_settings, legacy_receipt.ticket_no)
    ticket_id = int(legacy_ticket["id"])
    runs_before = _count(
        demo_settings, "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?", (ticket_id,)
    )
    events_before = _count(
        demo_settings, "SELECT COUNT(*) FROM ticket_events WHERE ticket_id = ?", (ticket_id,)
    )

    enterprise_settings = make_enterprise_settings(tmp_path, oidc_issuer)
    app = create_app(
        settings=enterprise_settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    with TestClient(app) as client:
        preserved = _ticket_row(enterprise_settings, legacy_receipt.ticket_no)
        assert preserved["verified_email"] is None
        assert preserved["customer_email"] == DEFAULT_EMAIL
        assert (
            _count(
                enterprise_settings,
                "SELECT COUNT(*) FROM analysis_runs WHERE ticket_id = ?",
                (ticket_id,),
            )
            == runs_before
        )
        assert (
            _count(
                enterprise_settings,
                "SELECT COUNT(*) FROM ticket_events WHERE ticket_id = ?",
                (ticket_id,),
            )
            == events_before
        )

        lookup = client.get(
            "/api/public/tickets/lookup",
            params={"ticket_no": legacy_receipt.ticket_no, "email": DEFAULT_EMAIL},
        )
        assert lookup.status_code == 200

        complete_login(client, oidc_issuer)
        before_verification = _reanalyze(client, legacy_receipt.ticket_no)
        assert before_verification.status_code == 200
        assert fake_analyzer.requests[-1].verified_owner_email is None
        assert fake_analyzer.requests[-1].enforce_order_ownership is True

        resend = client.post(
            RESEND_URL,
            json={"ticket_no": legacy_receipt.ticket_no, "email": DEFAULT_EMAIL},
        )
        assert resend.status_code == 202
        token = _token_from_message(fake_mailer.messages[0])
        assert client.post(VERIFY_URL, json={"token": token}).status_code == 200

        after_verification = _reanalyze(client, legacy_receipt.ticket_no)
        assert after_verification.status_code == 200
        assert fake_analyzer.requests[-1].verified_owner_email == DEFAULT_EMAIL
        assert fake_analyzer.requests[-1].enforce_order_ownership is True


def test_demo_submission_sends_no_verification_and_keeps_anonymous_flow(
    tmp_path: Path,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> None:
    settings = make_settings(tmp_path)
    app = create_app(
        settings=settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    with TestClient(app) as client:
        receipt, _ = _submit(client)
        assert set(receipt) == set(PUBLIC_TICKET_FIELDS)
        assert fake_mailer.messages == []
        assert (
            _count(settings, "SELECT COUNT(*) FROM ticket_email_verifications") == 0
        )
        assert _table_exists(settings, "sandbox_order_owners") is False

        analysis_request = fake_analyzer.requests[0]
        assert analysis_request.enforce_order_ownership is False
        assert analysis_request.verified_owner_email is None

        lookup = client.get(
            "/api/public/tickets/lookup",
            params={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
        )
        assert lookup.status_code == 200
        assert client.post(VERIFY_URL, json={"token": "anything"}).status_code == 404
        assert (
            client.post(
                RESEND_URL,
                json={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
            ).status_code
            == 404
        )


def test_mail_failure_keeps_the_ticket_and_resend_recovers(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> None:
    settings = make_enterprise_settings(
        tmp_path, oidc_issuer, email_verification_resend_seconds=0
    )
    app = create_app(
        settings=settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    fake_mailer.queue_outcome(
        DeliveryOutcome(status="FAILED", error_message="smtp unavailable")
    )
    with TestClient(app) as client:
        receipt, _ = _submit(client)
        assert set(receipt) == set(PUBLIC_TICKET_FIELDS)
        assert _ticket_row(settings, receipt["ticket_no"])["verified_email"] is None
        assert len(fake_mailer.messages) == 1
        failed_token = _token_from_message(fake_mailer.messages[0])

        ticket = _ticket_row(settings, receipt["ticket_no"])
        failed_events = _ticket_events(
            settings, int(ticket["id"]), "EMAIL_VERIFICATION_FAILED"
        )
        assert len(failed_events) == 1
        assert failed_events[0]["actor"] == "system"
        assert failed_token not in failed_events[0]["payload_json"]
        assert "smtp unavailable" in failed_events[0]["payload_json"]

        resend = client.post(
            RESEND_URL,
            json={"ticket_no": receipt["ticket_no"], "email": DEFAULT_EMAIL},
        )
        assert resend.status_code == 202
        assert len(fake_mailer.messages) == 2
        recovered_token = _token_from_message(fake_mailer.messages[1])
        assert recovered_token != failed_token
        assert (
            client.post(VERIFY_URL, json={"token": recovered_token}).status_code
            == 200
        )
        assert (
            _ticket_row(settings, receipt["ticket_no"])["verified_email"]
            == DEFAULT_EMAIL
        )


def test_enterprise_startup_validates_and_reconciles_sandbox_order_owners(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    invalid = make_enterprise_settings(
        tmp_path, oidc_issuer, sandbox_order_owners={"A9999": "alice@example.test"}
    )
    with pytest.raises(SandboxOwnershipConfigError):
        TicketEngine(
            invalid.database_path, fake_analyzer, stub_notifier, invalid
        )

    settings = make_enterprise_settings(
        tmp_path,
        oidc_issuer,
        sandbox_order_owners={
            "A1001": "alice@example.test",
            "A1002": "bob@example.test",
        },
    )
    TicketEngine(settings.database_path, fake_analyzer, stub_notifier, settings)
    with closing(open_connection(settings.database_path)) as conn:
        grants = {
            row["order_id"]: row["owner_email"]
            for row in conn.execute(
                "SELECT order_id, owner_email FROM sandbox_order_owners"
            ).fetchall()
        }
    assert grants == {
        "A1001": "alice@example.test",
        "A1002": "bob@example.test",
    }

    reduced = make_enterprise_settings(
        tmp_path, oidc_issuer, sandbox_order_owners={"A1001": "alice@example.test"}
    )
    TicketEngine(reduced.database_path, fake_analyzer, stub_notifier, reduced)
    with closing(open_connection(reduced.database_path)) as conn:
        remaining = {
            row["order_id"]: row["owner_email"]
            for row in conn.execute(
                "SELECT order_id, owner_email FROM sandbox_order_owners"
            ).fetchall()
        }
    assert remaining == {"A1001": "alice@example.test"}


def test_sandbox_order_owners_env_accepts_blank_and_json(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SANDBOX_ORDER_OWNERS", "")
    assert make_settings(tmp_path).sandbox_order_owners == {}

    monkeypatch.setenv(
        "SANDBOX_ORDER_OWNERS", '{"A1001": "alice@example.test"}'
    )
    assert make_settings(tmp_path).sandbox_order_owners == {
        "A1001": "alice@example.test"
    }

    monkeypatch.setenv("SANDBOX_ORDER_OWNERS", "{not-json")
    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path)


def test_outbox_mailer_writes_restricted_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "mail" / "outbox.jsonl"
    outcome = OutboxMailer(path).send(
        MailMessage(recipient=DEFAULT_EMAIL, subject="验证主题", body="验证正文")
    )
    assert outcome.status == "SENT"
    assert path.stat().st_mode & 0o777 == 0o600
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert record["to"] == DEFAULT_EMAIL
    assert record["subject"] == "验证主题"
    assert record["body"] == "验证正文"
    assert record["created_at"].endswith("Z")


def test_build_mailer_defaults_to_outbox_beside_the_database(
    tmp_path: Path, oidc_issuer
) -> None:
    settings = make_enterprise_settings(tmp_path, oidc_issuer)
    outcome = build_mailer(settings).send(
        MailMessage(recipient=DEFAULT_EMAIL, subject="s", body="b")
    )
    assert outcome.status == "SENT"
    assert (tmp_path / "verification_outbox.jsonl").is_file()
