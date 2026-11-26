# AI_Ticket

AI-assisted ticket intake, triage, routing, and urgent notifications.

## Quickstart

1. Copy `.env.example` to `.env` and configure model credentials (such as `MODEL_API_KEY`; defaults target DeepSeek `deepseek-flash` and the internal `feishu-mock` webhook).
2. Build and start the core stack (`web`, `backend`, and `feishu-mock` bound to loopback):

```bash
docker compose up --build
```

Services exposed on loopback:
- Web UI and same-origin proxy: `http://127.0.0.1:3000`
- Backend API (debug): `http://127.0.0.1:8000`
- Feishu notification simulator: `http://127.0.0.1:9000`

### Observability Profile

To build the backend with optional OpenTelemetry/OpenInference instrumentation and launch Phoenix on `http://127.0.0.1:6006`:

```bash
BACKEND_BUILD_TARGET=observability ENABLE_TRACING=true OTEL_EXPORTER_OTLP_ENDPOINT=http://phoenix:6006/v1/traces docker compose --profile observability up --build -d
```

### Enterprise Pilot

Staff OIDC sign-in and customer mailbox verification are available as an optional profile;
the default demo above is unchanged. See [Enterprise access](docs/enterprise-access.md) for
OIDC client registration, staff group mapping, and verification mail settings. Start the
pilot with its separate `enterprise_ticket_data` volume:

```bash
docker compose -f docker-compose.yml -f docker-compose.enterprise.yml up --build
```

### Stopping the Stack

Stop containers while preserving the `ticket_data` SQLite volume (omit `-v`):

```bash
docker compose --profile observability down
```

## Documentation and Guides

- [Documentation](docs/README.md)
- [Development workflow](docs/development.md)
- [Project status](docs/status.md)
- [Frontend](frontend/AGENTS.md)
- [Backend](backend/AGENTS.md)
- [Notification simulator](feishu-mock/AGENTS.md)
