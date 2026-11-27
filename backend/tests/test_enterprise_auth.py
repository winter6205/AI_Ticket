"""Enterprise staff sign-in, admin access matrix, and deployment profile tests."""

from contextlib import closing
from pathlib import Path
import time
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError as PydanticValidationError
import pytest

from app.config import Settings
from app.constants import PUBLIC_TICKET_FIELDS
from app.db import DEPLOYMENT_PROFILE_MARKER, open_connection
from app.engine import TicketEngine
from app.errors import StartupConfigurationError, UnauthenticatedError
from app.identity import ROLE_CUSTOMER, ROLE_OPERATOR, identity_from_claims
from app.schemas import TicketCreateRequest
from tests.conftest import (
    FakeAnalyzerAdapter,
    StubNotifierAdapter,
    TEST_PUBLIC_ORIGIN,
    TEST_STAFF_GROUP,
    complete_login,
    make_enterprise_settings,
    make_settings,
)

SESSION_COOKIE = "ai_ticket_session"
SIGNIN_FAILED_LOCATION = f"{TEST_PUBLIC_ORIGIN}/login?error=signin_failed"

_ADMIN_ROUTES = [
    ("GET", "/api/admin/tickets"),
    ("GET", "/api/admin/tickets/{ticket_no}"),
    ("GET", "/api/admin/departments"),
    ("PATCH", "/api/admin/tickets/{ticket_no}"),
    ("POST", "/api/admin/tickets/{ticket_no}/reanalyze"),
    ("POST", "/api/admin/tickets/{ticket_no}/notifications/retry"),
]


def _seed_ticket(client: TestClient) -> str:
    response = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "请问订单 A1001 什么时候发货？",
            "order_id": "A1001",
        },
    )
    assert response.status_code == 201
    return response.json()["ticket_no"]


def _request_admin(
    client: TestClient, method: str, path: str, ticket_no: str
) -> httpx.Response:
    url = path.format(ticket_no=ticket_no)
    headers = {"Origin": TEST_PUBLIC_ORIGIN}
    if method == "PATCH":
        return client.patch(url, json={"status": "处理中"}, headers=headers)
    if method == "POST":
        return client.post(url, headers=headers)
    return client.get(url)


def _replace_query_param(url: str, key: str, value: str) -> str:
    parts = urlsplit(url)
    params = [
        (name, value if name == key else current)
        for name, current in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment)
    )


def _session_cookie_header(response: httpx.Response) -> str:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{SESSION_COOKIE}="):
            return header
    raise AssertionError("session cookie was not set")


def _deployment_marker(db_path: str) -> str:
    with closing(open_connection(db_path)) as conn:
        row = conn.execute(
            "SELECT value FROM app_metadata WHERE key = ?",
            (DEPLOYMENT_PROFILE_MARKER,),
        ).fetchone()
    assert row is not None
    return row["value"]


def _set_deployment_marker(db_path: str, value: str) -> None:
    with closing(open_connection(db_path)) as conn:
        conn.execute(
            "UPDATE app_metadata SET value = ? WHERE key = ?",
            (value, DEPLOYMENT_PROFILE_MARKER),
        )


@pytest.mark.parametrize("role", ["anonymous", "customer", "operator"])
@pytest.mark.parametrize(
    ("method", "path"),
    _ADMIN_ROUTES,
    ids=[f"{method.lower()} {path}" for method, path in _ADMIN_ROUTES],
)
def test_admin_routes_enforce_the_access_matrix(
    enterprise_client: TestClient,
    oidc_issuer,
    role: str,
    method: str,
    path: str,
) -> None:
    ticket_no = _seed_ticket(enterprise_client)
    if role != "anonymous":
        groups = ["ai-ticket-operators"] if role == "operator" else []
        response = complete_login(enterprise_client, oidc_issuer, groups=groups)
        assert response.status_code == 303

    response = _request_admin(enterprise_client, method, path, ticket_no)

    if role == "anonymous":
        assert response.status_code == 401
    elif role == "customer":
        assert response.status_code == 403
    else:
        assert response.status_code not in (401, 403)
        assert response.status_code < 500


