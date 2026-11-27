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
