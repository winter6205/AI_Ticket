# AI Ticket

AI Ticket is a single-host support workbench. A customer submits a request and receives a ticket number. The system checks order and payment evidence, routes the ticket to a department, and alerts staff when the case is urgent. An operator reviews the evidence, publishes a reply, and updates the status. The customer can look up both from the same portal.

The demo uses read-only sandbox data: 12 orders across CNY, USD, and CAD, including shipped and awaiting-shipment fulfillments, failed-then-successful payment histories, and the missing `A9999` case. Order A1002 has two successful ¥299 charges and qualifies for an urgent after-sales alert. A1001 has one successful ¥199 charge and stays at medium priority for manual verification when the customer reports a duplicate charge.

## How it works

1. **Intake.** Next.js collects the request. FastAPI persists an idempotent receipt in SQLite before calling the model.
2. **Triage.** An OpenAI-compatible model runs inside a LangGraph workflow. The read-only `query_order` and `query_payment` tools verify the resolved order. The backend validates the model's claims before applying priority and department routing.
3. **Delivery.** A high-priority ticket moves from `NONE` to `SENDING`, then to `SENT`, `FAILED`, or `UNKNOWN`. Confirmed delivery (`SENT`) is terminal. Proven rejection (`FAILED`) allows a manual retry. Ambiguous delivery (`UNKNOWN`) requires the operator to check the receiver and explicitly confirm before retrying. On startup an interrupted send becomes `UNKNOWN`.
4. **Disposition.** The workbench displays the triage pipeline, tool evidence, delivery attempts, and audit history. Operators can stream a new analysis over SSE, review the suggested reply, and publish a customer-facing update.

See the [architecture decisions](docs/architecture/AI_Ticket_System_ADRs_v1.1.md) and [workbench specification](docs/specs/interactive-triage-workbench.md).

## Quickstart

Install Docker with Compose v2, then create the local environment file from the repository root.

```bash
cp .env.example .env
```

| Setting | Value |
| --- | --- |
| `MODEL_BASE_URL` | `https://api.deepseek.com` for DeepSeek, or the base URL of a tool-capable OpenAI-compatible provider |
| `MODEL_API_KEY` | Set your provider key in the local `.env` |
| `MODEL_NAME` | `deepseek-flash` for the verified DeepSeek workflow |
| `FEISHU_WEBHOOK_URL` | `http://feishu-mock:9000/webhook` for the local simulator |
| `ANALYSIS_DEADLINE_SECONDS` | Optional analysis budget, 20 seconds by default |
| `NOTIFICATION_DEADLINE_SECONDS` | Optional webhook budget, 6.0 seconds by default and at most 10 seconds |

```bash
docker compose up --build
```

End-to-end model runs were verified with DeepSeek `deepseek-flash` over its OpenAI-compatible API. The backend container maps `host.docker.internal` to the host gateway for local model runtimes. For a host Ollama server, use `http://host.docker.internal:11434/v1` and a tool-capable model. Live host Ollama compatibility remains unverified.

| Entry point | Purpose |
| --- | --- |
| [Customer portal](http://127.0.0.1:3000/) | Submit a ticket and look it up |
| [Admin workbench](http://127.0.0.1:3000/admin) | Review, route, and resolve tickets |
| [Demo comparison](http://127.0.0.1:3000/admin/compare) | Compare A1002 and A1001 using sandbox payment evidence |
| [Backend debug](http://127.0.0.1:8000) | FastAPI service, with the API explorer at [`/docs`](http://127.0.0.1:8000/docs) |
| [Feishu simulator](http://127.0.0.1:9000) | Receive alerts with `POST /webhook`, inspect them with `GET /messages`, and set `ok`, `fail`, or `timeout` with `POST /mode` |

In the customer portal, open **查询工单进度** and enter the receipt's `ticket_no` and the submitted email. A wrong email returns HTTP 404. The public response exposes exactly eight fields: `ticket_no`, `customer_name`, `description`, `order_id`, `status`, `public_reply`, `created_at`, and `updated_at`. AI results and internal traces are visible in the workbench.

```bash
# Restart with the existing SQLite data
docker compose down && docker compose up

# Delete ticket_data and start with empty tickets and fresh sandbox fixtures
docker compose down -v && docker compose up --build
```

The `ticket_data` volume stores tickets, analysis, and delivery history. Restarting the Feishu simulator clears its in-memory `/messages` inbox and resets its mode to `ok`. If base-image pulls time out against `registry-1.docker.io`, configure a trusted Docker Hub registry mirror in the Docker daemon settings.

## Automated verification

Coverage includes terminal delivery locking, failed-delivery retries, uncertain-delivery confirmation and crash recovery, read-only evidence and refund/shipment guardrails, the public field allowlist and idempotent submission, and incremental SSE with disconnect-safe persistence.

Run each command from the directory listed.

| Directory | Command | Verified baseline |
| --- | --- | --- |
| `backend/` | `uv run --python 3.12 pytest -v` | 130 passed |
| `feishu-mock/` | `uv run --python 3.12 pytest -v` | 17 passed |
| `frontend/` | `pnpm test && pnpm typecheck && pnpm build` | 67 passed, type check and standalone build passed |
| Repository root | `python3 -m unittest discover -s scripts -v` | 27 passed |
| Repository root | `python3 scripts/check_release_bundle.py` | 8 checks passed |

## Engineering summary

Total actual development time was approximately 6 hours. Release improvements cover clause-scoped refund claim validation, sanitized model diagnostics, incremental SSE through the standalone Next.js proxy, and processing that persists results after browser disconnects. See the [engineering issue log](docs/logs/engineering-issues.md) and [project status](docs/status.md).

Open verification items include a live host Ollama run and live OIDC and SMTP integration for the optional enterprise pilot.

## Optional extensions

- **Observability.** The [observability profile](docs/development.md#root-docker-compose) enables Phoenix and OpenTelemetry traces with `--profile observability`.
- **Enterprise access.** Use `docker-compose.enterprise.yml` with the base Compose file for OIDC, mailbox verification, and strict sandbox order access. See the [enterprise setup guide](docs/enterprise-access.md).
