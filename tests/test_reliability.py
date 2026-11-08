"""Reliability summaries must preserve failures and distinguish expected controls."""
import copy
import io
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("reliability", Path(__file__).parents[1] / "host/reliability.py")
reliability = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reliability)


class ReliabilityTests(unittest.TestCase):
    def test_api_rejection_preserves_server_reason_and_does_not_retry(self):
        session = reliability.Session.__new__(reliability.Session)
        session.base, session.token = 'http://127.0.0.1:8765', 'test-only-token'
        failed = reliability.error.HTTPError(session.base+'/api/runs', 409, 'Conflict', {},
                                             io.BytesIO(b'{"error":"Finish or fetch the outstanding run before starting another."}'))
        with patch.object(reliability.request, 'urlopen', side_effect=failed) as call:
            with self.assertRaisesRegex(reliability.ApiError, 'HTTP 409.*outstanding run'):
                session.api('/api/runs', {'fixture':'conveyor'})
            self.assertEqual(call.call_count, 1)

    def test_rejected_launch_keeps_pending_case_without_inventing_a_run(self):
        with tempfile.TemporaryDirectory() as folder:
            session = reliability.Session.__new__(reliability.Session)
            session.directory = Path(folder)
            session.idle = lambda: None
            session.snapshot = lambda label: {'free_kib': 20000, 'remaining_processes': []}
            def reject(*args): raise reliability.ApiError('/api/runs', 409, 'Another run owns the target')
            session.api = reject
            state = {'runs': []}
            with self.assertRaises(reliability.ApiError): session.run(reliability.matrix()[7], 9, state)
            saved = json.loads((Path(folder)/'report.json').read_text())
            self.assertEqual(saved['pending_request']['case'], 'cpu-pressure')
            self.assertEqual(saved['pending_request']['cycle'], 9)
            self.assertEqual(saved['runs'], [])

    def baseline(self):
        return {"verdict": "FAIL", "checks": [{"name": "evidence_complete", "verdict": "PASS"},
                *[{"name": name, "verdict": "FAIL"} for name in reliability.BASELINE_FAILURES]]}

    def test_baseline_requires_exact_known_failures(self):
        report = self.baseline()
        self.assertEqual(reliability.assess(report, True), "PASS")
        report["checks"].append({"name": "plant_cycle_budget", "verdict": "FAIL"})
        self.assertEqual(reliability.assess(report, True), "FAIL")

    def test_missing_or_incomplete_baseline_cannot_pass(self):
        for verdict in ("FAIL", "INCONCLUSIVE"):
            report = self.baseline()
            report["checks"][0]["verdict"] = verdict
            self.assertEqual(reliability.assess(report, True), "FAIL")
        report = self.baseline()
        report["checks"].pop()
        self.assertEqual(reliability.assess(report, True), "FAIL")

    def test_hardened_failures_cannot_be_excused_as_baseline(self):
        self.assertEqual(reliability.assess(self.baseline()), "FAIL")
        for report in ({}, {"verdict": "PASS", "checks": []}, {"verdict": "PASS", "checks": [{"name": "other", "verdict": "PASS"}]}):
            self.assertEqual(reliability.assess(report), "FAIL")

    def test_valid_pass_and_duplicate_rejection(self):
        report = {"verdict": "PASS", "checks": [{"name": "evidence_complete", "verdict": "PASS"}]}
        self.assertEqual(reliability.assess(report), "PASS")
        report["checks"] *= 2
        self.assertEqual(reliability.assess(report), "FAIL")

    def test_free_space_requires_data_partition(self):
        self.assertEqual(reliability.free_kib('/dev/hd0t179 62592 55020 7572 88% /data/'), 7572)
        for text in ('garbage', '/dev/disk 100 10 90 10% /other'):
            with self.assertRaises(ValueError): reliability.free_kib(text)

    def test_process_detection_uses_executable_not_command_substrings(self):
        text = 'pid Arguments\n1 procnto\n222 /data/bin/faultlab_sensor --run x\n333 ssh faultlab_runner\n444 faultlab_ipc_check\n'
        self.assertEqual([p['pid'] for p in reliability.owned_processes(text)], [222, 444])

    def test_measured_native_windows_preserve_large_integer_precision(self):
        large = 9007199254740993000
        conveyor = [{'role': 'runner', 'event': kind, 'time_ns': str(value)} for kind, value in [('run_start', large), ('measurement_end', large + 15_000_000_007), ('run_end', large + 16_000_000_000)]]
        self.assertEqual(reliability.observation_ns(conveyor, 'conveyor'), 15_000_000_007)
        service = [{'type': 'case', 'start_ns': str(large), 'finish_ns': str(large + 7)}]
        self.assertEqual(reliability.observation_ns(service, 'ipc-service-v1'), 7)
        self.assertEqual(reliability.observation_ns([], 'conveyor'), 0)

    def test_aggregation_keeps_all_failed_samples_and_missing_metrics(self):
        rows = [{'case': 'normal', 'actual': 'FAIL', 'acceptance': 'FAIL', 'metrics': {'plant_max_gap_ns': '50000001'},
                 'nonpassing_checks': [{'name': 'plant_cycle_budget', 'verdict': 'FAIL'}]},
                {'case': 'normal', 'actual': 'PASS', 'acceptance': 'PASS', 'metrics': {'plant_max_gap_ns': '30000000'}},
                {'case': 'other', 'actual': 'INCONCLUSIVE', 'acceptance': 'FAIL', 'metrics': {}}]
        original = copy.deepcopy(rows)
        groups = reliability.aggregate(rows)
        self.assertEqual(groups['normal']['accepted'], 1)
        self.assertEqual(groups['normal']['maxima_ns']['plant_max_gap_ns'], '50000001')
        self.assertEqual(groups['normal']['verdicts'], {'FAIL': 1, 'PASS': 1})
        self.assertEqual(groups['other']['maxima_ns'], {})
        self.assertEqual(rows, original)


if __name__ == '__main__': unittest.main()
