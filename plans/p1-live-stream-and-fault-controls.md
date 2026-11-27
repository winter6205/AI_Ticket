# Plan: Phase 2 (P1) — Live SSE Reanalysis Stream & Demo Fault-Drill Controls

**Goal:** Deliver real-time Server-Sent Events (SSE) visibility into live AI reanalysis on `/admin/tickets/[ticket_no]` alongside a strictly demo-scoped `feishu-mock` delivery-mode control (`ok` / `fail` / `timeout`) with a persistent non-`ok` warning banner, while preserving all synchronous API contracts, SQLite transaction invariants, and enterprise isolation boundaries.

**Approach:** Slice Phase 2 (P1) into five dependency-ordered tracer bullets across `backend/`, `frontend/`, and `docs/`. Backend progress hooks plus the additive SSE endpoint (`T1`), the demo-only simulator mode proxy and fault-drill UI (`T2`), and the Next.js standalone SSE proxy buffering decision (`T3`) execute independently in parallel. Frontend live SSE consumption and incremental 5-step pipeline updates (`T4`) then build directly on `T1` and `T3`. Documentation boundary alignment, full cross-stack regression checks, and live Docker Compose verification close the phase (`T5`). Out of scope: SQLite schema changes, changes to existing synchronous REST endpoints or `PublicTicketView`, `feishu-mock` API modifications, background worker queues, and Phase 3 (`README.md` / demo media).

**Spec link:** [docs/specs/interactive-triage-workbench.md](../docs/specs/interactive-triage-workbench.md)

**ACR:** Passed (`OVERALL: PASS` in spec, confirmed below for Phase 2 implementation scope).
- **Trigger:** Cross-module change adding an operator SSE streaming endpoint (`backend/`), extending `AnalyzerSeam` / `TicketEngine` with live progress hooks, introducing a Next.js streaming transport decision and SSE client reducer (`frontend/`), and extending the demo-only server-side receiver proxy with simulator mode switching (`frontend/`, `docs/specs/product-walkthrough.md`).
- **Responsibilities, interfaces, and dependencies:** `yes` — `TicketEngine` remains the sole owner of SQLite WAL short transactions, run allocation, active-analysis `409` locking, deadline enforcement, `max_retries=0`, and notification state-machine claims (ADR-004). `AnalyzerSeam` (`AnalysisRequest`) gains only an additive optional progress callback; LangGraph framework types stay inside `backend/app/ai/` (ADR-002). Next.js server routes remain the sole bridge to fixed internal `http://feishu-mock:9000` and `BACKEND_INTERNAL_URL`, never exposing internal URLs to browsers and enforcing `AUTH_MODE !== "enterprise"` (`404`) for demo simulator controls (ADR-009).
- **Input contracts and test scenarios:** `yes` — Backend SSE route covers valid reanalysis (success, model/tool failure, deadline, retained effective snapshot), missing ticket (`404`), concurrent active run (`409`), enterprise auth (`401`) and role/same-origin rejection (`403`), secret redaction, and unchanged sync `reanalyze`. Demo simulator mode route covers `GET` current mode, `POST` valid mode (`ok` / `fail` / `timeout`), invalid/malformed mode (`422` without calling upstream), `enterprise` gating (`404` without calling upstream), and unreachable simulator (`503`). Frontend unit tests cover chunked SSE parsing, incremental 5-step stage transitions, `completed` / `failed` reconciliation, and disconnect/error handling.
- **Failure propagation and partial effects:** `yes` — Run reservation (`404` / `409` check and `PENDING` run creation) executes synchronously before starting the HTTP `200 text/event-stream` response so errors are never masked behind a `200` stream. Client disconnects mid-stream cannot deadlock the engine worker or leave `analysis_runs` / `tickets` stuck in `PENDING`; bounded execution still finalizes cleanly in short SQLite WAL transactions. Failed live runs preserve prior effective snapshots and redact secrets. Non-`ok` simulator mode displays a persistent admin banner with one-click reset to `ok` and never touches the isolated acceptance Compose stack (ADR-008).
- **Structural simplicity and caller burden:** `yes` — Reuses `TicketEngine`, `AiTriagePipeline`, and the existing server-side demo receiver pattern without introducing worker queues, checkpoint stores, WebSockets, or new database tables. Existing CLI/test callers continue using synchronous `reanalyze` unchanged.
- **Task scope and migration:** `yes` — Strictly additive with zero database migration, zero breaking API changes, zero `feishu-mock` contract changes, and full backward compatibility across backend, frontend, and walkthrough test suites.

**Persist list (`待写入`):** none (ADR-009 already persisted to `docs/architecture/AI_Ticket_System_ADRs_v1.1.md`).

**Evidence and closure:** follow `writing-plans` -> Neighbours.

