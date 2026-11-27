"""Opaque server-side staff sessions persisted as token hashes in SQLite."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from app.db import open_connection
from app.identity import Identity

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_TOKEN_BYTES = 32


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    """Create, resolve, and delete opaque sessions backed by SQLite."""

    def __init__(self, db_path: str, ttl_seconds: int) -> None:
        self._db_path = str(db_path)
        self._ttl_seconds = ttl_seconds

    def create(self, identity: Identity) -> str:
        """Persist a new session and return the raw token for the cookie."""
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        now = _utc_now()
        with closing(open_connection(self._db_path)) as conn:
            conn.execute(
                """
                INSERT INTO auth_sessions (
                    token_hash, issuer, subject, email, email_verified,
                    role, display_name, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _hash_token(token),
                    identity.issuer,
                    identity.subject,
                    identity.email,
                    1 if identity.email_verified else 0,
                    identity.role,
                    identity.display_name,
                    now.strftime(_ISO_FORMAT),
                    (now + timedelta(seconds=self._ttl_seconds)).strftime(_ISO_FORMAT),
                ),
            )
        return token

    def get(self, token: str) -> Identity | None:
        """Return the live identity for a token, deleting it once expired."""
        if not token:
            return None
        token_hash = _hash_token(token)
        now_iso = _utc_now().strftime(_ISO_FORMAT)
        with closing(open_connection(self._db_path)) as conn:
            row = conn.execute(
                "SELECT * FROM auth_sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] <= now_iso:
                conn.execute(
                    "DELETE FROM auth_sessions WHERE token_hash = ?",
                    (token_hash,),
                )
                return None
            return Identity(
                issuer=row["issuer"],
                subject=row["subject"],
                email=row["email"],
                email_verified=bool(row["email_verified"]),
                role=row["role"],
                display_name=row["display_name"],
            )

    def delete(self, token: str) -> None:
        """Delete a session; unknown tokens are ignored."""
        if not token:
            return
        with closing(open_connection(self._db_path)) as conn:
            conn.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?",
                (_hash_token(token),),
            )

    def purge_expired(self) -> None:
        """Delete every session whose expiry has passed."""
        with closing(open_connection(self._db_path)) as conn:
            conn.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?",
                (_utc_now().strftime(_ISO_FORMAT),),
            )
