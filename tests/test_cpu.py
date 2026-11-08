"""CPU scenario must prove real, bounded work on every configured processor."""
import unittest
from test_evaluate import evaluator, fixture, resequence, find_check, MS


def cpu_fixture():
    config, status, events = fixture(hook="none")
    config.update(hook="cpu", configured_cpus=2, load_workers=2, load_start_ms=5000,
                  load_end_ms=10000, load_priority=5, load_min_cpu_ns="2500000000")
    start = 1200*MS

    def emit(role, name, time, a=0, b=0, c=0, d=0):
        events.append(dict(schema_version=1, run_id="fixture", role=role, generation=1, event=name,
                           time_ns=str(time), dropped=0, a=str(a), b=str(b), c=str(c), d=str(d)))

    emit("runner", "load_requested", start+MS, 2, start+5000*MS, start+10000*MS, 5)
    for cpu in range(2):
        role = f"load_{cpu}"
        emit(role, "ready", 1000*MS, 14+cpu, cpu, 5, 1 << cpu)
        emit(role, "load_begin", start+5000*MS, cpu, 100*MS, start+10000*MS, 1 << cpu)
        for offset in range(250, 5000, 250):
            emit(role, "load_sample", start+(5000+offset)*MS, cpu, offset*MS*9//10, offset*MS, offset*4096)
        emit(role, "load_end", start+10000*MS, cpu, 4500*MS, 5000*MS, 0)
        emit(role, "final", start+10001*MS, 0, 0, 5)
        emit("runner", "child_exit", start+10010*MS, 4+cpu, 14+cpu, 0, 0)
    resequence(events)
    return config, status, events


class CpuTests(unittest.TestCase):
    def test_measured_load_passes(self):
        report = evaluator.evaluate(*cpu_fixture())
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["metrics"]["load_workers"][1]["cpu_fraction"], .9)

    def test_affinity_cannot_be_faked(self):
        args = cpu_fixture()
        next(e for e in args[2] if e["role"] == "load_1" and e["event"] == "ready")["d"] = "1"
        self.assertEqual(evaluator.evaluate(*args)["verdict"], "INCONCLUSIVE")

    def test_missing_schedule_is_inconclusive(self):
        config, status, events = cpu_fixture()
        events = [e for e in events if e["event"] != "load_requested"]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")

    def test_schedule_uses_recorded_start_exactly(self):
        args = cpu_fixture()
        request = next(e for e in args[2] if e["event"] == "load_requested")
        request["b"] = str(int(request["b"])-210)
        self.assertEqual(find_check(evaluator.evaluate(*args), "cpu_pressure"), "FAIL")

    def test_wrong_owned_exit_is_inconclusive(self):
        args = cpu_fixture()
        next(e for e in args[2] if e["event"] == "child_exit" and e["a"] == "2")["b"] = "99"
        self.assertEqual(evaluator.evaluate(*args)["verdict"], "INCONCLUSIVE")

    def test_missing_worker_is_inconclusive(self):
        config, status, events = cpu_fixture()
        events = [e for e in events if e["role"] != "load_1"]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")

    def test_insufficient_cpu_time_fails(self):
        args = cpu_fixture()
        for e in args[2]:
            if e["role"] == "load_1" and e["event"] in {"load_sample", "load_end"}:
                e["b"] = str(int(e["b"])//3)
        report = evaluator.evaluate(*args)
        self.assertEqual(find_check(report, "cpu_pressure"), "FAIL")
        self.assertEqual(report["verdict"], "FAIL")

    def test_missing_cpu_clock_tail_is_inconclusive(self):
        config, status, events = cpu_fixture()
        events = [e for e in events if not(e["role"] == "load_0" and e["event"] == "load_end")]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")

    def test_early_end_fails(self):
        args = cpu_fixture()
        for e in args[2]:
            if e["role"] == "load_0" and e["event"] == "load_end":
                e["time_ns"] = str(int(e["time_ns"])-100*MS)
                e["c"] = str(4900*MS)
        resequence(args[2])
        self.assertEqual(find_check(evaluator.evaluate(*args), "cpu_pressure"), "FAIL")

    def test_cpu_overrun_is_retained_with_missing_other_evidence(self):
        args = cpu_fixture()
        next(e for e in args[2] if e["role"] == "controller" and e["event"] == "tick" and
             int(e["time_ns"]) == 7000*MS)["a"] = str(51*MS)
        next(e for e in args[2] if e["role"] == "load_1" and e["event"] == "final")["b"] = "1"
        report = evaluator.evaluate(*args)
        self.assertEqual(report["verdict"], "INCONCLUSIVE")
        self.assertEqual(find_check(report, "controller_cycle_budget"), "FAIL")
        self.assertEqual(report["metrics"]["controller_timing"]["during"]["max_ns"], str(51*MS))

    def test_unloaded_run_cannot_claim_load(self):
        config, status, events = cpu_fixture()
        config["hook"] = "none"
        self.assertEqual(evaluator.evaluate(config, status, events)["verdict"], "INCONCLUSIVE")

    def test_percentiles_and_missed_whole_periods(self):
        result = evaluator.timing_statistics([{"a": x*MS} for x in (10, 10, 11, 20, 51)], 10*MS)
        self.assertEqual(result["p50_ns"], str(11*MS))
        self.assertEqual(result["p99_ns"], str(51*MS))
        self.assertEqual(result["missed_periods"], 5)
        self.assertIsNone(evaluator.timing_statistics([], 10*MS)["p50_ns"])


if __name__ == "__main__":
    unittest.main()
