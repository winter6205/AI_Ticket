"""Startup configuration and secret redaction utilities."""

from collections.abc import Iterable
import re
from urllib.parse import parse_qsl, urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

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


class Settings(BaseSettings):
    """Application runtime settings loaded once at startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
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

    def known_secrets(self) -> tuple[str, ...]:
        """Return non-empty secret strings configured on this settings instance."""
        secrets: list[str] = []
        api_key = self.model_api_key.get_secret_value().strip()
        if api_key:
            secrets.append(api_key)
        secrets.extend(extract_webhook_secrets(self.feishu_webhook_url))
        return tuple(dict.fromkeys(secrets))
