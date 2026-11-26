# Notification Simulator

Read the [root guidance](../AGENTS.md) and [MVP specification](../docs/specs/mvp.md). This scope owns the independent Feishu webhook simulator (`app/main.py`) with in-memory message history and mode controls (`ok`, `fail`, `timeout`).

## Commands

- Generate or refresh lockfile: `uv lock`
- Install dependencies (including dev): `uv sync`
- Run locally on port 9000: `uv run uvicorn app.main:app --host 0.0.0.0 --port 9000`
- Run tests: `uv run pytest`
- Build container image (requires `uv.lock`): `docker build -t feishu-mock .`

## Configuration

- `MOCK_TIMEOUT_SECONDS`: sleep duration in seconds when mode is `timeout` (default `30.0`, non-negative finite float).
