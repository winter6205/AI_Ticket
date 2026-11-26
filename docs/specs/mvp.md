# AI Ticket MVP delivery specification

## Objective and inherited decisions

Deliver one local workflow: a customer submits a problem, the backend records it, a real model checks sandbox facts and routes it, an administrator acts on it, and the customer looks up the published reply. The customer keeps the ticket number even if analysis or notification fails.

The [BRD](../requirements/AI_Ticket_System_BRD_v1.1.docx) defines routing, fixtures and UAT-01 through UAT-05. The [PRD](../requirements/AI_Ticket_System_PRD_v1.1.docx) defines fields, screens, TC-01 through TC-08 and their acceptance additions. [ADR-001 through ADR-007](../architecture/AI_Ticket_System_ADRs_v1.1.docx) govern deployment, execution and recovery. Those baselines remain normative. This spec resolves the implementation handoffs and names one evidence owner for each outcome.

**Changes agreed for delivery.** Use uv for both Python builds, pnpm for the Web build, pydantic-settings v2 for backend deployment inputs and DeepSeek's official V4.1 Flash endpoint by default. Include analysis status in the list filter. Only a receiver response that guarantees non-delivery justifies a failed attempt. Both clarifications apply to the PRD. See the [model identifier](https://api-docs.deepseek.com/api/list-models/) and [settings reference](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) (consulted 2026-11-26).

## Boundaries and ownership

| Owner | Ships | Consumer |
|---|---|---|
| A, backend | FastAPI HTTP contract, TicketEngine, SQLite volume contents, AnalyzerSeam with LangGraph, two sandbox tools, Feishu sender, backend image with optional instrumentation | Web, operators |
| B, Web and integration | Next.js customer and admin pages, same-origin proxy, independent FastAPI receiver, Compose, browser and deployment acceptance | Customers, demo administrators |
| Operator | Supplies model credentials and a compatible local model for compatibility acceptance, selects mock mode and checks the receiver before uncertain delivery is retried | Acceptance operator |

One trusted host, one backend process, one SQLite writer topology. Publish Web 3000, debug backend 8000 and mock 9000 on loopback. Remote demonstrations require a trusted entry point protecting admin pages and endpoints. Anonymous public access, real customer payment data, write tools, SSO, background workers and multi-host operation are outside this delivery. Confirm a change to these assumptions before extending deployment.

## Runtime and configuration contract

Each Python application has its own pyproject.toml, uv.lock and locked install. Pin the same supported Python minor in both images (use 3.12). Web commits its package-manager version and lockfile. Keep build contexts separate from the root .env. Compose passes the four integration variables and ANALYSIS_DEADLINE_SECONDS (optional, default 20) to backend only. Operators may add the latter to the root .env to override the default. On backend configuration changes, recreating that container must preserve the SQLite volume and the running receiver.

| Source | Consumer and meaning |
|---|---|
| MODEL_BASE_URL, MODEL_NAME, MODEL_API_KEY | Backend model adapter. Default official endpoint and deepseek-flash. Credentials come from the operator. Reachability is evaluated during analysis. A local compatible endpoint may use a nonsecret placeholder if its client requires a token. |
| FEISHU_WEBHOOK_URL | Backend sender, default http://feishu-mock:9000/webhook inside Compose. Persist only a credential-free destination identifier. |
| ANALYSIS_DEADLINE_SECONDS | Backend deployment setting in seconds, positive, default 20. HTTP proxy budget must exceed analysis plus delivery plus database and serialization overhead. Delivery has a 6-second end-to-end deadline. Clients make one attempt per requested call. |
| Business inputs | Version-controlled model price table with currency and units, department mappings and sandbox fixtures owned by backend. Seed idempotently. Enum values, permissible transitions and public field list live with their owning module. |

Construct BaseSettings once at backend startup. Validate shape and ranges there, pass each module its inputs, and keep tool policy and routing independent of process environment. Register known prices only with an attributable rate and unit. Unknown usage or unavailable pricing is NULL. Keep secrets out of logs, responses, stored exceptions, browser builds and traces. Backend health reports SQLite connectivity and configured model name without calling a model. Use ticket_data mounted at /app/data, enable WAL, foreign keys and 5000 ms busy timeout on connections, and finish abandoned-work recovery before serving requests.

## Shared HTTP interface

The PRD section 5 paths and status codes apply. JSON field names are snake_case, timestamps are ISO 8601 with offset, missing business values are null. Return a safe detail message for business errors and field-level details for input validation. Web branches on status and structured fields. Backend owns the FastAPI OpenAPI schema, including concrete response models and examples. B can start against the examples here. A publishes the complete response models, including the admin detail and filters, with the first public slice so both sessions can work independently on admin behavior.

