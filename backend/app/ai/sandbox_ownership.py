"""Sandbox order ownership mapping persisted alongside the demo fixtures."""

from __future__ import annotations

from collections.abc import Mapping
import re
import sqlite3

from email_validator import EmailNotValidError, validate_email

_ORDER_ID_PATTERN = re.compile(r"[A-Z0-9_-]{1,32}")
_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sandbox_order_owners (
    order_id TEXT PRIMARY KEY,
    owner_email TEXT NOT NULL
)
"""


class SandboxOwnershipConfigError(ValueError):
    """Raised when configured sandbox order ownership entries are invalid."""


def normalize_mailbox(value: object) -> str | None:
    """Return a stripped lowercase mailbox, or None for a blank or non-string value."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None


def normalize_order_id(value: object) -> str | None:
    """Return a stripped uppercase fixture order ID, or None when it is invalid."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return normalized if _ORDER_ID_PATTERN.fullmatch(normalized) else None


def initialize(conn: sqlite3.Connection, owners: Mapping[str, str]) -> None:
    """Validate and replace all order-to-owner grants inside the caller's transaction."""
    conn.execute(_CREATE_TABLE_SQL)
    # Sole writer: creation is idempotent, and grants are validated before the reconcile.
    normalized = _validate_owners(conn, owners)
    conn.execute("DELETE FROM sandbox_order_owners")
    conn.executemany(
        "INSERT INTO sandbox_order_owners (order_id, owner_email) VALUES (?, ?)",
        normalized.items(),
    )


def fetch_owner_email(conn: sqlite3.Connection, order_id: str) -> str | None:
    """Return the stored normalized owner mailbox for one order, or None when unmapped."""
    normalized = normalize_order_id(order_id)
    if normalized is None:
        return None
    row = conn.execute(
        "SELECT owner_email FROM sandbox_order_owners WHERE order_id = ?",
        (normalized,),
    ).fetchone()
    return None if row is None else str(row[0])


def order_is_owned_by(conn: sqlite3.Connection, order_id: str, owner_email: object) -> bool:
    """Return whether the order exists and its stored grant matches the mailbox."""
    normalized_order = normalize_order_id(order_id)
    normalized_owner = normalize_mailbox(owner_email)
    if normalized_order is None or normalized_owner is None:
        return False
    row = conn.execute(
        """
        SELECT 1
        FROM sandbox_order_owners AS grants
        JOIN mock_orders AS orders ON orders.order_id = grants.order_id
        WHERE grants.order_id = ? AND grants.owner_email = ?
        """,
        (normalized_order, normalized_owner),
    ).fetchone()
    return row is not None


def _validate_owners(conn: sqlite3.Connection, owners: Mapping[str, str]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for raw_order_id, raw_owner in owners.items():
        order_id = normalize_order_id(raw_order_id)
        if order_id is None:
            raise SandboxOwnershipConfigError(f"Invalid sandbox order ID: {raw_order_id!r}")
        if order_id in normalized:
            raise SandboxOwnershipConfigError(
                f"Duplicate sandbox order ID after normalization: {order_id}"
            )
        normalized[order_id] = _validated_owner(order_id, raw_owner)

    unknown = sorted(set(normalized) - _known_order_ids(conn))
    if unknown:
        raise SandboxOwnershipConfigError(f"Unknown sandbox order ID(s): {', '.join(unknown)}")
    return normalized


def _validated_owner(order_id: str, value: object) -> str:
    normalized = normalize_mailbox(value)
    if normalized is None:
        raise SandboxOwnershipConfigError(f"Invalid owner email for sandbox order: {order_id}")
    try:
        info = validate_email(normalized, check_deliverability=False, test_environment=True)
    except EmailNotValidError as exc:
        raise SandboxOwnershipConfigError(
            f"Invalid owner email for sandbox order: {order_id}"
        ) from exc
    return info.normalized.lower()


def _known_order_ids(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT order_id FROM mock_orders").fetchall()
    return {str(row[0]) for row in rows}
