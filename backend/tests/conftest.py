"""Shared test fixtures and deterministic seam fakes for backend tests."""

from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import Settings
from app.db import open_connection
from app.engine import TicketEngine
from app.main import create_app
from app.seams import (
    AnalysisOutcome,
    AnalysisRequest,
    AnalysisUsage,
    DeliveryOutcome,
    MailMessage,
    ToolCallRecord,
)
from tests.oidc_issuer import OidcIssuer

TEST_PUBLIC_ORIGIN = "http://testserver"
TEST_STAFF_GROUP = "ai-ticket-operators"
TEST_SESSION_SECRET = "test-oidc-session-secret-0123456789abcdef"


class FakeAnalyzerAdapter:
    """Deterministic AnalyzerSeam implementation driven by a queued handler."""

    def __init__(
        self,
        handler: Callable[[AnalysisRequest], AnalysisOutcome] | None = None,
    ) -> None:
        self._handler = handler
        self._outcomes: list[AnalysisOutcome | Exception] = []
        self.requests: list[AnalysisRequest] = []
        self._lock = threading.Lock()

    def queue_outcome(self, outcome: AnalysisOutcome | Exception) -> None:
        with self._lock:
            self._outcomes.append(outcome)

    def set_handler(
        self, handler: Callable[[AnalysisRequest], AnalysisOutcome] | None
    ) -> None:
        self._handler = handler

    def analyze(self, request: AnalysisRequest) -> AnalysisOutcome:
        with self._lock:
            self.requests.append(request)
            queued = self._outcomes.pop(0) if self._outcomes else None

        if isinstance(queued, Exception):
            raise queued
        if queued is not None:
            for call in queued.tool_calls:
                if request.on_tool_call is not None:
                    request.on_tool_call(call)
            return queued
        if self._handler is not None:
            return self._handler(request)

        return AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="其他",
            priority="低",
            summary="普通咨询工单",
            suggestion="请客服人工跟进回复客户。",
            usage=AnalysisUsage(
                prompt_tokens=100,
                completion_tokens=50,
                total_tokens=150,
            ),
            latency_ms=25,
        )


class StubNotifierAdapter:
    """Deterministic NotifierSeam stub recording every outbound call."""

    def __init__(
        self,
        destination_id: str = "http://feishu-mock:9000/webhook",
        outcomes: list[DeliveryOutcome] | None = None,
    ) -> None:
        self._destination_id = destination_id
        self._outcomes = list(outcomes or [])
        self.sent_texts: list[str] = []
        self._handler: Callable[[str], DeliveryOutcome] | None = None
        self._lock = threading.Lock()

    @property
    def destination_id(self) -> str:
        return self._destination_id

    def queue_outcome(self, outcome: DeliveryOutcome) -> None:
        with self._lock:
            self._outcomes.append(outcome)

    def set_handler(
        self, handler: Callable[[str], DeliveryOutcome] | None
    ) -> None:
        self._handler = handler

    def send_text(self, text: str) -> DeliveryOutcome:
        with self._lock:
            self.sent_texts.append(text)
            queued = self._outcomes.pop(0) if self._outcomes else None
        if self._handler is not None:
            return self._handler(text)
        if queued is not None:
            return queued
        return DeliveryOutcome(status="SENT", http_status=200, latency_ms=10)


class FakeMailer:
    """Deterministic MailerSeam capturing messages and queued delivery outcomes."""

    def __init__(self) -> None:
        self.messages: list[MailMessage] = []
        self._outcomes: list[DeliveryOutcome] = []
        self._handler: Callable[[MailMessage], DeliveryOutcome] | None = None
        self._lock = threading.Lock()

    def queue_outcome(self, outcome: DeliveryOutcome) -> None:
        with self._lock:
            self._outcomes.append(outcome)

    def set_handler(
        self, handler: Callable[[MailMessage], DeliveryOutcome] | None
    ) -> None:
        self._handler = handler

    def send(self, message: MailMessage) -> DeliveryOutcome:
        with self._lock:
            self.messages.append(message)
            queued = self._outcomes.pop(0) if self._outcomes else None
        if self._handler is not None:
            return self._handler(message)
        if queued is not None:
            return queued
        return DeliveryOutcome(status="SENT", latency_ms=5)


_TOKEN_PATTERN = re.compile(r"[?&]token=([A-Za-z0-9_\-]+)")


def query_one(
    settings: Settings, sql: str, params: tuple = ()
) -> sqlite3.Row:
    with closing(open_connection(settings.database_path)) as conn:
        row = conn.execute(sql, params).fetchone()
    assert row is not None
    return row


