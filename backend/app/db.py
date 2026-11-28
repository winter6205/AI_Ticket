"""SQLite WAL connection helper, schema DDL, and idempotent sandbox seeding."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from app.constants import DEPARTMENT_SEEDS
from app.errors import StartupConfigurationError

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS departments (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    default_assignee TEXT NOT NULL,
    ai_category_key TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS mock_orders (
    order_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mock_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL,
    paid_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mock_payments_order_id
    ON mock_payments(order_id);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no TEXT NOT NULL UNIQUE,
    submission_id TEXT NOT NULL UNIQUE,
    submission_fingerprint TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    submitted_order_id TEXT,
    effective_order_id TEXT,
    order_source TEXT NOT NULL,
    order_candidates_json TEXT NOT NULL,
    original_receipt_json TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL,
    ai_category TEXT,
    ai_priority TEXT,
    ai_summary TEXT,
    ai_suggestion TEXT,
    analysis_status TEXT NOT NULL,
    analysis_error TEXT,
    latest_run_id INTEGER,
    department_id TEXT REFERENCES departments(id),
    assignee_name TEXT,
    assignee_overridden INTEGER NOT NULL DEFAULT 0,
    notification_status TEXT NOT NULL,
    notification_error TEXT,
    public_reply TEXT,
    public_reply_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tickets_lookup
    ON tickets(ticket_no, customer_email);

CREATE TABLE IF NOT EXISTS analysis_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    run_no INTEGER NOT NULL,
    trigger_type TEXT NOT NULL,
    status TEXT NOT NULL,
    model_name TEXT NOT NULL,
    category TEXT,
    priority TEXT,
    summary TEXT,
    suggestion TEXT,
    error_message TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    estimated_cost_usd REAL,
    latency_ms INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE(ticket_id, run_no)
);

CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES analysis_runs(id) ON DELETE CASCADE,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    seq_no INTEGER NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tool_calls_run_id
    ON tool_calls(run_id, seq_no);

CREATE TABLE IF NOT EXISTS notification_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    trigger_type TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    payload_text TEXT NOT NULL,
    status TEXT NOT NULL,
    http_status INTEGER,
    error_message TEXT,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notification_attempts_ticket_id
    ON notification_attempts(ticket_id, id);

CREATE TABLE IF NOT EXISTS ticket_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket_id
    ON ticket_events(ticket_id, id);

CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    email TEXT,
    email_verified INTEGER NOT NULL,
    role TEXT NOT NULL,
    display_name TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires
    ON auth_sessions(expires_at);

CREATE TABLE IF NOT EXISTS ticket_email_verifications (
    ticket_id INTEGER PRIMARY KEY REFERENCES tickets(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_sent_at TEXT NOT NULL,
    consumed_at TEXT
);
"""

_TICKET_COLUMN_UPGRADES = (
    ("verified_email", "ALTER TABLE tickets ADD COLUMN verified_email TEXT"),
    ("email_verified_at", "ALTER TABLE tickets ADD COLUMN email_verified_at TEXT"),
)

_VERIFIED_EMAIL_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_tickets_verified_email
    ON tickets(ticket_no, verified_email)
