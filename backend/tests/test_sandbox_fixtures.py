"""Deterministic checks for the expanded idempotent sandbox fixture dataset."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from pathlib import Path

from app.ai.sandbox_ownership import initialize, order_is_owned_by
from app.ai.tools import RunToolExecutor, ToolExecutionContext
from app.db import init_db, open_connection, write_transaction


def _seed(tmp_path: Path) -> Path:
    db_path = tmp_path / "fixtures.db"
    init_db(db_path)
    return db_path


def test_init_db_is_idempotent_and_preserves_anchor_rows(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)
    init_db(db_path)

    with closing(open_connection(db_path)) as conn:
        orders = conn.execute(
            "SELECT order_id, status FROM mock_orders ORDER BY order_id"
        ).fetchall()
        payments = conn.execute(
            "SELECT id, order_id, amount_cents, currency, status FROM mock_payments ORDER BY id"
        ).fetchall()
        departments = conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0]

    assert len(orders) == 12
    assert len(payments) == 15
    assert departments == 3
    statuses = {row["order_id"]: row["status"] for row in orders}
    assert statuses["A1001"] == "已发货"
    assert statuses["A1002"] == "待发货"
    assert "A9999" not in statuses
    assert [tuple(payments[0])] == [(1, "A1001", 19900, "CNY", "SUCCESS")]
    assert [tuple(payments[1]), tuple(payments[2])] == [
        (2, "A1002", 29900, "CNY", "SUCCESS"),
        (3, "A1002", 29900, "CNY", "SUCCESS"),
    ]


def test_each_order_uses_one_currency(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)

    with closing(open_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT order_id, currency FROM mock_payments"
        ).fetchall()

    currencies: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        currencies[row["order_id"]].add(row["currency"])
    assert currencies
    assert all(len(values) == 1 for values in currencies.values())


def test_every_seeded_order_has_payment_evidence(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)

    with closing(open_connection(db_path)) as conn:
        orders = {
            row["order_id"]
            for row in conn.execute("SELECT order_id FROM mock_orders").fetchall()
        }
        payment_orders = {
            row["order_id"]
            for row in conn.execute(
                "SELECT DISTINCT order_id FROM mock_payments"
            ).fetchall()
        }

    assert payment_orders == orders


def test_new_fulfillment_fixtures_return_expected_order_evidence(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)
    context = ToolExecutionContext(ticket_id=1, ticket_no="TKT-1", customer_email="a@b.test")
    executor = RunToolExecutor(db_path=str(db_path), context=context)

    awaiting = executor.query_order("A1004")
    assert awaiting == {"exists": True, "order_id": "A1004", "status": "待发货"}

    shipped_usd = executor.query_payment("A1008")
    assert shipped_usd["successful_payment_count"] == 1
    assert shipped_usd["total_success_amount_cents"] == 7999
    assert shipped_usd["currency"] == "USD"

    awaiting_cad = executor.query_payment("A1009")
    assert awaiting_cad["successful_payment_count"] == 1
    assert awaiting_cad["total_success_amount_cents"] == 5450
    assert awaiting_cad["currency"] == "CAD"


def test_failed_then_successful_payment_counts_once(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)
    context = ToolExecutionContext(ticket_id=1, ticket_no="TKT-1", customer_email="a@b.test")
    executor = RunToolExecutor(db_path=str(db_path), context=context)

    for order_id, amount_cents, currency in (
        ("A1011", 6999, "USD"),
        ("A1012", 88900, "CNY"),
    ):
        result = executor.query_payment(order_id)
        assert [record["status"] for record in result["records"]] == ["FAILED", "SUCCESS"]
        assert result["successful_payment_count"] == 1
        assert result["total_success_amount_cents"] == amount_cents
        assert result["currency"] == currency


def test_new_fixtures_keep_strict_ownership_boundary(tmp_path: Path) -> None:
    db_path = _seed(tmp_path)

    with closing(open_connection(db_path)) as conn:
        with write_transaction(conn):
            initialize(conn, {"A1011": "owner@example.test"})
        assert order_is_owned_by(conn, "A1011", "owner@example.test")
        assert not order_is_owned_by(conn, "A1012", "owner@example.test")
