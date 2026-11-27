"""FastAPI application factory, lifespan startup recovery, and HTTP routes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import json
import threading
from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (
    OIDC_STATE_COOKIE,
    build_auth_router,
    build_oauth_registry,
    require_operator,
    require_same_origin,
)
from app.auth_sessions import SessionStore
from app.channels.feishu import FeishuWebhookAdapter
from app.channels.mail import build_mailer
from app.config import Settings, redact_json_value, redact_secrets
from app.constants import ACTOR_ADMIN, VERIFICATION_STATUS_SENT
from app.engine import TicketEngine
from app.errors import DomainError
from app.identity import Identity
from app.schemas import (
    AdminTicketDetail,
    AdminTicketListResponse,
    DepartmentView,
    EmailVerificationRequest,
    EmailVerificationResponse,
    HealthResponse,
    PublicConfigResponse,
    PublicTicketView,
    RetryNotificationRequest,
    TicketCreateRequest,
    TicketPatchRequest,
    VerificationResendRequest,
    VerificationResendResponse,
)
from app.seams import AnalysisProgressEvent, AnalyzerSeam, MailerSeam, NotifierSeam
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
    settings: Settings,
    analyzer: AnalyzerSeam | None,
    notifier: NotifierSeam | None,
    mailer: MailerSeam | None,
) -> TicketEngine:
    configure_telemetry(settings)
    resolved_analyzer = analyzer or _build_default_analyzer(settings)
    resolved_notifier = notifier or _build_default_notifier(settings)
    resolved_mailer = mailer
    if resolved_mailer is None and settings.auth_mode == "enterprise":
        resolved_mailer = build_mailer(settings)
    engine = TicketEngine(
        db_path=settings.database_path,
        analyzer=resolved_analyzer,
        notifier=resolved_notifier,
        settings=settings,
        mailer=resolved_mailer,
    )
    engine.recover_abandoned_work()
    app.state.settings = settings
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
        overrides["mailer"],
    )


def _audit_actor(identity: Identity | None) -> str:
    """Return the authenticated staff actor, or the demo administrator."""
    return identity.actor if identity is not None else ACTOR_ADMIN


def _format_sse_frame(
    event_name: str, data: dict[str, Any], secrets: tuple[str, ...]
) -> str:
    safe_data = redact_json_value(data, secrets)
    payload = json.dumps(safe_data, ensure_ascii=False)
    return f"event: {event_name}\ndata: {payload}\n\n"


def _wire_enterprise_auth(app: FastAPI, settings: Settings) -> None:
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.oidc_session_secret.get_secret_value(),
        session_cookie=OIDC_STATE_COOKIE,
        max_age=settings.login_state_ttl_seconds,
        same_site="lax",
        https_only=settings.session_cookie_secure,
    )
    app.state.oauth = build_oauth_registry(settings)
    app.state.session_store = SessionStore(
        settings.database_path, settings.session_ttl_seconds
    )


def _register_exception_handler(app: FastAPI, settings: Settings) -> None:
    @app.exception_handler(DomainError)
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


def _register_public_routes(app: FastAPI) -> None:
    @app.get("/api/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        return _get_engine(request).health_check()

    @app.get("/api/config", response_model=PublicConfigResponse)
    def public_config(request: Request) -> PublicConfigResponse:
        return PublicConfigResponse(auth_mode=request.app.state.settings.auth_mode)

    @app.post(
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

    @app.get(
        "/api/public/tickets/lookup",
        response_model=PublicTicketView,
    )
    def lookup_public_ticket(
        request: Request,
        ticket_no: str = Query(..., min_length=1),
        email: str = Query(..., min_length=1),
    ) -> PublicTicketView:
        return _get_engine(request).lookup_public_ticket(ticket_no, email)


def _register_verification_routes(app: FastAPI) -> None:
    @app.post(
        "/api/public/tickets/verify-email",
        response_model=EmailVerificationResponse,
    )
    def verify_public_email(
        payload: EmailVerificationRequest, request: Request
    ) -> EmailVerificationResponse:
        return EmailVerificationResponse(
            status=_get_engine(request).verify_email(payload.token)
        )

    @app.post(
        "/api/public/tickets/verification/resend",
        response_model=VerificationResendResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def resend_public_verification(
        payload: VerificationResendRequest, request: Request
    ) -> JSONResponse:
        result = _get_engine(request).resend_verification(
            payload.ticket_no, str(payload.email)
        )
        response_status = (
            status.HTTP_202_ACCEPTED
            if result == VERIFICATION_STATUS_SENT
            else status.HTTP_200_OK
        )
        return JSONResponse(
            status_code=response_status, content={"status": result}
        )


def _build_admin_router() -> APIRouter:
    router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_operator)])

    @router.get(
        "/tickets",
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

    @router.get(
        "/tickets/{ticket_no}",
        response_model=AdminTicketDetail,
    )
    def get_admin_ticket(ticket_no: str, request: Request) -> AdminTicketDetail:
        return _get_engine(request).get_admin_ticket(ticket_no)

    @router.patch(
        "/tickets/{ticket_no}",
        response_model=AdminTicketDetail,
        dependencies=[Depends(require_same_origin)],
    )
    def patch_admin_ticket(
        ticket_no: str,
        payload: TicketPatchRequest,
        request: Request,
        identity: Identity | None = Depends(require_operator),
    ) -> AdminTicketDetail:
        return _get_engine(request).update_ticket(
            ticket_no, payload, actor=_audit_actor(identity)
        )

    @router.post(
        "/tickets/{ticket_no}/reanalyze",
        response_model=AdminTicketDetail,
        dependencies=[Depends(require_same_origin)],
    )
    def reanalyze_admin_ticket(
        ticket_no: str,
        request: Request,
        identity: Identity | None = Depends(require_operator),
    ) -> AdminTicketDetail:
        return _get_engine(request).reanalyze_ticket(
            ticket_no, actor=_audit_actor(identity)
        )

    @router.post(
        "/tickets/{ticket_no}/reanalyze/stream",
        dependencies=[Depends(require_same_origin)],
    )
    async def reanalyze_admin_ticket_stream(
        ticket_no: str,
        request: Request,
        identity: Identity | None = Depends(require_operator),
    ) -> StreamingResponse:
        engine = _get_engine(request)
        reserved = engine.reserve_reanalysis(ticket_no, actor=_audit_actor(identity))
        active_settings: Settings = request.app.state.settings
        secrets = active_settings.known_secrets()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[AnalysisProgressEvent | None] = asyncio.Queue()
        client_disconnected = threading.Event()

        def on_progress(event: AnalysisProgressEvent) -> None:
            if client_disconnected.is_set():
                return
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # EXIT: event loop closed after client disconnect; worker finishes DB commit alone.
                return

        def run_worker() -> None:
            try:
                engine.execute_reserved_reanalysis(reserved, on_progress=on_progress)
            except Exception as exc:
                # EXIT: emit redacted failure frame if worker escapes engine error handling.
                safe_error = redact_secrets(f"{type(exc).__name__}: {exc}", secrets)
                detail_payload: dict[str, Any] | None = None
                try:
                    detail_payload = engine.get_admin_ticket(
                        reserved.ticket_no
                    ).model_dump()
                except Exception:
                    # EXIT: still emit failed SSE frame with detail=None if snapshot read fails.
                    detail_payload = None
                on_progress(
                    AnalysisProgressEvent(
                        event="failed",
                        data={"error_message": safe_error, "detail": detail_payload},
                    )
                )
            finally:
                if not client_disconnected.is_set():
                    try:
                        loop.call_soon_threadsafe(queue.put_nowait, None)
                    except RuntimeError:
                        # EXIT: event loop closed after client disconnect.
                        return

        worker = threading.Thread(
            target=run_worker,
            name=f"reanalyze-sse-{reserved.ticket_no}-{reserved.run_id}",
            daemon=True,
        )
        worker.start()

        async def event_stream() -> AsyncIterator[str]:
            try:
                while True:
                    if await request.is_disconnected():
                        client_disconnected.set()
                        break
                    item = await queue.get()
                    if item is None:
                        break
                    yield _format_sse_frame(item.event, item.data, secrets)
            finally:
                client_disconnected.set()

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post(
        "/tickets/{ticket_no}/notifications/retry",
        response_model=AdminTicketDetail,
        dependencies=[Depends(require_same_origin)],
    )
    def retry_admin_notification(
        ticket_no: str,
        request: Request,
        identity: Identity | None = Depends(require_operator),
        payload: RetryNotificationRequest | None = Body(default=None),
    ) -> AdminTicketDetail:
        body = payload or RetryNotificationRequest()
        return _get_engine(request).retry_notification(
            ticket_no,
            confirm_unknown=body.confirm_unknown,
            expected_attempt_id=body.expected_attempt_id,
            actor=_audit_actor(identity),
        )

    @router.get(
        "/departments",
        response_model=list[DepartmentView],
    )
    def list_departments(request: Request) -> list[DepartmentView]:
        return _get_engine(request).list_departments()

    return router


def create_app(
    settings: Settings | None = None,
    analyzer: AnalyzerSeam | None = None,
    notifier: NotifierSeam | None = None,
    mailer: MailerSeam | None = None,
) -> FastAPI:
    """Create the FastAPI app with optional settings, seams, and mailer injection."""
    resolved_settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        _init_engine(fastapi_app, resolved_settings, analyzer, notifier, mailer)
        session_store = getattr(fastapi_app.state, "session_store", None)
        if session_store is not None:
            session_store.purge_expired()
        yield

    fastapi_app = FastAPI(
        title="AI Ticket Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    fastapi_app.state.factory_overrides = {
        "settings": resolved_settings,
        "analyzer": analyzer,
        "notifier": notifier,
        "mailer": mailer,
    }
    fastapi_app.state.settings = resolved_settings
    if resolved_settings.auth_mode == "enterprise":
        _wire_enterprise_auth(fastapi_app, resolved_settings)
        _register_verification_routes(fastapi_app)

    _register_exception_handler(fastapi_app, resolved_settings)
    _register_public_routes(fastapi_app)
    fastapi_app.include_router(_build_admin_router())
    fastapi_app.include_router(build_auth_router(resolved_settings))

    return fastapi_app


app = create_app()
