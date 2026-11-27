# Frontend

Read the [root guidance](../AGENTS.md) and [MVP delivery specification](../docs/specs/mvp.md). This scope owns the Next.js App Router customer portal (`/`), admin workbench (`/admin`, `/admin/tickets/[ticket_no]`), staff sign-in (`/login`), mailbox verification (`/verify-email`), same-origin `/api/*` proxy rewrites (`next.config.mjs`), enterprise admin gate (`src/middleware.ts`), and order candidate parser (`src/lib/orderParser.ts`).

## Runtime and Boundaries

- Framework: Next.js `15.5.x` (`output: "standalone"`), React `19.1.0`, Tailwind CSS `3.4.17`, TypeScript, `pnpm@12.5.1`.
- Proxy: `/api/:path*` rewrites to `${BACKEND_INTERNAL_URL || "http://backend:8000"}/api/:path*` with `experimental.proxyTimeout: 65000`.
- Public customer views display only the 8 `PublicTicketView` fields (plus client-retained submitted email on the receipt). Never expose `MODEL_API_KEY`, internal AI analysis, or backend secrets in frontend assets.
- Staff auth mode and identity come from `GET /api/auth/session` via `AuthSessionProvider` / `useAuthSession`. Use it only for staff UI and the enterprise receipt notice; customer submit and lookup stay anonymous and must never be gated on a session or derive the email from one.
- Verification and resend tokens stay in the request body/query only. Never log them or persist them outside the tab.

## Enterprise Profile

- `src/middleware.ts` reads `AUTH_MODE` and `SESSION_COOKIE_NAME` (default `ai_ticket_session`) at request time. In `enterprise`, `/admin` and `/admin/:path*` without the session cookie redirect to `/login?next=<path>`; `demo` passes through. Verified with both `next start` and the standalone runner, so the values may be supplied at container start rather than build time.
- The middleware is an entry check only. Admin pages redirect to `/login?next=...` on API 401 and show a clear no-permission message on 403; the backend remains the authorization boundary.
- `/verify-email` posts only after the explicit confirm button and renders verified / already_verified / expired / invalid. Demo shows the disabled state.
- `/login` redirects an authenticated operator to `next` or `/admin`, other authenticated users to `next` or `/`, and shows `?error=signin_failed`.

## Implementation Pitfalls

- Declare `allowBuilds` in `pnpm-workspace.yaml` (not `ignoredBuiltDependencies` in `package.json`) and copy `pnpm-workspace.yaml` in `Dockerfile` before `pnpm install --frozen-lockfile` (`pnpm-workspace.yaml`, `Dockerfile`).
- Generate client-only identifiers (such as `submission_id` UUIDs) inside `useEffect` after mount rather than during initial render to prevent React SSR hydration mismatches (`src/components/CustomerSubmitForm.tsx`).
- Pages that read `useSearchParams` must wrap that content in `Suspense` for static prerendering (`src/app/login/page.tsx`, `src/app/verify-email/page.tsx`).

## Validation Commands

- Unit tests: `pnpm test` (runs the `node --test` file allowlist in `package.json`, covering the pure `src/lib/` helpers)
- Type check: `pnpm typecheck` (`tsc --noEmit`)
- Production build: `pnpm build` (`next build`)
