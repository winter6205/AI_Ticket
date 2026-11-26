"""Behavior tests for the sandbox order ownership mapping."""

from __future__ import annotations

from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.ai.sandbox_ownership import (
    SandboxOwnershipConfigError,
    fetch_owner_email,
    initialize,
)
from app.ai.tools import RunToolExecutor, ToolExecutionContext
from app.db import init_db, open_connection, write_transaction
from tests.conftest import initialize_sandbox_ownership


def _ownership_table_name(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name = 'sandbox_order_owners'"
    ).fetchone()
    return None if row is None else str(row[0])


def _strict_context(
    *, effective_order_id: str | None, verified_owner_email: str | None
) -> ToolExecutionContext:
    return ToolExecutionContext(
        ticket_id=1,
        ticket_no="TKT-1",
        customer_email="free-text@example.test",
        enforce_ownership=True,
        effective_order_id=effective_order_id,
        verified_owner_email=verified_owner_email,
    )


class TestSandboxOwnership(unittest.TestCase):
    """Mapping reconciliation, normalization, validation, and data preservation."""

    def test_initialize_normalizes_and_authorizes_both_owned_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            initialize_sandbox_ownership(db_path, {" a1002 ": " Alice@Example.Test "})

            with closing(open_connection(db_path)) as conn:
                self.assertEqual(fetch_owner_email(conn, "a1002"), "alice@example.test")
                self.assertEqual(fetch_owner_email(conn, " A1002 "), "alice@example.test")
                self.assertIsNone(fetch_owner_email(conn, "A1001"))

            executor = RunToolExecutor(
                db_path=db_path,
                context=_strict_context(
                    effective_order_id=" a1002 ",
                    verified_owner_email="  ALICE@Example.Test  ",
                ),
            )
            self.assertEqual(
                executor.query_order("A1002"),
                {"exists": True, "order_id": "A1002", "status": "待发货"},
            )
            payment = executor.query_payment("a1002")
            self.assertTrue(payment["exists"])
            self.assertEqual(payment["successful_payment_count"], 2)
            self.assertEqual(payment["total_success_amount_cents"], 59800)

    def test_initialize_creates_its_table_and_distinguishes_denial_from_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            with closing(open_connection(db_path)) as conn:
                self.assertIsNone(_ownership_table_name(conn))

            with closing(open_connection(db_path)) as conn:
                with self.assertRaises(SandboxOwnershipConfigError):
                    initialize(conn, {"A9999": "alice@example.test"})
            with closing(open_connection(db_path)) as conn:
                self.assertEqual(_ownership_table_name(conn), "sandbox_order_owners")
                grants = conn.execute("SELECT COUNT(*) FROM sandbox_order_owners").fetchone()[0]
            self.assertEqual(grants, 0)

            initialize_sandbox_ownership(db_path, {})
            executor = RunToolExecutor(
                db_path=db_path,
                context=_strict_context(
                    effective_order_id="A1002",
                    verified_owner_email="alice@example.test",
                ),
            )
            self.assertEqual(
                executor.query_order("A1002"),
                {"denied": True, "reason": "Order access denied"},
            )

            initialize_sandbox_ownership(db_path, {"A1002": "alice@example.test"})
            self.assertTrue(executor.query_order("A1002")["exists"])

            with closing(open_connection(db_path)) as conn:
                conn.execute("DROP TABLE sandbox_order_owners")
            failing = RunToolExecutor(
                db_path=db_path,
                context=_strict_context(
                    effective_order_id="A1002",
                    verified_owner_email="alice@example.test",
                ),
            )
            with self.assertRaises(sqlite3.OperationalError):
                failing.query_order("A1002")

    def test_initialize_stores_canonical_mailbox_and_matches_equivalent_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            initialize_sandbox_ownership(db_path, {"A1002": "user@xn--fsqu00a.xn--0zwm56d"})

            with closing(open_connection(db_path)) as conn:
                self.assertEqual(fetch_owner_email(conn, "A1002"), "user@例子.测试")

            ctx = ToolExecutionContext(
                ticket_id=1,
                ticket_no="TKT-1",
                customer_email="free-text@example.test",
                enforce_ownership=True,
                effective_order_id="A1002",
                verified_owner_email="USER@例子.测试",
            )
            executor = RunToolExecutor(db_path=db_path, context=ctx)
            self.assertEqual(
                executor.query_order("A1002"),
                {"exists": True, "order_id": "A1002", "status": "待发货"},
            )

            punycode_ctx = ToolExecutionContext(
                ticket_id=1,
                ticket_no="TKT-1",
                customer_email="free-text@example.test",
                enforce_ownership=True,
                effective_order_id="A1002",
                verified_owner_email="USER@xn--fsqu00a.xn--0zwm56d",
            )
            punycode_executor = RunToolExecutor(db_path=db_path, context=punycode_ctx)
            self.assertEqual(
                punycode_executor.query_order("A1002"),
                {"exists": True, "order_id": "A1002", "status": "待发货"},
            )

    def test_initialize_reconciles_grants_and_empty_mapping_clears_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)

            initialize_sandbox_ownership(db_path, {"A1001": "alice@example.test", "A1002": "alice@example.test"})
            initialize_sandbox_ownership(db_path, {"A1001": "carol@example.test"})
            with closing(open_connection(db_path)) as conn:
                self.assertEqual(fetch_owner_email(conn, "A1001"), "carol@example.test")
                self.assertIsNone(fetch_owner_email(conn, "A1002"))

            initialize_sandbox_ownership(db_path, {})
            with closing(open_connection(db_path)) as conn:
                self.assertIsNone(fetch_owner_email(conn, "A1001"))
                self.assertIsNone(fetch_owner_email(conn, "A1002"))
                remaining = conn.execute("SELECT COUNT(*) FROM sandbox_order_owners").fetchone()[0]
            self.assertEqual(remaining, 0)

    def test_invalid_configuration_is_rejected_before_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            initialize_sandbox_ownership(db_path, {"A1001": "alice@example.test"})

            invalid_cases: list[tuple[dict[str, str], str]] = [
                ({"A9999": "bob@example.test"}, "A9999"),
                ({"A1001": "   "}, "A1001"),
                ({"A1001": "not-an-email"}, "A1001"),
                ({"A1001": "alice@example.test", "a1001": "bob@example.test"}, "A1001"),
                ({"": "bob@example.test"}, "Invalid sandbox order ID"),
                ({"A 1001": "bob@example.test"}, "A 1001"),
            ]
            for owners, expected_fragment in invalid_cases:
                with self.subTest(owners=owners):
                    with closing(open_connection(db_path)) as conn:
                        with self.assertRaises(SandboxOwnershipConfigError) as raised:
                            with write_transaction(conn):
                                initialize(conn, owners)
                    self.assertIn(expected_fragment, str(raised.exception))
                    self.assertNotIn("@", str(raised.exception))

            with closing(open_connection(db_path)) as conn:
                self.assertEqual(fetch_owner_email(conn, "A1001"), "alice@example.test")

    def test_initialize_preserves_ticket_and_tool_call_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            with closing(open_connection(db_path)) as conn:
                with write_transaction(conn):
                    ticket_id = conn.execute(
                        """
                        INSERT INTO tickets (
                            ticket_no, submission_id, submission_fingerprint, customer_name,
                            customer_email, order_source, order_candidates_json,
                            original_receipt_json, description, status, analysis_status,
                            notification_status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "TKT-20261127-0001",
                            "sub-1",
                            "fingerprint-1",
                            "Lin",
                            "lin@example.test",
                            "FIELD",
                            '["A1001"]',
                            "{}",
                            "订单查询",
                            "待处理",
                            "SUCCEEDED",
                            "NONE",
                            "2026-11-27T00:00:00Z",
                            "2026-11-27T00:00:00Z",
                        ),
                    ).lastrowid
                    run_id = conn.execute(
                        """
                        INSERT INTO analysis_runs (
                            ticket_id, run_no, trigger_type, status, model_name, created_at
                        ) VALUES (?, 1, 'AUTO', 'SUCCEEDED', 'fake-model', ?)
                        """,
                        (ticket_id, "2026-11-27T00:00:00Z"),
                    ).lastrowid
                    conn.execute(
                        """
                        INSERT INTO tool_calls (
                            run_id, ticket_id, seq_no, tool_name, arguments_json,
                            result_json, latency_ms, created_at
                        ) VALUES (?, ?, 1, 'query_order', ?, ?, 3, ?)
                        """,
                        (
                            run_id,
                            ticket_id,
                            '{"order_id": "A1001"}',
                            '{"exists": true, "order_id": "A1001"}',
                            "2026-11-27T00:00:01Z",
                        ),
                    )

            initialize_sandbox_ownership(db_path, {"A1002": "alice@example.test"})

            with closing(open_connection(db_path)) as conn:
                ticket = conn.execute(
                    "SELECT ticket_no, customer_email FROM tickets WHERE id = ?",
                    (ticket_id,),
                ).fetchone()
                tool_call = conn.execute(
                    "SELECT tool_name, result_json FROM tool_calls WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
            self.assertEqual(ticket["ticket_no"], "TKT-20261127-0001")
            self.assertEqual(ticket["customer_email"], "lin@example.test")
            self.assertEqual(tool_call["tool_name"], "query_order")
            self.assertEqual(tool_call["result_json"], '{"exists": true, "order_id": "A1001"}')


if __name__ == "__main__":
    unittest.main()
