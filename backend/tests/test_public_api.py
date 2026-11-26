"""Public HTTP API, input contract, idempotency replay, and lookup isolation tests."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import uuid

from fastapi.testclient import TestClient
import pytest

from app.constants import PUBLIC_TICKET_FIELDS
from app.main import create_app
from app.order_parser import extract_order_candidates, resolve_order_id
from app.errors import InvalidOrderSelectionError
from app.seams import AnalysisOutcome, AnalysisUsage
from tests.conftest import FakeAnalyzerAdapter, StubNotifierAdapter, make_settings


def test_health_reports_sqlite_and_model_without_secrets(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"status": "ok", "database": "ok", "model_name": "deepseek-flash"}
    assert "sk-test-secret-key" not in resp.text


@pytest.mark.parametrize(
    "payload",
    [
        {
            "submission_id": "not-a-uuid",
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "Valid description text",
        },
        {
            "submission_id": str(uuid.uuid4()),
            "customer_name": "   ",
            "customer_email": "lin@example.test",
            "description": "Valid description text",
        },
        {
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "invalid-email",
            "description": "Valid description text",
        },
        {
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "abc",
        },
        {
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "x" * 2001,
        },
    ],
)
def test_create_ticket_rejects_invalid_inputs_with_422(
    client: TestClient, payload: dict
) -> None:
    resp = client.post("/api/public/tickets", json=payload)
    assert resp.status_code == 422
    admin_list = client.get("/api/admin/tickets").json()
    assert admin_list["kpi"]["total"] == 0


def test_order_candidate_extraction_and_confirmed_validation(
    client: TestClient,
) -> None:
    assert extract_order_candidates(" a1001 ", "核对a1002，A1001 与 XA1002Z") == [
        "A1001",
        "A1002",
    ]
    with pytest.raises(InvalidOrderSelectionError):
        resolve_order_id(None, "no order here", "A1001")

    invalid_confirm = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "请核对订单 a1001 与 a1002",
            "confirmed_order_id": "A9999",
        },
    )
    assert invalid_confirm.status_code == 422
    assert client.get("/api/admin/tickets").json()["kpi"]["total"] == 0

    ambiguous_resp = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "请核对订单 a1001 与 a1002",
        },
    )
    assert ambiguous_resp.status_code == 201
    ambiguous_no = ambiguous_resp.json()["ticket_no"]
    ambiguous_detail = client.get(f"/api/admin/tickets/{ambiguous_no}").json()
    assert ambiguous_detail["order_source"] == "AMBIGUOUS"
    assert ambiguous_detail["effective_order_id"] is None
    assert ambiguous_detail["order_candidates"] == ["A1001", "A1002"]

    confirmed_resp = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "请核对订单 a1001 与 a1002",
            "order_id": " a1001 ",
            "confirmed_order_id": " a1002 ",
        },
    )
    assert confirmed_resp.status_code == 201
    confirmed_detail = client.get(
        f"/api/admin/tickets/{confirmed_resp.json()['ticket_no']}"
    ).json()
    assert confirmed_detail["submitted_order_id"] == "A1001"
    assert confirmed_detail["effective_order_id"] == "A1002"
    assert confirmed_detail["order_source"] == "CONFIRMED"


def test_parallel_same_key_submissions_create_single_ticket_and_single_analysis(
    tmp_path: Path,
    stub_notifier: StubNotifierAdapter,
) -> None:
    def slow_analyze(req):
        time.sleep(0.15)
        return AnalysisOutcome(
            succeeded=True,
            model_name="deepseek-flash",
            category="其他",
            priority="低",
            summary="普通咨询",
            suggestion="人工回复。",
            usage=AnalysisUsage(10, 10, 20),
        )

    analyzer = FakeAnalyzerAdapter(handler=slow_analyze)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, analyzer=analyzer, notifier=stub_notifier)
    submission_id = str(uuid.uuid4())
    body = {
        "submission_id": submission_id,
        "customer_name": "Lin",
        "customer_email": "LIN@EXAMPLE.TEST",
        "description": "批量采购有优惠吗？",
    }

    with TestClient(app) as local_client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(local_client.post, "/api/public/tickets", json=body)
            f2 = pool.submit(local_client.post, "/api/public/tickets", json=body)
            r1 = f1.result()
            r2 = f2.result()

        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 201]
        assert r1.json() == r2.json()
        assert set(r1.json().keys()) == set(PUBLIC_TICKET_FIELDS)
        assert len(analyzer.requests) == 1
        assert local_client.get("/api/admin/tickets").json()["kpi"]["total"] == 1


def test_replay_returns_original_receipt_after_admin_edit_and_rejects_changed_input(
    client: TestClient,
) -> None:
    submission_id = str(uuid.uuid4())
    body = {
        "submission_id": submission_id,
        "customer_name": "Lin",
        "customer_email": "lin@example.test",
        "description": "Please check order A1002.",
        "order_id": "a1002",
    }
    created = client.post("/api/public/tickets", json=body)
    assert created.status_code == 201
    original_receipt = created.json()
    assert set(original_receipt.keys()) == set(PUBLIC_TICKET_FIELDS)
    assert original_receipt["order_id"] == "A1002"
    assert original_receipt["status"] == "待处理"
    assert original_receipt["public_reply"] is None

    ticket_no = original_receipt["ticket_no"]
    patch = client.patch(
        f"/api/admin/tickets/{ticket_no}",
        json={"status": "已解决", "public_reply": "已经为您处理完成。"},
    )
    assert patch.status_code == 200

    replay = client.post("/api/public/tickets", json=body)
    assert replay.status_code == 200
    assert replay.json() == original_receipt

    conflict = client.post(
        "/api/public/tickets",
        json={**body, "description": "Modified description under same key"},
    )
    assert conflict.status_code == 409


def test_distinct_submission_ids_with_identical_content_create_distinct_tickets(
    client: TestClient,
) -> None:
    base = {
        "customer_name": "Lin",
        "customer_email": "lin@example.test",
        "description": "批量采购有优惠吗？",
    }
    r1 = client.post(
        "/api/public/tickets", json={"submission_id": str(uuid.uuid4()), **base}
    )
    r2 = client.post(
        "/api/public/tickets", json={"submission_id": str(uuid.uuid4()), **base}
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["ticket_no"] != r2.json()["ticket_no"]
    assert client.get("/api/admin/tickets").json()["kpi"]["total"] == 2


def test_reopen_db_and_public_lookup_isolates_fields_and_blocks_wrong_credentials(
    tmp_path: Path,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    settings = make_settings(tmp_path)
    app1 = create_app(
        settings=settings, analyzer=fake_analyzer, notifier=stub_notifier
    )
    with TestClient(app1) as c1:
        created = c1.post(
            "/api/public/tickets",
            json={
                "submission_id": str(uuid.uuid4()),
                "customer_name": "Lin",
                "customer_email": "Lin@Example.Test",
                "description": "请问订单 A1001 什么时候发货？",
                "order_id": "A1001",
            },
        )
        assert created.status_code == 201
        ticket_no = created.json()["ticket_no"]
        c1.patch(
            f"/api/admin/tickets/{ticket_no}",
            json={"status": "处理中", "public_reply": "已安排物流跟进。"},
        )

    app2 = create_app(
        settings=settings, analyzer=fake_analyzer, notifier=stub_notifier
    )
    with TestClient(app2) as c2:
        lookup_ok = c2.get(
            "/api/public/tickets/lookup",
            params={"ticket_no": ticket_no, "email": " lin@example.test "},
        )
        assert lookup_ok.status_code == 200
        data = lookup_ok.json()
        assert set(data.keys()) == set(PUBLIC_TICKET_FIELDS)
        assert data["status"] == "处理中"
        assert data["public_reply"] == "已安排物流跟进。"
        for forbidden in (
            "ai_category",
            "ai_priority",
            "ai_summary",
            "ai_suggestion",
            "department_id",
            "assignee_name",
            "tool_calls",
            "notification_status",
        ):
            assert forbidden not in data

        wrong_email = c2.get(
            "/api/public/tickets/lookup",
            params={"ticket_no": ticket_no, "email": "other@example.test"},
        )
        wrong_no = c2.get(
            "/api/public/tickets/lookup",
            params={"ticket_no": "TKT-20261126-9999", "email": "lin@example.test"},
        )
        assert wrong_email.status_code == 404
        assert wrong_no.status_code == 404
        assert wrong_email.json() == wrong_no.json()
        assert wrong_email.json()["detail"] == "未找到匹配的工单，请核对工单编号与邮箱"
