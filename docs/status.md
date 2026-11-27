# Project Status

The goal is a single-host ticket workflow with AI triage, read-only order verification, and urgent alerts. The current requirements and decisions are linked from the [documentation index](README.md).

On branch `feat/ai-ticket-mvp`, the MVP implementation (`backend/`, `feishu-mock/`, `frontend/`, and root Docker Compose) is integrated and verified across deterministic test suites and live stack acceptance, with one open host-Ollama compatibility gap.

On branch `feat/v2-identity-ticket-access` (baseline `main` at `78aca95` plus the Plan B handoff `95c6f2c`), Plan A adds an enterprise profile with staff OIDC sign-in, operator-only admin access, per-staff audit actors, anonymous customer submission, and time-limited mailbox verification. Customer flows stay identity-free; a typed address or a successful lookup is never ownership proof. Plan B's strict order ownership policy is integrated on the same branch.

## Deterministic Test Suites

- **M1–M3 (`backend/`)**: `uv run --python 3.12 pytest -v` — **36 passed**. Covers public API contract, submission idempotency, lookup isolation, AI LangGraph/tools/validator, `TicketEngine`, admin filters/KPIs, and Feishu notification state machine and startup recovery.
- **B1 (`feishu-mock/`)**: `uv run --python 3.12 pytest -v` — **17 passed**. Covers `ok`/`fail`/`timeout` simulator modes, concurrent non-blocking message history, and 422 payload validation.
- **B2–B3 (`frontend/`)**:
  - `node --test src/lib/orderParser.test.ts` — **5 passed**.
  - `pnpm typecheck && pnpm build` — passed cleanly (`next@15.5.29`, `proxyTimeout: 65000`).

## Live Integration and Acceptance Runs

- **M4 (Live DeepSeek `deepseek-flash` + independent `feishu-mock` via `http://127.0.0.1:3000`)**:
  - UAT-01 (`TKT-20261126-0001`): ordinary inquiry verified.
  - UAT-02a/b (`TKT-20261126-0002`, `TKT-20261126-0003`): both payment cases verified.
  - UAT-03 (`TKT-20261126-0006`): model outage and recovery verified.
  - UAT-04 (`TKT-20261126-0002`, `TKT-20261126-0004`, `TKT-20261126-0005`): `SENT` lock, `fail` -> retry, and `timeout` -> `UNKNOWN` verified.
  - UAT-05 + same-key replay (`TKT-20261126-0001`): reassignment, public reply, lookup, and retained-key replay verified.
  - Playwright browser verification (`TKT-20261126-0007`): interactive submission, order conflict UI, receipt copy, public lookup isolation, `/admin`, `/admin/tickets/...`, and 0 console errors.
- **M5 (Deployment, persistence, and secret hygiene)**:
  - Loopback-only bindings verified (`127.0.0.1:3000`, `127.0.0.1:8000`, `127.0.0.1:9000`).
  - Default `backend` image excludes OTel SDK, OTLP exporter, and OpenInference packages.
  - Backend-only configuration recreate preserves the `feishu-mock` container and in-memory history.
  - `docker compose down` / `up` preserves SQLite `ticket_data` volume contents.
  - Zero credential exposure observed across web assets, `/api/health`, and traces.
- **M6 (Observability profile + Phoenix on `127.0.0.1:6006`)**:
  - Observed sanitized LangGraph trace (`TKT-20261126-0010`: `LangGraph`, `agent_node`, `ChatOpenAI`, `tool_node`, `finalize_node`).
  - Verified exporter-down resilience (`TKT-20261126-0011` completed normally when the OTLP collector was unreachable).

## V2 Identity and Ticket Access

Targeted suites on 2026-11-27 (no full-suite run):

- `pytest -q tests/test_email_verification.py tests/test_enterprise_auth.py` — **54 passed**. Covers the access matrix, OIDC callback rejection, session expiry/logout, same-origin mutations, enterprise profile switching, verification lifecycle, resend cooldown, mail failure recovery, owner handoff on reanalysis, and concurrent same-key submissions that still produce one ticket, one verification row, and one mail.
- `pytest -q tests/test_identity_access_adversarial.py tests/test_sandbox_ownership.py tests/test_sandbox_ownership_adversarial.py tests/test_public_api.py` — **24 passed**. Covers concurrent confirmation, audit actor provenance, strict read denial paths, and public API idempotency.
- `pnpm typecheck`, `pnpm test` (**8 passed**), `pnpm build` — passed (`next@15.5.29`).

Browser acceptance ran through the enterprise Web origin on `127.0.0.1:3000` against the real FastAPI backend, a local OIDC issuer with signed responses, a deterministic OpenAI-compatible model stub, the outbox mailer, and the Feishu mock:

- `TKT-20261126-0001` (own order `A1001`): before verification, order and payment facts were denied; mailbox confirmation bound the address without a new analysis run; operator reanalysis then read the owned order.
- `TKT-20261126-0002` (foreign order `A1002`): denied both before and after mailbox verification.
- An operator reply and status change were visible through the anonymous ticket-number/email lookup; manual events recorded the staff actor as `issuer#subject`, automatic events stayed `system`; 0 console errors.

## Pending Live-Pilot Prerequisites

- Register the real issuer client and exact `${PUBLIC_ORIGIN}/api/auth/callback`, and confirm the staff group claim. The local issuer evidence does not replace a live staff login.
- Provide a working SMTP relay (`MAIL_TRANSPORT=smtp`); the outbox file is local acceptance evidence only.
- Populate `SANDBOX_ORDER_OWNERS` from the sandbox order source. Grants refresh only at startup until a live ownership source is integrated.
- Serve the enterprise profile over the organization's trusted HTTPS entry with `SESSION_COOKIE_SECURE=true` and the matching `PUBLIC_ORIGIN`.
- Live model compatibility via a tool-capable endpoint remains deferred; browser evidence used the deterministic model stub.

## Open Gaps

- **M6 host Ollama compatibility**: Live compatibility run against a tool-capable host model via `http://host.docker.internal:11434/v1` remains open because no local Ollama server was running on the test host (`ConnectError: Connection refused`).