def test_operator_login_through_callback_opens_the_queue(
    enterprise_client: TestClient, oidc_issuer
) -> None:
    assert enterprise_client.get("/api/config").json() == {
        "auth_mode": "enterprise"
    }
    anonymous_session = enterprise_client.get("/api/auth/session").json()
    assert anonymous_session == {
        "auth_mode": "enterprise",
        "authenticated": False,
        "role": None,
        "email": None,
        "display_name": None,
    }
    assert enterprise_client.get("/api/admin/tickets").status_code == 401

    response = complete_login(enterprise_client, oidc_issuer, return_to="/admin")
    assert response.status_code == 303
    assert response.headers["location"] == f"{TEST_PUBLIC_ORIGIN}/admin"
    cookie_header = _session_cookie_header(response).lower()
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "path=/" in cookie_header

    session = enterprise_client.get("/api/auth/session").json()
    assert session == {
        "auth_mode": "enterprise",
        "authenticated": True,
        "role": "operator",
        "email": "operator@example.test",
        "display_name": "Test Operator",
    }
    assert enterprise_client.get("/api/admin/tickets").status_code == 200


def test_identity_mapping_normalizes_claims_and_requires_subject() -> None:
    identity = identity_from_claims(
        {
            "sub": " staff-9 ",
            "email": "Operator@Example.Test",
            "email_verified": "true",
            "groups": f"other {TEST_STAFF_GROUP}",
            "name": " Op ",
        },
        issuer="https://issuer.example",
        staff_group=TEST_STAFF_GROUP,
        groups_claim="groups",
    )
    assert identity.actor == "https://issuer.example#staff-9"
    assert identity.email == "operator@example.test"
    assert identity.role == ROLE_OPERATOR
    assert identity.display_name == "Op"

    customer = identity_from_claims(
        {"sub": "staff-10", "email_verified": 0, "groups": []},
        issuer="https://issuer.example",
        staff_group=TEST_STAFF_GROUP,
        groups_claim="groups",
    )
    assert customer.role == ROLE_CUSTOMER
    assert customer.email_verified is False

    with pytest.raises(UnauthenticatedError):
        identity_from_claims(
            {"email": "operator@example.test"},
            issuer="https://issuer.example",
            staff_group=TEST_STAFF_GROUP,
            groups_claim="groups",
        )


@pytest.mark.parametrize("flag", [True, "true", 1])
def test_identity_accepts_supported_email_verified_claims(flag: object) -> None:
    identity = identity_from_claims(
        {"sub": "staff-1", "email": "lin@example.test", "email_verified": flag},
        issuer="https://issuer.example",
        staff_group=TEST_STAFF_GROUP,
        groups_claim="groups",
    )
    assert identity.email == "lin@example.test"
    assert identity.email_verified is True


