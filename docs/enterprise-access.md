# Enterprise Access (Pilot)

The enterprise profile adds staff OIDC sign-in, role enforcement, and customer mailbox
verification to the existing anonymous ticket flow. The default demo profile is unchanged.
The [MVP specification](specs/mvp.md) remains the product contract; architecture decisions
are recorded in the [ADRs](architecture/AI_Ticket_System_ADRs_v1.1.docx).

## Profiles and Storage

- `AUTH_MODE=demo` (default): anonymous admin, no OIDC, no verification mail.
- `AUTH_MODE=enterprise`: staff sign-in and admin authorization are enforced; customers
  remain anonymous on the public endpoints.

Both profiles expose `GET /api/config`, which returns only `{"auth_mode": "demo" |
"enterprise"}`. Customer pages use it to render profile-specific guidance without touching
the staff session or its cookie.

Run the enterprise pilot with the dedicated volume override:

```bash
docker compose -f docker-compose.yml -f docker-compose.enterprise.yml up --build
```

The override mounts `enterprise_ticket_data` at the backend `/app/data` path instead of the
demo `ticket_data` volume. Core services keep their loopback bindings (`web` 3000, `backend`
8000, `feishu-mock` 9000). `docker compose down` preserves both volumes; do not pass `-v`
for the enterprise stack.

Each SQLite database records its deployment profile. Demo mode refuses to open an
enterprise-marked database at startup, so anonymous demo access can never serve enterprise
data. Enterprise mode opening a populated demo database upgrades the marker in a
transaction and preserves existing tickets, runs, and events.

## Staff Sign-In

Register a confidential OIDC web client with the organization's issuer. The redirect URI is
fixed and must match exactly:

```
${PUBLIC_ORIGIN}/api/auth/callback
```

No wildcard redirect. One issuer is used for staff authentication only. The backend uses
the authorization-code flow with PKCE S256, state, and nonce, discovers endpoints from
`${OIDC_ISSUER}/.well-known/openid-configuration`, and validates token signature, issuer,
audience, and lifetime server-side. Staff identity is the issuer plus subject; tokens stay
in the backend.

