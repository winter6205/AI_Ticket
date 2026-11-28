# Engineering Issue Log

Structured record of technical defects, architectural edge cases, root causes, and verified resolutions encountered during implementation and integration of `AI_Ticket`.

---

## ENG-001: Validator False Positives on Negated Refund-Claim Cautions

- **Date:** 2026-11-27
- **Severity:** High (Reliability)
- **Area:** `backend/app/ai/validator.py`, `backend/tests/test_ai_analyzer.py`
- **Status:** Resolved

### Symptom
Live duplicate-charge analyses (`A1002`) intermittently failed with `AnalysisOutputError: Model output claims an unsupported completed refund` even when the model output explicitly instructed operators *not* to claim a refund had been completed (for example, `"切勿在系统中宣称退款已完成"` and `"在退款实际完成前不得向客户声称退款已完成"`).

### Root Cause
`_REFUND_NEGATION_PATTERN` previously matched only negation tokens immediately adjacent to the end of the prefix before `_COMPLETED_REFUND_PATTERN`. Any intervening modifier (such as `"在系统中"`) or alternative prohibition phrasing (such as `"不得…声称"`, `"核实是否"`) caused the check to miss the negation and reject valid operator advice.

### Resolution
Replaced the tight-suffix check with clause-scoped negation analysis (`_CLAUSE_BOUNDARY_PATTERN` + `_REFUND_NEGATION_PATTERN`). The prefix before each refund-completion phrase is split on clause punctuation (`[。！？!?；;，,\n]`, sentence-ending `.`) and adversative conjunctions (`但是`, `但`, `不过`, `然而`, `而是`, `but`, `however`). Cautionary, negated, or interrogative markers inside the active preceding clause allow the phrase, while affirmative claims and cross-clause smuggling remain strictly rejected.

### Verification
Added positive, negative, and cross-clause regression tests in `backend/tests/test_ai_analyzer.py` (`test_refund_negation_is_bound_to_the_claim`). Full backend suite passed (`124 passed`).

---

## ENG-002: Missing Diagnostic Context on Rejected Model Outputs

- **Date:** 2026-11-27
- **Severity:** Medium (Observability)
- **Area:** `backend/app/ai/validator.py`, `backend/app/ai/analyzer.py`, `backend/tests/test_ai_analyzer.py`
- **Status:** Resolved

### Symptom
When post-validation rejected model output, persisted `analysis_runs.error_message` and container logs contained only the generic exception text, making it impossible to distinguish policy false positives from actual model hallucinations without ad-hoc reproduction.

### Root Cause
Per ADR-006, full unredacted raw model responses are intentionally excluded from SQLite persistence. However, neither `AnalysisOutputError` nor `LangGraphAnalyzerAdapter` emitted a bounded, sanitized excerpt around the rejected token.

### Resolution
Added `_diagnostic_snippet(text, start, end, max_len=120)` in `backend/app/ai/validator.py` to attach a whitespace-collapsed, bounded excerpt to refund-claim and fabricated-shipment `AnalysisOutputError` messages while preserving existing message prefixes. Added a single secret-redacted, `<= 500`-character `logger.warning` in `LangGraphAnalyzerAdapter.analyze()` on failure paths. No SQLite schema changes were required.

### Verification
Verified snippet formatting, length bounds, prefix compatibility, and secret redaction in `backend/tests/test_ai_analyzer.py` (`test_validation_failures_include_collapsed_bounded_diagnostic_snippets`, `test_rejected_output_redacts_secrets_and_logs_truncated_sanitized_warning`).

---

## ENG-003: Next.js Standalone SSE Proxy Buffering and Client-Disconnect Safety

- **Date:** 2026-11-27
- **Severity:** High (Streaming / Concurrency)
- **Area:** `frontend/src/app/api/admin/tickets/[ticket_no]/reanalyze/stream/route.ts`, `backend/app/main.py`, `backend/app/engine.py`
- **Status:** Resolved

