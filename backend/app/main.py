"""FastAPI application factory, lifespan startup recovery, and HTTP routes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, Query, Request, status
from fastapi.responses import JSONResponse

from app.channels.feishu import FeishuWebhookAdapter
from app.config import Settings, redact_secrets
from app.engine import TicketEngine
from app.errors import DomainError
from app.schemas import (
    AdminTicketDetail,
    AdminTicketListResponse,
    DepartmentView,
    HealthResponse,
    PublicTicketView,
    RetryNotificationRequest,
    TicketCreateRequest,
    TicketPatchRequest,
)
from app.seams import AnalyzerSeam, NotifierSeam
from app.telemetry import configure_telemetry


def _build_default_analyzer(settings: Settings) -> AnalyzerSeam:
    from app.ai.analyzer import LangGraphAnalyzerAdapter

    return LangGraphAnalyzerAdapter(
        settings=settings,
        db_path=settings.database_path,
    )


def _build_default_notifier(settings: Settings) -> NotifierSeam:
    return FeishuWebhookAdapter(
        webhook_url=settings.feishu_webhook_url,
        trusted_mock_url=settings.trusted_mock_webhook_url,
        timeout_seconds=settings.notification_deadline_seconds,
        secrets=settings.known_secrets(),
    )


def _init_engine(
    app: FastAPI,
    settings: Settings | None,
    analyzer: AnalyzerSeam | None,
    notifier: NotifierSeam | None,
) -> TicketEngine:
    resolved_settings = settings or Settings()
    configure_telemetry(resolved_settings)
    resolved_analyzer = analyzer or _build_default_analyzer(resolved_settings)
    resolved_notifier = notifier or _build_default_notifier(resolved_settings)
    engine = TicketEngine(
        db_path=resolved_settings.database_path,
        analyzer=resolved_analyzer,
        notifier=resolved_notifier,
        settings=resolved_settings,
    )
    engine.recover_abandoned_work()
    app.state.settings = resolved_settings
    app.state.engine = engine
    return engine


def _get_engine(request: Request) -> TicketEngine:
    engine = getattr(request.app.state, "engine", None)
    if engine is not None:
        return engine
    overrides = request.app.state.factory_overrides
    return _init_engine(
        request.app,
        overrides["settings"],
        overrides["analyzer"],
        overrides["notifier"],
    )


def create_app(
    settings: Settings | None = None,
    analyzer: AnalyzerSeam | None = None,
    notifier: NotifierSeam | None = None,
) -> FastAPI:
    """Create the FastAPI app with optional settings, analyzer, and notifier injection."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        _init_engine(fastapi_app, settings, analyzer, notifier)
        yield

    fastapi_app = FastAPI(
        title="AI Ticket Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    fastapi_app.state.factory_overrides = {
        "settings": settings,
        "analyzer": analyzer,
        "notifier": notifier,
    }

    @fastapi_app.exception_handler(DomainError)
    async def handle_domain_error(
        request: Request, exc: DomainError
    ) -> JSONResponse:
        active_settings: Settings | None = getattr(
            request.app.state, "settings", settings
        )
        secrets = active_settings.known_secrets() if active_settings else ()
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": redact_secrets(exc.detail, secrets)},
        )

    @fastapi_app.get("/api/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        return _get_engine(request).health_check()

    @fastapi_app.post(
        "/api/public/tickets",
        response_model=PublicTicketView,
        status_code=status.HTTP_201_CREATED,
    )
    def create_public_ticket(
        payload: TicketCreateRequest, request: Request
    ) -> JSONResponse:
        receipt, created = _get_engine(request).submit_ticket(payload)
        return JSONResponse(
            status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
            content=receipt.model_dump(),
        )

    @fastapi_app.get(
        "/api/public/tickets/lookup",
        response_model=PublicTicketView,
    )
    def lookup_public_ticket(
        request: Request,
        ticket_no: str = Query(..., min_length=1),
        email: str = Query(..., min_length=1),
    ) -> PublicTicketView:
        return _get_engine(request).lookup_public_ticket(ticket_no, email)

    @fastapi_app.get(
        "/api/admin/tickets",
        response_model=AdminTicketListResponse,
    )
    def list_admin_tickets(
        request: Request,
        status_filter: str | None = Query(default=None, alias="status"),
        priority: str | None = Query(default=None),
        department_id: str | None = Query(default=None),
        analysis_status: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> AdminTicketListResponse:
        return _get_engine(request).list_admin_tickets(
            status=status_filter,
            priority=priority,
            department_id=department_id,
            analysis_status=analysis_status,
            q=q,
        )

    @fastapi_app.get(
        "/api/admin/tickets/{ticket_no}",
        response_model=AdminTicketDetail,
    )
    def get_admin_ticket(ticket_no: str, request: Request) -> AdminTicketDetail:
        return _get_engine(request).get_admin_ticket(ticket_no)

    @fastapi_app.patch(
        "/api/admin/tickets/{ticket_no}",
        response_model=AdminTicketDetail,
    )
    def patch_admin_ticket(
        ticket_no: str, payload: TicketPatchRequest, request: Request
    ) -> AdminTicketDetail:
        return _get_engine(request).update_ticket(ticket_no, payload)

    @fastapi_app.post(
        "/api/admin/tickets/{ticket_no}/reanalyze",
        response_model=AdminTicketDetail,
    )
    def reanalyze_admin_ticket(
        ticket_no: str, request: Request
    ) -> AdminTicketDetail:
        return _get_engine(request).reanalyze_ticket(ticket_no)

    @fastapi_app.post(
        "/api/admin/tickets/{ticket_no}/notifications/retry",
        response_model=AdminTicketDetail,
    )
    def retry_admin_notification(
        ticket_no: str,
        request: Request,
        payload: RetryNotificationRequest | None = Body(default=None),
    ) -> AdminTicketDetail:
        body = payload or RetryNotificationRequest()
        return _get_engine(request).retry_notification(
            ticket_no,
            confirm_unknown=body.confirm_unknown,
            expected_attempt_id=body.expected_attempt_id,
        )

    @fastapi_app.get(
        "/api/admin/departments",
        response_model=list[DepartmentView],
    )
    def list_departments(request: Request) -> list[DepartmentView]:
        return _get_engine(request).list_departments()

    return fastapi_app


app = create_app()
