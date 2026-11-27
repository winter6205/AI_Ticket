# Plan: Phase 1 (P0) — Interactive Triage UI & Causal Decision Workbench

**Goal:** Deliver the Phase 1 (P0) pure-frontend UX redesign so customers experience guided intake and clear progress tracking while operators triage tickets through a unified 5-step AI causal pipeline, streamlined reply handoff, auto-loaded demo Feishu alert card, and collapsible technical trace drawer.

**Approach:** Slice P0 into six vertical tracer bullets across `frontend/` with zero backend contract changes. Customer portal improvements (T1), admin list queue upgrades (T2), and the shared 5-step triage pipeline model/view (T3) execute independently in parallel; the ticket detail workbench (T4) and side-by-side comparison upgrade (T5) then build directly on T3; final integration and browser smoke verification close the phase (T6).

**Spec link:** [docs/specs/interactive-triage-workbench.md](../docs/specs/interactive-triage-workbench.md)

**ACR:** Passed (`OVERALL: PASS` in spec). Five-dimension verdicts:
- Responsibilities, interfaces, and dependencies: `yes` (strictly scoped to `frontend/`, consuming existing typed APIs and server-side demo receiver route).
- Input contracts and test scenarios: `yes` (pure pipeline state builder covered by unit tests across normal, missing-order, ambiguous-order, failed-run, and `UNKNOWN`-notification cases; enterprise/demo gating verified).
- Failure propagation and partial effects: `yes` (preserves ambiguous-transport `submission_id` retry, retained effective snapshots on failed reanalysis, and `UNKNOWN` manual verification flow).
- Structural simplicity and caller burden: `yes` (consolidates duplicated evidence blocks into one shared 5-step pipeline and one tabbed collapsible trace drawer; zero fake backend fields).
- Task scope and migration: `yes` (zero DB/API migration; backward-compatible with all existing backend tests and walkthrough runner checks).

**Persist list (`待写入`):** none (ADR-009 already persisted to `docs/architecture/AI_Ticket_System_ADRs_v1.1.md`).

**Evidence and closure:** follow `writing-plans` -> Neighbours.

## Tasks (ordered by dependency)

1. **Guided customer intake, separated demo quick-fill, and 3-stage lookup progress** — tag: `[implementation]` `[parallel]`
   - **Inherits:** Public customer views display only the 8 `PublicTicketView` fields plus client-retained submitted email on the receipt (`frontend/AGENTS.md`, `docs/specs/mvp.md`); `submission_id` UUID generation runs client-side in `useEffect` and retains key/payload on ambiguous transport failure; enterprise mode omits demo-only shortcuts and warnings (`docs/specs/interactive-triage-workbench.md` P0-1, P0-2).
   - **Surface:** `frontend/` customer portal (`/` submission flow and lookup view).
   - **Acceptance:**
     - `/` displays a 3-step service flow header and 3 pure-frontend scenario guidance cards (order/payment, technical incident, general inquiry) that dynamically emphasize the order ID field and tailor description placeholders without adding extra API fields.
     - Form ordering places problem description and optional order ID (plus inline multi-candidate confirmation when detected) before customer name and email.
     - Technical `submission_id` text is hidden during normal submission and remains visible only when ambiguous-transport recovery is active.
     - In `demo` mode only, a visually distinct quick-fill bar offers 3 editable scenarios (ordinary inquiry, `A1002` duplicate charge, `A1001` single charge) and the receipt displays a link to inspect the ticket in `/admin/tickets/[ticket_no]`; in `enterprise` mode, both demo elements are absent.
     - Lookup copy uses plain customer language (no internal security jargon) and renders a 3-stage progress bar (`待处理` -> `处理中` -> `已解决`) synchronized with `ticket.status` above the official reply section.
   - Status: [x] done

2. **Operator workbench queue tabs and business-language filtering** — tag: `[implementation]` `[parallel]`
   - **Inherits:** `/admin` preserves existing filter query parameters (`status`, `priority`, `department_id`, `analysis_status`, `q`), global KPI strip, 401 login redirect in enterprise mode, and demo-only comparison navigation (`frontend/AGENTS.md`, `docs/specs/interactive-triage-workbench.md` P0-3).
   - **Surface:** `frontend/` admin ticket list workbench (`/admin`).
   - **Acceptance:**
     - Quick queue tabs allow one-click switching between all tickets (`全部工单`), high-priority urgent tickets (`高优急件`), and tickets requiring operator attention (`需人工介入`, covering failed analysis or `FAILED`/`UNKNOWN` notifications).
     - Filter dropdowns display Chinese business labels (`分析完成` / `分析失败` / `待分析`) without raw database enum tokens (`SUCCEEDED` / `FAILED` / `PENDING`).
     - Recent-submission shortcut (when present in session storage) and demo-only comparison link are integrated cleanly into the header/toolbar rather than floating unstyled above the KPI strip.
   - Status: [x] done