### Symptom
1. In Next.js `output: "standalone"`, `rewrites()` proxies can buffer or compress `text/event-stream` responses until upstream completion, preventing incremental UI updates.
2. In FastAPI SSE endpoints, acquiring the analysis lock inside an async generator would return HTTP `200` before `404`/`409` checks, and abrupt client disconnects risked blocking the worker thread or leaving `PENDING` runs stuck in SQLite.

### Root Cause
Default reverse-proxy rewrites do not guarantee unbuffered chunk flushing, and HTTP response status codes become immutable once streaming headers are sent.

### Resolution
1. Added a dedicated dynamic App Router Route Handler (`frontend/src/app/api/admin/tickets/[ticket_no]/reanalyze/stream/route.ts`) that forwards `Cookie`, `Origin`, and `Referer`, preserves non-200 status codes/bodies (`401`/`403`/`404`/`409`), and streams `ReadableStream` chunks with `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`.
2. Reserved the `PENDING` analysis run synchronously in `TicketEngine` before returning `StreamingResponse`, and decoupled bounded background execution from dropped SSE consumers via a disconnect-aware non-blocking queue so SQLite always commits terminal state cleanly.

### Verification
Verified via backend SSE unit/concurrency/disconnect tests (`124 passed`), frontend SSE parser/reducer unit tests (`54 passed`), and live Docker Compose standalone verification.

---

## ENG-004: Audit Timeline Event Label Mismatch and Empty-Database Copy

- **Date:** 2026-11-27
- **Severity:** Low (UI / UX)
- **Area:** `frontend/src/lib/format.ts`, `frontend/src/components/AdminTicketTable.tsx`, `frontend/src/app/admin/page.tsx`
- **Status:** Resolved

### Symptom
1. Manual notification retry and reanalysis request events appeared as raw enum keys (`NOTIFICATION_RETRY_REQUESTED`, `ANALYSIS_REQUESTED`) in the audit timeline because `formatEventType` mapped `NOTIFICATION_RETRIED` instead of `NOTIFICATION_RETRY_REQUESTED`.
2. Opening `/admin` on a fresh database showed `"暂无符合条件的工单 / 尝试调整筛选条件..."` despite zero active filters and zero tickets in SQLite.

### Root Cause
Frontend event-label constants drifted from `backend/app/constants.py`, and `AdminTicketTable` did not distinguish an empty database from an empty filtered query.

### Resolution
Added `NOTIFICATION_RETRY_REQUESTED` and `ANALYSIS_REQUESTED` mappings in `frontend/src/lib/format.ts` (with unit tests in `frontend/src/lib/format.test.ts`), and passed `isEmptyDatabase` (`kpi.total === 0 && !hasActiveFilters`) and `mode` into `AdminTicketTable` to display a cold-start ready card with direct links to `/` and (demo-only) `/admin/compare`.

### Verification
`pnpm test` (`54 passed`), `pnpm typecheck`, and `pnpm build` exited `0`.

---

## ENG-005: Customer Order Provenance Visibility and Writing-Hint Disambiguation

- **Date:** 2026-11-27
- **Severity:** Low (UI / UX)
- **Area:** `frontend/src/lib/orderParser.ts`, `frontend/src/components/CustomerSubmitForm.tsx`, `frontend/src/components/CustomerLookupForm.tsx`
- **Status:** Resolved

### Symptom
1. When a customer included an order ID only inside the complaint description (leaving the optional `order_id` input empty), the receipt and lookup cards displayed `"未填写"` even though the backend extracted the order ID for verification.
2. Pure-frontend intake scenario cards displayed a `"当前选择"` badge that could be misread as a submitted manual classification field.

### Root Cause
`PublicTicketView.order_id` intentionally preserves `submitted_order_id` (not internal AI fields), so the frontend rendered `null` directly as `"未填写"`; scenario cards used active-selection styling without an explicit disclaimer that classification is determined solely by backend AI.

