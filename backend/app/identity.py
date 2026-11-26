"""Staff identity model and OIDC claim mapping for enterprise sign-in."""

from dataclasses import dataclass
from typing import Any

from app.emails import normalize_email
from app.errors import UnauthenticatedError

ROLE_OPERATOR = "operator"
ROLE_CUSTOMER = "customer"


@dataclass(frozen=True)
class Identity:
    """Verified staff identity established from a validated ID token."""

    issuer: str
    subject: str
    email: str | None
    email_verified: bool
    role: str
    display_name: str | None = None

    @property
    def actor(self) -> str:
        """Return the audit actor qualified by issuer."""
        return f"{self.issuer}#{self.subject}"

    @property
    def verified_email(self) -> str | None:
        """Return the normalized email only when the issuer verified it."""
        if self.email_verified and self.email:
            return self.email
        return None


def _claim_flag(value: Any) -> bool:
    if value is True or value == 1:
        return True
    return isinstance(value, str) and value.strip().lower() == "true"


def _groups(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return tuple(value.split())
    if isinstance(value, (list, tuple, set)):
        return tuple(item for item in value if isinstance(item, str))
    return ()


def _optional_email(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return normalize_email(value)
    except ValueError:
        # EXIT: a malformed optional email claim leaves the identity without email.
        return None


def identity_from_claims(
    claims: Any,
    *,
    issuer: str,
    staff_group: str,
    groups_claim: str,
) -> Identity:
    """Map validated ID-token claims to an identity or raise UnauthenticatedError."""
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise UnauthenticatedError("OIDC token is missing a subject")
    groups = _groups(claims.get(groups_claim))
    name = claims.get("name")
    return Identity(
        issuer=issuer,
        subject=subject.strip(),
        email=_optional_email(claims.get("email")),
        email_verified=_claim_flag(claims.get("email_verified")),
        role=ROLE_OPERATOR if staff_group in groups else ROLE_CUSTOMER,
        display_name=name.strip() if isinstance(name, str) and name.strip() else None,
    )
