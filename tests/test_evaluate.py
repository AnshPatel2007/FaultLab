"""Behavioral evidence tests: failures and missing data must not become passes."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("evaluate", Path(__file__).parents[1] / "host" / "evaluate.py")
evaluator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluator)
MS = 1_000_000


def fixture(profile="hardened", hook="after", rearm=0, fault_ms=5000, release_ms=8000):
    config = dict(schema_version=1, timing_profile="qnx-vm-v2", profile=profile, hook=hook, duration_ms=15000,
                  fault_ms=fault_ms, release_ms=release_ms, rearm_ms=rearm, speed_um_s=500000,
                  valid_samples=10, period_ns=str(10*MS), rpc_timeout_ns=str(2*MS),
                  freshness_ns=str(50*MS), lease_ns=str(200*MS), cycle_limit_ns=str(40*MS),
                  discontinuity_ns=str(100*MS), brake_limit_ns=str(50*MS), stationary_limit_ns=str(250*MS))
    events = []
    start = 1200*MS
    fault, release, finish = start+fault_ms*MS, start+release_ms*MS, start+15000*MS
    brake = fault+(200 if profile == "baseline" else 10)*MS
    stationary = brake+100*MS
    armed = start+rearm*MS+10*MS if rearm > release_ms else None

    def emit(role, name, t, a=0, b=0, c=0, d=0):
        events.append(dict(schema_version=1, run_id="fixture", role=role, generation=1,
                           event=name, time_ns=str(t), dropped=0, a=str(a), b=str(b), c=str(c), d=str(d)))

    for role, pid, priority in (("sensor",11,30),("controller",12,40),("plant",13,50)):
        emit(role,"ready",1000*MS,pid,1,priority)
    emit("controller","armed",1090*MS,1,0,10)
    emit("controller","state",1090*MS,1)
    emit("runner","run_start",start,start-100*MS,start,500000)
    if hook != "none":
        emit("runner","fault_requested",fault,1 if hook == "before" else 2,11)
        emit("sensor","hook_"+hook,fault+MS)
        emit("runner","fault_stopped",fault+2*MS,1,11,17)
        emit("plant","brake_applied",brake,6 if profile == "baseline" else 5,500000)
        emit("plant","stationary",stationary)
        emit("runner","fault_released",release,11)
        detected = release+5*MS if profile == "baseline" else fault+3*MS
        emit("controller","fault_detected",detected,1,260)
        emit("controller","state",detected,2)
        emit("controller","state",release+110*MS,3,0,10)
        if rearm:
            emit("runner","rearm_requested",start+rearm*MS,2)
            if armed:
                emit("controller","armed",armed,2,7,10)
                emit("controller","state",armed,1)
            else:
                emit("controller","rearm_rejected",start+rearm*MS+10*MS,2,0)
    for t in range(start, finish+1, 10*MS):
        emit("plant","tick",t,10*MS)
        if hook == "none" or t < brake or (armed and t >= armed):
            speed, braking = 500000, 0
        elif t < stationary:
            speed, braking = int(500000*(stationary-t)/(stationary-brake)), 1
        else:
            speed, braking = 0, 1
        emit("plant","plant_state",t,speed,0,braking,1)
        if not (profile == "baseline" and hook != "none" and fault <= t < release):
            gap = (release_ms-fault_ms+10)*MS if profile == "baseline" and hook != "none" and t == release else 10*MS
            emit("controller","tick",t,gap)
    emit("runner","measurement_end",finish)
    emit("runner","cleanup",finish+10*MS)
    for role, number, priority in (("sensor",1,30),("controller",2,40),("plant",3,50)):
        emit(role,"final",finish+20*MS,0,0,priority)
        emit("runner","child_exit",finish+30*MS,number,10+number,0,1)
    emit("runner","run_end",finish+40*MS)
    resequence(events)
    return config, dict(schema_version=1,state="COMPLETE",exit_code=0), events


def resequence(events):
    events.sort(key=lambda e: int(e["time_ns"]))
    sequences = {}
    for receive, e in enumerate(events, 1):
        producer = (e["role"], e["generation"])
        sequences[producer] = sequences.get(producer,0)+1
        e["sequence"] = sequences[producer]
        e["receive_sequence"] = receive


def find_check(report, name):
    return next(c for c in report["checks"] if c["name"] == name)["verdict"]


class EvidenceTests(unittest.TestCase):
    def test_hardened_passes(self):
        for hook in ("before", "after"):
            self.assertEqual(evaluator.evaluate(*fixture(hook=hook))["verdict"], "PASS")

    def test_baseline_keeps_real_failures(self):
        report = evaluator.evaluate(*fixture(profile="baseline"))
        self.assertEqual(report["verdict"], "FAIL")
        for name in ("fault_to_brake","fault_to_stationary","controller_cycle_budget"):
            self.assertEqual(find_check(report,name),"FAIL")

    def test_explicit_rearm(self):
        report = evaluator.evaluate(*fixture(rearm=11000))
        self.assertEqual(report["verdict"],"PASS")
        self.assertEqual(find_check(report,"explicit_rearm"),"PASS")

    def test_premature_rearm_is_rejected(self):
        self.assertEqual(evaluator.evaluate(*fixture(rearm=6000))["verdict"],"PASS")

    def test_no_fault(self):
        self.assertEqual(evaluator.evaluate(*fixture(hook="none"))["verdict"],"PASS")

    def test_cycle_gap_above_declared_profile_fails(self):
        config,status,events=fixture(hook="none")
        next(e for e in events if e["role"]=="controller" and e["event"]=="tick")["a"]=str(45*MS)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"controller_cycle_budget"),"FAIL")

    def test_truncated_stream_cannot_pass(self):
        config,status,events=fixture()
        self.assertEqual(evaluator.evaluate(config,status,events[:-4])["verdict"],"INCONCLUSIVE")

    def test_missing_event_cannot_pass(self):
        config,status,events=fixture()
        events.pop(300)
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_drop_counter_cannot_pass(self):
        config,status,events=fixture()
        events[400]["dropped"]=1
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_incomplete_run_preserves_observed_failures(self):
        config,status,events=fixture(profile="baseline")
        report=evaluator.evaluate(config,status,events[:-4])
        self.assertEqual(report["verdict"],"INCONCLUSIVE")
        self.assertEqual(find_check(report,"fault_to_brake"),"FAIL")

    def test_no_auto_rearm(self):
        config,status,events=fixture()
        sample=next(e for e in events if e["role"]=="plant" and e["event"]=="plant_state"
                    and int(e["time_ns"])>12000*MS)
        sample["a"]="500000"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"no_automatic_rearm"),"FAIL")

    def test_rearm_without_authorization_fails(self):
        config,status,events=fixture(rearm=11000)
        events[:]=[e for e in events if e["event"]!="rearm_requested"]
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"no_automatic_rearm"),"FAIL")

    def test_wrong_hook_cannot_pass(self):
        config,status,events=fixture()
        next(e for e in events if e["event"]=="hook_after")["event"]="hook_before"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"deterministic_fault"),"INCONCLUSIVE")

    def test_stationary_missing_with_complete_telemetry_fails(self):
        config,status,events=fixture()
        events[:]=[e for e in events if e["event"]!="stationary"]
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"fault_to_stationary"),"FAIL")

    def test_plant_discontinuity_does_not_become_a_safe_stop(self):
        config,status,events=fixture()
        event=copy.deepcopy(next(e for e in events if e["role"]=="plant" and e["event"]=="tick"))
        event.update(event="discontinuity",time_ns=str(6250*MS),a=str(110*MS))
        events.append(event)
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"fault_to_stationary"),"INCONCLUSIVE")

    def test_time_order_is_checked(self):
        config,status,events=fixture()
        events[100]["time_ns"]="1"
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_numeric_timestamp_is_rejected(self):
        config,status,events=fixture()
        events[100]["time_ns"]=10
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_evaluator_does_not_mutate_raw_evidence(self):
        arguments=fixture()
        original=copy.deepcopy(arguments)
        evaluator.evaluate(*arguments)
        self.assertEqual(arguments,original)

    def test_malformed_json_shapes_are_inconclusive(self):
        for index in range(3):
            arguments = list(fixture())
            arguments[index] = [] if index < 2 else [None]
            self.assertEqual(evaluator.evaluate(*arguments)["verdict"], "INCONCLUSIVE")

    def test_directory_rejects_nonobject_configuration_without_crashing(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for config in ([], None, "invalid", 1, True):
                with self.subTest(config=config):
                    (directory / "config.json").write_text(json.dumps(config), encoding="utf-8")
                    report = evaluator.evaluate_directory(directory)
                    self.assertEqual(report["verdict"], "INCONCLUSIVE")
                    self.assertEqual(report["exit_code"], 2)
                    self.assertIn("Configuration must be an object", report["checks"][0]["detail"])

    def test_invalid_numeric_configuration_is_inconclusive(self):
        for field in ("valid_samples", "rearm_ms", "speed_um_s"):
            for value in (None, [], {}, "10", True, -1):
                with self.subTest(field=field, value=value):
                    config, status, events = fixture(rearm=11000)
                    config[field] = value
                    report = evaluator.evaluate(config, status, events)
                    self.assertEqual(report["verdict"], "INCONCLUSIVE")
                    self.assertIn(field, report["checks"][0]["detail"])


if __name__ == "__main__":
    unittest.main()
