# Phase 3 (P2) Handoff — Release Documentation & Demo Closeout

## Current Verified Baseline

- **Repository:** `/home/winner/projects/AI_Ticket` on branch `main`
- **Completed Phases:**
  - **Phase 1 (P0):** Pure-frontend interactive triage workbench UI (`plans/p0-interactive-triage-ui.md`, all `T1`–`T6` done).
  - **Phase 2 (P1):** Live SSE reanalysis streaming endpoint + Next.js unbuffered Route Handler + demo-only `feishu-mock` mode proxy and fault-drill UI (`plans/p1-live-stream-and-fault-controls.md`, all `T1`–`T5` done).
  - **Pre-Release Polish:** Clause-scoped refund-claim validator fix + bounded sanitized diagnostic snippets/logging, `/admin` cold-start empty state, audit timeline event labels (`NOTIFICATION_RETRY_REQUESTED`, `ANALYSIS_REQUESTED`), public receipt/lookup unique body-order display, and intake writing-hint disambiguation.
- **Automated Verification Baseline (211 tests passing, zero failures):**
  - `backend/`: `uv run --python 3.12 pytest -v` (or `.venv/bin/pytest -v`) -> **124 passed**
  - `feishu-mock/`: `uv run --python 3.12 pytest -v` -> **17 passed**
  - `frontend/`: `pnpm test && pnpm typecheck && pnpm build` -> **54 passed**, 0 TypeScript errors, standalone build succeeded
  - `scripts/`: `python3 -m unittest discover -s scripts -v` -> **16 passed**

## Reference Artifacts

- Global specification: [docs/specs/interactive-triage-workbench.md](../docs/specs/interactive-triage-workbench.md) (`P2-1`)
- Architecture decisions: [docs/architecture/AI_Ticket_System_ADRs_v1.1.md](../docs/architecture/AI_Ticket_System_ADRs_v1.1.md) (especially ADR-001 through ADR-009)
- Engineering issue log: [docs/logs/engineering-issues.md](../docs/logs/engineering-issues.md)
- Updated project status: [docs/status.md](../docs/status.md)
- Updated development workflow: [docs/development.md](../docs/development.md)
- Current README to rewrite: [README.md](../README.md)

## Phase 3 Scope (Owned by Receiving Agent / Operator)

### 1. Rewrite Root `README.md`
Produce a clear, product- and engineering-focused `README.md` (strictly product/engineering terminology; never embed credentials or internal scratch paths) covering:
- **System Overview & Architecture:** Customer intake -> real OpenAI-compatible AI + LangGraph read-only tool verification (`query_order`, `query_payment`) -> department routing -> high-priority Feishu notification state machine (`NONE`/`SENDING`/`SENT`/`FAILED`/`UNKNOWN`) -> operator disposition & customer lookup.
- **Quickstart (`docker compose up --build`):**
  - Exact `.env.example` -> `.env` steps (`MODEL_BASE_URL`, `MODEL_API_KEY`, `MODEL_NAME`, `FEISHU_WEBHOOK_URL`, optional `ANALYSIS_DEADLINE_SECONDS` / `NOTIFICATION_DEADLINE_SECONDS` default `6.0s` <= `10s`).
  - Verified model/provider section: explicitly document that end-to-end live runs were validated with **DeepSeek (`deepseek-flash`)** over OpenAI-compatible API; document `host.docker.internal` support for local model runtimes and note host Ollama live compatibility as unverified.
  - Access URLs: Customer portal (`http://127.0.0.1:3000/`), Admin workbench (`http://127.0.0.1:3000/admin`), Demo comparison (`http://127.0.0.1:3000/admin/compare`), Backend debug (`http://127.0.0.1:8000`), Feishu simulator (`http://127.0.0.1:9000` with `POST /webhook`, `GET /messages`, `POST /mode`).
  - Customer lookup instructions: use `ticket_no` + submitted `email` on `/` ("查询工单进度"); wrong email returns not found and public view exposes strictly 8 fields without internal AI fields.
  - Persistence & reset commands: `docker compose down && docker compose up` preserves SQLite `ticket_data` (while `feishu-mock` `/messages` and `mode` are in-memory and reset to `ok` on simulator restart); `docker compose down -v && docker compose up --build` performs a clean reset.
  - Operational tip: configuring a Docker Hub registry mirror if `registry-1.docker.io` times out in local environments.
  - Optional extensions (keep concise at the bottom): Observability profile (`--profile observability`) and Enterprise profile (`docker-compose.enterprise.yml`, linked to `docs/enterprise-access.md`).
