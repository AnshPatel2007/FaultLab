"""Testbed attribution: a measured platform stall may explain a failure, never excuse one."""
import copy
import importlib.util
from pathlib import Path
import unittest

from test_evaluate import evaluator, fixture, resequence, MS
from test_cpu import cpu_fixture

SPEC = importlib.util.spec_from_file_location("testbed", Path(__file__).parents[1] / "host" / "testbed.py")
testbed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(testbed)

BOUNDS = [100000, 250000, 500000, 1000000, 1500000, 2000000, 5000000, 10000000, 20000000, -1]
NORMAL_LATENESS = 300_000  # an ordinary 0.3 ms wake-up


def bucket(lateness):
    for index, bound in enumerate(BOUNDS[:-1]):
        if lateness < bound:
            return index
    return len(BOUNDS) - 1


def with_probe(config, status, events, stalls=(), cpus=2):
    """Add consistent probe evidence; stalls are (cpu, scheduled_ns, lateness_ns)."""
    config = dict(config, configured_cpus=config.get("configured_cpus", cpus),
                  platform_probe=dict(testbed.PROBE_CONFIG))
    cpus = config["configured_cpus"]
    events = copy.deepcopy(events)
    finish = max(int(e["time_ns"]) for e in events if e["event"] == "measurement_end")

    def emit(role, name, t, a=0, b=0, c=0, d=0):
        events.append(dict(schema_version=1, run_id="fixture", role=role, generation=1, event=name,
                           time_ns=str(t), dropped=0, a=str(a), b=str(b), c=str(c), d=str(d)))

    emit("probe", "ready", 999 * MS, 20, cpus, 60, MS)
    for cpu in range(cpus):
        mine = [s for s in stalls if s[0] == cpu]
        totals = {"max": 0, "samples": 0, "stalls": 0}
        histogram = [0] * len(BOUNDS)
        for end in list(range(1250 * MS, finish, 250 * MS)) + [finish + 12 * MS]:
            inside = [s for s in mine if end - 250 * MS < s[1] + s[2] <= end]
            samples = 250
            window_max = max([NORMAL_LATENESS] + [s[2] for s in inside])
            emit("probe", "probe_window", end, cpu, window_max, samples, len(inside))
            totals["max"] = max(totals["max"], window_max)
            totals["samples"] += samples
            totals["stalls"] += len(inside)
            histogram[bucket(NORMAL_LATENESS)] += samples - len(inside)
            for stall in inside:
                histogram[bucket(stall[2])] += 1
        for stall in mine:
            emit("probe", "probe_stall", stall[1] + stall[2] + 100_000, cpu, stall[1], stall[2])
        emit("probe", "probe_summary", finish + 15 * MS, cpu, totals["max"], totals["samples"], totals["stalls"])
        for index, count in enumerate(histogram):
            emit("probe", "probe_histogram", finish + 15 * MS, cpu, index, count, BOUNDS[index])
    emit("probe", "final", finish + 20 * MS, 0, 0, 60)
    emit("runner", "child_exit", finish + 30 * MS, 8, 20, 0, 1)
    resequence(events)
    return config, status, events


def check(report, name):
    return next(c for c in report["checks"] if c["name"] == name)


def false_trip(config, status, events, at_ms=7200):
    """A no-fault run whose controller latches a stop after a bounded sensor call timed out."""
    events = copy.deepcopy(events)
    start = 1200 * MS
    tick = start + at_ms * MS
    detected = tick + 4_400_000
    for event in events:
        if event["role"] == "plant" and event["event"] == "plant_state" and int(event["time_ns"]) > detected:
            event["a"], event["c"] = "0", "1"
    events.append(dict(schema_version=1, run_id="fixture", role="controller", generation=1, event="fault_detected",
                       time_ns=str(detected), dropped=0, a="1", b="260", c="0", d="0"))
    resequence(events)
    return config, status, events, tick


