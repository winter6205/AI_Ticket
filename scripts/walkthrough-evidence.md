# Isolated walkthrough acceptance evidence

Recorded 2026-11-27. The runner uses a dedicated Compose project and ephemeral data; ticket numbers below may recur between runs because each run creates a fresh volume.

## Reproduction

From the repository root, configure a reachable tool-capable model using the existing `.env` settings and run:

```sh
python3 scripts/walkthrough.py --full
```

Docker Compose, free loopback ports 13000, 18000 and 19000, and a configured model credential are required. The command creates real tickets in the dedicated project, sends simulated notifications, changes that project's simulator mode, temporarily disrupts its model endpoint, restarts it, and removes its project resources including its volume. Model advice requires human review even if machine checks succeed. Never include credentials in captured evidence.

On this host the resolved default Web/backend/simulator ports were 3000/8000/9000, and the isolated ports were 13000/18000/19000. The isolated profile resolved to demo and its webhook to the built-in simulator. A process lock and resource/port preflight guard the runner target. The focused command `python3 -m unittest discover -s scripts -v` passed 13 tests on the reviewed candidate, including failed checks, interruption cleanup, occupied ports, concurrent runner rejection, reanalysis prerequisites, strict receiver header matching, and rejection of ignored updates.

During an isolated model fault, a separate default-stack public inquiry returned HTTP 201 as `TKT-20261127-0006`. Subsequent admin inspection observed SUCCEEDED, low priority and support routing (`/tmp/walkthrough-default-isolation.json`). An earlier interrupted run cleaned up, and later invocations started successfully.

The reviewed runner matches the fixed generated alert header and checks that the requested status and reply are applied before checking persistence. A failed update makes dependent persistence checks skipped and the run unsuccessful.

## Live runs

- `/tmp/walkthrough-acceptance.jsonl`: initial implementation run exited 0 and removed resources. Cases used ticket numbers 0001 (inquiry), 0002/0003 (A1002/A1001), 0004 (outage/recovery), 0005 (fail/retry), 0006 (timeout). It recorded 29900 + 29900 versus 19900 CNY minor units, one versus zero matching receipts, failed delivery followed by one retry receipt, UNKNOWN with one receipt after the delay, and persistence after restart. Narrative review remains pending.
- `/tmp/walkthrough-final.jsonl`: later run exited 1. A1001 analysis was rejected with `AnalysisOutputError: Model output claims an unsupported completed refund`; the timeout ticket had no delivery attempt. These discrepancies remain part of the evidence.
- `/tmp/walkthrough-integrated.jsonl`: integrated run exited 1. A1002 initial analysis was rejected with the same error; the fail and timeout tickets did not establish their delivery prerequisites. The logged reanalysis receipt PASS is invalid: the original A1002 ticket had failed, so the later receipt was not evidence of a locked prior delivery. The runner was subsequently corrected to skip reanalysis without a successful sent ticket and a baseline receipt.

- `/tmp/walkthrough-integrated-final.jsonl`: final integrated run exited 1 and removed resources. Cases 1–3 passed, including both payment amounts and receipt counts; reanalysis preserved the original receipt. The fail-mode ticket 0005 had FAILED analysis with the same unsupported-refund error, notification status NONE and zero receipts, so retry was SKIPPED. Timeout ticket 0006 reached UNKNOWN with one receipt both immediately and after the delay. Restart persistence and public reply lookup passed. The Web image was built while frontend changes were present in the worktree; final frontend integration must account for its exact candidate.

- `/tmp/walkthrough-reviewed-final.jsonl`: reviewed code candidate `9dbf44b` exited 1 and removed its dedicated resources. The inquiry, A1001 comparison, model outage and recovery, requested status/reply update, restart persistence and public lookup passed. A1002 ticket 0002, fail-mode ticket 0005, and timeout-mode ticket 0006 each had FAILED analysis with `AnalysisOutputError: Model output claims an unsupported completed refund`. A1002 payment and notification checks failed; its reanalysis, the fail-mode retry, and timeout delivery checks were SKIPPED because their prerequisites were absent. The run does not establish all five machine outcomes.

Raw logs under `/tmp` are local, temporary evidence and are not committed. They contain fictional ticket content and model advice, not credentials. Machine failures are preserved rather than hidden by later successful calls; live model behavior may vary between runs.