### Resolution
Added `formatPublicOrderDisplay(orderId, description)` in `frontend/src/lib/orderParser.ts` to derive `"已从描述识别 <ORDER_ID>"` strictly from the customer's own public `description` when `order_id` is empty and a single unique candidate exists (preserving `"未填写"` on ambiguous or absent order IDs and keeping the 8-field `PublicTicketView` contract untouched). Relabeled scenario cards as writing-hint guidance (`填写示例引导`), removed the `"当前选择"` badge, updated the general quick-fill preset to `"批量采购有优惠吗？"`, and added an `A9999` nonexistent-order preset.

### Verification
Added unit tests in `frontend/src/lib/orderParser.test.ts`; `pnpm test` (`54 passed`), `pnpm typecheck`, and `pnpm build` exited `0`.

---

## ENG-006: Operational Environment Notes and Known Open Limitations

- **Date:** 2026-11-27
- **Severity:** Informational / Open Limitation
- **Area:** Deployment & External Model Runtime
- **Status:** Documented

### Recorded Items
1. **Docker Hub registry connectivity:** On networks where `registry-1.docker.io` fails DNS/TLS resolution during `docker compose up --build`, configuring a Docker daemon registry mirror in `/etc/docker/daemon.json` resolves base image pulls.
2. **In-memory notification simulator state:** `feishu-mock` holds both its delivery `mode` (`ok`/`fail`/`timeout`) and `/messages` inbox in memory. Restarting `feishu-mock` resets `mode` to `ok` and clears `/messages` (ticket, analysis, tool call, and notification attempt records remain persisted in SQLite `ticket_data`).
3. **Host Ollama compatibility (open gap):** OpenAI-compatible `MODEL_BASE_URL` configuration and `host.docker.internal` container mapping are in place, and live end-to-end runs are verified against DeepSeek (`deepseek-flash`). Live tool-calling compatibility against a local host Ollama instance (`http://host.docker.internal:11434/v1`) remains unverified.
4. **Notification timeout configuration:** `NOTIFICATION_DEADLINE_SECONDS` defaults to `6.0` seconds (hard-capped at `<= 10.0` in `backend/app/config.py`) to keep outbound webhook attempts strictly within the 10-second SLA while leaving gateway margin.

---

## ENG-007: Demo Fault-Drill Control Discoverability Under Default-Collapsed State

- **Date:** 2026-11-28
- **Severity:** Low (UI / Discoverability)
- **Area:** `frontend/src/components/DemoFaultDrillBar.tsx`, `docs/specs/interactive-triage-workbench.md`
- **Status:** Resolved

### Symptom
`DemoFaultDrillBar` initializes with `isExpanded = false`, hiding the `ok` / `fail` / `timeout` simulator mode toggle buttons behind a secondary expand control. Operators opening `/admin` for the first time can overlook the browser-accessible fault-injection workflow unless they manually expand the header bar.

### Root Cause
Phase 2 (`P1-3`) prioritized vertical chrome compactness by collapsing the mode selector by default, trading off immediate single-click discoverability in `demo` mode.

### Resolution
`DemoFaultDrillBar` now renders inline `ok` / `fail` / `timeout` segmented buttons in the compact header row with `aria-pressed`, disabled-while-updating, and per-mode spinner feedback. The former switch cards became static explanatory notes behind a default-collapsed 「说明」 toggle (ADR-009 amendment). The persistent non-`ok` warning banner, one-click reset, `503` recovery semantics (GET clears the known mode; POST preserves it), and the `AUTH_MODE=enterprise` omission with zero `/receiver/mode` requests are unchanged.

### Verification
`pnpm test` (61 passed), `pnpm typecheck`, and `pnpm build` exited `0`. Live demo-mode browser verification on an isolated Compose stack confirmed inline switching to `fail` / `timeout`, the persistent banner with one-click reset, and error/retry recovery while `feishu-mock` was stopped; during a stalled switch all three inline buttons were disabled with one pending spinner while the prior `ok` selection stayed pressed. An enterprise-mocked page issued zero `/receiver/mode` requests (Playwright trace), while a demo reload issued one.

---

## ENG-008: Cold-Start Empty Admin Queue vs. Clean Acceptance Database Invariant

