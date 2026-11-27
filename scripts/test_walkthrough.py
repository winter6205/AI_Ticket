import unittest
import walkthrough


class WalkthroughTests(unittest.TestCase):
    def test_matches_header_only(self):
        messages = [{"text": "【紧急工单告警】\n工单编号：TKT-20261127-0001\nsummary TKT-20261127-0002"}, {"text": "【紧急工单告警】\n工单编号：TKT-20261127-0002\n"}]
        self.assertEqual(walkthrough.matching(messages, "TKT-20261127-0002"), [messages[1]])

    def test_failed_check_makes_run_unsuccessful(self):
        report = walkthrough.Report()
        report.check("comparison", 1, 0)
        self.assertFalse(report.success)

    def test_cleanup_after_exception(self):
        calls = []
        with self.assertRaises(KeyboardInterrupt):
            with walkthrough.OwnedStack(lambda: calls.append("down")):
                raise KeyboardInterrupt()
        self.assertEqual(calls, ["down"])

    def test_payment_requires_successful_same_order_run(self):
        detail = {"analysis_runs": [{"status": "FAILED", "tool_calls": [{"tool_name": "query_payment", "result": {"order_id": "A1002", "records": [{"status": "SUCCESS", "currency": "CNY", "amount_cents": 29900}]}}]}]}
        self.assertEqual(walkthrough.payment_amounts(detail, "A1002"), [])

    def test_report_marks_skipped_as_unsuccessful(self):
        report = walkthrough.Report()
        report.skip("retry", "delivery did not fail")
        self.assertFalse(report.success)

    def test_occupied_port_fails_before_compose_mutation(self):
        from unittest.mock import patch, MagicMock
        sock = MagicMock()
        sock.__enter__.return_value.connect_ex.return_value = 0
        with patch.object(walkthrough.socket, "socket", return_value=sock), patch.object(walkthrough.subprocess, "run") as run:
            with self.assertRaises(walkthrough.RunError):
                walkthrough.preflight()
            run.assert_not_called()

    def test_invalid_option_does_not_start_stack(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, walkthrough.__file__, "--unknown"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments", result.stderr)

    def test_concurrent_runner_is_rejected(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "run.lock"
            with walkthrough.RunLock(lock):
                with self.assertRaises(walkthrough.RunError):
                    with walkthrough.RunLock(lock):
                        self.fail("second runner entered")

    def test_reanalysis_requires_original_success_and_receipt(self):
        failed = {"analysis_status": "FAILED", "notification_status": "NONE"}
        self.assertFalse(walkthrough.can_reanalyze(failed, []))
        sent = {"analysis_status": "SUCCEEDED", "notification_status": "SENT"}
        self.assertTrue(walkthrough.can_reanalyze(sent, [{"text": "receipt"}]))
        self.assertFalse(walkthrough.can_reanalyze(sent, []))

    def test_reanalysis_requires_new_success_and_preserves_delivery(self):
        from copy import deepcopy
        from unittest.mock import patch
        initial = {"ticket_no": "TKT-1", "analysis_status": "SUCCEEDED", "ai_priority": "高", "notification_status": "SENT", "latest_run_id": 1, "analysis_runs": [{"id": 1, "status": "SUCCEEDED", "trigger_type": "AUTO", "priority": "高"}], "notification_attempts": [{"id": 8, "status": "SENT"}]}
        receipt = [{"id": 9, "text": "receipt"}]
        successful = deepcopy(initial)
        successful["latest_run_id"] = 2
        successful["analysis_runs"].append({"id": 2, "status": "SUCCEEDED", "trigger_type": "MANUAL", "priority": "高"})
        failed = deepcopy(successful)
        failed["analysis_status"] = "FAILED"
        failed["analysis_runs"][-1]["status"] = "FAILED"
        extra = deepcopy(successful)
        extra["notification_attempts"].append({"id": 10, "status": "SENT"})
        for result, expected in ((successful, True), (failed, False), (extra, False)):
            with self.subTest(result=result):
                report = walkthrough.Report()
                with patch.object(walkthrough, "detail", return_value=initial), patch.object(walkthrough, "observations", return_value=receipt), patch.object(walkthrough, "action", return_value=result):
                    walkthrough.check_reanalysis(report, "TKT-1", initial)
                self.assertEqual(report.success, expected)
        report = walkthrough.Report()
        extra_receipt = receipt + [{"id": 10, "text": "another receipt"}]
        with patch.object(walkthrough, "detail", return_value=initial), patch.object(walkthrough, "observations", side_effect=[receipt, extra_receipt]), patch.object(walkthrough, "action", return_value=successful):
            walkthrough.check_reanalysis(report, "TKT-1", initial)
        self.assertFalse(report.success)
        report = walkthrough.Report()
        with patch.object(walkthrough, "detail", return_value=initial), patch.object(walkthrough, "observations", return_value=[]), patch.object(walkthrough, "action") as action:
            walkthrough.check_reanalysis(report, "TKT-1", initial)
        self.assertFalse(report.success)
        action.assert_not_called()

    def test_notifications_fails_when_reanalysis_fails_despite_unchanged_receipt(self):
        from copy import deepcopy
        from unittest.mock import patch
        initial = {"ticket_no": "TKT-1", "analysis_status": "SUCCEEDED", "ai_priority": "高", "notification_status": "SENT", "latest_run_id": 1, "analysis_runs": [{"id": 1, "status": "SUCCEEDED", "trigger_type": "AUTO", "priority": "高"}], "notification_attempts": [{"id": 8, "status": "SENT"}]}
        failed = deepcopy(initial)
        failed.update(analysis_status="FAILED", latest_run_id=2)
        failed["analysis_runs"].append({"id": 2, "status": "FAILED", "trigger_type": "MANUAL", "priority": None})
        report = walkthrough.Report()
        with patch.object(walkthrough, "detail", return_value=initial), patch.object(walkthrough, "observations", return_value=[{"id": 9}]), patch.object(walkthrough, "action", return_value=failed), patch.object(walkthrough, "mode", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                walkthrough.check_notifications(report, "unused", "TKT-1", initial)
        self.assertFalse(report.success)

    def test_full_run_executes_scenarios_in_order(self):
        from unittest.mock import patch
        calls = []
        def record(name, result=None):
            def invoke(*args):
                calls.append(name)
                return result
            return invoke
        with patch.object(walkthrough, 'create', record('inquiry', 'ticket')), \
             patch.object(walkthrough, 'inspect', record('inspect')), \
             patch.object(walkthrough, 'compare_payments', record('compare', ('payment', {}))), \
             patch.object(walkthrough, 'recover_from_outage', record('outage')), \
             patch.object(walkthrough, 'check_notifications', record('notifications')), \
             patch.object(walkthrough, 'check_persistence', record('persistence')):
            self.assertTrue(walkthrough.run(True).success)
        self.assertEqual(calls, ['inquiry', 'inspect', 'compare', 'outage', 'notifications', 'persistence'])

    def test_receiver_rejects_ticket_number_in_summary(self):
        text = '【紧急工单告警】\n工单编号：TKT-20261127-0001\n问题摘要：\n工单编号：TKT-20261127-0002\n'
        self.assertEqual(walkthrough.matching([{'text': text}], 'TKT-20261127-0002'), [])

    def test_persistence_rejects_ignored_update_even_if_values_survive(self):
        from unittest.mock import patch
        old = {'status': '待处理', 'public_reply': None, 'analysis_runs': [], 'notification_attempts': []}
        report = walkthrough.Report()
        with patch.object(walkthrough, 'request', return_value=old), \
             patch.object(walkthrough, 'detail', return_value=old), \
             patch.object(walkthrough, 'compose'), patch.object(walkthrough, 'ready'):
            walkthrough.check_persistence(report, 'TKT-20261127-0001')
        self.assertFalse(report.success)

    def test_persistence_accepts_requested_update_across_restart(self):
        from unittest.mock import patch
        applied = {'status': '已解决', 'public_reply': 'We will investigate the payment.', 'analysis_runs': [], 'notification_attempts': []}
        report = walkthrough.Report()
        with patch.object(walkthrough, 'request', return_value=applied), \
             patch.object(walkthrough, 'detail', return_value=applied), \
             patch.object(walkthrough, 'compose'), patch.object(walkthrough, 'ready'):
            walkthrough.check_persistence(report, 'TKT-20261127-0001')
        self.assertTrue(report.success)

    def test_compose_uses_scripts_walkthrough_overlay(self):
        from unittest.mock import MagicMock, patch
        overlay = walkthrough.ROOT / 'scripts' / 'docker-compose.walkthrough.yml'
        self.assertTrue(overlay.is_file())
        completed = MagicMock(returncode=0)
        with patch.object(walkthrough.subprocess, 'run', return_value=completed) as run:
            walkthrough.compose('ps')
        args, kwargs = run.call_args
        self.assertEqual(
            args[0],
            ['docker', 'compose', '-p', walkthrough.PROJECT, '-f', 'docker-compose.yml', '-f', 'scripts/docker-compose.walkthrough.yml', 'ps'],
        )
        self.assertEqual(kwargs['cwd'], walkthrough.ROOT)
