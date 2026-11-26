"""Integration and contract tests for the Feishu webhook mock gateway."""

from __future__ import annotations

import asyncio
from datetime import datetime
import time

import httpx
import pytest

from app.main import create_app


def _make_client(timeout_seconds: float = 0.2) -> httpx.AsyncClient:
    app = create_app(timeout_seconds=timeout_seconds)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def test_health_and_initial_messages_default_to_ok_mode() -> None:
    async def scenario() -> None:
        async with _make_client() as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "mode": "ok"}

            messages = await client.get("/messages")
            assert messages.status_code == 200
            assert messages.json() == {"mode": "ok", "count": 0, "messages": []}

    asyncio.run(scenario())


def test_webhook_ok_mode_stores_sequential_messages_and_returns_success() -> None:
    async def scenario() -> None:
        async with _make_client() as client:
            first = await client.post(
                "/webhook",
                json={"msg_type": "text", "content": {"text": "alert one"}},
            )
            assert first.status_code == 200
            assert first.json() == {"code": 0, "msg": "success"}

            second = await client.post(
                "/webhook",
                json={"msg_type": "text", "content": {"text": "alert two"}},
            )
            assert second.status_code == 200
            assert second.json() == {"code": 0, "msg": "success"}

            snapshot = await client.get("/messages")
            assert snapshot.status_code == 200
            body = snapshot.json()
            assert body["mode"] == "ok"
            assert body["count"] == 2
            assert len(body["messages"]) == 2
            assert body["messages"][0]["id"] == 1
            assert body["messages"][0]["msg_type"] == "text"
            assert body["messages"][0]["text"] == "alert one"
            assert body["messages"][1]["id"] == 2
            assert body["messages"][1]["text"] == "alert two"

            for item in body["messages"]:
                assert item["received_at"].endswith("Z")
                parsed = datetime.fromisoformat(item["received_at"].replace("Z", "+00:00"))
                assert parsed.utcoffset().total_seconds() == 0

    asyncio.run(scenario())


def test_webhook_fail_mode_returns_500_without_storing_message() -> None:
    async def scenario() -> None:
        async with _make_client() as client:
            mode_resp = await client.post("/mode", json={"mode": "fail"})
            assert mode_resp.status_code == 200
            assert mode_resp.json() == {"mode": "fail"}

            webhook_resp = await client.post(
                "/webhook",
                json={"msg_type": "text", "content": {"text": "should not persist"}},
            )
            assert webhook_resp.status_code == 500
            assert webhook_resp.json() == {"code": 500, "msg": "mock failure"}

            messages = await client.get("/messages")
            assert messages.status_code == 200
            assert messages.json() == {"mode": "fail", "count": 0, "messages": []}

            await client.post("/mode", json={"mode": "ok"})
            ok_resp = await client.post(
                "/webhook",
                json={"msg_type": "text", "content": {"text": "stored after fail"}},
            )
            assert ok_resp.status_code == 200
            after_ok = await client.get("/messages")
            assert after_ok.json()["count"] == 1
            assert after_ok.json()["messages"][0]["id"] == 1

    asyncio.run(scenario())


def test_webhook_timeout_mode_stores_immediately_and_does_not_block_concurrent_calls() -> None:
    async def scenario() -> None:
        async with _make_client(timeout_seconds=0.35) as client:
            await client.post("/mode", json={"mode": "timeout"})

            started = time.monotonic()
            webhook_task = asyncio.create_task(
                client.post(
                    "/webhook",
                    json={"msg_type": "text", "content": {"text": "slow delivery"}},
                )
            )

            # Yield so the webhook handler runs up to its sleep point.
            await asyncio.sleep(0.05)

            mid_messages = await client.get("/messages")
            assert mid_messages.status_code == 200
            mid_body = mid_messages.json()
            assert mid_body["mode"] == "timeout"
            assert mid_body["count"] == 1
            assert mid_body["messages"][0]["text"] == "slow delivery"

            mode_switch = await client.post("/mode", json={"mode": "ok"})
            assert mode_switch.status_code == 200
            assert mode_switch.json() == {"mode": "ok"}

            elapsed_before_sleep_ends = time.monotonic() - started
            assert elapsed_before_sleep_ends < 0.3

            webhook_resp = await webhook_task
            assert webhook_resp.status_code == 200
            assert webhook_resp.json() == {"code": 0, "msg": "success"}
            assert time.monotonic() - started >= 0.3

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"mode": None},
        {"mode": "invalid"},
        {"mode": "OK"},
        {"mode": 123},
    ],
)
def test_mode_rejects_invalid_payload_with_422_and_preserves_current_mode(
    payload: dict[str, object],
) -> None:
    async def scenario() -> None:
        async with _make_client() as client:
            await client.post("/mode", json={"mode": "fail"})
            resp = await client.post("/mode", json=payload)
            assert resp.status_code == 422

            health = await client.get("/health")
            assert health.json() == {"status": "ok", "mode": "fail"}

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"msg_type": "post", "content": {"text": "wrong type"}},
        {"msg_type": "text"},
        {"msg_type": "text", "content": {}},
        {"msg_type": "text", "content": {"text": None}},
        {"msg_type": "text", "content": {"text": 42}},
    ],
)
def test_webhook_rejects_invalid_payload_with_422_and_stores_nothing(
    payload: dict[str, object],
) -> None:
    async def scenario() -> None:
        async with _make_client() as client:
            resp = await client.post("/webhook", json=payload)
            assert resp.status_code == 422

            messages = await client.get("/messages")
            assert messages.json()["count"] == 0

    asyncio.run(scenario())


def test_timeout_reads_mock_timeout_seconds_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_TIMEOUT_SECONDS", "0.05")
    app = create_app()

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/mode", json={"mode": "timeout"})
            started = time.monotonic()
            resp = await client.post(
                "/webhook",
                json={"msg_type": "text", "content": {"text": "env timeout"}},
            )
            assert resp.status_code == 200
            assert time.monotonic() - started >= 0.04

    asyncio.run(scenario())


def test_invalid_mock_timeout_seconds_env_raises_value_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_TIMEOUT_SECONDS", "-5")
    with pytest.raises(ValueError):
        create_app()
