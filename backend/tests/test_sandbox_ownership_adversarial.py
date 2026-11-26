"""Adversarial integration tests for strict sandbox order/payment ownership (Plan B1/B2)."""

from __future__ import annotations

from contextlib import closing
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from app.ai.analyzer import LangGraphAnalyzerAdapter
from app.ai.sandbox_ownership import (
    SandboxOwnershipConfigError,
    fetch_owner_email,
    initialize,
)
from app.config import Settings
from app.db import init_db, open_connection, write_transaction
from app.seams import AnalysisOutcome, AnalysisRequest, ToolCallRecord

_DENIAL = {"denied": True, "reason": "Order access denied"}


def _initialize(db_path: str, owners: dict[str, str]) -> None:
    with closing(open_connection(db_path)) as conn:
        with write_transaction(conn):
            initialize(conn, owners)


def _make_settings() -> Settings:
    return Settings(
        model_base_url="http://127.0.0.1:11434/v1",
        model_name="deepseek-flash",
        model_api_key="sk-adversarial-test",
        analysis_deadline_seconds=20,
    )


def _make_request(**overrides: Any) -> AnalysisRequest:
    fields: dict[str, Any] = {
        "ticket_id": 1,
        "ticket_no": "TKT-ADV-0001",
        "customer_name": "Lin",
        "customer_email": "lin@example.test",
        "description": "请核实订单",
        "submitted_order_id": None,
        "effective_order_id": None,
        "order_source": "NONE",
        "order_candidates": [],
        "deadline_seconds": 5.0,
    }
    fields.update(overrides)
    return AnalysisRequest(**fields)


class _ScriptedFakeModel:
    """Deterministic chat model returning queued AIMessages and recording prompts."""

    def __init__(self, steps: list[Any]) -> None:
        self._steps = list(steps)
        self.calls: list[list[Any]] = []

    def bind_tools(self, tools: list[Any]) -> _ScriptedFakeModel:
        return self

    def invoke(self, messages: list[Any]) -> Any:
        self.calls.append(messages)
        step = self._steps.pop(0)
        if callable(step):
            return step(messages)
        if isinstance(step, Exception):
            raise step
        return step


def _analyze(
    db_path: str, steps: list[Any], request: AnalysisRequest
) -> tuple[AnalysisOutcome, _ScriptedFakeModel]:
    fake_model = _ScriptedFakeModel(steps)
    adapter = LangGraphAnalyzerAdapter(
        settings=_make_settings(),
        db_path=db_path,
        llm_factory=lambda _timeout: fake_model,
    )
    return adapter.analyze(request), fake_model


def _tool_message_payloads(messages: list[Any]) -> list[dict[str, Any]]:
    return [
        json.loads(message.content)
        for message in messages
        if isinstance(message, ToolMessage)
    ]


def _serialize_records(records: list[ToolCallRecord]) -> str:
    return json.dumps(
        [
            {
                "tool_name": record.tool_name,
                "arguments": record.arguments,
                "result": record.result,
            }
            for record in records
        ],
        ensure_ascii=False,
    )


def _serialize_messages(messages: list[Any]) -> str:
    parts: list[str] = []
    for message in messages:
        parts.append(str(getattr(message, "content", "")))
        parts.append(
            json.dumps(
                getattr(message, "tool_calls", None) or [],
                ensure_ascii=False,
                default=str,
            )
        )
    return "\n".join(parts)