## Tasks (ordered by dependency)

1. **Backend progress hooks and additive SSE reanalysis stream** — tag: `[implementation]` `[parallel]` `[blocks: T4]`
   - **Inherits:** Synchronous `POST /api/admin/tickets/{ticket_no}/reanalyze` contract remains unchanged; `TicketEngine` owns all short `BEGIN IMMEDIATE` SQLite WAL transactions, single active-analysis `409` locking, `analysis_deadline_seconds` truncation, `max_retries=0`, retained effective snapshots on failure, secret redaction, and notification state-machine transitions; LangGraph types stay inside `backend/app/ai/`; operator routes enforce `require_operator` and `require_same_origin` (`docs/architecture/AI_Ticket_System_ADRs_v1.1.md` ADR-002, ADR-004, ADR-006, ADR-009; `backend/AGENTS.md`; `docs/specs/interactive-triage-workbench.md` P1-1).
   - **Surface:** `backend/` (`app/seams.py`, `app/ai/`, `app/engine.py`, `app/main.py`, and `backend/tests/`).
   - **Acceptance:**
     - `POST /api/admin/tickets/{ticket_no}/reanalyze/stream` enforces `require_operator` (`401`/`403` in enterprise mode) and `require_same_origin` (`403` on cross-origin mutation), returning normal JSON error status codes (`404` for unknown ticket, `409` when an analysis run is already `PENDING`) before emitting a `200` `text/event-stream` response.
     - During a live run, the stream emits structured SSE events in execution order (`order_resolved`, `llm_started`, `tool_called`, `validation_completed`, `routing_applied`, `notification_evaluated`) followed by a terminal `completed` or `failed` event carrying the reconciled `AdminTicketDetail` snapshot (and redacted error message on failure), with `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`.
     - If the HTTP client disconnects mid-stream, the bounded reanalysis worker does not block and still commits terminal run/notification state cleanly in SQLite without leaving `PENDING` rows stuck.
     - All error text emitted over SSE passes through secret redaction; existing synchronous `POST /api/admin/tickets/{ticket_no}/reanalyze` behavior and the full backend pytest suite (`uv run --python 3.12 pytest -v`) pass with zero regressions.
   - Status: [x] done

2. **Demo-only simulator mode proxy, collapsible fault-drill bar, and persistent non-`ok` banner** — tag: `[implementation]` `[parallel]` `[blocks: T5]`
   - **Inherits:** Server-side demo receiver proxy lives outside `/api/*`, targets only the fixed internal `http://feishu-mock:9000` service (never accepts caller-supplied upstream URLs), strictly returns HTTP `404` when `AUTH_MODE=enterprise`, isolates simulator unavailability (`503`) from backend notification status, displays a persistent UI indicator whenever mode is non-`ok`, and never interacts with the isolated acceptance Compose project (`docs/architecture/AI_Ticket_System_ADRs_v1.1.md` ADR-008, ADR-009; `docs/specs/interactive-triage-workbench.md` P1-3).
   - **Surface:** `frontend/` demo server-side receiver routes, pure receiver/mode library and unit tests, and admin workbench UI chrome.
   - **Acceptance:**
     - A demo-only Next.js server route outside `/api/*` supports reading current simulator mode (`GET`) and switching mode (`POST` with `mode` in `"ok" | "fail" | "timeout"`) against the fixed internal `feishu-mock` upstream.
     - In `enterprise` mode, both `GET` and `POST` return HTTP `404` before any upstream call; invalid or missing `mode` payloads return HTTP `422` before any upstream call; upstream network/non-OK failures return HTTP `503` with an unavailable status payload.
     - In `demo` mode across admin workbench pages, a collapsible fault-drill control allows inspecting and toggling `ok` / `fail` / `timeout`, and a persistent high-visibility warning banner remains visible whenever the active mode is `fail` or `timeout` with a one-click reset to `ok`.
     - In `enterprise` mode and on the public customer portal (`/`), all fault-drill controls, banners, and simulator mode fetches are completely absent.
     - Unit tests (`pnpm test`) cover `enterprise` `404`, invalid-mode `422`, valid `GET`/`POST` mode transitions, and upstream `503` unavailability.
   - Status: [x] done

