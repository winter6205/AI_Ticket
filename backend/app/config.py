"""Startup configuration and secret redaction utilities."""

from collections.abc import Iterable
import json
import re
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_HOOK_TOKEN_PATTERN = re.compile(r"(/hook/)([^/\s?#]+)")
_BEARER_PATTERN = re.compile(r"(Bearer\s+)([A-Za-z0-9._\-]+)", re.IGNORECASE)


def extract_webhook_secrets(url: str) -> tuple[str, ...]:
    """Extract credential-like tokens from a webhook URL for redaction."""
    if not url:
        return ()
    parts = urlsplit(url)
    tokens: list[str] = []
    if parts.password:
        tokens.append(parts.password)
    if parts.username and parts.password:
        tokens.append(parts.username)
    hook_match = _HOOK_TOKEN_PATTERN.search(parts.path)
    if hook_match:
        tokens.append(hook_match.group(2))
    for _, value in parse_qsl(parts.query, keep_blank_values=False):
        if value:
            tokens.append(value)
    return tuple(dict.fromkeys(tokens))


def redact_secrets(text: str, secrets: Iterable[str]) -> str:
    """Scrub known API keys, bearer tokens, and webhook secrets from text."""
    if not text:
        return text
    redacted = _HOOK_TOKEN_PATTERN.sub(r"\1[REDACTED]", text)
    redacted = _BEARER_PATTERN.sub(r"\1[REDACTED]", redacted)
    ordered = sorted({s for s in secrets if s}, key=len, reverse=True)
    for secret in ordered:
        redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def redact_json_value(value: Any, secrets: Iterable[str]) -> Any:
    """Recursively scrub secrets from JSON-serializable values."""
    if isinstance(value, str):
        return redact_secrets(value, secrets)
    if isinstance(value, dict):
        return {str(k): redact_json_value(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_json_value(item, secrets) for item in value]
    return value


def _is_present(value: object) -> bool:
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value().strip())
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _validate_issuer(issuer: str) -> None:
    parts = urlsplit(issuer)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("oidc_issuer must be an http(s) URL")
    if parts.query or parts.fragment:
        raise ValueError("oidc_issuer must not carry a query or fragment")


def _normalize_public_origin(origin: str) -> str:
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("public_origin must be an http(s) origin")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("public_origin must contain only scheme, host, and port")
    if parts.username or parts.password:
        raise ValueError("public_origin must not carry credentials")
    return f"{parts.scheme}://{parts.netloc}"


class Settings(BaseSettings):
    """Application runtime settings loaded once at startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    model_base_url: str = "https://api.deepseek.com"
    model_api_key: SecretStr = SecretStr("")
    model_name: str = "deepseek-flash"
    feishu_webhook_url: str = "http://feishu-mock:9000/webhook"
    trusted_mock_webhook_url: str = "http://feishu-mock:9000/webhook"
    analysis_deadline_seconds: float = Field(default=20.0, gt=0, le=300.0)
    notification_deadline_seconds: float = Field(default=6.0, gt=0, le=10.0)
    database_path: str = "/app/data/tickets.db"
    enable_tracing: bool = False
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "ai-ticket-backend"

    auth_mode: Literal["demo", "enterprise"] = "demo"
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_staff_group: str | None = None
    oidc_staff_groups_claim: str = "groups"
    oidc_scopes: str = "openid email profile"
    public_origin: str | None = None
    oidc_session_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SESSION_SECRET", "OIDC_SESSION_SECRET"),
    )
    session_cookie_name: str = "ai_ticket_session"
    session_cookie_secure: bool = True
    session_ttl_seconds: int = 28800
    login_state_ttl_seconds: int = 600
    oidc_timeout_seconds: float = 10.0

    # Fixture order-to-owner grants for the enterprise profile only;
    # the environment carries a JSON object.
    sandbox_order_owners: Annotated[dict[str, str], NoDecode] = Field(
        default_factory=dict
    )

    email_verification_ttl_seconds: int = 86400
    email_verification_resend_seconds: int = 60
    verification_mail_mode: Literal["outbox", "smtp"] = "outbox"
    verification_outbox_path: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True
    smtp_timeout_seconds: float = 10.0

    @field_validator("sandbox_order_owners", mode="before")
    @classmethod
    def _parse_sandbox_order_owners(cls, value: object) -> object:
        if value is None:
            return {}
        if isinstance(value, str):
            if not value.strip():
                return {}
            return json.loads(value)
        return value

    @model_validator(mode="after")
    def _validate_auth_profile(self) -> "Settings":
        self._normalize_urls()
        self._require_enterprise_settings()
        self._require_smtp_settings()
        return self

    def _normalize_urls(self) -> None:
        if self.public_origin:
            self.public_origin = _normalize_public_origin(self.public_origin)
        if self.oidc_issuer:
            _validate_issuer(self.oidc_issuer)

    def _require_enterprise_settings(self) -> None:
        if self.auth_mode != "enterprise":
            return
        required = {
            "oidc_issuer": self.oidc_issuer,
            "oidc_client_id": self.oidc_client_id,
            "oidc_client_secret": self.oidc_client_secret,
            "oidc_staff_group": self.oidc_staff_group,
            "public_origin": self.public_origin,
            "oidc_session_secret": self.oidc_session_secret,
        }
        missing = [name for name, value in required.items() if not _is_present(value)]
        if missing:
            raise ValueError(f"enterprise auth requires: {', '.join(missing)}")
        if len(self.oidc_session_secret.get_secret_value()) < 32:
            raise ValueError("oidc_session_secret must be at least 32 characters")
        if "openid" not in self.oidc_scopes.split():
            raise ValueError("oidc_scopes must include openid")

    def _require_smtp_settings(self) -> None:
        if self.verification_mail_mode != "smtp":
            return
        if not _is_present(self.smtp_host) or not _is_present(self.smtp_from):
            raise ValueError(
                "smtp verification mail requires smtp_host and smtp_from"
            )

    @property
    def redirect_uri(self) -> str:
        """Return the OIDC callback URL registered on the public origin."""
        if not self.public_origin:
            raise ValueError("public_origin is required for the OIDC redirect URI")
        return f"{self.public_origin}/api/auth/callback"

    def known_secrets(self) -> tuple[str, ...]:
        """Return non-empty secret strings configured on this settings instance."""
        secrets: list[str] = []
        api_key = self.model_api_key.get_secret_value().strip()
        if api_key:
            secrets.append(api_key)
        secrets.extend(extract_webhook_secrets(self.feishu_webhook_url))
        for secret in (
            self.oidc_client_secret,
            self.oidc_session_secret,
            self.smtp_password,
        ):
            if secret is not None and secret.get_secret_value().strip():
                secrets.append(secret.get_secret_value().strip())
        return tuple(dict.fromkeys(secrets))
