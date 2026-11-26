"""Pydantic request and response schemas for public and admin APIs."""

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    WithJsonSchema,
    field_validator,
)

from app.emails import normalize_email


NormalizedEmail = Annotated[
    str,
    BeforeValidator(normalize_email),
    WithJsonSchema({"type": "string", "format": "email"}),
]


def _strip_optional_text(value: Any, *, max_len: int, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters")
    return trimmed


class TicketCreateRequest(BaseModel):
    """Customer ticket submission payload."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "submission_id": "2c551ea8-043c-4426-a029-70b31ee2f232",
                "customer_name": "Lin",
                "customer_email": "lin@example.test",
                "description": "Please check order A1002. I was charged twice.",
                "order_id": "A1002",
            }
        }
    )

    submission_id: UUID
    customer_name: str
    customer_email: NormalizedEmail
    description: str
    order_id: str | None = None
    confirmed_order_id: str | None = None

    @field_validator("customer_name", mode="before")
    @classmethod
    def _validate_customer_name(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("customer_name must be a string")
        trimmed = value.strip()
        if len(trimmed) < 1 or len(trimmed) > 64:
            raise ValueError("customer_name must be between 1 and 64 characters")
        return trimmed

    @field_validator("description", mode="before")
    @classmethod
    def _validate_description(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("description must be a string")
        trimmed = value.strip()
        if len(trimmed) < 5 or len(trimmed) > 2000:
            raise ValueError("description must be between 5 and 2000 characters")
        return trimmed

    @field_validator("order_id", mode="before")
    @classmethod
    def _validate_order_id(cls, value: Any) -> str | None:
        return _strip_optional_text(value, max_len=32, field_name="order_id")

    @field_validator("confirmed_order_id", mode="before")
    @classmethod
    def _validate_confirmed_order_id(cls, value: Any) -> str | None:
        return _strip_optional_text(value, max_len=32, field_name="confirmed_order_id")


class PublicTicketView(BaseModel):
    """Customer-facing ticket projection restricted to the eight public fields."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "ticket_no": "TKT-20261126-0001",
                "customer_name": "Lin",
                "description": "Please check order A1002. I was charged twice.",
                "order_id": "A1002",
                "status": "待处理",
                "public_reply": None,
                "created_at": "2026-11-26T09:00:00Z",
                "updated_at": "2026-11-26T09:00:00Z",
            }
        },
    )

    ticket_no: str
    customer_name: str
    description: str
    order_id: str | None
    status: str
    public_reply: str | None
    created_at: str
    updated_at: str


class ToolCallView(BaseModel):
    """Read-only tool call record associated with an analysis run."""

    id: int
    seq_no: int
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    latency_ms: int
    created_at: str


class AnalysisRunView(BaseModel):
    """Versioned AI analysis run including nested tool calls and usage."""

    id: int
    run_no: int
    trigger_type: str
    status: str
    model_name: str
    category: str | None
    priority: str | None
    summary: str | None
    suggestion: str | None
    error_message: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: float | None
    latency_ms: int | None
    created_at: str
    tool_calls: list[ToolCallView] = Field(default_factory=list)


class NotificationAttemptView(BaseModel):
    """Outbound notification attempt snapshot."""

    id: int
    event_type: str
    trigger_type: str
    destination_id: str
    payload_text: str
    status: str
    http_status: int | None
    error_message: str | None
    latency_ms: int
    created_at: str


class TicketEventView(BaseModel):
    """Append-only audit event attached to a ticket."""

    id: int
    event_type: str
    actor: str
    payload: dict[str, Any]
    created_at: str


class DepartmentView(BaseModel):
    """Department routing metadata exposed to the admin console."""

    id: str
    name: str
    default_assignee: str
    ai_category_key: str


