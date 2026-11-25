import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HOST = Path(__file__).parents[1] / "host"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HOST / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


qualify = load("qualify")
reevaluate = load("reevaluate")


def report(verdict, **checks):
    rows = [{"name": "evidence_complete", "verdict": "PASS"}]
    rows += [{"name": name, "verdict": value} for name, value in checks.items()]
    return {"verdict": verdict, "checks": rows}


class QualifyOutcomeTests(unittest.TestCase):
    def test_clean_pass_matches(self):
        self.assertTrue(qualify.outcome(report("PASS", normal_motion="PASS"), "PASS", frozenset())["matches_expected"])

    def test_baseline_needs_exactly_its_intended_failures(self):
        exact = report("FAIL", controller_cycle_budget="FAIL", fault_to_brake="FAIL", fault_to_stationary="FAIL")
        self.assertTrue(qualify.outcome(exact, "FAIL", qualify.STALL_BASELINE)["matches_expected"])
        extra = report("FAIL", controller_cycle_budget="FAIL", fault_to_brake="FAIL",
                       fault_to_stationary="FAIL", motion_before_fault="FAIL")
        result = qualify.outcome(extra, "FAIL", qualify.STALL_BASELINE)
        self.assertFalse(result["matches_expected"])
        self.assertIn("motion_before_fault", result["reasons"][0])

    def test_baseline_that_never_moved_is_not_an_expected_failure(self):
        stalled = report("INCONCLUSIVE", motion_before_fault="FAIL", controller_cycle_budget="FAIL",
                         fault_to_brake="INCONCLUSIVE")
        self.assertFalse(qualify.outcome(stalled, "FAIL", qualify.STALL_BASELINE)["matches_expected"])

    def test_incomplete_evidence_never_matches(self):
        missing = {"verdict": "PASS", "checks": [{"name": "normal_motion", "verdict": "PASS"}]}
        self.assertIn("evidence incomplete", qualify.outcome(missing, "PASS", frozenset())["reasons"])

    def test_duplicate_checks_never_match(self):
        duplicated = report("PASS", normal_motion="PASS")
        duplicated["checks"].append({"name": "normal_motion", "verdict": "PASS"})
        self.assertFalse(qualify.outcome(duplicated, "PASS", frozenset())["matches_expected"])

    def test_matrix_names_are_unique_and_expectations_consistent(self):
        for name, cases in qualify.MATRICES.items():
            names = [case[0] for case in cases]
            self.assertEqual(len(names), len(set(names)), name)
            for case in cases:
                self.assertEqual(case[4] == "FAIL", bool(case[5]), case[0])

    def test_summary_counts_matches_per_case(self):
        rows = [{"name": "normal", "verdict": "PASS", "matches_expected": True},
                {"name": "normal", "verdict": "FAIL", "matches_expected": False},
                {"name": "cpu", "verdict": "NOT_COLLECTED", "matches_expected": False}]
        summary = qualify.summarize(rows)
        self.assertEqual((summary["runs"], summary["matched"], summary["unmatched"]), (3, 1, 2))
        self.assertEqual(summary["cases"]["normal"]["verdicts"], {"PASS": 1, "FAIL": 1})


class ReevaluateTests(unittest.TestCase):
    def make_run(self, parent, run_id, saved=None):
        directory = parent / run_id
        directory.mkdir(parents=True)
        (directory / "config.json").write_text("{}", encoding="utf-8")
        (directory / "events.jsonl").write_text("", encoding="utf-8")
        if saved is not None:
            (directory / "report.json").write_text(json.dumps(saved), encoding="utf-8")
        return directory

    def test_reports_only_verdict_or_check_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            same = report("PASS", normal_motion="PASS")
            self.make_run(base, "run-same", same)
            self.make_run(base, "run-changed", report("PASS", normal_motion="PASS"))
            self.make_run(base / "retained", "run-archived")
            (base / "not-a-run").mkdir()
            current = {"run-same": same, "run-changed": report("FAIL", normal_motion="FAIL"),
                       "run-archived": report("PASS")}
            before = {p: p.stat().st_mtime_ns for p in base.rglob("*") if p.is_file()}
            result = reevaluate.reevaluate(base, evaluator=lambda directory: current[directory.name])
            self.assertEqual(result["runs_evaluated"], 3)
            self.assertEqual(result["reports_compared"], 2)
            self.assertEqual([row["run_id"] for row in result["verdict_or_check_changes"]], ["run-changed"])
            self.assertEqual(result["counts"], {"FAIL": 1, "PASS": 2})
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in base.rglob("*") if p.is_file()})

    def test_added_metrics_do_not_count_as_a_verdict_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            saved = report("PASS", normal_motion="PASS")
            self.make_run(base, "run", saved)
            current = dict(saved, platform={"recorded": False})
            result = reevaluate.reevaluate(base, evaluator=lambda directory: current)
            self.assertEqual(result["verdict_or_check_changes"], [])
            self.assertFalse(result["rows"][0]["report_unchanged"])

    def test_evaluator_exception_is_reported_not_hidden(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            self.make_run(base, "run", report("PASS"))

            def broken(directory):
                raise KeyError("boom")
            result = reevaluate.reevaluate(base, evaluator=broken)
            self.assertEqual(len(result["skipped"]), 1)
            self.assertEqual(result["runs_evaluated"], 0)


if __name__ == "__main__":
    unittest.main()
