# Plan C: refund diagnosis and live acceptance

Candidate `ba21f2b`; provider/model DeepSeek `deepseek-flash`. No credentials are included. The earlier failed model outputs were not stored: their error and same-run tool facts cannot establish whether the model actually asserted a completed refund.

## Focused diagnosis

Constructed examples, not recorded model output: `请勿告知客户退款已完成。` was rejected, while `未核实，但退款已完成。` was accepted. The previous implementation searched an arbitrary eight-character prefix for any negation, allowing an unrelated earlier clause to negate an affirmative claim and failing to recognize a prohibition on telling the customer. The new check binds explicit negation or a prohibition on telling the customer to the claim. It is conservative and does not establish the cause of any historical live failure.

The new integration test failed before the change (`uv run --python 3.12 pytest -q tests/test_ai_analyzer.py -k refund_negation_is_bound --tb=short`, exit 1), then passed with the fix (exit 0). `uv run --python 3.12 pytest -q` exited 0: 111 passed, 1 warning in 42.03s. An unsupported affirmative completed-refund claim, including one following an unrelated negative clause, remains rejected by the regression test.

After the final integrated run, three additional fictional direct analyzer calls captured model response and same-run tool evidence without modifying application logging: [first](evidence/plan-c-capture-result.jsonl), [second](evidence/plan-c-capture-2.jsonl), [third](evidence/plan-c-capture-3.jsonl). The first two used a similar A1002 complaint; the third used the same complaint text as the CLI. All three succeeded with two verified CNY 299 payments. None reproduces the failed run, so they cannot classify its missing response. Their suggestions refer to review and refund processing, not a completed refund. No further model calls were made to manufacture a pass.

## Integrated live run

`python3 scripts/walkthrough.py --full` on `ba21f2b` exited 1; the isolated project and its volume were removed. [Full sanitized raw report](evidence/plan-c-live.jsonl) records all ticket IDs and machine checks. No result from the earlier successful run supersedes these observations.

- 0001 ordinary inquiry: SUCCEEDED, low priority, support, zero receipts. Its advice refers to usage guidance and contains no price claim.
- 0002 A1002 and 0003 A1001: analyses FAILED with `AnalysisOutputError: Model output claims an unsupported completed refund`; response text and advice are unavailable. Same-run tools recorded A1002 two successful CNY 299 payments and A1001 one CNY 199 payment. Machine priority/routing and successful-run payment checks failed. A1001 manual-verification advice and unsupported-refund narrative checks are unreviewable for these failures.
- 0004 same-ticket model outage and recovery: failure then successful order lookup, medium priority, support, zero receipts. Advice refers to shipment and does not assert a price or completed refund.
- No-resend reanalysis was skipped because 0002 lacked the sent prerequisite. 0005 fail-mode delivery and retry passed (zero then one receipt). 0006 timeout reached UNKNOWN with one receipt, still one after the delay. State/reply persistence and public reply lookup passed after restart.

R1 machine and narrative acceptance remain pending. The raw report retains each actual observation, including successful side scenarios. The human first-time observation is separately owned by the integration coordinator.

## First-use substitute and final verification

The operator explicitly requested a subagent in place of a human participant. A fresh-context agent used only the normal browser interface, without control guidance or source/API inspection. It completed submission, inspection, reply publication and customer retrieval in 130 seconds. [Observation](evidence/plan-c-first-use-observation.md) and [customer snapshot](evidence/plan-c-first-use-customer.yaml) distinguish the original successful A1002 from the failed A1002 created on the comparison page. This is an agent substitute, not a human observation. The comparison failure prevents an unconditional I1 success claim; the participant explained the different observed payment outcomes and public visibility correctly.

Final review of `feead1c..ba21f2b`: Standards 0 High/Medium/Low; Spec 0 High/Medium/Low. Radon refund-check complexity changed from 4 to 3; validator-file maximum remains 13. Earlier A/B review applies to unchanged scope. No CI was run. No lockfile or configuration changes were needed.

| Plan outcome | Current evidence and status |
| --- | --- |
| C1 diagnosis | Completed: representative false rejection and false acceptance reproduced. Historical failed raw responses unavailable; their cause remains unresolved. |
| C2 correction | Completed for demonstrated defect only: RED then GREEN, backend 111 tests passed; unsupported affirmative claims remain rejected. |
| C3 R1 live machine and narrative | Failed/pending: full command exit 1, payment comparison failed, no-resend skipped. Other recorded scenarios passed; missing advice cannot be reviewed. Independent successful captured responses do not supersede failures. |
| C4 I1 substitute | Authorized agent substitution executed in 130 seconds; explanations and public loop observed. Comparison analysis failed. Real human observation was replaced at operator request and is not claimed. |
| C5 closure | Evidence mapped and discrepancies retained; overall acceptance remains open due to R1 and the comparison obstacle. W1–W3/R2 prior evidence is reused for unchanged surfaces; this backend change adds focused validator and real live evidence. |

