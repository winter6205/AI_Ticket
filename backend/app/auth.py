"""Enterprise staff OIDC sign-in, session endpoints, and access dependencies."""

import logging
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, Request, Response, status
from starlette.responses import RedirectResponse

from app.auth_sessions import SessionStore
from app.config import Settings
from app.errors import ForbiddenError, UnauthenticatedError
from app.identity import Identity, ROLE_OPERATOR, identity_from_claims

logger = logging.getLogger(__name__)

OIDC_STATE_COOKIE = "ai_ticket_oidc_state"
_SIGNIN_FAILED_PATH = "/login?error=signin_failed"


def build_oauth_registry(settings: Settings) -> OAuth:
    """Create the Authlib registry for the configured enterprise issuer."""
    oauth = OAuth()
    oauth.register(
        name="oidc",
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret.get_secret_value(),
        server_metadata_url=f"{settings.oidc_issuer}/.well-known/openid-configuration",
        client_kwargs={
            "scope": settings.oidc_scopes,
            "code_challenge_method": "S256",
            "timeout": settings.oidc_timeout_seconds,
        },
    )
    return oauth


def current_identity(request: Request) -> Identity | None:
    """Resolve the opaque session cookie to its live identity when signed in."""
    settings: Settings = request.app.state.settings
    if settings.auth_mode != "enterprise":
        return None
    store: SessionStore = request.app.state.session_store
    token = request.cookies.get(settings.session_cookie_name, "")
    return store.get(token)


def require_operator(request: Request) -> Identity | None:
    """Allow demo access, or demand an enterprise operator session."""
    settings: Settings = request.app.state.settings
    if settings.auth_mode == "demo":
        return None
    identity = current_identity(request)
    if identity is None:
        raise UnauthenticatedError("Authentication required")
    if identity.role != ROLE_OPERATOR:
        raise ForbiddenError("Operator role required")
    return identity


def require_same_origin(request: Request) -> None:
    """Reject cookie-authenticated mutations that originate off the public origin."""
    settings: Settings = request.app.state.settings
    if settings.auth_mode == "demo":
        return
    origin = request.headers.get("origin")
    if origin is not None:
        if origin != settings.public_origin:
            raise ForbiddenError("Cross-origin request rejected")
        return
    referer = request.headers.get("referer")
    if referer:
        parts = urlsplit(referer)
        if f"{parts.scheme}://{parts.netloc}" == settings.public_origin:
            return
    raise ForbiddenError("Cross-origin request rejected")


def _safe_return_to(value: object) -> str:
    if not isinstance(value, str):
        return "/"
    if not value.startswith("/") or value.startswith("//"):
        return "/"
    return value


def _session_payload(settings: Settings, identity: Identity | None) -> dict[str, object]:
    return {
        "auth_mode": settings.auth_mode,
        "authenticated": identity is not None,
        "role": identity.role if identity else None,
        "email": identity.email if identity else None,
        "display_name": identity.display_name if identity else None,
    }


def build_auth_router(settings: Settings) -> APIRouter:
    """Build session and enterprise sign-in routes for one settings profile."""
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.get("/session")
    def read_session(request: Request) -> dict[str, object]:
        return _session_payload(settings, current_identity(request))

    if settings.auth_mode != "enterprise":
        return router

    @router.get("/login")
    async def login(request: Request, return_to: str = "/"):
        target = _safe_return_to(return_to)
        request.session["return_to"] = target
        oauth: OAuth = request.app.state.oauth
        return await oauth.oidc.authorize_redirect(request, settings.redirect_uri)

    @router.get("/callback")
    async def callback(request: Request) -> Response:
        try:
            token = await request.app.state.oauth.oidc.authorize_access_token(request)
            claims = token.get("userinfo") or {}
            if claims.get("iss") != settings.oidc_issuer:
                raise UnauthenticatedError("OIDC issuer mismatch")
            identity = identity_from_claims(
                claims,
                issuer=settings.oidc_issuer,
                staff_group=settings.oidc_staff_group,
                groups_claim=settings.oidc_staff_groups_claim,
            )
            session_token = request.app.state.session_store.create(identity)
        except Exception as exc:
            # EXIT: any OAuth, state, or claim failure becomes one generic sign-in failure.
            logger.warning("OIDC callback rejected: %s", type(exc).__name__)
            return RedirectResponse(
                f"{settings.public_origin}{_SIGNIN_FAILED_PATH}",
                status_code=status.HTTP_303_SEE_OTHER,
            )

        target = _safe_return_to(request.session.pop("return_to", "/"))
        response = RedirectResponse(
            f"{settings.public_origin}{target}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
        response.set_cookie(
            key=settings.session_cookie_name,
            value=session_token,
            max_age=settings.session_ttl_seconds,
            httponly=True,
            secure=settings.session_cookie_secure,
            samesite="lax",
            path="/",
        )
        return response

    @router.post("/logout")
    def logout(
        request: Request, _: None = Depends(require_same_origin)
    ) -> Response:
        token = request.cookies.get(settings.session_cookie_name, "")
        request.app.state.session_store.delete(token)
        response = Response(status_code=status.HTTP_204_NO_CONTENT)
        response.delete_cookie(settings.session_cookie_name, path="/")
        return response

    return router