def test_login_rejects_unsafe_return_to(enterprise_client: TestClient, oidc_issuer) -> None:
    response = complete_login(
        enterprise_client, oidc_issuer, return_to="//evil.example/steal"
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"{TEST_PUBLIC_ORIGIN}/"


@pytest.mark.parametrize(
    "case",
    [
        "bad_state",
        "bad_nonce",
        "wrong_issuer",
        "wrong_audience",
        "expired_token",
        "bad_signature",
    ],
)
def test_callback_rejections_redirect_to_signin_failed(
    enterprise_client: TestClient, oidc_issuer, case: str
) -> None:
    mutator = None
    if case == "bad_state":
        mutator = lambda url: _replace_query_param(url, "state", "tampered-state")
    elif case == "bad_nonce":
        oidc_issuer.claim_overrides = {"nonce": "wrong-nonce"}
    elif case == "wrong_issuer":
        oidc_issuer.claim_overrides = {"iss": "https://other-issuer.example"}
    elif case == "wrong_audience":
        oidc_issuer.claim_overrides = {"aud": "another-client"}
    elif case == "expired_token":
        oidc_issuer.claim_overrides = {"exp": int(time.time()) - 600}
    elif case == "bad_signature":
        oidc_issuer.reject_signature = True

    response = complete_login(
        enterprise_client, oidc_issuer, callback_mutator=mutator
    )

    assert response.status_code == 303
    assert response.headers["location"] == SIGNIN_FAILED_LOCATION
    assert SESSION_COOKIE not in response.cookies
    assert enterprise_client.get("/api/admin/tickets").status_code == 401


def test_logout_invalidates_the_session(
    enterprise_client: TestClient, oidc_issuer
) -> None:
    complete_login(enterprise_client, oidc_issuer)
    assert enterprise_client.get("/api/admin/tickets").status_code == 200

    response = enterprise_client.post(
        "/api/auth/logout", headers={"Origin": TEST_PUBLIC_ORIGIN}
    )
    assert response.status_code == 204
    assert enterprise_client.get("/api/admin/tickets").status_code == 401
    assert (
        enterprise_client.get("/api/auth/session").json()["authenticated"] is False
    )


def test_expired_session_is_rejected_and_removed(
    enterprise_client: TestClient, enterprise_settings: Settings, oidc_issuer
) -> None:
    complete_login(enterprise_client, oidc_issuer)
    assert enterprise_client.get("/api/admin/tickets").status_code == 200

    with closing(open_connection(enterprise_settings.database_path)) as conn:
        conn.execute(
            "UPDATE auth_sessions SET expires_at = '2000-01-01T00:00:00Z'"
        )

    assert enterprise_client.get("/api/admin/tickets").status_code == 401
    with closing(open_connection(enterprise_settings.database_path)) as conn:
        remaining = conn.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0]
    assert remaining == 0


def test_cross_origin_mutations_are_rejected(
    enterprise_client: TestClient, oidc_issuer
) -> None:
    ticket_no = _seed_ticket(enterprise_client)
    complete_login(enterprise_client, oidc_issuer)
    ticket_url = f"/api/admin/tickets/{ticket_no}"

    foreign_origin = enterprise_client.patch(
        ticket_url,
        json={"status": "处理中"},
        headers={"Origin": "https://evil.example"},
    )
    assert foreign_origin.status_code == 403
    foreign_referer = enterprise_client.patch(
        ticket_url,
        json={"status": "处理中"},
        headers={"Referer": "https://evil.example/admin"},
    )
    assert foreign_referer.status_code == 403

    same_origin = enterprise_client.patch(
        ticket_url,
        json={"status": "处理中"},
        headers={"Origin": TEST_PUBLIC_ORIGIN},
    )
    assert same_origin.status_code == 200
    same_referer = enterprise_client.patch(
        ticket_url,
        json={"status": "已解决"},
        headers={"Referer": f"{TEST_PUBLIC_ORIGIN}/admin/tickets"},
    )
    assert same_referer.status_code == 200

    rejected_logout = enterprise_client.post(
        "/api/auth/logout", headers={"Origin": "https://evil.example"}
    )
    assert rejected_logout.status_code == 403
    assert enterprise_client.get("/api/admin/tickets").status_code == 200

    accepted_logout = enterprise_client.post(
        "/api/auth/logout", headers={"Origin": TEST_PUBLIC_ORIGIN}
    )
    assert accepted_logout.status_code == 204
    assert enterprise_client.get("/api/admin/tickets").status_code == 401


def test_session_secret_uses_the_documented_environment_name(
    monkeypatch, tmp_path: Path
) -> None:
    secret = "s" * 32
    monkeypatch.setenv("SESSION_SECRET", secret)
    monkeypatch.delenv("OIDC_SESSION_SECRET", raising=False)

    from_env = make_settings(tmp_path)
    assert from_env.oidc_session_secret is not None
    assert from_env.oidc_session_secret.get_secret_value() == secret

    direct = make_settings(tmp_path, oidc_session_secret=secret)
    assert direct.oidc_session_secret is not None
    assert direct.oidc_session_secret.get_secret_value() == secret


