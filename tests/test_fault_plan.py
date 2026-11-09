"""Configurable fault timing and the slow-reply fault must keep evidence-first verdicts."""
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_evaluate import fixture, resequence, find_check, MS

SPEC = importlib.util.spec_from_file_location("evaluate", Path(__file__).parents[1] / "host" / "evaluate.py")
evaluator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluator)


def emit(events, role, name, t, a=0, b=0, c=0, d=0):
    events.append(dict(schema_version=1, run_id="fixture", role=role, generation=1, event=name,
                       time_ns=str(t), dropped=0, a=str(a), b=str(b), c=str(c), d=str(d)))


def slow_reply(outcome="stopped", delay_ms=5, replies=3, measured_ms=None, keep_end=True, keep_hook=True):
    """Turn recorded stall/no-fault evidence into slow-reply evidence with the same plant response."""
    base = {"stopped": fixture(hook="after"), "late": fixture(profile="baseline", hook="after"),
            "tolerated": fixture(hook="none")}[outcome]
    config, status, events = base
    config = dict(config, hook="delay", delay_ns=str(delay_ms * MS))
    events = [e for e in events if e["event"] not in ("hook_after", "fault_stopped")]
    start = 1200 * MS
    fault, release = start + 5000 * MS, start + 8000 * MS
    if outcome == "tolerated":
        emit(events, "runner", "fault_requested", fault, 5, 11)
        emit(events, "runner", "fault_released", release, 11)
    for e in events:
        if e["event"] == "fault_requested":
            e["a"] = "5"
    if keep_hook:
        emit(events, "sensor", "hook_delay", fault + MS, delay_ms * MS)
    for i in range(replies):
        emit(events, "sensor", "sample", fault + (i + 2) * 10 * MS, 500 + i, fault, 1, (measured_ms or delay_ms) * MS)
    if keep_end:
        emit(events, "sensor", "delay_end", release + MS, replies)
    resequence(events)
    return config, status, events


class SlowReplyTests(unittest.TestCase):
    def test_tolerated_slow_reply_passes_without_a_brake(self):
        report = evaluator.evaluate(*slow_reply("tolerated"))
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(find_check(report, "delay_tolerated"), "PASS")
        self.assertEqual(find_check(report, "deterministic_fault"), "PASS")
        self.assertEqual(report["metrics"]["delay_outcome"], "tolerated")
        self.assertEqual(report["metrics"]["injected_delay"],
                         {"requested_ns": str(5 * MS), "replies": 3, "min_ns": str(5 * MS), "p50_ns": str(5 * MS), "max_ns": str(5 * MS)})
        self.assertNotIn("fault_to_brake", [c["name"] for c in report["checks"]])
        # Consumers (compare-stall.ps1 under StrictMode, the UI) read these keys on every fault run.
        self.assertIsNone(report["metrics"]["fault_to_brake_ns"])
        self.assertIsNone(report["metrics"]["fault_to_stationary_ns"])

    def test_stopped_slow_reply_uses_the_existing_brake_contracts(self):
        report = evaluator.evaluate(*slow_reply("stopped"))
        self.assertEqual(report["verdict"], "PASS")
        for name in ("deterministic_fault", "fault_to_brake", "fault_to_stationary", "no_automatic_rearm"):
            self.assertEqual(find_check(report, name), "PASS", name)
        self.assertEqual(report["metrics"]["delay_outcome"], "stopped")

    def test_late_brake_after_a_slow_reply_fails(self):
        report = evaluator.evaluate(*slow_reply("late", delay_ms=60))
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(find_check(report, "fault_to_brake"), "FAIL")

    def test_missing_or_contradicting_delay_evidence_never_passes(self):
        for name, kwargs in (("no hook", dict(keep_hook=False)), ("no end", dict(keep_end=False)),
                             ("short hold", dict(measured_ms=4)), ("no replies", dict(replies=0))):
            for outcome in ("tolerated", "stopped"):
                with self.subTest(case=name, outcome=outcome):
                    report = evaluator.evaluate(*slow_reply(outcome, **kwargs))
                    self.assertEqual(find_check(report, "deterministic_fault"), "INCONCLUSIVE")
                    self.assertNotEqual(report["verdict"], "PASS")

    def test_delay_end_count_must_match_the_delayed_replies(self):
        config, status, events = slow_reply("tolerated")
        next(e for e in events if e["event"] == "delay_end")["a"] = "7"
        self.assertNotEqual(evaluator.evaluate(config, status, events)["verdict"], "PASS")

    def test_delayed_reply_outside_a_slow_reply_run_is_inconclusive(self):
        config, status, events = fixture(hook="after")
        emit(events, "sensor", "sample", 7000 * MS, 1, 7000 * MS, 1, 3 * MS)
        resequence(events)
        report = evaluator.evaluate(config, status, events)
        self.assertEqual(find_check(report, "evidence_complete"), "INCONCLUSIVE")