- **Date:** 2026-11-28
- **Severity:** Low (UX / Demo Ergonomics)
- **Area:** `frontend/src/components/AdminTicketTable.tsx`, `frontend/src/app/admin/page.tsx`
- **Status:** Resolved

### Symptom
On a fresh SQLite volume (`docker compose down -v && docker compose up`), `/admin` starts with zero tickets by design so acceptance ticket totals and `feishu-mock` `/messages` counts remain clean. Although `ENG-004` added an empty-database guidance card with links to `/` and `/admin/compare`, operators landing directly on `/admin` still need multiple page transitions before inspecting a live 5-step triage pipeline.

### Root Cause
Pre-seeding static tickets in SQLite violates the live-model analysis invariant (every ticket classification, tool trace, and notification outcome must originate from the configured OpenAI-compatible model and tool-calling loop, never static fixture rows).

### Resolution
The zero-ticket guidance card now offers an explicit 「运行 2 条真实模型示例（A1002 + A1001）」 action when `mode === "demo"`. It sequentially submits both sandbox scenarios through the real `POST /api/public/tickets` endpoint with a fresh `submission_id` per sample, shows live per-step progress, stops at the first failure with the real error detail, and always refreshes the list and KPIs afterward. Concurrent clicks are rejected, nothing runs on page load, and the control is absent in `enterprise` mode (ADR-010).

### Verification
`pnpm test` (7 new `demoSampleRunner` tests, 61 total), `pnpm typecheck`, and `pnpm build` exited `0`. A live clean-volume run produced `TKT-20261127-0001` (A1002, 高, 售后组, one `SENT` simulator alert) and `TKT-20261127-0002` (A1001, 中, 售后组, no alert) from real model calls (5049 tokens). A mocked `500` response surfaced the upstream detail, left A1001 pending, and kept the database at zero tickets; an ambiguous `502` transport outcome is reported as unconfirmed with a do-not-resubmit warning, and the page alert is dismissible. An enterprise-mocked empty `/admin` showed only the `/` link — no sample trigger, no `/admin/compare` link — and the page issued no intake request before the explicit click.

---

## ENG-009: Frozen-Lockfile Packaging Dependency and Release Metadata Completeness

- **Date:** 2026-11-28
- **Severity:** Medium (Release Engineering / Build Reproducibility)
- **Area:** `backend/Dockerfile`, `feishu-mock/Dockerfile`, `frontend/Dockerfile`, `README.md`, `.env.example`
- **Status:** Resolved

### Symptom
1. Service Dockerfiles enforce deterministic frozen installs (`uv sync --frozen` in `backend` and `feishu-mock`, `pnpm install --frozen-lockfile` in `frontend`). While `backend/uv.lock`, `feishu-mock/uv.lock`, and `frontend/pnpm-lock.yaml` are tracked on `main`, ad-hoc source exports or external workspace imports that strip lockfiles fail during `docker compose up --build`.
2. Root `README.md` omitted confirmed total development time, and `.env.example` lacked an explicit note to update `MODEL_NAME` alongside `MODEL_BASE_URL` when switching providers or host Ollama.

### Root Cause
No automated pre-package verification step validated required lockfiles, `.env.example` template keys, and excluded local/runtime artifacts prior to creating a delivery archive; release-closeout documentation left development time pending owner confirmation.

### Resolution
Recorded confirmed development time (6 hours) in `README.md` and added provider/Ollama `MODEL_NAME` alignment guidance in `.env.example`. Added the read-only `scripts/check_release_bundle.py` preflight: it requires the three frozen lockfiles to exist and be tracked, enforces the `.env.example` baseline keys with an empty `MODEL_API_KEY`, refuses tracked `.env` variants plus `local-only/` / `.playwright-cli/` artifacts, and fails on a dirty or untracked `frontend/tsconfig.tsbuildinfo`. Per-check `PASS`/`FAIL` lines make any failure actionable, and `docs/development.md` documents the preflight plus the clean `git archive` packaging command (ADR-010).

