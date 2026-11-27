"""Seam protocols and data transfer dataclasses for AI analysis and delivery."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class ToolCallRecord:
    """Single read-only tool invocation captured during an analysis run."""

    seq_no: int
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    latency_ms: int


@dataclass
class AnalysisUsage:
    """Token counts reported by the underlying model provider."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class AnalysisProgressEvent:
    """Structured progress event emitted during analysis and triage."""

    event: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnalysisRequest:
    """Normalized ticket payload passed to an AnalyzerSeam implementation."""

    ticket_id: int
    ticket_no: str
    customer_name: str
    customer_email: str
    description: str
    submitted_order_id: str | None
    effective_order_id: str | None
    order_source: str
    order_candidates: list[str]
    deadline_seconds: float
    on_tool_call: Callable[[ToolCallRecord], None] | None = None
    on_progress: Callable[[AnalysisProgressEvent], None] | None = None
    enforce_order_ownership: bool = False
    verified_owner_email: str | None = None


@dataclass
class AnalysisOutcome:
    """Result returned by AnalyzerSeam with partial trace and token usage."""

    succeeded: bool
    model_name: str
    category: str | None = None
    priority: str | None = None
    summary: str | None = None
    suggestion: str | None = None
    error_message: str | None = None
    usage: AnalysisUsage = field(default_factory=AnalysisUsage)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    latency_ms: int = 0


@runtime_checkable
class AnalyzerSeam(Protocol):
    """Boundary between TicketEngine and the model/tool orchestration adapter."""

    def analyze(self, request: AnalysisRequest) -> AnalysisOutcome:
        """Analyze the ticket within request.deadline_seconds without raising."""
        ...


@dataclass
class DeliveryOutcome:
    """Result of a single notification delivery attempt."""

    status: str
    http_status: int | None = None
    error_message: str | None = None
    latency_ms: int = 0


@runtime_checkable
class NotifierSeam(Protocol):
    """Boundary between TicketEngine and outbound notification transports."""

    @property
    def destination_id(self) -> str:
        """Credential-free identifier of the notification destination."""
        ...

    def send_text(self, text: str) -> DeliveryOutcome:
        """Send one text notification synchronously without automatic retries."""
        ...


@dataclass(frozen=True)
class MailMessage:
    """One outbound mailbox verification message."""

    recipient: str
    subject: str
    body: str


@runtime_checkable
class MailerSeam(Protocol):
    """Boundary between TicketEngine and verification mail transports."""

    def send(self, message: MailMessage) -> DeliveryOutcome:
        """Attempt one delivery and report SENT or FAILED without raising."""
        ...