class TestSandboxOwnershipAdversarial(unittest.TestCase):
    """Strict-mode compositions that the per-actor tests do not exercise."""

    def test_mixed_run_keeps_owned_payment_evidence_and_hides_foreign_payment_facts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            _initialize(db_path, {"A1001": "bob@example.test", "A1002": "alice@example.test"})
            persisted: list[ToolCallRecord] = []

            steps = [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "query_payment", "args": {"order_id": "A1001"}, "id": "tc_foreign"},
                        {"name": "query_payment", "args": {"order_id": "A1002"}, "id": "tc_owned"},
                    ],
                ),
                AIMessage(
                    content=json.dumps(
                        {
                            "category": "支付与退款",
                            "priority": "高",
                            "summary": "客户反馈订单 A1002 被扣款两次，另请核查 A1001。",
                            "suggestion": "请售后组优先核实并处理。",
                            "high_priority_reason": "duplicate_charge",
                        },
                        ensure_ascii=False,
                    ),
                ),
            ]
            request = _make_request(
                description="订单 A1002 被扣款两次，另请核查 A1001",
                submitted_order_id="A1002",
                effective_order_id="A1002",
                order_source="FIELD",
                enforce_order_ownership=True,
                verified_owner_email="alice@example.test",
                on_tool_call=persisted.append,
            )
            outcome, fake_model = _analyze(db_path, steps, request)

            self.assertTrue(outcome.succeeded)
            self.assertIsNone(outcome.error_message)
            self.assertEqual(len(outcome.tool_calls), 2)
            self.assertEqual(outcome.tool_calls[0].result, _DENIAL)
            owned_payment = outcome.tool_calls[1].result
            self.assertEqual(owned_payment["successful_payment_count"], 2)
            self.assertEqual(owned_payment["total_success_amount_cents"], 59800)
            self.assertEqual([r.result for r in persisted], [_DENIAL, owned_payment])

            # Foreign facts never reach the model: the denied call is the only tool payload it sees.
            visible = _tool_message_payloads(fake_model.calls[1])
            self.assertEqual(visible, [_DENIAL, owned_payment])
            foreign_payload = json.dumps(visible[0], ensure_ascii=False)
            for foreign_fact in ("A1001", "19900", "199.00", "records", "successful_payment_count"):
                self.assertNotIn(foreign_fact, foreign_payload)

            # The owned evidence still drives the high-priority duplicate-charge result.
            self.assertEqual(outcome.category, "支付与退款")
            self.assertEqual(outcome.priority, "高")
            self.assertIn("A1002", outcome.summary or "")
            self.assertIn("598.00", outcome.summary or "")

            persisted_payload = _serialize_records(outcome.tool_calls)
            self.assertNotIn("19900", persisted_payload)
            self.assertNotIn("199.00", persisted_payload)

    def test_ambiguous_submitted_order_owned_by_requester_cannot_widen_tool_access(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            _initialize(db_path, {"A1001": "alice@example.test"})
            with closing(open_connection(db_path)) as conn:
                # Non-vacuous: the submitted order exists and is genuinely owned by the requester.
                self.assertEqual(fetch_owner_email(conn, "A1001"), "alice@example.test")
            persisted: list[ToolCallRecord] = []

            steps = [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "query_order", "args": {"order_id": "A1001"}, "id": "tc_1"},
                        {"name": "query_payment", "args": {"order_id": "A1001"}, "id": "tc_2"},
                    ],
                ),
                AIMessage(
                    content=json.dumps(
                        {
                            "category": "其他",
                            "priority": "高",
                            "summary": "客户询问 A1001 与 A1002 的发货进度。",
                            "suggestion": "请优先跟进。",
                        },
                        ensure_ascii=False,
                    ),
                ),
            ]
            request = _make_request(
                description="我收到两个订单号 A1001 和 A1002，想确认发货情况",
                submitted_order_id="A1001",
                effective_order_id=None,
                order_source="AMBIGUOUS",
                order_candidates=["A1001", "A1002"],
                enforce_order_ownership=True,
                verified_owner_email="alice@example.test",
                on_tool_call=persisted.append,
            )
            outcome, fake_model = _analyze(db_path, steps, request)

            # A missing strict context is a policy denial, not a failed analysis.
            self.assertTrue(outcome.succeeded)
            self.assertIsNone(outcome.error_message)
            self.assertEqual([r.result for r in outcome.tool_calls], [_DENIAL, _DENIAL])
            self.assertEqual([r.result for r in persisted], [_DENIAL, _DENIAL])
            visible = _tool_message_payloads(fake_model.calls[1])
            self.assertEqual(visible, [_DENIAL, _DENIAL])
            self.assertEqual(outcome.priority, "中")
            self.assertIn("确认", outcome.suggestion or "")

            for payload in visible:
                serialized = json.dumps(payload, ensure_ascii=False)
                for fact in ("已发货", "待发货", "19900", "records", "exists"):
                    self.assertNotIn(fact, serialized)

    def test_identity_emails_never_appear_in_model_messages_or_tool_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            _initialize(db_path, {"A1002": "owner-sentinel@example.test"})
            persisted: list[ToolCallRecord] = []

            steps = [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "query_order", "args": {"order_id": "A1002"}, "id": "tc_1"},
                        {"name": "query_payment", "args": {"order_id": "A1002"}, "id": "tc_2"},
                    ],
                ),
                AIMessage(
                    content=json.dumps(
                        {
                            "category": "支付与退款",
                            "priority": "中",
                            "summary": "订单 A1002 重复扣款待核实。",
                            "suggestion": "建议人工核实支付流水。",
                        },
                        ensure_ascii=False,
                    ),
                ),
            ]
            request = _make_request(
                description="订单 A1002 被扣款两次，请核实",
                submitted_order_id="A1002",
                effective_order_id="A1002",
                order_source="FIELD",
                enforce_order_ownership=True,
                verified_owner_email="Owner-Sentinel@Example.Test",
                customer_email="free-text-sentinel@example.test",
                on_tool_call=persisted.append,
            )
            outcome, fake_model = _analyze(db_path, steps, request)

            # Non-vacuous: both sentinels were part of the request and the authorized path ran.
            self.assertEqual(request.verified_owner_email, "Owner-Sentinel@Example.Test")
            self.assertEqual(request.customer_email, "free-text-sentinel@example.test")
            self.assertEqual(len(outcome.tool_calls), 2)
            self.assertTrue(all(record.result.get("exists") is True for record in outcome.tool_calls))

            model_visible = "\n".join(
                _serialize_messages(messages) for messages in fake_model.calls
            ).lower()
            for sentinel in ("owner-sentinel@example.test", "free-text-sentinel@example.test"):
                self.assertNotIn(sentinel, model_visible)
                self.assertNotIn(sentinel, _serialize_records(outcome.tool_calls).lower())
                self.assertNotIn(sentinel, _serialize_records(persisted).lower())

    def test_blank_or_absent_verified_owner_denies_even_when_customer_email_matches_owner(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            _initialize(db_path, {"A1002": "alice@example.test"})
            with closing(open_connection(db_path)) as conn:
                # Non-vacuous: the free-text customer email equals the stored owner.
                self.assertEqual(fetch_owner_email(conn, "A1002"), "alice@example.test")

            for verified_owner in (None, "   "):
                with self.subTest(verified_owner=verified_owner):
                    persisted: list[ToolCallRecord] = []
                    steps = [
                        AIMessage(
                            content="",
                            tool_calls=[
                                {"name": "query_order", "args": {"order_id": "A1002"}, "id": "tc_1"},
                                {"name": "query_payment", "args": {"order_id": "A1002"}, "id": "tc_2"},
                            ],
                        ),
                        AIMessage(
                            content=json.dumps(
                                {
                                    "category": "其他",
                                    "priority": "中",
                                    "summary": "客户咨询订单 A1002 的状态。",
                                    "suggestion": "请人工核实订单状态。",
                                },
                                ensure_ascii=False,
                            ),
                        ),
                    ]
                    request = _make_request(
                        description="订单 A1002 状态查询",
                        submitted_order_id="A1002",
                        effective_order_id="A1002",
                        order_source="FIELD",
                        customer_email="alice@example.test",
                        enforce_order_ownership=True,
                        verified_owner_email=verified_owner,
                        on_tool_call=persisted.append,
                    )
                    outcome, fake_model = _analyze(db_path, steps, request)

                    self.assertTrue(outcome.succeeded)
                    self.assertIsNone(outcome.error_message)
                    self.assertEqual([r.result for r in outcome.tool_calls], [_DENIAL, _DENIAL])
                    self.assertEqual([r.result for r in persisted], [_DENIAL, _DENIAL])
                    self.assertEqual(_tool_message_payloads(fake_model.calls[1]), [_DENIAL, _DENIAL])
                    self.assertEqual(outcome.priority, "中")
                    self.assertNotIn("已发货", _serialize_records(outcome.tool_calls))

    def test_initialize_rejects_non_string_keys_and_values_without_mutating_grants(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "sandbox.db")
            init_db(db_path)
            _initialize(db_path, {"A1001": "alice@example.test"})

            invalid_owners: list[dict[Any, Any]] = [
                {123: "bob@example.test"},
                {"A1001": None},
                {"A1001": 42},
            ]
            for owners in invalid_owners:
                with self.subTest(owners=owners):
                    with closing(open_connection(db_path)) as conn:
                        with self.assertRaises(SandboxOwnershipConfigError):
                            with write_transaction(conn):
                                initialize(conn, owners)

            with closing(open_connection(db_path)) as conn:
                self.assertEqual(fetch_owner_email(conn, "A1001"), "alice@example.test")


if __name__ == "__main__":
    unittest.main()