def query_all(
    settings: Settings, sql: str, params: tuple = ()
) -> list[sqlite3.Row]:
    with closing(open_connection(settings.database_path)) as conn:
        return conn.execute(sql, params).fetchall()


def count_rows(settings: Settings, sql: str, params: tuple = ()) -> int:
    return int(query_one(settings, sql, params)[0])


def initialize_sandbox_ownership(
    db_path: str, owners: dict[str, str]
) -> None:
    # Lazy import keeps the app.ai package out of the shared fixture load path.
    from app.ai.sandbox_ownership import initialize
    from app.db import write_transaction

    with closing(open_connection(db_path)) as conn:
        with write_transaction(conn):
            initialize(conn, owners)


def verification_token_from_mail(message: MailMessage) -> str:
    match = _TOKEN_PATTERN.search(message.body)
    assert match is not None, "verification link missing from mail body"
    return match.group(1)


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    """Construct isolated Settings pointing at a temporary SQLite database."""
    defaults: dict[str, Any] = {
        "database_path": str(tmp_path / "tickets.db"),
        "model_api_key": "sk-test-secret-key",
        "feishu_webhook_url": "http://feishu-mock:9000/webhook",
        "trusted_mock_webhook_url": "http://feishu-mock:9000/webhook",
        "analysis_deadline_seconds": 5.0,
        "notification_deadline_seconds": 2.0,
        "enable_tracing": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def make_enterprise_settings(
    tmp_path: Path, issuer: OidcIssuer, **overrides: Any
) -> Settings:
    """Construct enterprise Settings bound to a local test issuer."""
    defaults: dict[str, Any] = {
        "auth_mode": "enterprise",
        "oidc_issuer": issuer.issuer,
        "oidc_client_id": issuer.client_id,
        "oidc_client_secret": issuer.client_secret,
        "oidc_staff_group": TEST_STAFF_GROUP,
        "public_origin": TEST_PUBLIC_ORIGIN,
        "oidc_session_secret": TEST_SESSION_SECRET,
        "session_cookie_secure": False,
    }
    defaults.update(overrides)
    return make_settings(tmp_path, **defaults)


def start_staff_login(
    client: TestClient, *, return_to: str = "/admin"
) -> httpx.Response:
    """Request the app login redirect without following it."""
    return client.get(
        "/api/auth/login",
        params={"return_to": return_to},
        follow_redirects=False,
    )


def authorize_at_issuer(authorize_url: str) -> str:
    """Approve at the real issuer and return the callback URL it redirects to."""
    with httpx.Client(follow_redirects=False, timeout=5.0) as http:
        response = http.get(authorize_url)
    assert response.status_code == 302, response.text
    return response.headers["location"]


def callback_target(callback_url: str) -> str:
    """Reduce the absolute callback URL to the path the app client can request."""
    parts = urlsplit(callback_url)
    return f"{parts.path}?{parts.query}" if parts.query else parts.path


def complete_login(
    client: TestClient,
    issuer: OidcIssuer,
    *,
    return_to: str = "/admin",
    groups: list[str] | None = None,
    callback_mutator: Callable[[str], str] | None = None,
) -> httpx.Response:
    """Run the full login redirect through the local issuer and app callback."""
    if groups is not None:
        issuer.identity.groups = list(groups)
    start = start_staff_login(client, return_to=return_to)
    assert start.status_code == 302, start.text
    callback_url = authorize_at_issuer(start.headers["location"])
    if callback_mutator is not None:
        callback_url = callback_mutator(callback_url)
    return client.get(callback_target(callback_url), follow_redirects=False)


@pytest.fixture
def fake_analyzer() -> FakeAnalyzerAdapter:
    return FakeAnalyzerAdapter()


@pytest.fixture
def stub_notifier() -> StubNotifierAdapter:
    return StubNotifierAdapter()


@pytest.fixture
def fake_mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def engine(
    settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> TicketEngine:
    return TicketEngine(
        db_path=settings.database_path,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        settings=settings,
    )


@pytest.fixture
def client(
    settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> TestClient:
    app = create_app(
        settings=settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def oidc_issuer() -> Iterator[OidcIssuer]:
    with OidcIssuer() as issuer:
        yield issuer


@pytest.fixture
def enterprise_settings(tmp_path: Path, oidc_issuer: OidcIssuer) -> Settings:
    return make_enterprise_settings(tmp_path, oidc_issuer)


@pytest.fixture
def enterprise_client(
    enterprise_settings: Settings,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
    fake_mailer: FakeMailer,
) -> Iterator[TestClient]:
    app = create_app(
        settings=enterprise_settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
        mailer=fake_mailer,
    )
    with TestClient(app) as test_client:
        yield test_client