"""

DEPLOYMENT_PROFILE_MARKER = "deployment_profile"

MOCK_ORDER_SEEDS = [
    ("A1001", "已发货", "2026-11-26T08:00:00Z"),
    ("A1002", "待发货", "2026-11-26T08:00:00Z"),
    ("A1003", "已发货", "2026-11-23T02:30:00Z"),
    ("A1004", "待发货", "2026-11-22T14:03:00Z"),
    ("A1005", "已发货", "2026-11-24T03:10:00Z"),
    ("A1006", "已发货", "2026-11-25T01:45:00Z"),
    ("A1007", "待发货", "2026-11-25T11:07:00Z"),
    ("A1008", "已发货", "2026-11-24T06:20:00Z"),
    ("A1009", "待发货", "2026-11-23T20:12:00Z"),
    ("A1010", "已发货", "2026-11-26T04:05:00Z"),
    ("A1011", "已发货", "2026-11-26T02:40:00Z"),
    ("A1012", "待发货", "2026-11-26T07:38:00Z"),
]

# One currency per order: query_payment sums successful rows under a single currency.
MOCK_PAYMENT_SEEDS = [
    (1, "A1001", 19900, "CNY", "SUCCESS", "2026-11-26T08:00:00Z"),
    (2, "A1002", 29900, "CNY", "SUCCESS", "2026-11-26T08:10:00Z"),
    (3, "A1002", 29900, "CNY", "SUCCESS", "2026-11-26T08:11:00Z"),
    (4, "A1003", 45900, "CNY", "SUCCESS", "2026-11-21T10:24:00Z"),
    (5, "A1004", 12900, "CNY", "SUCCESS", "2026-11-22T14:03:00Z"),
    (6, "A1005", 68900, "CNY", "SUCCESS", "2026-11-23T09:41:00Z"),
    (7, "A1006", 25900, "CNY", "SUCCESS", "2026-11-24T16:18:00Z"),
    (8, "A1007", 32800, "CNY", "SUCCESS", "2026-11-25T11:07:00Z"),
    (9, "A1008", 7999, "USD", "SUCCESS", "2026-11-22T18:45:00Z"),
    (10, "A1009", 5450, "CAD", "SUCCESS", "2026-11-23T20:12:00Z"),
    (11, "A1010", 12000, "USD", "SUCCESS", "2026-11-24T21:30:00Z"),
    (12, "A1011", 6999, "USD", "FAILED", "2026-11-25T09:15:00Z"),
    (13, "A1011", 6999, "USD", "SUCCESS", "2026-11-25T09:17:00Z"),
    (14, "A1012", 88900, "CNY", "FAILED", "2026-11-26T07:35:00Z"),
    (15, "A1012", 88900, "CNY", "SUCCESS", "2026-11-26T07:38:00Z"),
]


def open_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection configured for WAL concurrency and foreign keys."""
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        path_str,
        timeout=5.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Wrap SQLite DML statements in a short BEGIN IMMEDIATE transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _upgrade_ticket_columns(conn: sqlite3.Connection) -> None:
    """Add post-MVP ticket columns and their index inside one transaction."""
    with write_transaction(conn):
        existing = {
            row["name"] for row in conn.execute("PRAGMA table_info(tickets)")
        }
        for column, statement in _TICKET_COLUMN_UPGRADES:
            if column not in existing:
                conn.execute(statement)
        conn.execute(_VERIFIED_EMAIL_INDEX_SQL)


def init_db(db_path: str | Path) -> None:
    """Create schema tables and idempotently seed departments and sandbox fixtures."""
    with closing(open_connection(db_path)) as conn:
        conn.executescript(SCHEMA_SQL)
        _upgrade_ticket_columns(conn)
        with write_transaction(conn):
            conn.executemany(
                """
                INSERT OR IGNORE INTO departments (id, name, default_assignee, ai_category_key)
                VALUES (?, ?, ?, ?)
                """,
                DEPARTMENT_SEEDS,
            )
            conn.executemany(
                """
                INSERT OR IGNORE INTO mock_orders (order_id, status, updated_at)
                VALUES (?, ?, ?)
                """,
                MOCK_ORDER_SEEDS,
            )
            conn.executemany(
                """
                INSERT OR IGNORE INTO mock_payments (id, order_id, amount_cents, currency, status, paid_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                MOCK_PAYMENT_SEEDS,
            )


def ensure_deployment_profile(db_path: str | Path, auth_mode: str) -> None:
    """Bind the database to one profile and reject serving it under another."""
    with closing(open_connection(db_path)) as conn:
        with write_transaction(conn):
            row = conn.execute(
                "SELECT value FROM app_metadata WHERE key = ?",
                (DEPLOYMENT_PROFILE_MARKER,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO app_metadata (key, value) VALUES (?, ?)",
                    (DEPLOYMENT_PROFILE_MARKER, auth_mode),
                )
                return
            stored = row["value"]
            if stored == auth_mode:
                return
            if stored == "demo" and auth_mode == "enterprise":
                conn.execute(
                    "UPDATE app_metadata SET value = ? WHERE key = ?",
                    ("enterprise", DEPLOYMENT_PROFILE_MARKER),
                )
                return
            raise StartupConfigurationError(
                "Deployment profile does not match the configured auth mode"
            )