Required enterprise settings: `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`,
`PUBLIC_ORIGIN`, `SESSION_SECRET` (at least 32 characters), and `OIDC_STAFF_GROUP`.
Incomplete enterprise settings stop startup. `OIDC_SCOPES` defaults to
`openid email profile` and must include `openid`. `SANDBOX_ORDER_OWNERS` is optional and
supplies the fixture ownership grants described under [Sandbox Order Ownership](#sandbox-order-ownership).

Group mapping: a user whose `OIDC_STAFF_GROUPS_CLAIM` claim (default `groups`) contains
`OIDC_STAFF_GROUP` becomes an operator. Other signed-in users get the customer role. Admin
APIs return 401 without a session and 403 for non-operators; direct backend calls apply the
same rule.

Sessions are opaque random tokens stored server-side in SQLite as SHA-256 hashes. The cookie
named by `SESSION_COOKIE_NAME` (default `ai_ticket_session`) is HttpOnly, SameSite=Lax,
path `/`, and Secure per `SESSION_COOKIE_SECURE`. Logout deletes the server-side session.
Keep `SESSION_COOKIE_SECURE=true` for any HTTPS pilot; set it to `false` only for loopback
HTTP testing.

The OIDC library is Authlib (1.9.x at the time of writing, consulted 2026-11-27; BSD-3-Clause;
source <https://github.com/authlib/authlib>, documentation <https://docs.authlib.org/>).
Authlib's Starlette integration keeps transient OAuth state, nonce, and code verifier in a
signed Starlette session cookie, which requires `itsdangerous` (2.2.0 at the time of writing,
consulted 2026-11-27; BSD-3-Clause; <https://itsdangerous.palletsprojects.com/>). The
application session itself stays server-side; the signed cookie carries only login state.

## Customer Mailbox Verification

Customer submission and lookup stay public and identity-free, and the eight-field receipt
is unchanged. A typed address, a successful lookup, and a staff sign-in are never ownership
proof.

In enterprise mode a new ticket persists with no verified owner and a one-time, time-limited
link is sent to the submitted normalized address. Confirming the link binds that address to
the ticket and records an audit event; confirmation never starts an analysis run. Replaying
a submission key never resends a message. A resend endpoint rotates the token under a
cooldown, invalidating the previous link. The link uses
`${PUBLIC_ORIGIN}/verify-email?token=<token>`; only the token hash is stored.

- `EMAIL_VERIFICATION_TTL_SECONDS` (default 86400): link lifetime.
- `EMAIL_VERIFICATION_RESEND_SECONDS` (default 60): resend cooldown.

Verification mail delivery is selected by `VERIFICATION_MAIL_MODE`:

- `outbox` (default, local sandbox only): appends one JSON object per line
  (`to`, `subject`, `body`, `created_at`) to `VERIFICATION_OUTBOX_PATH`, default
  `<database directory>/verification_outbox.jsonl` (Compose resolves this to
  `/app/data/verification_outbox.jsonl` on the backend volume). The file is created with
  mode 0600.
  The operator reads the link from this file; never serve it over HTTP or copy it off the
  host. This mode is not a production delivery path.
- `smtp`: one attempt through the standard library with `SMTP_TIMEOUT_SECONDS` (default 10).
  Requires `SMTP_HOST` and `SMTP_FROM`; `SMTP_PORT` defaults to 587 with STARTTLS
  (`SMTP_STARTTLS=true`); `SMTP_USERNAME` and `SMTP_PASSWORD` are optional.

A send failure never fails ticket creation; the failure is recorded without the token.
Raw verification tokens, verification URLs, OIDC tokens, session tokens, and SMTP
credentials must not appear in logs, events, traces, or model input.

## Sandbox Order Ownership

Strict order and payment reads authorize against a persisted owner mapping. Configure it
with `SANDBOX_ORDER_OWNERS`, a JSON object from sandbox fixture order ID to the pilot
mailbox that owns it:

```json
{"A1001": "buyer@example.com", "A1002": "buyer2@example.com"}
```

Enterprise startup validates every entry against the seeded sandbox orders, rejects
unknown IDs or invalid mailboxes, and replaces the stored grants, so removing an entry
revokes it on restart. An empty mapping is valid and denies every strict order and payment
read. The tool policy compares the ticket's persisted verified mailbox with the mapping
for the resolved order; an absent grant, a foreign mailbox, or a conflicting requested
order returns the same sanitized denial with no order or payment facts. The operator who
triggers reanalysis is the audit actor only and never grants order access. Use synthetic
fixture addresses, never real customer data.

## Security Notes

- Terminate TLS at a trusted entry in front of `web`, and expose only that HTTPS entry to
  pilot users. Keep the Compose bindings loopback-only; do not expose ports 3000, 8000, or
  9000 directly.
- `PUBLIC_ORIGIN` is an explicit setting used for redirects, verification links, and
  same-origin checks. Never derive it from proxy headers.
- Cookie-authenticated mutations (admin update, reanalyze, notification retry, logout)
  require a same-origin `Origin` or `Referer`; cross-origin requests are rejected.
- Restrict access to the SQLite database and the outbox file. Rotate `SESSION_SECRET` to
  invalidate all staff sessions; sessions also expire server-side.

## Current Limitation

The strict order and payment ownership policy is integrated in this branch: enterprise
creation requests enforcement with no verified owner, an operator reanalysis supplies the
ticket's stored verified mailbox, and the Plan B tool policy denies every strict read until
an owner match exists. Local deterministic evidence uses a signed test issuer, an
OpenAI-compatible stub model, and the outbox mailer. A live pilot still requires the
organization's issuer client registration, the trusted HTTPS entry, real SMTP delivery, and
a tool-capable model endpoint; record a sanitized acceptance run before onboarding users.