| Operation | Contract |
|---|---|
| POST /api/public/tickets | Client UUID submission_id, customer_name, customer_email, description, optional order_id and confirmed_order_id. Trim, normalize and validate the PRD limits. Bind key and canonical fingerprint atomically. New submission 201, matching replay 200 original receipt, changed input under same key 409, invalid input 422. Persist the original public receipt values in the creation transaction so replay after a later edit can still return the original view. A replay may return while first analysis is in progress. |
| GET /api/public/tickets/lookup | ticket_no and normalized email must both match. Return the current public view or the same 404 for either mismatch. Both public endpoints serialize only the eight keys in the example below. Web displays the submitted email from its own form. |
| GET /api/admin/tickets | Optional status, priority, department_id, analysis_status and q filter items; search ticket number, customer name/email and description. Sort newest first. Return items and global kpi with total, pending, high_priority, total_tokens, estimated_cost (USD), and counts of runs with unknown usage or cost. Totals sum known values. |
| GET /api/admin/tickets/{ticket_no} and GET /api/admin/departments | Return current snapshot, order provenance, runs with nested tool calls, notification attempts and events; departments list exposes id, name and default_assignee. Unknown ticket returns 404. |
| PATCH /api/admin/tickets/{ticket_no} | Apply only supplied status, department_id, assignee_name or public_reply. Record changed fields and server actor. Return updated detail. Allow status corrections in either direction. Manual routing survives reanalysis; an edit does not resend alerts. |
| POST /api/admin/tickets/{ticket_no}/reanalyze | Create a new numbered run, return 200 detail even on analysis failure. Allow one active analysis per ticket; reject a competing reanalysis with 409. A failed run leaves the last successful snapshot intact. |
| POST /api/admin/tickets/{ticket_no}/notifications/retry | Return updated detail on an accepted attempt. Require current high priority; otherwise 400. Reject NONE/SENDING/SENT with 409. For UNKNOWN require confirm_unknown=true and expected_attempt_id for the current attempt; missing confirmation 400, stale attempt 409. |
| GET /api/health | Return health, database connectivity and model name. |

Example public creation body:

    {"submission_id":"2c551ea8-043c-4426-a029-70b31ee2f232","customer_name":"Lin","customer_email":"lin@example.test","description":"Please check order A1002. I was charged twice.","order_id":"A1002"}

Example public view (Chinese status labels follow the PRD):

    {"ticket_no":"TKT-20261126-0001","customer_name":"Lin","description":"Please check order A1002. I was charged twice.","order_id":"A1002","status":"待处理","public_reply":null,"created_at":"2026-11-26T09:00:00Z","updated_at":"2026-11-26T09:00:00Z"}

For the same ticket an admin detail includes ai_category, ai_priority, department_id, assignee_name, analysis_status, notification_status, analysis_runs, notification_attempts and ticket_events. For example a successful duplicate-charge investigation has ai_priority “高”, department_id “after_sales” and a query_payment entry under the successful run. A subsequent failed run changes analysis_status to FAILED and appends its error. The effective priority and successful evidence stay available.

## Processing contract

1. The form retains the same submission key and inputs on ambiguous transport failure and disables duplicate clicks. Each intentional fresh submission gets a new key. Show conflicting order candidates before submission. Normalize IDs and validate the selected candidate server-side. Keep submitted, resolved and actually queried IDs distinguishable. For the V1 sandbox, recognize body IDs as ASCII A followed by four digits, case-insensitive, with no adjacent ASCII letter or digit. Treat Chinese text and punctuation as delimiters. Include the trimmed, uppercased nonempty form field as a candidate and deduplicate in encounter order, field first. For example, field " a1001 " plus body "核对a1002，A1001" offers A1001 and A1002; "XA1002Z" adds no candidate. A single candidate resolves directly. Multiple candidates require an explicit selection; an absent selection leaves the conflict unresolved and a selection outside the set returns 422. An unresolved conflict asks for clarification at medium priority.
2. TicketEngine records the ticket, receipt and analysis identity before external work. Reserve run numbers transactionally. Keep transactions short. Bound synchronous model and tool work by the remaining wall-clock budget and ignore late results. On restart mark interrupted analysis FAILED and outstanding SENDING attempts UNKNOWN. No automatic replay.
3. Inside AnalyzerSeam use langchain-openai and a three-node LangGraph with recursion_limit=8, at most six tool requests per run including repeated calls. Reuse identical normalized results within that run. query_order and query_payment are parameterized read-only lookups for the server-resolved ID. Return sanitized denials for invalid requests. On exhaustion, timeout or infrastructure error retain partial calls and known usage. Keep framework types inside the adapter.
4. Generate prompt enum vocabulary from validation constants. Customer text is a user message. Accept bare JSON or one JSON fence and validate the four PRD result fields. Verify facts against same-run, same-order evidence. A duplicate-charge complaint requires two successful charges for high priority; missing evidence or one charge yields medium and manual verification. Widespread outage has its independent high-priority path. Reject invented facts and completed refunds. Use the BRD mappings for other, technical and payment cases. Real model success is required for the live acceptance cases.
5. Atomically publish successful analysis and claim first high-priority delivery only from NONE. Persist SENDING, attempt identity and a payload snapshot containing ticket number, summary, priority, department and assignee. Commit, POST once outside the transaction, finalize only that attempt. SENT is permanent. Proven non-delivery becomes FAILED. The configured built-in simulator destination (the exact Compose webhook URL above) guarantees non-delivery on its documented 500 response with code 500 and message "mock failure". Match destination and response together. Treat a generic 500 from any other receiver as ambiguous. Ambiguous response, timeout or interrupted send becomes UNKNOWN. Manual retry snapshots current routing. Backend owns the transitions; backend/app/channels/feishu.py implements the wire exchange.
6. Compose runs the receiver independently. POST /mode selects ok, fail or timeout (invalid mode 422). POST /webhook accepts the PRD Feishu text envelope. In ok mode store once and return code 0; fail returns the documented 500 rejection and stores nothing; timeout stores immediately then responds after 30 seconds. GET /messages returns mode, count and received entries. Receiver history lasts for the lifetime of its process.
7. Web provides the customer receipt, copy action and lookup at /, admin filters and KPIs at /admin, and audit history, reassignment, status, public reply, reanalysis and eligible retry at /admin/tickets/[ticket_no]. For UNKNOWN instruct the operator to check the receiver; send the confirmed attempt identity only after that check. Backend enforces all state checks regardless of button state.