### Verification
`python3 scripts/check_release_bundle.py` reported all 8 checks passing with exit `0`. `python3 -m unittest discover -s scripts -v` ran 27 tests (`OK`), including 11 fixture-repository cases for missing/untracked lockfiles, missing or populated `.env.example` values, tracked secret/local artifacts, a dirty build-info file, and non-Git directories. The documented `git archive` command only packages committed content.

---

## ENG-010: Sandbox Fixture Realism and Shared Demo Quick-Fill Refresh

- **Date:** 2026-11-28
- **Severity:** Low (Demo Data / Sample Realism)
- **Area:** `backend/app/db.py`, `backend/tests/test_sandbox_fixtures.py`, `backend/tests/test_engine_and_admin.py`, `frontend/src/lib/demoPresets.ts`, `frontend/src/lib/demoPresets.test.ts`, `frontend/src/lib/demoSampleRunner.ts`, `frontend/src/components/CustomerSubmitForm.tsx`, `frontend/src/components/AdminTicketTable.tsx`, `frontend/src/components/CompareTickets.tsx`
- **Status:** Resolved

### Symptom
The sandbox dataset exposed only `A1001` (one CNY 199 success) and `A1002` (two CNY 299 successes). Every quick fill used the same `示例客户` / `demo@example.test` contact, the customer and admin entry points hardcoded different payment copy, and the four presets did not cover a body-only missing order, a multi-site technical outage, a new fulfillment state, or a failed-then-successful payment history.

### Root Cause
Fixtures and demo presets were originally sized for the two walkthrough anchors (ADR-010 context), and the preset definitions were duplicated inline in the customer form and the admin sample runner.

### Resolution
Seed 12 read-only sandbox orders and 15 payment rows idempotently with `INSERT OR IGNORE`, preserving `A1001`/`A1002`, the absent `A9999`, the three department mappings, and the enterprise ownership boundary. Each order uses one currency because `query_payment` sums successful amounts. The final seed facts are:

| Order | Status | Payments |
| --- | --- | --- |
| `A1001` | 已发货 | 1 success, CNY 199.00 |
| `A1002` | 待发货 | 2 successes, CNY 299.00 each |
| `A1003` | 已发货 | 1 success, CNY 459.00 |
| `A1004` | 待发货 | 1 success, CNY 129.00 |
| `A1005` | 已发货 | 1 success, CNY 689.00 |
| `A1006` | 已发货 | 1 success, CNY 259.00 |
| `A1007` | 待发货 | 1 success, CNY 328.00 |
| `A1008` | 已发货 | 1 success, USD 79.99 |
| `A1009` | 待发货 | 1 success, CAD 54.50 |
| `A1010` | 已发货 | 1 success, USD 120.00 |
| `A1011` | 已发货 | `FAILED` then `SUCCESS`, USD 69.99 |
| `A1012` | 待发货 | `FAILED` then `SUCCESS`, CNY 889.00 |

Replace the duplicate inline presets with one `demoPresets` module: five editable demo-only quick fills (bulk purchase, `A1002` duplicate, `A1001` single charge, body-only `A9999` logistics, multi-site checkout outage) using distinct fictional names and `@example.test` addresses. The admin empty-queue runner derives its A1002/A1001 payloads from the same presets, the payment writing hint is shared, successful progress reads `已受理 #<ticket_no>`, and the empty-state copy names the alert and result-visibility behavior. Quick fills remain one-click fill only; submission stays a separate explicit action.

