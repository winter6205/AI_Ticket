# Plan B — Enforce order ownership in sandbox analysis

## Delivery boundary

Within the same enterprise access milestone as [Plan A](v2-identity-and-ticket-access.md), make both existing read-only tools expose facts only for the resolved order owned by the verified ticket submitter. This delivers the strict policy anticipated by ADR-003 on the SQLite fixtures required by PRD v1.1 sections 3.3 and 6.2. The BRD section 8 roadmap supplies the V2 rationale. ERP, payment-center connections and reminders have no acceptance items in this plan.

## Parallel ownership and contract

Start immediately in a separate worktree. Own backend/app/seams.py, the analyzer and tools under backend/app/ai, the sandbox ownership module and related tests. A owns the engine, global db initializer, config, HTTP and frontend. Both sessions may read all files. A integrates the branches. The canonical field definitions, defaults and startup call are in Plan A's “Parallel handoff and integration” section. Publish the additive AnalysisRequest fields first and send A the commit reference. Use constructed AnalysisRequest inputs and temporary SQLite for the rest of B; no OIDC tenant or A branch is required.

### B1 [implementation] — Authorize a sandbox order read

**Inherits** ADR-003, server-provided execution context and policy enforcement before a read. **Surface** AnalysisRequest, analyzer, ToolExecutionContext, ToolPolicy and SQLite sandbox. Add the two defaulted fields agreed with A. Carry the request's resolved order and trusted mailbox into the per-run context. Add an order-to-normalized-mailbox mapping keyed by the existing mock order ID. Implement the agreed initialize function with parameterized operations in the caller's transaction. Reconcile the configured fixture mapping on startup, including removed mappings. Preserve ticket data. Reject unknown fixture IDs or invalid mapping values with a useful configuration error.

**Acceptance** Run the normal analyzer tool path against a temporary database. A matching strict-mode request reads its own resolved order. An absent claim, absent mapping, missing order, conflicting ID or foreign owner yields the same sanitized denial without order facts. A free-text customer email cannot substitute for verified_owner_email. Repeat startup and remove one grant: the removed grant no longer authorizes a new run. Demo requests retain their existing fixture behavior.

### B2 [implementation] — Enforce the same boundary for payment evidence

**Depends on** B1. **Inherits** the MVP same-run, same-order evidence rule, remaining deadline, audit and six-call budget. **Surface** RunToolExecutor, analyzer and validation. Apply the same policy before payment reads and cache reuse. Keep model-visible tool signatures stable. The identity of the operator requesting a rerun never grants tool access.

**Acceptance** An owned two-charge fixture supports the existing high-priority duplicate-charge result. With the same complaint and a foreign order, both tools reveal no payment facts, the result requests manual verification, and the duplicate-charge path cannot trigger a high-priority alert. Exercise a missing strict context and a failed database read: the former is a policy denial, the latter follows the failed-analysis path and preserves completed evidence. Check the tool output that feeds the model and persisted tool records for the absence of foreign facts. Existing independent outage prioritization remains valid.

## Evidence and handoff

Use the existing analyzer pytest suite plus focused cases for the mapping and strict reads, following the [project commands](../docs/development.md). Report the candidate commit, tested cases and any unresolved result to A. A owns the integrated browser exercise and confirms both initial submission and operator reanalysis use the stored owner. B requires no live model or remote order data to establish the deterministic policy.

## Design assessment

The tool boundary owns authorization, while TicketEngine supplies provenance. One SQLite mapping supports both reads. The common denial prevents an existence signal, database failure preserves failure semantics, and the defaulted request fields preserve existing demo callers.
