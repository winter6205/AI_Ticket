"""FastAPI webhook simulator emulating Feishu bot delivery modes in memory."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import math
import os
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

MockMode = Literal["ok", "fail", "timeout"]

DEFAULT_TIMEOUT_SECONDS = 30.0


class WebhookContent(BaseModel):
    """Text content payload for a Feishu webhook message."""

    text: str


class WebhookRequest(BaseModel):
    """Feishu text webhook envelope."""

    msg_type: Literal["text"]
    content: WebhookContent


class ModeRequest(BaseModel):
    """Mode switch request body."""

    mode: MockMode


class StoredMessage(BaseModel):
    """In-memory record of an accepted webhook delivery."""

    id: int
    received_at: str
    msg_type: Literal["text"]
    text: str


class MessagesResponse(BaseModel):
    """Response payload for recorded webhook messages."""

    mode: MockMode
    count: int
    messages: list[StoredMessage]


class ModeResponse(BaseModel):
    """Response payload for current simulator mode."""

    mode: MockMode


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: Literal["ok"]
    mode: MockMode


class WebhookSuccessResponse(BaseModel):
    """Standard Feishu webhook success response."""

    code: Literal[0]
    msg: Literal["success"]


class MockGatewayState:
    """In-memory mode and message store for the webhook simulator."""

    def __init__(self, timeout_seconds: float) -> None:
        self.mode: MockMode = "ok"
        self.timeout_seconds = timeout_seconds
        self._messages: list[StoredMessage] = []

    def append_text(self, text: str) -> StoredMessage:
        """Append a text message with a 1-based id and UTC Z timestamp."""
        entry = StoredMessage(
            id=len(self._messages) + 1,
            received_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            msg_type="text",
            text=text,
        )
        self._messages.append(entry)
        return entry

    def snapshot(self) -> list[StoredMessage]:
        """Return a shallow copy of stored messages in arrival order."""
        return list(self._messages)


def _resolve_timeout_seconds(override: float | None) -> float:
    """Resolve and validate the timeout sleep duration in seconds."""
    if override is not None:
        value = float(override)
    else:
        raw = os.getenv("MOCK_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid MOCK_TIMEOUT_SECONDS value: {raw!r}") from exc

    if not math.isfinite(value) or value < 0:
        raise ValueError("Timeout seconds must be a finite non-negative number")
    return value


def create_app(timeout_seconds: float | None = None) -> FastAPI:
    """Create an isolated Feishu mock gateway FastAPI application."""
    resolved_timeout = _resolve_timeout_seconds(timeout_seconds)
    state = MockGatewayState(timeout_seconds=resolved_timeout)
    gateway = FastAPI(title="Feishu Mock Gateway", version="0.1.0")
    gateway.state.gateway = state

    @gateway.post("/webhook", response_model=WebhookSuccessResponse)
    async def receive_webhook(payload: WebhookRequest) -> WebhookSuccessResponse | JSONResponse:
        current_mode = state.mode
        if current_mode == "fail":
            return JSONResponse(status_code=500, content={"code": 500, "msg": "mock failure"})

        state.append_text(payload.content.text)
        if current_mode == "timeout":
            await asyncio.sleep(state.timeout_seconds)

        return WebhookSuccessResponse(code=0, msg="success")

    @gateway.get("/messages", response_model=MessagesResponse)
    async def list_messages() -> MessagesResponse:
        messages = state.snapshot()
        return MessagesResponse(mode=state.mode, count=len(messages), messages=messages)

    @gateway.post("/mode", response_model=ModeResponse)
    async def set_mode(payload: ModeRequest) -> ModeResponse:
        state.mode = payload.mode
        return ModeResponse(mode=state.mode)

    @gateway.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", mode=state.mode)

    return gateway


app = create_app()
