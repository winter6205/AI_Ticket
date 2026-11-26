"""Shared test fixtures and deterministic seam fakes for backend tests."""

from collections.abc import Callable
from pathlib import Path
import threading
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.engine import TicketEngine
from app.main import create_app
from app.seams import (
    AnalysisOutcome,
    AnalysisRequest,
    AnalysisUsage,
    DeliveryOutcome,
    ToolCallRecord,
)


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


@pytest.fixture
def fake_analyzer() -> FakeAnalyzerAdapter:
    return FakeAnalyzerAdapter()


@pytest.fixture
def stub_notifier() -> StubNotifierAdapter:
    return StubNotifierAdapter()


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
) -> TestClient:
    app = create_app(
        settings=settings,
        analyzer=fake_analyzer,
        notifier=stub_notifier,
    )
    with TestClient(app) as test_client:
        yield test_client
