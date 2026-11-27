"""One-time mailbox verification tokens, expiry rules, and Chinese mail copy."""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from app.errors import DomainError
from app.seams import MailMessage

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
LOOKUP_NOT_FOUND_DETAIL = "未找到匹配的工单，请核对工单编号与邮箱"
INVALID_TOKEN_DETAIL = "验证链接无效"
BINDING_MISMATCH_DETAIL = "验证链接与当前工单绑定不一致"
EXPIRED_TOKEN_DETAIL = "验证链接已过期，请重新发送验证邮件"
RESEND_COOLDOWN_DETAIL = "验证邮件发送过于频繁，请稍后重试"


class ExpiredVerificationError(DomainError):
    """Raised when an unconsumed verification token is past its expiry."""

    status_code = 410


class VerificationCooldownError(DomainError):
    """Raised when a resend arrives before the configured cooldown."""

    status_code = 429


def new_verification_token() -> str:
    """Return a single-use URL-safe token whose hash is the only stored form."""
    return secrets.token_urlsafe(32)


def hash_verification_token(token: str) -> str:
    """Return the SHA-256 hex digest persisted for one verification token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def expiry_iso(now: datetime, ttl_seconds: int) -> str:
    """Return the UTC expiry timestamp in the shared ticket timestamp format."""
    return _format_iso(now + timedelta(seconds=ttl_seconds))


def is_expired(expires_at: str, now: datetime) -> bool:
    """Report whether an unconsumed token has reached its stored expiry."""
    return _parse_iso(expires_at) <= now


def resend_cooldown_elapsed(
    last_sent_at: str, now: datetime, cooldown_seconds: int
) -> bool:
    """Report whether enough time has passed since the last verification mail."""
    return (now - _parse_iso(last_sent_at)).total_seconds() >= cooldown_seconds


def build_verification_mail(
    *,
    recipient: str,
    ticket_no: str,
    raw_token: str,
    public_origin: str,
    ttl_seconds: int,
) -> MailMessage:
    """Build the customer verification mail containing the one-time link."""
    hours = max(1, ttl_seconds // 3600)
    link = f"{public_origin}/verify-email?token={raw_token}"
    body = (
        "您好：\n\n"
        f"您提交的工单 {ticket_no} 已收到。为保护订单与支付信息安全，请验证提交时使用的邮箱。\n\n"
        f"请在 {hours} 小时内打开以下链接完成验证：\n{link}\n\n"
        "验证完成后，客服可基于已验证的邮箱核对您的订单信息。若非本人操作，请忽略本邮件。"
    )
    return MailMessage(
        recipient=recipient,
        subject=f"请验证您的邮箱（工单 {ticket_no}）",
        body=body,
    )


def _parse_iso(value: str) -> datetime:
    return datetime.strptime(value, _TIME_FORMAT).replace(tzinfo=timezone.utc)


def _format_iso(value: datetime) -> str:
    return value.strftime(_TIME_FORMAT)