## Success criteria and evidence ownership

| ID | Owner and observable acceptance |
|---|---|
| M1 | A exercises public HTTP with temporary SQLite. Invalid input 422; same-key parallel submissions produce one ticket and one analysis; changed fingerprint 409; intentional same-content submissions get distinct tickets. Read after reopening returns only public fields; wrong credentials 404. |
| M2 | A exercises TicketEngine with deterministic adapters. Model failure preserves receipt and partial trace, successful reanalysis creates the next run, later failure preserves effective snapshot, independent manual routing survives. Query fixtures A1001/A1002/A9999 and wrong-order evidence yield the BRD outcomes. Unavailable usage and cost remain identifiable. |
| M3 | A exercises raced claims, writes a separate ticket during a blocked send, interrupts after claim and starts backend recovery. Exactly one POST per claim, confirmed delivery stays terminal, stale confirmation cannot resend, abandoned claim is UNKNOWN and interrupted analysis FAILED before traffic. |
| M4 | B drives BRD UAT-01 through UAT-05 on the assembled system via port 3000. Use real DeepSeek and the independent receiver: check ordinary inquiry, both payment cases, model outage and recovery, reassignment/public reply and lookup. Discard a create response and recover with the retained key. Observe gateway count deltas in ok/fail/timeout, including an UNKNOWN delivered before timeout. A slow valid request completes through the proxy. |
| M5 | B starts the three core containers via docker compose up --build with loopback bindings. A backend-only model configuration change preserves mock history. Compose down/up without volume deletion preserves ticket, run, attempts, events and public reply. Model credentials are absent from frontend assets and sanitized error/telemetry output. |
| M6 | A supplies a backend build with optional OTel/OpenInference; B enables the observability profile and observes one sanitized LangGraph trace in local Phoenix on loopback 6006. Default image excludes the instrumentation. Export failure leaves ticket processing usable. In the same integration environment switch to a tool-capable host Ollama model via host.docker.internal and demonstrate actual tool call plus validated result. Record model IDs and which run supplied each piece of evidence. |

PRD TC-01–03 map to M3, TC-04/07/08 to M2 and TC-05/06 to M1. B records user-visible results in M4–M6; deterministic state and concurrency coverage belongs to A. An existing result for the same input, behavior and build satisfies any overlapping criterion. Status records the observed commands, build and outstanding gaps. Local fixtures and deterministic adapters support development without credentials; live model and receiver results are required to close their respective acceptance items.

## Open questions and handoff

No unresolved design decision blocks either stream. Access to a funded DeepSeek key and a tool-capable Ollama model are execution prerequisites for M4/M6. Record missing access against those checks and keep them open until observed. A publishes the schema and runnable image to B when public creation and lookup work. B owns final integration and status. Both sessions use this tracked contract; local plans carry sequencing only.

### Design review

| Dimension | Verdict | Basis |
|---|---|---|
| Responsibilities and dependencies | Yes | A owns state and the wire contract; B owns Web, receiver and integration. |
| Inputs and tests | Yes | The order candidate example can be implemented in both languages. The public HTTP table and M1–M6 define observable outcomes. |
| Failures and partial effects | Yes | Receipt replay, run recovery, durable claims and receiver-specific rejection semantics cover ambiguous transport. |
| Simplicity and caller burden | Yes | One settings entry point, one workflow owner and one Feishu adapter keep state rules local. |
| Scope and migration | Yes | Three core containers on one host; the existing skeleton has no runtime data to migrate. |

The design review passed. Runtime acceptance is pending implementation.
