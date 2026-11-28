# Spec: Interactive Triage Workbench & Live AI Status Flow

## Objective

Upgrade the customer portal and operator workbench of AI Ticket from raw audit-oriented forms into a cohesive, evidence-driven triage workflow across three delivery phases:

- **Phase 1 (P0 — Pure Frontend UX & Causal Decision Flow):** Introduce guided customer intake, customer lookup progress tracking, an operator task-queue view, a reusable 5-step AI triage status pipeline (covering normal and failure/fallback paths), streamlined operator reply handoff, an auto-loaded demo Feishu alert card, and a unified collapsible technical trace drawer that eliminates duplicate evidence rendering.
- **Phase 2 (P1 — Real-Time SSE Observability & Demo Fault Controls):** Add an additive server-sent events (SSE) streaming reanalysis endpoint so operators observe live LangGraph node execution and tool lookups step by step, plus a strictly demo-scoped notification simulator fault-mode control (`ok` / `fail` / `timeout`).
- **Phase 3 (P2 — Release Documentation & Media Closeout):** Refresh `README.md` and regenerate product walkthrough media against the updated UI and live status flow.
- **Phase 4 (P3 — Post-Release Demo Usability & Packaging Polish):** Surface single-click inline `ok` / `fail` / `timeout` toggles on the demo fault-drill bar, add a user-triggered demo-only live sample intake action in the empty `/admin` state (invoking the real `POST /api/public/tickets` pipeline with zero static ticket seeding), and add a deterministic release-packaging preflight check for frozen lockfiles and clean archive hygiene.

The target users are anonymous external customers submitting or tracking support tickets and internal support operators triaging, verifying, replying to, and escalating tickets. Existing backend invariants, public DTO isolation, and deterministic test suites remain intact throughout.

## Inherits / Changes

### Inherited Workspace Contracts