3. **Reusable 5-step AI triage pipeline model and view component** — tag: `[implementation]` `[parallel]` `[blocks: T4, T5]`
   - **Inherits:** Effective facts follow the last applied `ANALYSIS_SUCCEEDED` event (`effectiveRun`), never inventing usable facts when no applied successful run exists; failed later reanalysis retains prior effective facts attributed to their successful run (`docs/specs/product-walkthrough.md` W2, `docs/specs/interactive-triage-workbench.md` P0-4).
   - **Surface:** `frontend/` shared triage domain logic and UI components (`src/lib` and `src/components`).
   - **Acceptance:**
     - Pure state-mapping logic derives 5 ordered pipeline stages (`单号解析` -> `只读工具查证` -> `事实与防幻觉校验` -> `定级与部门分流` -> `紧急告警状态机`) from `AdminTicketDetail` with human-readable summaries, durations, and status states (`completed` / `warning` / `failed` / `skipped` / `running`).
     - Unit tests (`pnpm test`) verify all key scenarios: `A1002` verified duplicate charge (high + `SENT`), `A1001` single charge (medium + `NONE`), missing order `A9999`, unresolved multi-order conflict, failed reanalysis with retained prior snapshot, failed initial analysis with no snapshot, and `UNKNOWN` notification status.
     - Visual component renders the 5 stages cleanly in both full-detail and compact side-by-side layouts without duplicating raw JSON dumps inline.
   - Status: [x] done

4. **Ticket detail causal workbench, AI-draft reply handoff, auto-loaded Feishu card, and collapsible trace drawer** — tag: `[implementation]` `[blocks: T6]` (depends on T3)
   - **Inherits:** Internal AI suggestion stays strictly inside admin views; manual routing survives reanalysis without resending alerts; `UNKNOWN` notification retry requires explicit confirmation modal tied to current attempt ID; `SENT` remains permanently locked; demo receiver fetch uses `/receiver/[ticket_no]` and handles unavailable (`503`) gracefully without masking status; enterprise mode omits simulated receiver calls (`docs/specs/mvp.md`, `docs/specs/product-walkthrough.md`, `docs/specs/interactive-triage-workbench.md` P0-4).
   - **Surface:** `frontend/` admin ticket detail (`/admin/tickets/[ticket_no]`) and its evidence/audit/notification components.
   - **Acceptance:**
     - Main column displays customer request and order provenance, the shared 5-step AI triage pipeline (T3), and current effective AI summary/suggestion with zero duplicated payment-fact sections.
     - Action column provides one-click adoption of AI suggestion into the public reply editor (`参考 AI 建议生成回复草稿`) and allows updating status smoothly alongside publishing the reply.
     - Notification panel in `demo` mode automatically fetches `/receiver/[ticket_no]` on load/refresh and renders received alerts as a structured simulated Feishu alert card alongside delivery controls (`SENT` lock, `FAILED` retry, `UNKNOWN` modal confirmation); in `enterprise` mode, simulated receiver fetch and card are omitted.
     - All multi-run history, raw tool call arguments/results JSON, token/cost breakdown, raw notification payloads, and audit events live inside one collapsible tabbed bottom drawer (`技术追踪与审计明细`), collapsed or cleanly tabbed so primary operator scanning remains uncluttered.
   - Status: [x] done

5. **Side-by-side comparison page upgrade using shared 5-step pipeline** — tag: `[implementation]` `[blocks: T6]` (depends on T3)
   - **Inherits:** Comparison creates two real tickets via normal public submission with distinct `submission_id` keys, retains key on ambiguous transport failure, leaves either side usable if the other fails, and remains gated to `demo` mode (`docs/specs/product-walkthrough.md` W3, `docs/specs/interactive-triage-workbench.md` P0-5).
   - **Surface:** `frontend/` demo comparison view (`/admin/compare`).
   - **Acceptance:**
     - Side-by-side result cards reuse the shared 5-step AI triage pipeline (T3) and auto-loaded receiver evidence summary so divergence between `A1002` and `A1001` is immediately visible step by step.
     - Operators can click a reset action (`重新对比`) after a run to unlock inputs and start a fresh comparison with new submission keys without reloading the page.
   - Status: [x] done

6. **Frontend verification, build validation, and P0 closure** — tag: `[implementation]` (depends on T1, T2, T4, T5)
   - **Inherits:** Frontend validation commands in `frontend/AGENTS.md` and round-level closure rules.
   - **Surface:** `frontend/` test suite, TypeScript typecheck, production Next.js build, and live demo/enterprise smoke check.
   - **Acceptance:**
     - `pnpm test`, `pnpm typecheck`, and `pnpm build` all exit `0`.
     - Zero regressions in existing `orderParser`, `navigation`, `walkthrough`, and `receiver` unit tests, plus all new pipeline unit tests pass.
     - Interactive browser verification confirms zero console errors across `/`, `/admin`, `/admin/tickets/[ticket_no]`, and `/admin/compare` (and confirms demo-only elements remain hidden in `enterprise` mode).
   - Status: [x] done
