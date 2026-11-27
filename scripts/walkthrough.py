#!/usr/bin/env python3
"""Run the isolated live walkthrough against the configured tool-capable model."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent.parent
PROJECT = "ai-ticket-walkthrough-acceptance"
PORTS = {"WEB_HOST_PORT": "13000", "BACKEND_HOST_PORT": "18000", "MOCK_HOST_PORT": "19000"}
WEB = "http://127.0.0.1:13000"
MOCK = "http://127.0.0.1:19000"
EMAIL = "walkthrough@example.test"


class RunError(Exception):
    pass


def matching(messages, ticket):
    return [m for m in messages if m["text"].startswith("【紧急工单告警】\n工单编号：" + ticket + "\n")]


class Report:
    def __init__(self):
        self.success = True

    def check(self, label, expected, observed):
        passed = expected == observed
        self.success &= passed
        print(json.dumps({"check": label, "expected": expected, "observed": observed, "result": "PASS" if passed else "FAIL"}, ensure_ascii=False), flush=True)


    def skip(self, label, reason):
        self.success = False
        print(json.dumps({"check": label, "result": "SKIPPED", "reason": reason}), flush=True)


class RunLock:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.file = open(self.path, "a", encoding="utf-8")
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.file.close()
            raise RunError("Another acceptance run owns the project; no resources were changed") from exc
        return self

    def __exit__(self, *args):
        self.file.close()


class OwnedStack:
    def __init__(self, cleanup):
        self.cleanup = cleanup

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cleanup()


def request(base, path, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(base + path, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=80) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise RunError(f"Request failed: {method} {path}: {type(exc).__name__}") from exc


def compose(*args, fault=False):
    env = os.environ.copy()
    env.update(PORTS)
    if fault:
        env["MODEL_BASE_URL"] = "http://127.0.0.1:1"
    result = subprocess.run(["docker", "compose", "-p", PROJECT, "-f", "docker-compose.yml", "-f", "scripts/docker-compose.walkthrough.yml", *args], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RunError(f"Compose {' '.join(args)} failed (exit {result.returncode}); inspect Docker availability and port conflicts")


def preflight():
    for port in PORTS.values():
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", int(port))) == 0:
                raise RunError(f"Port {port} is occupied; no resources were changed")
    for kind in ("container", "volume", "network"):
        result = subprocess.run(["docker", kind, "ls", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"], capture_output=True, text=True, check=True)
        if result.stdout.strip():
            raise RunError(f"Project {PROJECT} already owns {kind} resources; no resources were changed")


def ready():
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            request(WEB, "/api/health")
            request(MOCK, "/health")
            return
        except RunError:
            time.sleep(2)  # EXIT: both services become ready or the deadline expires.
    raise RunError("Startup timed out waiting for Web/API and simulator")


def create(description, order=None):
    payload = {"submission_id": str(uuid.uuid4()), "customer_name": "Walkthrough", "customer_email": EMAIL, "description": description, "order_id": order}
    try:
        receipt = request(WEB, "/api/public/tickets", "POST", payload)
    except RunError:
        # EXIT: one replay with the identical key resolves an ambiguous create.
        receipt = request(WEB, "/api/public/tickets", "POST", payload)
    print(json.dumps({"created": receipt["ticket_no"]}), flush=True)
    return receipt["ticket_no"]


def detail(ticket):
    return request(WEB, f"/api/admin/tickets/{ticket}")


def action(ticket, suffix, payload=None):
    return request(WEB, f"/api/admin/tickets/{ticket}/{suffix}", "POST", payload)


def observations(ticket):
    return matching(request(MOCK, "/messages")["messages"], ticket)


def mode(value):
    request(MOCK, "/mode", "POST", {"mode": value})


def inspect(report, label, ticket, priority, department, count):
    d = detail(ticket)
    print(json.dumps({"case": label, "ticket": ticket, "advice": d["ai_suggestion"], "runs": d["analysis_runs"], "attempts": d["notification_attempts"], "receipts": observations(ticket)}, ensure_ascii=False), flush=True)
    report.check(label + " analysis", "SUCCEEDED", d["analysis_status"])
    report.check(label + " priority", priority, d["ai_priority"])
    report.check(label + " department", department, d["department_id"])
    report.check(label + " receipts", count, len(observations(ticket)))
    return d


def payment_amounts(d, order):
    calls = [c for r in d["analysis_runs"] if r["status"] == "SUCCEEDED" for c in r["tool_calls"] if c["tool_name"] == "query_payment" and c["result"].get("order_id") == order and c["arguments"].get("order_id") == order]
    records = calls[-1]["result"].get("records", []) if calls else []
    return [p["amount_cents"] for p in records if p["status"] == "SUCCESS" and p["currency"] == "CNY" and p["order_id"] == order]


def payment(report, ticket, order, amounts):
    report.check(order + " payments", amounts, payment_amounts(detail(ticket), order))


def can_reanalyze(initial, receipts):
    return initial["analysis_status"] == "SUCCEEDED" and initial["notification_status"] == "SENT" and len(receipts) == 1


def compare_payments(report, complaint):
    a = create(complaint.format(order="A1002"), "A1002")
    b = create(complaint.format(order="A1001"), "A1001")
    a_initial = inspect(report, "2 A1002", a, "高", "after_sales", 1)
    inspect(report, "2 A1001", b, "中", "after_sales", 0)
    alert = observations(a)
    a_detail = detail(a)
    expected_payload = a_detail["notification_attempts"][0]["payload_text"] if a_detail["notification_attempts"] else None
    report.check("2 alert payload", expected_payload, alert[0]["text"] if alert else None)
    report.check("2 alert completeness", True, bool(expected_payload and all(value and value in expected_payload for value in (a, a_detail["ai_summary"], a_detail["ai_priority"], a_detail["department_name"], a_detail["assignee_name"]))))
    payment(report, a, "A1002", [29900, 29900])
    payment(report, b, "A1001", [19900])
    return a, a_initial


def recover_from_outage(report):
    compose("up", "-d", "--no-deps", "--force-recreate", "backend", fault=True)
    ready()
    try:
        default_health = request("http://127.0.0.1:3000", "/api/health")
        print(json.dumps({"default_stack_during_fault": default_health}, ensure_ascii=False), flush=True)
    except RunError as exc:
        print(f"Default stack observation unavailable: {exc}", flush=True)
    outage = create("订单 A1001 什么时候发货？", "A1001")
    report.check("3 outage", "FAILED", detail(outage)["analysis_status"])
    compose("up", "-d", "--no-deps", "--force-recreate", "backend")
    ready()
    action(outage, "reanalyze")
    d = inspect(report, "3 recovery", outage, "中", "support", 0)
    report.check("3 order lookup", True, any(c["tool_name"] == "query_order" and c["result"].get("order_id") == "A1001" and c["result"].get("exists") is True for r in d["analysis_runs"] if r["status"] == "SUCCEEDED" for c in r["tool_calls"]))


def check_reanalysis(report, ticket, initial):
    before = detail(ticket)
    receipts = observations(ticket)
    attempts = before["notification_attempts"]
    eligible = (can_reanalyze(initial, receipts) and can_reanalyze(before, receipts)
                and initial["ticket_no"] == ticket == before["ticket_no"]
                and initial["ai_priority"] == before["ai_priority"] == "高"
                and len(attempts) == 1 and attempts[0]["status"] == "SENT")
    if not eligible:
        report.skip("4 reanalysis", "A successful high-priority ticket with one sent attempt and receipt is required")
        return
    prior_runs = {run["id"] for run in before["analysis_runs"]}
    after = action(ticket, "reanalyze")
    new_runs = [run for run in after["analysis_runs"] if run["id"] not in prior_runs]
    after_receipts = observations(ticket)
    print(json.dumps({"case": "4 reanalysis", "ticket": ticket, "before": before, "after": after, "receipts_before": receipts, "receipts_after": after_receipts}, ensure_ascii=False), flush=True)
    report.check("4 reanalysis same ticket", ticket, after["ticket_no"])
    report.check("4 reanalysis new run count", 1, len(new_runs))
    if len(new_runs) == 1:
        run = new_runs[0]
        report.check("4 reanalysis latest run", run["id"], after["latest_run_id"])
        report.check("4 reanalysis trigger", "MANUAL", run["trigger_type"])
        report.check("4 reanalysis run status", "SUCCEEDED", run["status"])
        report.check("4 reanalysis run priority", "高", run["priority"])
    else:
        report.skip("4 reanalysis run", "Exactly one new run is required")
    report.check("4 reanalysis status", "SUCCEEDED", after["analysis_status"])
    report.check("4 reanalysis priority", "高", after["ai_priority"])
    report.check("4 reanalysis delivery", "SENT", after["notification_status"])
    report.check("4 reanalysis attempts", [a["id"] for a in attempts], [a["id"] for a in after["notification_attempts"]])
    report.check("4 reanalysis receipts", receipts, after_receipts)


def check_notifications(report, complaint, a, a_initial):
    check_reanalysis(report, a, a_initial)
    mode("fail")
    failed = create(complaint.format(order="A1002"), "A1002")
    report.check("4 failure status", "FAILED", detail(failed)["notification_status"])
    report.check("4 failure receipts", 0, len(observations(failed)))
    mode("ok")
    failed_detail = detail(failed)
    print(json.dumps({"case": "4 failed attempt", "ticket": failed, "analysis_status": failed_detail["analysis_status"], "analysis_error": failed_detail["analysis_error"], "priority": failed_detail["ai_priority"], "attempts": failed_detail["notification_attempts"], "receipts": observations(failed)}, ensure_ascii=False), flush=True)
    if failed_detail["notification_status"] == "FAILED":
        action(failed, "notifications/retry", {})
        retried = detail(failed)
        print(json.dumps({"case": "4 retry", "ticket": failed, "attempts": retried["notification_attempts"], "receipts": observations(failed)}, ensure_ascii=False), flush=True)
        report.check("4 retry status", "SENT", retried["notification_status"])
        report.check("4 retry receipts", 1, len(observations(failed)))
    else:
        report.skip("4 retry", "FAILED delivery prerequisite was not met")
    mode("timeout")
    unknown = create(complaint.format(order="A1002"), "A1002")
    unknown_detail = detail(unknown)
    print(json.dumps({"case": "4 timeout", "ticket": unknown, "analysis_status": unknown_detail["analysis_status"], "analysis_error": unknown_detail["analysis_error"], "priority": unknown_detail["ai_priority"], "attempts": unknown_detail["notification_attempts"], "receipts": observations(unknown)}, ensure_ascii=False), flush=True)
    report.check("4 timeout analysis", "SUCCEEDED", unknown_detail["analysis_status"])
    report.check("4 timeout priority", "高", unknown_detail["ai_priority"])
    if unknown_detail["notification_attempts"]:
        report.check("4 timeout status", "UNKNOWN", unknown_detail["notification_status"])
        report.check("4 timeout receipt", 1, len(observations(unknown)))
        time.sleep(31)
        report.check("4 timeout delayed receipt", 1, len(observations(unknown)))
    else:
        report.skip("4 timeout delivery", "No delivery attempt was created")
    mode("ok")


def check_persistence(report, a):
    expected_status = "已解决"
    expected_reply = "We will investigate the payment."
    before = request(WEB, f"/api/admin/tickets/{a}", "PATCH", {"status": expected_status, "public_reply": expected_reply})
    report.check("5 applied status", expected_status, before["status"])
    report.check("5 applied public reply", expected_reply, before["public_reply"])
    compose("down")
    compose("up", "-d")
    ready()
    after = detail(a)
    for field in ("analysis_runs", "notification_attempts"):
        report.check("5 persisted " + field, before[field], after[field])
    for field, expected in (("status", expected_status), ("public_reply", expected_reply)):
        if before[field] == expected:
            report.check("5 persisted " + field, expected, after[field])
        else:
            report.skip("5 persisted " + field, "Requested update was not applied")
    query = urllib.parse.urlencode({"ticket_no": a, "email": EMAIL})
    report.check("5 public reply", expected_reply, request(WEB, "/api/public/tickets/lookup?" + query)["public_reply"])


def run(full):
    report = Report()
    inquiry = create("你好，请问产品如何使用？")
    inspect(report, "1 inquiry", inquiry, "低", "support", 0)
    if not full:
        return report
    complaint = "订单 {order} 被重复扣款，请核实并处理。"
    a, a_initial = compare_payments(report, complaint)
    recover_from_outage(report)
    check_notifications(report, complaint, a, a_initial)
    check_persistence(report, a)
    return report


def main():
    parser = argparse.ArgumentParser(description="Start a disposable isolated stack and run live acceptance. Requires Docker Compose and configured MODEL_API_KEY / tool-capable model in .env. The full run creates tickets, sends simulated alerts, changes simulator modes, disrupts the isolated model and restarts the stack. Example: python3 scripts/walkthrough.py --full")
    parser.add_argument("--full", action="store_true", help="Run all five cases (default: ordinary inquiry only)")
    args = parser.parse_args()
    try:
        with RunLock(Path("/tmp/ai-ticket-walkthrough-acceptance.lock")):
            preflight()
            with OwnedStack(lambda: compose("down", "-v", "--remove-orphans")):
                compose("up", "--build", "-d")
                ready()
                report = run(args.full)
        print("Resources removed. Narrative advice requires human review; overall acceptance pending.")
        return 0 if report.success else 1
    except (RunError, OSError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        print(f"Incomplete run: {type(exc).__name__}: {exc}. Check model configuration and Docker; owned resources were cleaned up if started.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
