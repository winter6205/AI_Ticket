# Backend

Read the [root guidance](../AGENTS.md) and [architecture decisions](../docs/architecture/AI_Ticket_System_ADRs_v1.1.docx). This scope owns the ticket API, SQLite persistence, model and tool integration, routing, and notification attempts.

## Entry points

- API server: `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- Dependency lock: `uv lock`
- Test suite: `uv run pytest`

## Boundaries

- `app/engine.py` (`TicketEngine`) owns all ticket, analysis run, notification claim, and audit state transitions using short `BEGIN IMMEDIATE` SQLite WAL transactions.
- `app/seams.py` defines `AnalyzerSeam`, `NotifierSeam`, and `MailerSeam`; framework types stay inside `app/ai/` and transport details stay inside `app/channels/`.
- `app/auth.py`, `app/auth_sessions.py`, and `app/identity.py` own enterprise staff OIDC sign-in, opaque server-side sessions, and role mapping. `app/verification.py` owns one-time verification token lifecycle, and `app/channels/mail.py` owns outbox/SMTP delivery.
- `app/channels/feishu.py` enforces `retries=0` and distinguishes `SENT`, trusted mock `FAILED`, and ambiguous `UNKNOWN`.
- `app/telemetry.py` is optional; default image builds exclude OTel/OpenInference dependencies.

## Implementation Pitfalls

- Validate customer emails with `email_validator.validate_email(..., check_deliverability=False, test_environment=True)` rather than Pydantic's default `EmailStr` so RFC 2606 `.test` fixture addresses pass syntax validation (`app/emails.py`, `docs/specs/mvp.md`).
