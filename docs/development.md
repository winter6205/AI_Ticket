# Development Workflow

1. Read the requirements and relevant architecture decisions. Define the outcome, owner, write scope, and acceptance criteria.
2. Assign each write scope one owner. Run independent work in parallel when appropriate and integrate before delivery.
3. Verify the affected behavior and callers. Check expected and failure outcomes through their normal entry points and expand checks for integration risk. Record exact commands, observed results, and gaps.
4. Update [project status](status.md) when the outcome changes and use Conventional Commits.

## Verified Build, Run, and Test Commands

### Root Docker Compose

- Start core stack (`web` on `127.0.0.1:3000`, `backend` on `127.0.0.1:8000`, `feishu-mock` on `127.0.0.1:9000`):
  ```bash
  docker compose up --build
  ```
- Start with the `observability` profile (adds Phoenix UI on `127.0.0.1:6006` and backend OTel/OpenInference instrumentation):
  ```bash
  BACKEND_BUILD_TARGET=observability ENABLE_TRACING=true OTEL_EXPORTER_OTLP_ENDPOINT=http://phoenix:6006/v1/traces docker compose --profile observability up --build -d
  ```
- Stop stack while preserving the `ticket_data` volume (omit `-v`):
  ```bash
  docker compose --profile observability down
  ```
- Perform a clean reset removing the `ticket_data` SQLite volume (re-seeds departments and the 12-order sandbox fixture dataset with 0 tickets):
  ```bash
  docker compose down -v && docker compose up --build
  ```
- Start the enterprise pilot with its separate `enterprise_ticket_data` volume:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.enterprise.yml up --build
  ```
  Configure the enterprise settings from `.env.example` first; see
  [Enterprise access](enterprise-access.md). Validate the merged configuration without
  starting containers:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.enterprise.yml config -q
  ```

### Enterprise Checks

- Backend auth and verification tests:
  ```bash
  cd backend && uv run --python 3.12 pytest -q tests/test_enterprise_auth.py tests/test_email_verification.py
  ```
- Frontend checks after customer/admin page changes:
  ```bash
  cd frontend && pnpm test && pnpm typecheck && pnpm build
  ```

Do not run CI; this repository has no pipeline. Run the focused checks locally and record
the commands and results.

### Component Checks and Builds

- `backend/` (Python 3.12 via `uv`):
  ```bash
  uv run --python 3.12 pytest -v
  ```
- `feishu-mock/` (Python 3.12 via `uv`):
  ```bash
  uv run --python 3.12 pytest -v
  ```
- `frontend/` (Node / `pnpm`):
  ```bash
  pnpm test && pnpm typecheck && pnpm build
  ```
- `scripts/` (walkthrough acceptance runner unit tests):
  ```bash
  python3 -m unittest discover -s scripts -v
  ```

## Container & Local Observability Pitfalls

- Install pinned `uv` inside `python:3.12-slim` via `pip install --no-cache-dir uv==<version>` rather than `COPY --from=ghcr.io/astral-sh/uv:...` to avoid GitHub Container Registry pull failures (`backend/Dockerfile`, `feishu-mock/Dockerfile`).
- Set `PHOENIX_ENABLE_AUTH=false` on the loopback-bound `phoenix` Compose service when running local unauthenticated OTLP ingestion (`docker-compose.yml`).

## Release Packaging

Run the read-only preflight before exporting a delivery archive:

```bash
python3 scripts/check_release_bundle.py
```

It checks that `backend/uv.lock`, `feishu-mock/uv.lock`, and `frontend/pnpm-lock.yaml`
exist and are tracked, that `.env.example` keeps the baseline model and Feishu keys with
an empty `MODEL_API_KEY`, and that `.env` variants, `local-only/`, and `.playwright-cli/`
are not tracked while `frontend/tsconfig.tsbuildinfo` has no dirty or untracked status entry.
Every check prints `PASS` or `FAIL`; any failure exits non-zero.

Package committed content only, from the repository root on a clean working tree:

```bash
git archive --format=zip --output=/tmp/ai-ticket-release.zip HEAD
```

The preflight must pass first. Untracked local files such as `.env` are never included in
the archive, while tracked `.env`, `local-only/`, and `.playwright-cli/` entries fail the
preflight.
