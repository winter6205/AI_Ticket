# Project Status

The goal is a single-host ticket workflow with AI triage, read-only order verification, department routing, and urgent alerts. Core requirements, specifications, architecture decisions, and issue logs are linked from the [documentation index](README.md).

## Current Baseline (`main`)

All MVP, enterprise pilot, walkthrough runner, Phase 1 (P0) interactive triage UI, Phase 2 (P1) live SSE reanalysis & demo fault-drill controls, and pre-release validator/UX polish increments are integrated on `main`.

- **Phase 1 (P0 — Completed):** Guided customer intake, 3-stage customer lookup progress, `/admin` queue tabs and business-language filters, shared 5-step causal AI triage pipeline (`AiTriagePipeline`), AI-draft reply handoff, auto-loaded demo simulated Feishu alert card, unified collapsible tabbed technical trace drawer, and upgraded `/admin/compare` ([plans/p0-interactive-triage-ui.md](../plans/p0-interactive-triage-ui.md)).
- **Phase 2 (P1 — Completed):** Additive `POST /api/admin/tickets/{ticket_no}/reanalyze/stream` SSE endpoint with synchronous `404`/`409` reservation and disconnect-safe SQLite persistence, dedicated unbuffered Next.js streaming Route Handler, live incremental 5-step pipeline updates, and demo-only `feishu-mock` mode proxy (`ok`/`fail`/`timeout`, strictly `404` in `enterprise` mode, `422` on invalid mode) with persistent non-`ok` warning banner ([plans/p1-live-stream-and-fault-controls.md](../plans/p1-live-stream-and-fault-controls.md), ADR-009).
- **Pre-Release Polish (Completed):** Clause-scoped refund-claim negation validation (`ENG-001`), bounded sanitized diagnostic snippets and failure warning logs (`ENG-002`), `/admin` cold-start empty-database guidance, audit event Chinese label mappings (`NOTIFICATION_RETRY_REQUESTED`, `ANALYSIS_REQUESTED`), public receipt/lookup unique body-order display, and intake writing-hint disambiguation ([docs/logs/engineering-issues.md](logs/engineering-issues.md)).
- **Phase 3 (P2 — Verified):** Rewrote the root [README](../README.md), verified the live workflow from a new SQLite volume, and recorded a 2:47 product demo delivered locally as `AI_Ticket-Product-Demo.mp4`. See the [closeout handoff](../plans/p3-release-closeout-handoff.md) for the acceptance scope.

## Deterministic Test Suites (Latest Verified Baseline)

All deterministic suites pass with zero external network dependencies (**211 total tests passed**):

- **`backend/` (`uv run --python 3.12 pytest -v` / `.venv/bin/pytest -v`):** **124 passed** — covers public submission idempotency, order extraction, 8-field `PublicTicketView` lookup isolation, LangGraph orchestration, read-only `query_order`/`query_payment` tools, clause-scoped refund & shipment guardrails, diagnostic redaction, `TicketEngine` short SQLite WAL transactions, additive SSE streaming (`401`/`403`/`404`/`409`, disconnect safety), Feishu notification three-outcome state machine (`SENT`/`FAILED`/`UNKNOWN` + startup crash recovery), and enterprise OIDC/mailbox verification/strict ownership suites.
- **`feishu-mock/` (`uv run --python 3.12 pytest -v`):** **17 passed** — covers `ok`/`fail`/`timeout` simulator modes, concurrent non-blocking message history, and `422` payload validation.
- **`frontend/` (`pnpm test && pnpm typecheck && pnpm build`):** **54 passed**, 0 TypeScript errors, production Next.js standalone build succeeded — covers order parser & public order display, event label formatting, navigation, walkthrough helpers, demo receiver & simulator mode proxy gating (`404`/`422`/`503`), admin queue filtering, 5-step triage pipeline builder, and chunked SSE stream parsing/reduction.
- **`scripts/` (`python3 -m unittest discover -s scripts -v`):** **16 passed** — covers isolated Compose acceptance runner (`scripts/docker-compose.walkthrough.yml`), port conflict checks, reanalysis assertions, and cleanup restoration.

## Live Integration Summary

- **Phase 3 clean-volume run (2026-11-27, `deepseek-flash`):** An isolated Compose project booted with zero tickets, three departments, and sandbox orders A1001 and A1002. A1002 succeeded on its first run with two ¥299 charges, high priority, after-sales routing, and one simulator receipt. A1001 returned one ¥199 charge and a medium-priority manual check. Bulk purchasing routed to customer service at low priority, and A9999 returned explicit missing-order evidence. The browser received six SSE chunks over 3.5 seconds and the original delivery attempt remained terminal. The fault drill verified rejection and manual retry, as well as a timeout with an existing simulator receipt. The customer received the updated public reply and status through the eight-field lookup. A mismatched email returned HTTP 404. A volume-preserving restart retained two analysis runs, one delivery attempt, seven audit events, the public reply, and the status. The simulator restarted in `ok` mode with an empty inbox.
- **Core Stack & Acceptance (`docker compose up --build`, DeepSeek `deepseek-flash`):** End-to-end verification covers ordinary inquiry (low / customer service / no alert), `A1002` duplicate charge (high / after-sales / 1 alert) vs `A1001` single charge (medium / no alert / manual verification), model outage & recovery reanalysis, notification `SENT` lock / `fail` -> retry / `timeout` -> `UNKNOWN` (6.0s timeout <= 10s SLA), persistence across `docker compose down` + `up` (without `-v`), wrong-email lookup rejection, loopback-only port bindings (`127.0.0.1:3000/8000/9000`), and optional observability profile (`phoenix` on `127.0.0.1:6006`).
- **Enterprise Profile (`docker-compose.enterprise.yml`):** Verified locally with signed OIDC stub, outbox mailer, strict order ownership denial before mailbox confirmation, staff `issuer#subject` audit actors, and `404` gating on demo-only receiver/compare/simulator routes. Real pilot deployment requires live OIDC client registration, HTTPS `PUBLIC_ORIGIN`, SMTP relay (`MAIL_TRANSPORT=smtp`), and populated `SANDBOX_ORDER_OWNERS`.

## Open Gaps & Pending Release Items

- **Host Ollama compatibility:** Live end-to-end validation against a tool-capable local Ollama server (`http://host.docker.internal:11434/v1`) remains unverified; live verification used DeepSeek (`deepseek-flash`).
- **Engineering summary:** The project owner's confirmed total development time is pending.