def test_incomplete_enterprise_settings_are_rejected(tmp_path: Path) -> None:
    complete = {
        "auth_mode": "enterprise",
        "oidc_issuer": "http://127.0.0.1:9999",
        "oidc_client_id": "client",
        "oidc_client_secret": "secret",
        "oidc_staff_group": "operators",
        "public_origin": "http://testserver",
        "oidc_session_secret": "s" * 32,
    }
    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path, **{**complete, "oidc_staff_group": ""})

    missing_secret = dict(complete)
    missing_secret.pop("oidc_session_secret")
    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path, **missing_secret)

    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path, **{**complete, "oidc_session_secret": "too-short"})

    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path, **{**complete, "public_origin": "http://testserver/path"})

    with pytest.raises(PydanticValidationError):
        make_settings(tmp_path, **{**complete, "oidc_issuer": "http://127.0.0.1:9999?x=1"})


def test_public_origin_trailing_slash_is_normalized(
    tmp_path: Path, oidc_issuer
) -> None:
    settings = make_enterprise_settings(
        tmp_path, oidc_issuer, public_origin="http://testserver/"
    )
    assert settings.public_origin == "http://testserver"
    assert settings.redirect_uri == "http://testserver/api/auth/callback"


def test_demo_refuses_a_database_marked_for_enterprise(
    tmp_path: Path,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    settings = make_settings(tmp_path)
    TicketEngine(settings.database_path, fake_analyzer, stub_notifier, settings)
    assert _deployment_marker(settings.database_path) == "demo"

    _set_deployment_marker(settings.database_path, "enterprise")
    with pytest.raises(StartupConfigurationError):
        TicketEngine(settings.database_path, fake_analyzer, stub_notifier, settings)

    _set_deployment_marker(settings.database_path, "staging")
    with pytest.raises(StartupConfigurationError):
        TicketEngine(settings.database_path, fake_analyzer, stub_notifier, settings)


def test_enterprise_upgrade_preserves_a_populated_demo_database(
    tmp_path: Path,
    oidc_issuer,
    fake_analyzer: FakeAnalyzerAdapter,
    stub_notifier: StubNotifierAdapter,
) -> None:
    demo_settings = make_settings(tmp_path)
    demo_engine = TicketEngine(
        demo_settings.database_path, fake_analyzer, stub_notifier, demo_settings
    )
    receipt, _ = demo_engine.submit_ticket(
        TicketCreateRequest(
            submission_id=uuid.uuid4(),
            customer_name="Legacy",
            customer_email="legacy@example.test",
            description="历史工单在升级后仍可查询",
        )
    )
    assert _deployment_marker(demo_settings.database_path) == "demo"

    enterprise_settings = make_enterprise_settings(tmp_path, oidc_issuer)
    enterprise_engine = TicketEngine(
        enterprise_settings.database_path,
        fake_analyzer,
        stub_notifier,
        enterprise_settings,
    )

    assert _deployment_marker(enterprise_settings.database_path) == "enterprise"
    items = enterprise_engine.list_admin_tickets().items
    assert [item.ticket_no for item in items] == [receipt.ticket_no]
    detail = enterprise_engine.get_admin_ticket(receipt.ticket_no)
    assert detail.ticket_events
    assert detail.analysis_runs


def test_demo_mode_keeps_anonymous_flows(client: TestClient) -> None:
    assert client.get("/api/config").json() == {"auth_mode": "demo"}
    assert client.get("/api/admin/tickets").status_code == 200

    created = client.post(
        "/api/public/tickets",
        json={
            "submission_id": str(uuid.uuid4()),
            "customer_name": "Lin",
            "customer_email": "lin@example.test",
            "description": "请检查订单 A1002 的扣款记录",
            "order_id": "A1002",
        },
    )
    assert created.status_code == 201
    assert set(created.json()) == set(PUBLIC_TICKET_FIELDS)
    lookup = client.get(
        "/api/public/tickets/lookup",
        params={
            "ticket_no": created.json()["ticket_no"],
            "email": "lin@example.test",
        },
    )
    assert lookup.status_code == 200
    assert set(lookup.json()) == set(PUBLIC_TICKET_FIELDS)

    assert client.get("/api/auth/session").json() == {
        "auth_mode": "demo",
        "authenticated": False,
        "role": None,
        "email": None,
        "display_name": None,
    }
    assert client.get("/api/auth/login").status_code == 404
    assert client.get("/api/auth/callback").status_code == 404
    assert client.post("/api/auth/logout").status_code == 404
