"""Email address normalization shared by public requests and staff claims."""

from email_validator import EmailNotValidError, validate_email


def normalize_email(value: object) -> str:
    """Return the lower-case normalized address or raise ValueError when invalid."""
    if not isinstance(value, str):
        raise ValueError("customer_email must be a string")
    try:
        info = validate_email(
            value.strip(),
            check_deliverability=False,
            test_environment=True,
        )
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from exc
    normalized = info.normalized.lower()
    if len(normalized) < 5 or len(normalized) > 128:
        raise ValueError("customer_email must be between 5 and 128 characters")
    return normalized