3. **Verify Next.js standalone SSE proxy flushing strategy** — tag: `[decision]` `[parallel]` `[blocks: T4]`
   - **Inherits:** Single-host deployment proxies browser `/api/*` requests through Next.js `output: "standalone"` with `BACKEND_INTERNAL_URL` and preserves `Cookie`, `Origin`, and `Referer` headers for enterprise operator auth and same-origin checks (`docs/architecture/AI_Ticket_System_ADRs_v1.1.md` ADR-001; `frontend/AGENTS.md`; `docs/specs/interactive-triage-workbench.md` Open Questions).
   - **Surface:** `frontend/` Next.js `output: "standalone"` HTTP proxy / Route Handler boundary.
   - **Acceptance:**
     - Empirical check in Next.js `output: "standalone"` verifies whether `next.config.mjs` `rewrites()` flushes incremental `text/event-stream` chunks immediately upon arrival (before upstream closes) or buffers/compresses them.
     - Records a clear decision and supporting evidence before `T4` begins: either retain `rewrites()` (if verified unbuffered end-to-end in standalone) or adopt a dedicated streaming App Router Route Handler for `/api/admin/tickets/[ticket_no]/reanalyze/stream` that forwards `Cookie`/`Origin`/`Referer`, preserves non-200 status/body (`401`/`403`/`404`/`409`), and streams `ReadableStream` chunks with `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`.
   - Status: [x] done

4. **Frontend live SSE reanalysis consumer and incremental 5-step pipeline progression** — tag: `[implementation]` `[blocks: T5]` (depends on `T1`, `T3`)
   - **Inherits:** Reusable 5-step AI triage pipeline (`单号解析` -> `只读工具查证` -> `事实与防幻觉校验` -> `定级与部门分流` -> `紧急告警状态机`), retained effective snapshot attribution on failed reanalysis, `401` login redirect in enterprise mode, demo auto-refresh of simulated Feishu alert card, and `PublicTicketView` isolation (`docs/specs/interactive-triage-workbench.md` P0-4, P1-2; `frontend/AGENTS.md`).
   - **Surface:** `frontend/` API/SSE client utilities, triage pipeline state model and unit tests, `AiTriagePipeline`, and `/admin/tickets/[ticket_no]`.
   - **Acceptance:**
     - Implements the streaming forwarding seam chosen in `T3` (if a dedicated Next.js streaming Route Handler was selected) so browser requests to `POST /api/admin/tickets/{ticket_no}/reanalyze/stream` receive incremental SSE frames in `output: "standalone"` mode.
     - Clicking「重新分析」on `/admin/tickets/[ticket_no]` consumes the SSE stream and incrementally updates the 5-step pipeline stages (`running` / `completed` / `warning` / `failed` / live tool facts & latencies) as `order_resolved`, `llm_started`, `tool_called`, `validation_completed`, `routing_applied`, and `notification_evaluated` events arrive.
     - Upon terminal `completed` or `failed`, the page reconciles against the final `AdminTicketDetail` snapshot without reloading the page, refreshes the demo Feishu simulated inbox (`mode === "demo"`), and displays clear success or retained-snapshot failure feedback.
     - Pre-stream HTTP errors (`401` -> login redirect, `403`, `404`, `409` active run conflict) and mid-stream transport disconnects are handled gracefully (refreshing detail or surfacing clear error without leaving the button permanently stuck), and unmounting the page aborts any in-flight stream cleanly.
     - Pure unit tests (`pnpm test`) verify SSE frame parsing across arbitrary chunk boundaries and stage-by-stage state reduction for normal, tool-denied, missing-order, and failed/retained-snapshot streams.
   - Status: [x] done

5. **Boundary documentation alignment, cross-stack regression, and live Compose smoke verification** — tag: `[implementation]` (depends on `T2`, `T4`)
   - **Inherits:** Validation commands in `backend/AGENTS.md`, `frontend/AGENTS.md`, and `docs/specs/interactive-triage-workbench.md` (P1-1 through P1-4); ADR-008 isolated acceptance stack remains untouched by demo UI controls; round-level closure rules in `writing-plans` -> Neighbours.
   - **Surface:** `docs/specs/product-walkthrough.md`, `backend/`, `frontend/`, `scripts/`, and live `docker-compose.yml` stack.
   - **Acceptance:**
     - `docs/specs/product-walkthrough.md` adds a concise cross-reference note linking to ADR-009 so the demo-only simulator mode boundary matches the accepted architecture record without altering acceptance runner contracts.
     - All automated verification suites exit `0`: `uv run --python 3.12 pytest -v`, `pnpm test`, `pnpm typecheck`, `pnpm build`, and `python3 -m unittest discover -s scripts -v`.
     - Live verification against the Docker Compose standalone stack confirms: (a) incremental SSE stage updates arrive live during「重新分析」before completion, (b) toggling `fail` -> high-priority alert yields `FAILED` -> toggling `ok` -> manual retry yields `SENT` + simulated Feishu card, (c) toggling `timeout` yields `UNKNOWN` with confirmation modal while persistent non-`ok` warning banner stays visible until reset to `ok`, and (d) `enterprise` mode returns `404` on the simulator mode endpoint and omits fault-drill UI controls.
   - Status: [x] done