- **Deployment and proxy topology ([ADR-001](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-001-单机三容器部署拓扑与-nextjs-内置路径代理策略)):** Single-host three-container stack (`web`, `backend`, `feishu-mock`) bound to loopback, with Next.js proxying `/api/*` to the internal backend.
- **LangGraph orchestration and read-only tools ([ADR-002](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-002-基于-fastapi-与-langgraph-自建轻量编排引擎), [ADR-003](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-003-受控参数化只读工具与策略分离模式替代-text-to-sql)):** Three-node LangGraph inside `AnalyzerSeam` (`agent_node` <-> `tool_node` -> `finalize_node`), `recursion_limit=8`, max 6 tool requests per run, read-only parameterized `query_order` and `query_payment`, deterministic post-validation, and zero write tools.
- **Single deep domain engine ([ADR-004](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-004-单核心深领域模块ticketengine与同步无隐式重试编排)):** `TicketEngine` owns all SQLite WAL short transactions, run allocation, notification claims, and `max_retries=0` external calls.
- **Notification state machine and audit model ([ADR-005](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-005-紧急通知三态状态机数据库级幂等锁与通知通道语义解耦), [ADR-006](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-006-sqlite-wal-持久化版本化分析追踪与追加式事件审计流), [ADR-007](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-007-双轨可观测性与本地按需遥测架构sqlite-内生统计--otelphoenix-profile)):** `NONE` / `SENDING` / `SENT` / `FAILED` / `UNKNOWN` transitions, `SENT` terminal lock, `UNKNOWN` manual verification requirement, versioned `analysis_runs` + `tool_calls`, append-only `ticket_events`, and strict 8-field `PublicTicketView` isolation (`frontend/AGENTS.md`, `docs/specs/mvp.md`).
- **Isolated acceptance runs ([ADR-008](../architecture/AI_Ticket_System_ADRs_v1.1.md#adr-008--isolate-disruptive-acceptance-runs)):** Automated disruptive acceptance runs operate in a separate Compose project on isolated loopback ports (13000/18000/19000) via `scripts/walkthrough.py`.
- **Configuration contract (`backend/app/config.py`, `backend/Dockerfile`, `docker-compose.yml`):** Immutable Docker image, runtime environment injection, and `pydantic-settings` v2 startup validation with `SecretStr` redaction.
- **Validation commands (`frontend/AGENTS.md`, `backend/AGENTS.md`):**
  - Frontend: `pnpm test`, `pnpm typecheck`, `pnpm build`
  - Backend: `uv run --python 3.12 pytest -v`
  - Walkthrough runner: `python3 -m unittest discover -s scripts -v`

### Resolved Decisions & Changes

- **Choice:** Retain flat environment configuration + `pydantic-settings` v2; do not add a `config.yaml` layer. — **Rationale:** Active runtime settings are flat key-value inputs and already satisfy 12-Factor immutability and fail-fast validation; adding YAML adds deployment indirection without solving a current constraint. — **Authority:** Confirmed by project owner.
- **Choice:** Relocate `docker-compose.walkthrough.yml` to `scripts/docker-compose.walkthrough.yml`. — **Rationale:** The overlay is consumed solely by `scripts/walkthrough.py`; relocating keeps the repository root focused on primary Compose entry points. — **Authority:** Confirmed by project owner.
- **Choice:** Keep customer intake (`/`) strictly form-based with pure-frontend scenario guidance cards (order/payment, technical incident, general inquiry) and no customer chatbot. — **Rationale:** Preserves public/internal isolation and prevents prompt-injection exposure or unauthorized commitments while guiding customers to supply actionable context (such as order IDs). Backend AI remains the independent authority for classification, priority, routing, and escalation. — **Authority:** Confirmed by project owner.
- **Choice:** Keep existing synchronous `POST /api/admin/tickets/{ticket_no}/reanalyze` unchanged and introduce an additive SSE streaming endpoint (`POST /api/admin/tickets/{ticket_no}/reanalyze/stream`) in Phase 2 (P1). — **Rationale:** Preserves 100% backward compatibility with all existing API contracts, acceptance runners, and tests while enabling live operator observation of node-by-node AI execution. — **Authority:** Confirmed by project owner.
- **Choice:** Amend the demo receiver boundary from `docs/specs/product-walkthrough.md` in Phase 2 (P1) to permit demo-only switching of the local `feishu-mock` delivery mode (`ok` / `fail` / `timeout`) through a fixed-upstream server-side route, strictly returning `404` in `enterprise` mode, showing a persistent UI indicator whenever mode is non-`ok`, and keeping the isolated acceptance Compose project untouched. — **Rationale:** Enables self-contained browser verification of `FAILED` retry and `UNKNOWN` manual-reconciliation flows without terminal commands while preserving enterprise security boundaries and ADR-008 acceptance isolation. — **Authority:** Explicitly approved by project owner (persisted as ADR-009).
- **Choice:** Defer `README.md` rewrite and replacement demo video production to Phase 3 (P2). — **Rationale:** Prior demo media reflects the pre-redesign UI; release materials should be generated once after P0 and P1 land. — **Authority:** Confirmed by project owner.
- **Choice:** In Phase 4 (P3), upgrade `DemoFaultDrillBar` to inline single-click `ok` / `fail` / `timeout` toggles, add an explicit user-triggered demo-only live sample intake button in empty `/admin` invoking `POST /api/public/tickets` (zero static ticket seeding), and add a frozen-lockfile release preflight script (`scripts/check_release_bundle.py`). — **Rationale:** Removes cold-start demo friction and guards reproducible Docker builds without compromising acceptance cleanliness or real-model invariants. — **Authority:** Confirmed by project owner (persisted as ADR-009 amendment and ADR-010).

### Persist List (Pending Domain Modeling Flush)

- Append **ADR-009** to `docs/architecture/AI_Ticket_System_ADRs_v1.1.md` documenting: (a) additive SSE streaming for admin reanalysis while preserving ADR-004 invariants, and (b) demo-only server-proxied simulator mode switching scoped alongside ADR-008.

## Boundaries

- **Does:**
  - **Phase 1 (P0):**
    - Redesign `/` customer submission with a 3-step service flow header, 3 pure-frontend scenario guidance cards (dynamically highlighting order ID relevance and adapting description placeholders), human-first field ordering (issue details before contact info), removal of customer-facing engineering jargon (`submission_id` hidden unless ambiguous-transport recovery triggers; plain-language lookup copy), a visually separated demo-only quick-fill bar (5 editable scenarios: bulk purchase inquiry, `A1002` duplicate charge, `A1001` single charge, body-only `A9999` logistics lookup, and multi-site checkout outage), a demo receipt shortcut to `/admin/tickets/[ticket_no]`, and a 3-stage customer lookup progress bar (`待处理` -> `处理中` -> `已解决`).
    - Upgrade `/admin` with business-language filter labels, operator queue quick-tabs (`全部工单` / `高优急件` / `需人工介入`), and clean toolbar placement for demo navigation actions.
    - Refactor `/admin/tickets/[ticket_no]` around a single causal layout: customer request and order provenance -> reusable 5-step AI triage pipeline (`单号解析` -> `只读工具查证` -> `事实与防幻觉校验` -> `定级与部门分流` -> `紧急告警状态机`) covering success and failure/fallback states (`FAILED`, non-existent order `A9999`, unresolved multi-order conflict, `UNKNOWN` notification) -> internal AI summary/suggestion -> operator action workbench with one-click draft adoption (`参考 AI 建议生成回复草稿`) and combined reply/status workflow -> auto-loaded demo Feishu simulated alert card -> unified collapsible bottom `技术追踪与审计明细` tabbed drawer (runs & tool calls, notification payloads, audit events), eliminating duplicate evidence rendering.
    - Upgrade `/admin/compare` to render side-by-side 5-step AI triage pipelines and include a reset action (`重新对比`).
  - **Phase 2 (P1):**
    - Add `POST /api/admin/tickets/{ticket_no}/reanalyze/stream` emitting structured SSE progress events during live `TicketEngine` / `AnalyzerSeam` execution, wired into the 5-step pipeline UI on `/admin/tickets/[ticket_no]`.
    - Add a demo-only server-side proxy route for inspecting and toggling the fixed internal `feishu-mock` delivery mode (`ok` / `fail` / `timeout`), strictly returning `404` when `AUTH_MODE=enterprise`, paired with a collapsible fault-drill control and persistent non-`ok` warning banner in the admin UI.
  - **Phase 3 (P2):**
    - Finalize `README.md` in product and technical architecture language and regenerate walkthrough demo media from the updated stack.
  - **Phase 4 (P3):**
    - Upgrade `DemoFaultDrillBar` in `demo` mode to display directly clickable inline `ok` / `fail` / `timeout` toggles in the header row while keeping explanatory notes collapsible and retaining the persistent non-`ok` warning banner.
    - Add a user-triggered, demo-only live sample intake action inside the empty `/admin` guidance card that sequentially submits `A1002` and `A1001` through the real `POST /api/public/tickets` endpoint with fresh `submission_id` values (strictly hidden in `enterprise` mode; never auto-executed on mount).
    - Add a deterministic release-packaging preflight script (`scripts/check_release_bundle.py`) with unit tests verifying tracked frozen lockfiles, `.env.example` baseline keys, and clean archive exclusions.
- **Confirms with human:**
  - Transition gate from Phase 1 (P0) completion to Phase 2 (P1) planning/implementation.
  - Transition gate from Phase 2 (P1) completion to Phase 3 (P2) release closeout.
- **Out of this spec:**
  - Changes to SQLite database schema or `PublicTicketView` 8-field contract.
  - Changes to existing synchronous public or admin HTTP endpoint contracts (`POST /api/public/tickets`, `GET /api/public/tickets/lookup`, `PATCH /api/admin/tickets/{ticket_no}`, `POST /api/admin/tickets/{ticket_no}/reanalyze`, `POST /api/admin/tickets/{ticket_no}/notifications/retry`).
  - Customer-facing conversational chat, write-capable AI tools, new enterprise OIDC/SMTP features, or `config.yaml` configuration layers.

## Phased Architecture & Deliverables

| Phase | Scope & Module Ownership | Key Architectural Invariants |
|---|---|---|
| **Phase 1 (P0)** | `frontend/` only (customer portal, admin list, admin detail, shared 5-step pipeline builder/component, Feishu alert panel, unified trace drawer, compare page) | Zero backend changes; `PublicTicketView` isolation untouched; enterprise mode hides demo quick-fill bar, demo receipt admin jump, `/admin/compare`, and simulated Feishu receiver inbox; failed later reanalysis continues attributing retained facts to the last applied successful run (`effectiveRun`). |
| **Phase 2 (P1)** | `backend/` (`TicketEngine` progress callback hook, `AnalyzerSeam` node event emission, additive SSE route), `frontend/` (SSE consumer + non-buffered proxy verification, demo-only simulator mode route + UI drill toggle), `docs/specs/product-walkthrough.md` boundary note | Existing sync `reanalyze` route and all 111 backend tests remain green; `TicketEngine` retains single active-analysis lock (409 on concurrent run), `max_retries=0`, and short SQLite write transactions; simulator mode endpoint enforces `AUTH_MODE !== 'enterprise'` (404) and fixed internal upstream URL. |
| **Phase 3 (P2)** | Root `README.md`, `local-only/promo/` regenerated media, final status update | Documentation uses strictly product/engineering terminology; media reflects live P0+P1 behavior. |
| **Phase 4 (P3)** | `frontend/` (`DemoFaultDrillBar`, empty-state live sample runner), `scripts/` (`check_release_bundle.py` + tests), `docs/` | Zero backend/schema changes; zero static ticket seeding; real `POST /api/public/tickets` execution only on explicit operator click in `demo` mode; `enterprise` omits all demo controls; frozen lockfiles enforced. |

## Success Criteria

### Phase 1 (P0)

- **P0-1 (Customer guided intake & isolation):** `/` displays the 3-step service flow header, 3 pure-frontend scenario guidance cards that dynamically update order-field emphasis and description placeholders without adding fake API fields, issue-first field ordering, hidden `submission_id` during normal submission (preserved and surfaced on ambiguous-transport recovery), a demo-only 5-scenario editable quick-fill bar, and a receipt containing strictly the 8 `PublicTicketView` fields (plus client-submitted email and, in demo mode only, a navigation shortcut to `/admin/tickets/[ticket_no]`). In `enterprise` mode, demo quick-fill and admin shortcut are absent.
- **P0-2 (Customer lookup progress):** Lookup page uses plain customer copy (no internal security jargon) and renders a 3-stage progress indicator (`待处理` -> `处理中` -> `已解决`) synced to `ticket.status` above the official reply card.
- **P0-3 (Admin queue & terminology):** `/admin` exposes quick queue tabs (`全部工单`, `高优急件`, `需人工介入`), displays Chinese business labels instead of raw database enum tokens in filter options, and organizes demo tools cleanly in the header/toolbar.
- **P0-4 (Unified 5-step causal pipeline & operator workbench):** `/admin/tickets/[ticket_no]` renders the 5-step AI triage pipeline once (zero duplicated payment evidence blocks), accurately reflects normal (`A1002` high/SENT vs `A1001` medium/NONE) and abnormal states (`FAILED` run with retained effective snapshot, missing order `A9999`, ambiguous multi-order conflict, `UNKNOWN` notification), provides one-click adoption of AI suggestion into the public reply editor, auto-loads the demo Feishu simulated alert card when `mode === "demo"` (omitted in `enterprise`), and houses runs/tool JSON/notification payloads/audit events inside a single collapsible tabbed trace drawer.
- **P0-5 (Side-by-side comparison & deterministic checks):** `/admin/compare` renders shared 5-step pipelines side by side and provides a reset action (`重新对比`). Unit tests cover the pure 5-step pipeline builder across all normal and abnormal states; `pnpm test`, `pnpm typecheck`, and `pnpm build` exit `0`.

### Phase 2 (P1)

- **P1-1 (Live SSE reanalysis stream):** `POST /api/admin/tickets/{ticket_no}/reanalyze/stream` streams real-time SSE events (`order_resolved`, `llm_started`, `tool_called`, `validation_completed`, `routing_applied`, `notification_evaluated`, `completed` / `failed`) while enforcing operator auth, same-origin checks, single active-analysis 409 lock, deadline truncation, and `max_retries=0`. Existing sync `POST /api/admin/tickets/{ticket_no}/reanalyze` behavior is unchanged.
- **P1-2 (Live UI state progression):** Clicking「重新分析」in `/admin/tickets/[ticket_no]` updates each node of the 5-step pipeline incrementally as SSE events arrive, then reconciles against the final `AdminTicketDetail` snapshot without page reload.
- **P1-3 (Demo-only simulator fault drill):** In `demo` mode, operators can view and switch `feishu-mock` mode (`ok` / `fail` / `timeout`) from the collapsible fault-drill bar and see a persistent banner whenever mode is non-`ok`. In `enterprise` mode, the simulator mode endpoint returns HTTP `404` and UI controls are omitted.
- **P1-4 (Full regression green):** `uv run --python 3.12 pytest -v`, `pnpm test`, `pnpm typecheck`, `pnpm build`, and `python3 -m unittest discover -s scripts -v` all exit `0`.

### Phase 3 (P2)

- **P2-1 (README & media alignment):** `README.md` reflects the updated workflow, architecture, and Compose structure with accurate quickstart and documentation links; new demo media reflects the live P0+P1 interface.

### Phase 4 (P3)

- **P3-1 (Inline demo fault controls):** In `demo` mode, `DemoFaultDrillBar` exposes directly clickable `ok` / `fail` / `timeout` toggles in its compact header row without requiring an expand click, keeps explanatory notes collapsible, retains the persistent non-`ok` banner, and remains completely absent in `enterprise` mode (ADR-009 amendment).
- **P3-2 (Demo-only live sample intake):** When `/admin` has zero tickets (`kpi.total === 0 && !hasActiveFilters`) and `mode === "demo"`, an explicit user-triggered button submits `A1002` and `A1001` sequentially via the real `POST /api/public/tickets` endpoint with fresh `submission_id` values, displays step progress/errors honestly, refreshes `/admin` on completion, never auto-runs on load, and is absent in `enterprise` mode (ADR-010).
- **P3-3 (Release-bundle preflight):** `python3 scripts/check_release_bundle.py` verifies tracked frozen lockfiles (`backend/uv.lock`, `feishu-mock/uv.lock`, `frontend/pnpm-lock.yaml`), `.env.example` required baseline keys, and excluded secret/local artifacts, backed by `scripts/test_check_release_bundle.py` under `python3 -m unittest discover -s scripts -v` (ADR-010).

## Open Questions

- **Phase 1 (P0):** `(none)` — all assumptions, boundaries, and contracts for P0 are resolved and ready for planning.
- **Phase 2 (P1 — deferred to P1 planning, does not block P0):** Verify whether Next.js `rewrites()` streams `text/event-stream` without response buffering in standalone mode, or whether a dedicated Next.js streaming Route Handler is required to forward `/api/admin/tickets/[ticket_no]/reanalyze/stream`.

## Architecture Review

**Trigger:** Cross-module frontend UX refactor (>3 code files in P0) plus additive backend SSE streaming contract and demo simulator control boundary (P1).

| Dimension | Verdict | Basis |
|---|---|---|
| Responsibilities, interfaces, and dependencies | **yes** | P0 is strictly isolated to `frontend/` consuming existing typed APIs. P1 keeps `TicketEngine` as sole owner of SQLite transactions, concurrency locks, and notification claims (ADR-004), exposing an additive SSE route without pushing business rules into LangGraph nodes (ADR-002) or exposing backend URLs to browsers. |
| Input contracts and test scenarios | **yes** | P0 covers pure-function unit tests for the 5-step pipeline builder across normal, missing-order, ambiguous-order, failed-run, and `UNKNOWN`-notification cases, plus enterprise/demo gating. P1 specifies SSE event schemas, invalid mode 422 rejection, enterprise 404 gating, and 409 concurrent reanalysis lock. |
| Failure propagation and partial effects | **yes** | P0 preserves ambiguous-transport `submission_id` retry, retained effective snapshots on failed reanalysis, and `UNKNOWN` manual verification confirmation. P1 preserves short SQLite transactions, `max_retries=0`, SSE disconnect cleanup without corrupting persisted run state, and explicit UI warning for non-`ok` demo simulator modes. |
| Structural simplicity and caller burden | **yes** | Consolidates duplicated evidence rendering into one shared 5-step pipeline component and one collapsible trace drawer; avoids fake fields, customer chatbots, worker queues, and unnecessary `config.yaml` layers. |
| Task scope and migration | **yes** | Zero database migration, zero breaking API changes, and cleanly staged P0 -> P1 -> P2 gates so each phase is independently shippable and verifiable. |

**OVERALL: PASS**