class AdminTicketSummary(BaseModel):
    """Summary row for the admin ticket list."""

    ticket_no: str
    customer_name: str
    customer_email: str
    description: str
    submitted_order_id: str | None
    effective_order_id: str | None
    order_source: str
    status: str
    ai_category: str | None
    ai_priority: str | None
    ai_summary: str | None
    analysis_status: str
    department_id: str | None
    department_name: str | None
    assignee_name: str | None
    notification_status: str
    created_at: str
    updated_at: str


class AdminKpi(BaseModel):
    """Global SQLite aggregate metrics across all tickets and runs."""

    total: int
    pending: int
    high_priority: int
    total_tokens: int
    estimated_cost: float
    unknown_usage_runs: int
    unknown_cost_runs: int


class AdminTicketListResponse(BaseModel):
    """Admin ticket list payload combining global KPIs and filtered rows."""

    kpi: AdminKpi
    items: list[AdminTicketSummary]


class AdminTicketDetail(BaseModel):
    """Full administrative detail view with provenance, runs, attempts, and events."""

    ticket_no: str
    submission_id: str
    customer_name: str
    customer_email: str
    verified_email: str | None
    email_verified_at: str | None
    description: str
    submitted_order_id: str | None
    effective_order_id: str | None
    order_source: str
    order_candidates: list[str]
    status: str
    ai_category: str | None
    ai_priority: str | None
    ai_summary: str | None
    ai_suggestion: str | None
    analysis_status: str
    analysis_error: str | None
    latest_run_id: int | None
    department_id: str | None
    department_name: str | None
    assignee_name: str | None
    assignee_overridden: bool
    notification_status: str
    notification_error: str | None
    current_notification_attempt_id: int | None = None
    public_reply: str | None
    public_reply_at: str | None
    created_at: str
    updated_at: str
    analysis_runs: list[AnalysisRunView] = Field(default_factory=list)
    notification_attempts: list[NotificationAttemptView] = Field(default_factory=list)
    ticket_events: list[TicketEventView] = Field(default_factory=list)


class TicketPatchRequest(BaseModel):
    """Partial update payload for admin ticket triage and public replies."""

    status: Literal["待处理", "处理中", "已解决"] | None = None
    department_id: str | None = None
    assignee_name: str | None = None
    public_reply: str | None = None

    @field_validator("department_id", mode="before")
    @classmethod
    def _validate_department_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("department_id must be a non-empty string")
        return value.strip()

    @field_validator("assignee_name", mode="before")
    @classmethod
    def _validate_assignee_name(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("assignee_name must be a string")
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 64:
            raise ValueError("assignee_name must be between 1 and 64 characters")
        return trimmed

    @field_validator("public_reply", mode="before")
    @classmethod
    def _validate_public_reply(cls, value: Any) -> str | None:
        return _strip_optional_text(value, max_len=4000, field_name="public_reply")


class RetryNotificationRequest(BaseModel):
    """Manual notification retry payload requiring confirmation on UNKNOWN."""

    confirm_unknown: bool = False
    expected_attempt_id: int | None = None


class EmailVerificationRequest(BaseModel):
    """One-time mailbox verification token submitted by the customer."""

    token: str = Field(min_length=1, max_length=512)


class EmailVerificationResponse(BaseModel):
    """Verification outcome for a submitted one-time token."""

    status: Literal["verified", "already_verified"]


class VerificationResendRequest(BaseModel):
    """Customer request to reissue a verification mail for one ticket."""

    ticket_no: str
    email: NormalizedEmail

    @field_validator("ticket_no", mode="before")
    @classmethod
    def _validate_ticket_no(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("ticket_no must be a string")
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 64:
            raise ValueError("ticket_no must be between 1 and 64 characters")
        return trimmed


class VerificationResendResponse(BaseModel):
    """Resend outcome, with a new mail issued only for the sent status."""

    status: Literal["sent", "already_verified"]


class PublicConfigResponse(BaseModel):
    """Identity-free deployment mode for customer UI decisions."""

    auth_mode: Literal["demo", "enterprise"]


class HealthResponse(BaseModel):
    """Service health response without calling external models or exposing secrets."""

    status: str
    database: str
    model_name: str
