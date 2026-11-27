# Product walkthrough verification

Basis: `plans/product-walkthrough-web.md`, `plans/product-walkthrough-acceptance.md`, and `docs/specs/product-walkthrough.md`. Product candidate: baseline `c016332`, repaired code `9dbf44b`. Instructions: root and frontend AGENTS.md, development workflow, architecture and reference rules. Documentation additions after this candidate do not alter runtime behavior.

| Outcome | Evidence and current status |
| --- | --- |
| W1 editable intake, role navigation, same receipt, public boundary | Live browser scripts `/tmp/walkthrough-browser.js` and `/tmp/walkthrough-continue.js`; issued 0001, operator reply retrieved by ticket/email. Runtime profile gates use existing auth session. Enterprise direct routes checked separately. |
| W2 effective facts, failed later analysis, missing facts, unrelated receiver, UNKNOWN, unavailable receiver | `frontend/src/lib/walkthrough.test.ts` and `receiver.test.ts`; frontend total 16 passing tests. Focused browser fixture outputs `/tmp/walkthrough-unknown-output.txt`, `/tmp/walkthrough-missing-facts-output.txt`, `/tmp/walkthrough-analysis-error-output.txt`. These injected edge cases are not live-model observations. |
| W3 two intentional submissions, partial failure, public loop | Live browser tickets 0004/0005: 29900 cents twice/high/1 receipt versus 19900 once/medium/0 receipts. Second create injected 503 retained first receipt; retry succeeded. Initial independent model failures 0001/0002 remain recorded. Raw details `/tmp/walkthrough-ticket-0004.json` and `-0005.json`; browser observations `/tmp/walkthrough-browser-evidence.txt`. |
| R1 five cases and expected versus observed reporting | `scripts/walkthrough-evidence.md` identifies all runs, commands and discrepancies. Final live run status remains authoritative; earlier exit-zero evidence does not erase later failed machine checks. Live acceptance is pending. |
| R2 ownership, port conflict, interruption, failed assertion, cleanup, isolation | Runner 13 tests pass, including concurrency lock, occupied port, exception cleanup and failed checks. During isolated fault, default ticket 0006 was SUCCEEDED/low/support (`/tmp/walkthrough-default-isolation.json`). Full runs clean owned resources; original normal bindings remain 3000/8000/9000, dedicated ports 13000/18000/19000. |
| I1 first-time human five-minute observation | Deferred by shared specification to later integration; no claim of measurement. |

Commands: frontend `pnpm test`, `pnpm typecheck`, `pnpm build` exited zero. Runner `python3 -m unittest discover -s scripts -v` exited zero (13 tests). `git diff --check` passed. Browser temporary servers and sessions were stopped. CI was not run.

Final review: Standards initially 1 High (Python complexity), Spec initially 2 High (header matching and unchecked requested PATCH). Original reviewers confirmed all three repairs closed. Standards retains 1 Medium for pre-existing detail-page complexity 47 to 48 under an approximate TypeScript AST metric. Python Radon maximum 12, main orchestration 2; new TypeScript functions maximum 9. Raw AST results `/tmp/walkthrough-typescript-complexity.txt`; exact ESLint and clone measurement unavailable. No new dependencies or lockfile changes.

No migration, backend behavior change or externally published deployment is included. Local `/tmp` artifacts are temporary and contain fictional customer data. Narrative advice review remains pending; no durable memory changes were made.
