"""Deterministic order ID extraction and conflict resolution."""

from dataclasses import dataclass
import re

from app.errors import InvalidOrderSelectionError

ORDER_ID_PATTERN = re.compile(r"(?<![A-Za-z0-9])[Aa]\d{4}(?![A-Za-z0-9])", re.ASCII)


@dataclass(frozen=True)
class OrderResolution:
    """Resolved order ID outcome and candidate provenance for a submission."""

    submitted_order_id: str | None
    effective_order_id: str | None
    order_source: str
    candidates: list[str]


def _normalize_optional_order(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().upper()
    return normalized if normalized else None


def extract_order_candidates(order_id: str | None, description: str) -> list[str]:
    """Extract deduplicated order candidates with trimmed form field first."""
    candidates: list[str] = []
    seen: set[str] = set()

    submitted = _normalize_optional_order(order_id)
    if submitted is not None:
        candidates.append(submitted)
        seen.add(submitted)

    for match in ORDER_ID_PATTERN.finditer(description):
        candidate = match.group(0).upper()
        if candidate not in seen:
            candidates.append(candidate)
            seen.add(candidate)

    return candidates


def resolve_order_id(
    order_id: str | None,
    description: str,
    confirmed_order_id: str | None = None,
) -> OrderResolution:
    """Resolve effective order ID and validate optional user selection."""
    submitted = _normalize_optional_order(order_id)
    confirmed = _normalize_optional_order(confirmed_order_id)
    candidates = extract_order_candidates(submitted, description)

    if not candidates:
        if confirmed is not None:
            raise InvalidOrderSelectionError(
                "confirmed_order_id is invalid when no order candidates exist"
            )
        return OrderResolution(
            submitted_order_id=submitted,
            effective_order_id=None,
            order_source="NONE",
            candidates=candidates,
        )

    if len(candidates) == 1:
        sole = candidates[0]
        if confirmed is not None and confirmed != sole:
            raise InvalidOrderSelectionError(
                "confirmed_order_id does not match the detected order candidate"
            )
        source = "FIELD" if submitted is not None else "BODY"
        return OrderResolution(
            submitted_order_id=submitted,
            effective_order_id=sole,
            order_source=source,
            candidates=candidates,
        )

    if confirmed is None:
        return OrderResolution(
            submitted_order_id=submitted,
            effective_order_id=None,
            order_source="AMBIGUOUS",
            candidates=candidates,
        )

    if confirmed not in candidates:
        raise InvalidOrderSelectionError(
            "confirmed_order_id must be one of the detected order candidates"
        )

    return OrderResolution(
        submitted_order_id=submitted,
        effective_order_id=confirmed,
        order_source="CONFIRMED",
        candidates=candidates,
    )
