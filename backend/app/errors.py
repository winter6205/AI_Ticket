"""Typed domain errors mapped to HTTP status codes by the API layer."""


class DomainError(Exception):
    """Base domain error carrying an HTTP status code and safe detail text."""

    status_code: int = 500

    def __init__(self, detail: str, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class BadRequestError(DomainError):
    """Raised when a state precondition for an operation is not met."""

    status_code = 400


class NotFoundError(DomainError):
    """Raised when a requested ticket or lookup credential pair is absent."""

    status_code = 404


class ConflictError(DomainError):
    """Raised on idempotency conflicts, competing runs, or stale claims."""

    status_code = 409


class ValidationError(DomainError):
    """Raised when domain-level input validation fails."""

    status_code = 422


class InvalidOrderSelectionError(ValidationError):
    """Raised when confirmed_order_id is outside detected candidates."""

    status_code = 422


class UnauthenticatedError(DomainError):
    """Raised when an endpoint requires a signed-in staff session."""

    status_code = 401


class ForbiddenError(DomainError):
    """Raised when a signed-in identity lacks the required role or origin."""

    status_code = 403


class StartupConfigurationError(DomainError):
    """Raised when persisted deployment state conflicts with the configured mode."""

    status_code = 500
