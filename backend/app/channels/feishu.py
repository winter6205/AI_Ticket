"""Feishu webhook adapter implementing single-attempt delivery semantics."""

from collections.abc import Iterable
import re
import time
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import redact_secrets
from app.seams import DeliveryOutcome

_HOOK_SEGMENT_PATTERN = re.compile(r"(/hook/)([^/]+)")


def sanitize_destination_id(url: str) -> str:
    """Strip userinfo, query parameters, and webhook token segments from a URL."""
    if not url or not url.strip():
        return "[UNCONFIGURED_DESTINATION]"
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return "[INVALID_DESTINATION]"
    host_port = parts.hostname or ""
    if ":" in host_port and not host_port.startswith("["):
        host_port = f"[{host_port}]"
    if parts.port is not None:
        netloc = f"{host_port}:{parts.port}"
    else:
        netloc = host_port
    safe_path = _HOOK_SEGMENT_PATTERN.sub(r"\1[REDACTED]", parts.path)
    return urlunsplit((parts.scheme.lower(), netloc.lower(), safe_path, "", ""))


def _normalize_endpoint(url: str) -> str:
    parts = urlsplit(url.strip())
    host_port = parts.hostname or ""
    if ":" in host_port and not host_port.startswith("["):
        host_port = f"[{host_port}]"
    netloc = f"{host_port}:{parts.port}" if parts.port is not None else host_port
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), netloc.lower(), path, parts.query, ""))


class FeishuWebhookAdapter:
    """Synchronous Feishu text webhook sender with zero implicit retries."""

    def __init__(
        self,
        webhook_url: str,
        trusted_mock_url: str,
        timeout_seconds: float = 6.0,
        secrets: Iterable[str] = (),
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._webhook_url = webhook_url.strip()
        self._trusted_mock_url = trusted_mock_url.strip()
        self._timeout_seconds = timeout_seconds
        self._secrets = tuple(s for s in secrets if s)
        self._transport = transport
        self._destination_id = sanitize_destination_id(self._webhook_url)

    @property
    def destination_id(self) -> str:
        """Credential-free destination identifier persisted in attempts."""
        return self._destination_id

    def _is_trusted_mock_destination(self) -> bool:
        if not self._webhook_url or not self._trusted_mock_url:
            return False
        return _normalize_endpoint(self._webhook_url) == _normalize_endpoint(
            self._trusted_mock_url
        )

    def send_text(self, text: str) -> DeliveryOutcome:
        """POST one Feishu text payload and classify SENT, FAILED, or UNKNOWN."""
        started = time.monotonic()
        payload = {"msg_type": "text", "content": {"text": text}}
        transport = self._transport or httpx.HTTPTransport(retries=0)
        try:
            with httpx.Client(
                timeout=self._timeout_seconds,
                transport=transport,
            ) as client:
                response = client.post(self._webhook_url, json=payload)
        except httpx.TimeoutException as exc:
            # EXIT: deadline expiration leaves delivery in-doubt and returns UNKNOWN.
            latency_ms = int((time.monotonic() - started) * 1000)
            return DeliveryOutcome(
                status="UNKNOWN",
                http_status=None,
                error_message=redact_secrets(
                    f"Notification timed out: {exc}", self._secrets
                ),
                latency_ms=latency_ms,
            )
        except httpx.HTTPError as exc:
            # EXIT: ambiguous transport errors return UNKNOWN without retrying.
            latency_ms = int((time.monotonic() - started) * 1000)
            return DeliveryOutcome(
                status="UNKNOWN",
                http_status=None,
                error_message=redact_secrets(
                    f"Notification transport error: {exc}", self._secrets
                ),
                latency_ms=latency_ms,
            )

        latency_ms = int((time.monotonic() - started) * 1000)
        return self._classify_response(response, latency_ms)

    def _classify_response(
        self, response: httpx.Response, latency_ms: int
    ) -> DeliveryOutcome:
        try:
            body = response.json()
        except ValueError:
            # EXIT: non-JSON response cannot prove delivery or non-delivery.
            return DeliveryOutcome(
                status="UNKNOWN",
                http_status=response.status_code,
                error_message=f"Non-JSON webhook response (HTTP {response.status_code})",
                latency_ms=latency_ms,
            )

        if response.status_code == 200 and isinstance(body, dict) and body.get("code") == 0:
            return DeliveryOutcome(
                status="SENT",
                http_status=200,
                error_message=None,
                latency_ms=latency_ms,
            )

        if (
            self._is_trusted_mock_destination()
            and response.status_code == 500
            and isinstance(body, dict)
            and body.get("code") == 500
            and (body.get("msg") == "mock failure" or body.get("message") == "mock failure")
        ):
            return DeliveryOutcome(
                status="FAILED",
                http_status=500,
                error_message="mock failure",
                latency_ms=latency_ms,
            )

        raw_msg = ""
        if isinstance(body, dict):
            raw_msg = str(body.get("msg") or body.get("message") or "")
        safe_msg = redact_secrets(raw_msg, self._secrets)
        detail = (
            f"Ambiguous webhook response (HTTP {response.status_code}): {safe_msg}"
            if safe_msg
            else f"Ambiguous webhook response (HTTP {response.status_code})"
        )
        return DeliveryOutcome(
            status="UNKNOWN",
            http_status=response.status_code,
            error_message=detail,
            latency_ms=latency_ms,
        )