### Verification
`backend/.venv/bin/pytest -q` (`130 passed`), `feishu-mock` (`17 passed`), `pnpm test` (`67 passed`), `pnpm typecheck`, `pnpm build`, `python3 -m unittest discover -s scripts -v` (`27 passed`), and `python3 scripts/check_release_bundle.py` (8/8) all exited `0`. A live clean-volume run on `deepseek-flash` verified repeat seeding (12 orders / 15 payments / 3 departments with zero tickets), the admin shortcut (A1002 high `SENT` + one alert, then A1001 medium `NONE`, progress `已受理 #…`), bulk purchase (low/support/no alert), body-only `A9999` (`BODY`, truthful `订单不存在`, medium/support/no alert), multi-site checkout 502 (high/tech/`SENT`, second alert), `A1004` (`待发货`), `A1011` (two attempts, one success, 69.99 USD, medium, no alert), and conflicting A1001/A1002 with an explicit A1001 confirmation (`CONFIRMED`, effective A1001, medium, no alert). Enterprise-mocked pages hid both demo entrances and issued no intake POST or `/receiver/mode` request.

---

## ENG-011: Unverified Payment and Shipment Claims Passing Factual Validation

- **Date:** 2026-11-28
- **Severity:** High (Reliability / Factual Accuracy)
- **Area:** `backend/app/ai/validator.py`, `backend/app/ai/analyzer.py`, `backend/tests/test_ai_analyzer.py`, `backend/tests/test_sse_reanalyze.py`
- **Status:** Resolved

### Symptom
Deterministic review showed that an `A1001` output asserting "three payments totaling CNY 999" (while the same run's `query_payment` returned one successful CNY 199 charge), or describing the shipped `A1001` as `待发货`, would pass validation. The contradiction was injected in focused validator and adapter tests; real live `deepseek-flash` runs did not spontaneously fabricate it. `validate_and_reconcile` rejected completed-refund claims and shipment claims without any order evidence, but never compared explicit payment counts/totals or shipment wording with same-run, same-order tool evidence. A rejected output also ended the run without giving the real model a chance to repair it.

### Root Cause
The validator had no deterministic extraction for explicit payment counts (`N笔/次`, Arabic or Chinese numerals) or total-worded amounts, and `_check_no_fabricated_shipment` only ran when order evidence was absent or missing, so verified status contradictions passed. `finalize_node` raised `AnalysisOutputError` directly, so the model never saw its concrete validation failure plus the evidence it had already fetched.

### Resolution
- `_check_payment_claims` rejects payment-count and total-amount assertions contradicted by `successful_payment_count` / `total_success_amount_cents`, while allowing customer-attributed reports, negated clauses, failed-to-successful record counts, and per-payment amounts distinct from the total. Counts with a `成功` qualifier must equal the successful-payment count. Chinese compound numerals such as `十一` are parsed, and malformed matched forms are rejected instead of skipped. Total amounts require a currency marker/unit, and the numeric span is matched atomically so `共 12 笔`/`共 12 个门店` cannot be read as an amount of `1`.
- `_check_shipment_claims` compares `已发货`/`待发货` with the verified same-order status and keeps the existing non-existent-order rejection.
- Attributed and negated claims are scoped per clause with independent-assertion markers (`实际`, `经核实`, adversatives, coordinators such as `且`/`并且`) so a later coordinated or factual clause is still checked.
- `LangGraphAnalyzerAdapter.finalize_node` catches the first `AnalysisOutputError`, appends one `HumanMessage` with the concrete issue and same-order `query_order`/`query_payment` evidence to the existing conversation, invokes the real model once without tools inside the remaining deadline, and revalidates. A second rejection uses the existing failure path; token usage and tool-call audit records are preserved, valid first outputs incur no extra model call, and transport errors are not swallowed or retried as output repair.

### Verification
RED: focused tests failed with `AnalysisOutputError not raised` for contradictory count/amount and shipment cases, and invalid output returned `succeeded=True` because no revision ran. GREEN: `backend/.venv/bin/python -m pytest -q` reported `136 passed`, including the non-monetary total (`共 12 个门店`, `共 12 笔订单`), compound-numeral (`十一笔`), `成功`-qualifier, and coordinated-clause (`未发现异常且…`) regressions. Live `deepseek-flash` runs kept A1001 at medium with two tool calls and A1002 high with two tool calls; an injected A1001 run asserting three payments totaling CNY 999 was corrected by the real default `ChatOpenAI` factory in three factory calls with one tool call, producing one successful CNY 199 payment within the 20-second deadline.