Temporary browser sessions and both dedicated live acceptance resources and the integration-user stack were stopped; the normal integration-user volume was retained. No changes were made to unrelated running services. No release materials or durable agent instructions were created. Remaining work needs a captured failing model response to classify the unresolved rejection; the current error label alone does not justify another product correction.

## Real-chain capture follow-up

Product candidate `c2c4bbf` corrects a directly observed false rejection. The same isolated Web submission path captured `在退款实际完成前不要向客户宣称已退款或退款已完成。` for ticket 0005/run 5, with two successful CNY 299 payments. See [reproduction and limitations](evidence/plan-c-reproduction.md), [actual rejected response](evidence/plan-c-rejected-actual.json), and [uninstrumented full report](evidence/plan-c-repaired-full.jsonl). Temporary diagnostic code was never committed. Prior failures are retained and cannot be reclassified without their raw text.

The focused observed-wording regression went RED then GREEN, including rejection of an independent affirmative refund claim. Backend checks: 111 passed, exit 0. The single post-fix complete CLI run exited 0 and removed its resources. AI review of the effective advice found no unsupported price or completed-refund claim; A1001 requested manual payment-channel/evidence verification. This is an agent assessment, not a human narrative assessment. Reanalysis run 2 failed with unavailable raw text: unchanged receipt count proves no duplicate during that failed attempt, not the successful reanalysis path. That specific coverage and classification gap remains unresolved.

The authorized browser-agent substitute supplemented only the previously blocked comparison: [report](evidence/plan-c-browser-report.md), [raw comparison](evidence/plan-c-browser-evidence.yml), [A1002 detail](evidence/plan-c-browser-ticket-0001.yml), [A1001 detail](evidence/plan-c-browser-ticket-0002.yml). Both real analyses succeeded: two CNY 299/high/SENT/1 receipt versus one CNY 199/medium/NONE/0 receipts. The agent explained why only the first escalated; console had no errors or warnings. The prior 130-second journey is reused; no new full first-time timing or human measurement is claimed. The post-result disabled form is recorded as an observation, not a demonstrated persistent defect.

Final review for `9a5d025..c2c4bbf`: Standards and Spec each 0 High/Medium/Low. Radon refund-check complexity remains 3 and file maximum 13. No CI ran. Final verification reuses unaffected W1–W3/R2 evidence and adds the regression, complete live run and focused browser comparison. Machine checks and substituted browser comparison passed; overall unrestricted acceptance remains qualified by the failed reanalysis/raw-text gap and the absence of a real human observation. No video, publication or merge was performed. The temporary normal browser stack was stopped with its data volume retained; diagnostic and full-run isolated stacks removed their resources.

## No-resend gap closure

The previous CLI exit-zero result was insufficient: it compared only receipts after reanalysis and discarded the HTTP-200 detail, which can describe a failed analysis. This is an acceptance-runner defect, not evidence that the failed model run succeeded. That historical failure remains recorded.

Behavior commit `4d51eb4` and follow-up single-snapshot fix `734c6b2` require a new successful high-priority MANUAL run, current successful/high snapshot, same ticket, unchanged SENT attempt identity and unchanged matching receipts. Missing prerequisites mark the report unsuccessful. [Focused verification](evidence/no-resend-verification.md) includes the old-entrypoint RED and corrected GREEN, 15 passing runner tests, and [raw live observations](evidence/no-resend-live.jsonl).

Exactly one targeted live check, without retry, established `TKT-20261127-0001` AUTO run 1 SUCCEEDED/high followed by MANUAL run 2 SUCCEEDED/high. Attempt 1 remained SENT and the single matching receipt was unchanged. All 11 targeted checks passed, exit 0, and owned resources were removed. Other previously passing cases were not rerun. The successful-reanalysis no-resend coverage gap is now closed; this does not reclassify prior failures or claim a human observation.

Final no-resend review: Standards and Spec findings were repaired and closed by their original reviewers; both axes have 0 unresolved findings. Script maximum Radon complexity is 13. Main-agent verification reused the current live artifacts and fifteen passing runner tests, including failed-new-run, extra-attempt, extra-receipt and unmet-prerequisite cases. No other acceptance scenarios were rerun.