class FaultPlanTests(unittest.TestCase):
    def test_non_default_fault_time_and_duration_are_evaluated(self):
        report = evaluator.evaluate(*fixture(hook="after", fault_ms=3000, release_ms=4000, rearm=7000))
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(find_check(report, "explicit_rearm"), "PASS")

    def test_default_plan_keeps_the_original_timing_window(self):
        report = evaluator.evaluate(*fixture(hook="after"))
        during = report["metrics"]["controller_timing"]["during"]
        self.assertGreater(during["samples"], 400)  # 5–10 s window at 10 ms

    def test_unsupported_plans_are_inconclusive(self):
        cases = [dict(fault_ms=500), dict(fault_ms=12500), dict(release_ms=5050), dict(release_ms=14500),
                 dict(fault_ms="5000"), dict(delay_ns=str(5 * MS)), dict(delay_ns="abc")]
        for change in cases:
            with self.subTest(change=change):
                config, status, events = fixture(hook="after")
                config.update(change)
                self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")
        for change in (dict(fault_ms=4000), dict(release_ms=9000)):
            with self.subTest(no_fault=change):
                config, status, events = fixture(hook="none")
                config.update(change)
                self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")
        for delay in ("0", str(MS // 2), str(1001 * MS)):
            with self.subTest(delay=delay):
                config, status, events = slow_reply("stopped")
                config["delay_ns"] = delay
                self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")



sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from workbench import validate_start, RequestError  # noqa: E402
from reporting import reproduce  # noqa: E402


class WorkbenchFaultPlanTests(unittest.TestCase):
    def start(self, **body):
        return validate_start(dict(fixture='conveyor', profile='hardened', **body))

    def test_defaults_reproduce_the_original_schedule_and_rearm(self):
        for scenario in ('stall-after', 'stall-before', 'sensor-crash'):
            plan, _, rearm = self.start(scenario=scenario, scheduled_rearm=True)
            self.assertEqual(plan['plan'], {'fault_ms': 5000, 'release_ms': 8000, 'delay_ms': 0})
            self.assertEqual(rearm, 11000)
        plan, _, rearm = self.start(scenario='slow-reply')
        self.assertEqual((plan['hook'], plan['plan']['delay_ms'], rearm), ('delay', 5, 0))

    def test_custom_plan_moves_the_rearm_after_the_fault(self):
        plan, _, rearm = self.start(scenario='stall-after', fault_ms=3000, fault_duration_ms=1000, scheduled_rearm=True)
        self.assertEqual((plan['plan']['release_ms'], rearm), (4000, 7000))
        plan, _, rearm = self.start(scenario='slow-reply', fault_ms=12000, fault_duration_ms=2000, delay_ms=60, scheduled_rearm=True)
        self.assertEqual((plan['plan'], rearm), ({'fault_ms': 12000, 'release_ms': 14000, 'delay_ms': 60}, 14500))

    def test_out_of_range_or_misplaced_plans_are_refused(self):
        bad = [dict(scenario='stall-after', fault_ms=999), dict(scenario='stall-after', fault_ms=12001),
               dict(scenario='stall-after', fault_duration_ms=99), dict(scenario='stall-after', fault_ms=10000, fault_duration_ms=4001),
               dict(scenario='stall-after', fault_ms=True), dict(scenario='stall-after', fault_ms='5000'),
               dict(scenario='stall-after', delay_ms=5), dict(scenario='slow-reply', delay_ms=0),
               dict(scenario='slow-reply', delay_ms=1001), dict(scenario='normal', fault_ms=4000),
               dict(scenario='cpu-pressure', fault_duration_ms=2000), dict(scenario='stall-after', unknown=1)]
        for body in bad:
            with self.subTest(body=body), self.assertRaises(RequestError):
                self.start(**body)

    def test_reproduction_command_carries_the_fault_plan(self):
        config, _, _ = fixture(hook='after', fault_ms=3000, release_ms=4000)
        self.assertIn('-FaultAtMs 3000 -FaultDurationMs 1000', reproduce(config))
        config, _, _ = slow_reply('stopped', delay_ms=60)
        self.assertTrue(reproduce(config).endswith('-Hook delay -DelayMs 60'))
        self.assertNotIn('FaultAtMs', reproduce(fixture(hook='after')[0]))
        for change in (dict(fault_ms=500), dict(delay_ns='1500000'), dict(delay_ns='x; rm')):
            config, _, _ = slow_reply('stopped')
            config.update(change)
            self.assertNotIn('run-conveyor.ps1', reproduce(config))


if __name__ == "__main__":
    unittest.main()