- **Automated Test Commands & Verified Results:**
  - List commands and verified pass counts for all four suites (`backend` 124, `feishu-mock` 17, `frontend` 54, `scripts` 16).
  - Highlight core business coverage first: notification three-outcome state machine (`SENT` terminal lock, `FAILED` retry, `UNKNOWN` confirmation + startup recovery), read-only tools & refund/shipment guardrails, public view isolation & idempotent submission, and live SSE streaming.
- **Engineering Summary Section:**
  - Brief summary of AI development tooling used, key engineering issues resolved (link to `docs/logs/engineering-issues.md`), actual time invested (confirm final number with project owner before finalizing), and open items (host Ollama live verification, optional enterprise pilot live OIDC/SMTP).

### 2. Clean-Volume Live Sanity Run & Fresh Product Demo Video (< 5 Minutes)
1. **Clean reset before recording:** Run `docker compose down -v && docker compose up --build` so SQLite `ticket_data` starts clean (0 leftover debug tickets, auto-seeded `A1001`/`A1002` + 3 departments).
2. **Verify live stability with real `deepseek-flash`:** Confirm ordinary inquiry (`批量采购有优惠吗？`), `A1002` duplicate charge (high / after-sales / 1 Feishu alert, first-run pass after `ENG-001` fix), `A1001` single charge (medium / no alert / manual verification note), `A9999` nonexistent order, and live SSE reanalysis (`POST /api/admin/tickets/{ticket_no}/reanalyze/stream`).
3. **Record updated < 5-minute demo video** replacing the superseded pre-redesign `local-only/promo/AI_Ticket-Product-Demo.mp4`. Recommended single-take walkthrough flow:
   - Customer intake on `/` (scenario writing-hint + quick-fill or live typing -> receipt with unique ticket number -> jump to `/admin/tickets/[ticket_no]`).
   - Admin detail workbench: 5-step AI triage pipeline, read-only tool evidence, simulated Feishu alert card, collapsible technical trace drawer.
   - Side-by-side comparison (`/admin/compare`): `A1002` (2x ¥299 -> High + Alert) vs `A1001` (1x ¥199 -> Medium + No Alert).
   - Live SSE reanalysis on `/admin/tickets/[ticket_no]`: click 「重新分析」 and show incremental 5-step live progression + `SENT` terminal lock skipping duplicate delivery.
   - Demo fault-drill bar (`fail` -> `FAILED` -> `ok` -> manual retry -> `SENT`; `timeout` -> persistent non-`ok` banner + `UNKNOWN` -> manual confirmation modal).
   - Operator adopts AI draft (`参考 AI 建议生成回复草稿`), publishes public reply + status update, and customer verifies latest status & reply via ticket number + email lookup (and confirms wrong email is rejected).
   - Confirm persistence across `docker compose down` + `docker compose up` (without `-v`).
4. Confirm with the project owner where the final video artifact should be delivered or linked (note `/local-only/` is gitignored).

## Guardrails (Do Not Regress)

- Do **not** alter SQLite schema, existing synchronous REST endpoints, `PublicTicketView` 8-field isolation, `feishu-mock` endpoints, or `enterprise` mode `404` gating.
- Keep `frontend/tsconfig.tsbuildinfo` out of git commits.
- If any minor doc/copy tweaks are made during Phase 3, re-run the affected checks (`pnpm test && pnpm typecheck && pnpm build` if frontend touched; `pytest` if backend touched) before final commit.
