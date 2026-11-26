"""Parameterized read-only sandbox tools and execution policy guardrails."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
import copy
from dataclasses import dataclass
import re
import time
from typing import Any

from app.db import open_connection
from app.seams import ToolCallRecord

ALLOWED_TOOL_NAMES = frozenset({"query_order", "query_payment"})
MAX_TOOL_CALLS_PER_RUN = 6
_ORDER_ID_PATTERN = re.compile(r"[A-Z0-9_-]{1,32}")


@dataclass(frozen=True)
class ToolExecutionContext:
    """Server-injected execution context carrying ticket identity and ownership hook."""

    ticket_id: int
    ticket_no: str
    customer_email: str
    actor_role: str = "system"
    enforce_ownership: bool = False
    allowed_order_ids: set[str] | None = None


class ToolPolicy:
    """Validates tool names, order_id format, call budget, and optional ownership."""

    def __init__(self, max_calls: int = MAX_TOOL_CALLS_PER_RUN) -> None:
        self.max_calls = max_calls

    def authorize(
        self,
        tool_name: str,
        raw_order_id: Any,
        context: ToolExecutionContext,
        call_number: int,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Validate a single tool request and return (normalized_order_id, denial)."""
        if call_number > self.max_calls:
            return None, {"denied": True, "reason": "Tool call budget exhausted"}
        if tool_name not in ALLOWED_TOOL_NAMES:
            return None, {"denied": True, "reason": "Unsupported tool"}
        if not isinstance(raw_order_id, str):
            return None, {"denied": True, "reason": "Invalid order_id format"}

        normalized = raw_order_id.strip().upper()
        if not _ORDER_ID_PATTERN.fullmatch(normalized):
            return None, {"denied": True, "reason": "Invalid order_id format"}

        if context.enforce_ownership and context.allowed_order_ids is not None:
            allowed = {item.strip().upper() for item in context.allowed_order_ids}
            if normalized not in allowed:
                return None, {"denied": True, "reason": "Order access denied by ownership policy"}

        return normalized, None


class RunToolExecutor:
    """Executes policy-checked read-only sandbox lookups with same-run caching."""

    def __init__(
        self,
        db_path: str,
        context: ToolExecutionContext,
        policy: ToolPolicy | None = None,
        on_tool_call: Callable[[ToolCallRecord], None] | None = None,
    ) -> None:
        self._db_path = db_path
        self._context = context
        self._policy = policy or ToolPolicy()
        self._on_tool_call = on_tool_call
        self._cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._records: list[ToolCallRecord] = []
        self._call_count = 0

    @property
    def call_count(self) -> int:
        """Total tool requests attempted in this run, including cached and denied calls."""
        return self._call_count

    @property
    def budget_exhausted(self) -> bool:
        """Whether the per-run tool request cap has been reached."""
        return self._call_count >= self._policy.max_calls

    @property
    def records(self) -> list[ToolCallRecord]:
        """Snapshot of all tool call records emitted during this run."""
        return list(self._records)

    def query_order(self, order_id: str) -> dict[str, Any]:
        """Look up sandbox order status by order_id."""
        return self.execute("query_order", order_id)

    def query_payment(self, order_id: str) -> dict[str, Any]:
        """Look up sandbox payment records and SUCCESS totals by order_id."""
        return self.execute("query_payment", order_id)

    def execute(self, tool_name: str, order_id: Any) -> dict[str, Any]:
        """Validate, execute or reuse cached result, and emit a ToolCallRecord."""
        started = time.monotonic()
        self._call_count += 1
        seq_no = self._call_count

        normalized_id, denial = self._policy.authorize(
            tool_name=tool_name,
            raw_order_id=order_id,
            context=self._context,
            call_number=seq_no,
        )
        if denial is not None:
            result = denial
            safe_arg = order_id.strip()[:128] if isinstance(order_id, str) else ""
            arguments: dict[str, Any] = {"order_id": safe_arg}
        else:
            assert normalized_id is not None
            arguments = {"order_id": normalized_id}
            cache_key = (tool_name, normalized_id)
            if cache_key in self._cache:
                result = copy.deepcopy(self._cache[cache_key])
            else:
                result = self._run_query(tool_name, normalized_id)
                self._cache[cache_key] = copy.deepcopy(result)

        latency_ms = max(0, int((time.monotonic() - started) * 1000))
        record = ToolCallRecord(
            seq_no=seq_no,
            tool_name=str(tool_name),
            arguments=arguments,
            result=copy.deepcopy(result),
            latency_ms=latency_ms,
        )
        self._records.append(record)
        if self._on_tool_call is not None:
            self._on_tool_call(record)
        return result

    def _run_query(self, tool_name: str, normalized_id: str) -> dict[str, Any]:
        with closing(open_connection(self._db_path)) as conn:
            if tool_name == "query_order":
                return self._fetch_order(conn, normalized_id)
            return self._fetch_payment(conn, normalized_id)

    @staticmethod
    def _fetch_order(conn: Any, order_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT order_id, status FROM mock_orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if row is None:
            return {"exists": False, "order_id": order_id, "message": "订单不存在"}
        return {"exists": True, "order_id": row["order_id"], "status": row["status"]}

    @staticmethod
    def _fetch_payment(conn: Any, order_id: str) -> dict[str, Any]:
        order_row = conn.execute(
            "SELECT order_id FROM mock_orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        payment_rows = conn.execute(
            "SELECT id, order_id, amount_cents, currency, status, paid_at "
            "FROM mock_payments WHERE order_id = ? ORDER BY id ASC",
            (order_id,),
        ).fetchall()

        if order_row is None and not payment_rows:
            return {
                "exists": False,
                "order_id": order_id,
                "records": [],
                "successful_payment_count": 0,
                "total_success_amount_cents": 0,
                "currency": "CNY",
            }

        records = [
            {
                "id": int(row["id"]),
                "order_id": row["order_id"],
                "amount_cents": int(row["amount_cents"]),
                "currency": row["currency"],
                "status": row["status"],
                "paid_at": row["paid_at"],
            }
            for row in payment_rows
        ]
        success_rows = [record for record in records if record["status"] == "SUCCESS"]
        total_cents = sum(record["amount_cents"] for record in success_rows)
        currency = (
            success_rows[0]["currency"]
            if success_rows
            else (records[0]["currency"] if records else "CNY")
        ) or "CNY"
        return {
            "exists": True,
            "order_id": order_id,
            "records": records,
            "successful_payment_count": len(success_rows),
            "total_success_amount_cents": total_cents,
            "currency": currency,
        }
