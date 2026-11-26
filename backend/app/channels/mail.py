"""Verification mail transports: a restricted local outbox and one-shot SMTP."""

from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
from pathlib import Path
import smtplib
import threading
import time

from app.config import Settings
from app.seams import DeliveryOutcome, MailMessage

OUTBOX_FILE_NAME = "verification_outbox.jsonl"
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class OutboxMailer:
    """Append-only JSONL outbox read locally by the sandbox operator."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def send(self, message: MailMessage) -> DeliveryOutcome:
        """Append one message line to the 0600 outbox file."""
        started = time.monotonic()
        record = {
            "to": message.recipient,
            "subject": message.subject,
            "body": message.body,
            "created_at": datetime.now(timezone.utc).strftime(_TIME_FORMAT),
        }
        line = json.dumps(record, ensure_ascii=False) + "\n"
        try:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(
                    self._path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600
                )
                try:
                    os.fchmod(fd, 0o600)
                    os.write(fd, line.encode("utf-8"))
                finally:
                    os.close(fd)
        except OSError as exc:
            # EXIT: an unwritable outbox is a delivery failure for the caller to record.
            return DeliveryOutcome(
                status="FAILED",
                error_message=f"Outbox write failed: {exc.strerror or type(exc).__name__}",
                latency_ms=_elapsed_ms(started),
            )
        return DeliveryOutcome(status="SENT", latency_ms=_elapsed_ms(started))


class SmtpMailer:
    """Single-attempt SMTP sender with optional STARTTLS and authentication."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        sender: str,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = True,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._host = host
        self._port = port
        self._sender = sender
        self._username = username
        self._password = password or ""
        self._starttls = starttls
        self._timeout_seconds = timeout_seconds

    def send(self, message: MailMessage) -> DeliveryOutcome:
        """Send exactly one SMTP message without retrying transport failures."""
        started = time.monotonic()
        mime = EmailMessage()
        mime["From"] = self._sender
        mime["To"] = message.recipient
        mime["Subject"] = message.subject
        mime.set_content(message.body)
        try:
            with smtplib.SMTP(
                self._host, self._port, timeout=self._timeout_seconds
            ) as client:
                if self._starttls:
                    client.starttls()
                if self._username:
                    client.login(self._username, self._password)
                client.send_message(mime)
        except (OSError, smtplib.SMTPException) as exc:
            # EXIT: one SMTP attempt only; the failure is reported, never retried.
            return DeliveryOutcome(
                status="FAILED",
                error_message=f"SMTP delivery failed: {type(exc).__name__}: {exc}",
                latency_ms=_elapsed_ms(started),
            )
        return DeliveryOutcome(status="SENT", latency_ms=_elapsed_ms(started))


def build_mailer(settings: Settings) -> OutboxMailer | SmtpMailer:
    """Build the configured verification mailer for the enterprise profile."""
    if settings.verification_mail_mode == "smtp":
        host = settings.smtp_host
        sender = settings.smtp_from
        if host is None or sender is None:
            raise ValueError("smtp verification mail requires smtp_host and smtp_from")
        password = (
            settings.smtp_password.get_secret_value()
            if settings.smtp_password is not None
            else None
        )
        return SmtpMailer(
            host=host,
            port=settings.smtp_port,
            sender=sender,
            username=settings.smtp_username,
            password=password,
            starttls=settings.smtp_starttls,
            timeout_seconds=settings.smtp_timeout_seconds,
        )
    path = settings.verification_outbox_path or str(
        default_outbox_path(settings.database_path)
    )
    return OutboxMailer(path)


def default_outbox_path(database_path: str) -> Path:
    """Return the outbox file beside the configured SQLite database."""
    return Path(database_path).parent / OUTBOX_FILE_NAME


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))