class TestbedAttributionTests(unittest.TestCase):
    def test_clean_run_with_probe_passes_and_reports_the_testbed(self):
        report = evaluator.evaluate(*with_probe(*fixture()))
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["metrics"]["testbed"]["stalls"], 0)
        self.assertEqual(report["metrics"]["testbed"]["max_lateness_ns"], str(NORMAL_LATENESS))
        plain = evaluator.evaluate(*fixture())
        self.assertEqual([c["name"] for c in report["checks"]], [c["name"] for c in plain["checks"]])
        self.assertNotIn("testbed", plain["metrics"])

    def test_every_stall_in_the_window_is_listed_in_time_order(self):
        stalls = [(k % 2, 1200 * MS + (1000 + 400 * k) * MS, 2_500_000) for k in range(30)]
        report = evaluator.evaluate(*with_probe(*fixture(hook="none"), stalls=stalls))
        listed = report["metrics"]["testbed"]["stall_list"]
        self.assertEqual(len(listed), 30)
        self.assertEqual([int(s["offset_ns"]) for s in listed], sorted(int(s["offset_ns"]) for s in listed))

    def test_false_trip_inside_a_measured_stall_is_attributed(self):
        config, status, events, tick = false_trip(*fixture(hook="none"))
        self.assertEqual(check(evaluator.evaluate(config, status, events), "normal_motion")["verdict"], "FAIL")
        report = evaluator.evaluate(*with_probe(config, status, events, stalls=[(1, tick + 400_000, 4_000_000)]))
        motion = check(report, "normal_motion")
        self.assertEqual((motion["verdict"], motion["attribution"], motion["unattributed_verdict"]),
                         ("INCONCLUSIVE", "testbed", "FAIL"))
        self.assertIn("CPU 1 was unavailable", motion["attribution_detail"])
        self.assertEqual(report["verdict"], "INCONCLUSIVE")

    def test_false_trip_without_an_overlapping_stall_stays_fail(self):
        config, status, events, tick = false_trip(*fixture(hook="none"))
        report = evaluator.evaluate(*with_probe(config, status, events, stalls=[(1, tick + 900 * MS, 18 * MS)]))
        self.assertEqual(check(report, "normal_motion")["verdict"], "FAIL")
        self.assertEqual(report["verdict"], "FAIL")

    def test_a_stall_too_short_to_cover_the_timeout_stays_fail(self):
        config, status, events, tick = false_trip(*fixture(hook="none"))
        report = evaluator.evaluate(*with_probe(config, status, events, stalls=[(0, tick + 400_000, 2_100_000)]))
        self.assertEqual(check(report, "normal_motion")["verdict"], "FAIL")

    def test_a_timeout_other_than_etimedout_is_never_attributed(self):
        config, status, events, tick = false_trip(*fixture(hook="none"))
        next(e for e in events if e["event"] == "fault_detected")["b"] = "3"  # ESRCH: the sensor is gone
        report = evaluator.evaluate(*with_probe(config, status, events, stalls=[(1, tick + 400_000, 4_000_000)]))
        self.assertEqual(check(report, "normal_motion")["verdict"], "FAIL")

    def test_baseline_deadline_miss_is_never_explained_by_a_short_stall(self):
        config, status, events = fixture(profile="baseline")
        fault = 1200 * MS + 5000 * MS
        report = evaluator.evaluate(*with_probe(config, status, events, stalls=[(0, fault + 20 * MS, 17 * MS)]))
        self.assertEqual(check(report, "fault_to_brake")["verdict"], "FAIL")
        self.assertEqual(report["verdict"], "FAIL")
        self.assertNotIn("attribution", check(report, "fault_to_brake"))

    def test_cycle_overrun_is_attributed_only_when_stalls_cover_the_excess(self):
        config, status, events = fixture(hook="none")
        overrun = next(e for e in events if e["role"] == "controller" and e["event"] == "tick"
                       and int(e["time_ns"]) == 1200 * MS + 7000 * MS)
        overrun["a"] = str(45 * MS)  # 5 ms over the 40 ms budget
        end = int(overrun["time_ns"])
        covered = evaluator.evaluate(*with_probe(config, status, events, stalls=[(0, end - 20 * MS, 8 * MS)]))
        self.assertEqual(check(covered, "controller_cycle_budget")["verdict"], "INCONCLUSIVE")
        short = evaluator.evaluate(*with_probe(config, status, events, stalls=[(0, end - 20 * MS, 4 * MS)]))
        self.assertEqual(check(short, "controller_cycle_budget")["verdict"], "FAIL")

    def test_cpu_shortfall_is_weighed_against_stalls_on_that_cpu_only(self):
        config, status, events = cpu_fixture()
        for event in events:
            if event["role"] == "load_0" and event["event"] == "load_sample":
                event["b"] = str(int(event["b"]) * 48 // 90)
            if event["role"] == "load_0" and event["event"] == "load_end":
                event["b"] = str(2400 * MS)  # 100 ms short of 2.5 s
        load_begin = 1200 * MS + 5000 * MS
        stalls_cpu0 = [(0, load_begin + k * 500 * MS, 40 * MS) for k in range(1, 4)]
        explained = evaluator.evaluate(*with_probe(config, status, events, stalls=stalls_cpu0))
        self.assertEqual(check(explained, "cpu_pressure")["verdict"], "INCONCLUSIVE")
        elsewhere = evaluator.evaluate(*with_probe(config, status, events, stalls=[(1, s[1], s[2]) for s in stalls_cpu0]))
        self.assertEqual(check(elsewhere, "cpu_pressure")["verdict"], "FAIL")

    def test_incomplete_probe_evidence_never_helps(self):
        config, status, events, tick = false_trip(*fixture(hook="none"))
        config, status, events = with_probe(config, status, events, stalls=[(1, tick + 400_000, 4_000_000)])
        for tamper in ("final", "probe_summary"):
            with self.subTest(missing=tamper):
                reduced = [e for e in events if not (e["role"] == "probe" and e["event"] == tamper)]
                resequence(reduced)
                report = evaluator.evaluate(config, status, reduced)
                self.assertEqual(check(report, "evidence_complete")["verdict"], "INCONCLUSIVE")
                self.assertNotIn("attribution", check(report, "normal_motion"))

    def test_histogram_and_stall_counts_must_account_for_every_sample(self):
        config, status, events = with_probe(*fixture(), stalls=[(0, 1200 * MS + 3000 * MS, 3 * MS)])
        for name, field in (("probe_histogram", "c"), ("probe_stall", "c")):
            with self.subTest(event=name):
                tampered = copy.deepcopy(events)
                target = next(e for e in tampered if e["event"] == name)
                target[field] = str(int(target[field]) + 1) if name == "probe_histogram" else "1000"
                self.assertEqual(evaluator.evaluate(config, status, tampered)["verdict"], "INCONCLUSIVE")

    def test_probe_configuration_must_match_the_declared_probe(self):
        config, status, events = with_probe(*fixture())
        config["platform_probe"] = dict(config["platform_probe"], stall_ns="100000000")
        self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")


class OverlapTests(unittest.TestCase):
    def test_union_of_overlapping_stalls_counts_once(self):
        intervals = [{"cpu": 0, "begin": 10, "end": 20, "lateness": 10, "scheduled": 9},
                     {"cpu": 1, "begin": 15, "end": 30, "lateness": 15, "scheduled": 14},
                     {"cpu": 0, "begin": 40, "end": 50, "lateness": 10, "scheduled": 39}]
        self.assertEqual(testbed.overlap(intervals, 0, 100), 30)
        self.assertEqual(testbed.overlap(intervals, 18, 45), 17)
        self.assertEqual(testbed.overlap(intervals, 0, 100, cpu=1), 15)
        self.assertEqual(testbed.overlap(intervals, 60, 70), 0)

    def test_nothing_is_explained_without_excess_or_coverage(self):
        intervals = [{"cpu": 0, "begin": 10, "end": 20, "lateness": 10, "scheduled": 9}]
        self.assertIsNone(testbed.explain(intervals, 0, 100, 0))
        self.assertIsNone(testbed.explain(intervals, 0, 100, 11))
        self.assertEqual(testbed.explain(intervals, 0, 100, 10)["covered_ns"], 10)


if __name__ == "__main__":
    unittest.main()
