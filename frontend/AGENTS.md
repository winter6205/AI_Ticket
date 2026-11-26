# Frontend

Read the [root guidance](../AGENTS.md) and [MVP delivery specification](../docs/specs/mvp.md). This scope owns the Next.js App Router customer portal (`/`), admin workbench (`/admin`, `/admin/tickets/[ticket_no]`), same-origin `/api/*` proxy rewrites (`next.config.mjs`), and order candidate parser (`src/lib/orderParser.ts`).

## Runtime and Boundaries

- Framework: Next.js `15.5.x` (`output: "standalone"`), React `19.1.0`, Tailwind CSS `3.4.17`, TypeScript, `pnpm@12.5.1`.
- Proxy: `/api/:path*` rewrites to `${BACKEND_INTERNAL_URL || "http://backend:8000"}/api/:path*` with `experimental.proxyTimeout: 65000`.
- Public customer views display only the 8 `PublicTicketView` fields (plus client-retained submitted email on the receipt). Never expose `MODEL_API_KEY`, internal AI analysis, or backend secrets in frontend assets.

## Implementation Pitfalls

- Declare `allowBuilds` in `pnpm-workspace.yaml` (not `ignoredBuiltDependencies` in `package.json`) and copy `pnpm-workspace.yaml` in `Dockerfile` before `pnpm install --frozen-lockfile` (`pnpm-workspace.yaml`, `Dockerfile`).
- Generate client-only identifiers (such as `submission_id` UUIDs) inside `useEffect` after mount rather than during initial render to prevent React SSR hydration mismatches (`src/components/CustomerSubmitForm.tsx`).

## Validation Commands

- Unit tests: `pnpm test` (runs `node --test src/lib/orderParser.test.ts`)
- Type check: `pnpm typecheck` (`tsc --noEmit`)
- Production build: `pnpm build` (`next build`)
