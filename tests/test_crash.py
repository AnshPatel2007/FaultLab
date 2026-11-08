"""Independent recovery traces: a dead sensor cannot authorize motion."""
import copy
import unittest
from test_evaluate import evaluator, fixture, resequence, find_check, MS


def crash_fixture(failed_starts=0, rearm=0, mode="exit"):
    config, status, events = fixture()
    config.update(hook="crash", rearm_ms=rearm, restart_limit=3,
                  restart_deadline_ns=str(2000*MS), restart_ready_ns=str(250*MS),
                  restart_backoff_ms=[100,250,500], restart_failures=failed_starts,
                  kill_signal=9, start_failure_code=75, restart_failure_mode=mode)
    start, fault, finish = 1200*MS, 6200*MS, 16200*MS
    events[:] = [e for e in events if not (
        (e["role"] == "sensor" and e["event"] == "final") or
        (e["event"] == "child_exit" and e["a"] == "1") or
        e["event"] == "fault_released" or
        (e["role"] == "controller" and e["event"] == "state" and e["a"] == "3"))]
    next(e for e in events if e["event"] == "fault_requested")["a"] = "3"
    next(e for e in events if e["event"] == "hook_after")["event"] = "hook_crash"

    def emit(role, name, t, a=0, b=0, c=0, d=0, generation=1):
        events.append(dict(schema_version=1, run_id="fixture", role=role, generation=generation,
                           event=name, time_ns=str(t), dropped=0, a=str(a), b=str(b), c=str(c), d=str(d)))

    emit("runner","crash_killed",fault+3*MS,11,1,9)
    emit("runner","child_exit",fault+4*MS,1,11,-9)
    emit("runner","sensor_exit",fault+5*MS,11,1,-9,1)
    emit("controller","sensor_disconnected",fault+6*MS,11,1,1)
    previous_exit = fault+5*MS
    recovered = None
    for attempt in range(1, min(failed_starts+1, 3)+1):
        generation, pid = attempt+1, 20+attempt
        scheduled = previous_exit+MS
        due = scheduled+config["restart_backoff_ms"][attempt-1]*MS
        emit("runner","restart_scheduled",scheduled,attempt,generation,config["restart_backoff_ms"][attempt-1],due)
        emit("runner","restart_attempt",due,attempt,generation,pid,due+250*MS)
        if attempt <= failed_starts:
            span, code, reason = (250*MS, -9, 3) if mode == "hang" else (0, 75, 0)
            emit("sensor","start_blocked" if mode == "hang" else "start_failed",due+MS,
                 0 if mode == "hang" else 75,generation=generation)
            emit("runner","child_exit",due+span+2*MS,1,pid,code)
            emit("runner","sensor_exit",due+span+3*MS,pid,generation,code,reason)
            emit("runner","restart_failed",due+span+4*MS,attempt,generation,code,reason)
            previous_exit = due+span+3*MS
            if attempt == 3:
                emit("runner","restart_exhausted",due+span+5*MS,attempt,generation,1)
        else:
            emit("sensor","ready",due+2*MS,pid,1,30,generation=generation)
            emit("runner","sensor_endpoint",due+3*MS,pid,1,generation,attempt)
            emit("controller","sensor_connected",due+4*MS,pid,1,generation)
            for sample in range(10):
                t = due+(5+sample*10)*MS
                emit("sensor","sample",t+1000,501+sample,t,1,generation=generation)
            emit("controller","sensor_validated",due+96*MS,generation,pid,10)
            recovered = due+97*MS
            emit("controller","state",recovered,3,0,10)
            emit("sensor","final",finish+20*MS,0,0,30,generation=generation)
            emit("runner","child_exit",finish+30*MS,1,pid,0,1)
    if rearm:
        requested = start+rearm*MS
        emit("runner","rearm_requested",requested,2)
        if recovered and requested >= recovered:
            arm = requested+10*MS
            emit("controller","armed",arm,2,7,10,generation)
            emit("controller","state",arm,1,5,2)
            for event in events:
                if event["role"] == "plant" and event["event"] == "plant_state" and int(event["time_ns"]) >= arm:
                    event.update(a="500000", c="0", d="2")
        else:
            emit("controller","rearm_rejected",requested+10*MS,2,0)
    resequence(events)
    return config, status, events


class CrashTests(unittest.TestCase):
    def test_crashed_generation_needs_no_final(self):
        report=evaluator.evaluate(*crash_fixture())
        self.assertEqual(report["verdict"],"PASS",report)
        self.assertEqual(report["metrics"]["restart_attempts"],1)

    def test_retry_then_recover(self):
        report=evaluator.evaluate(*crash_fixture(failed_starts=1))
        self.assertEqual(report["verdict"],"PASS",report)
        self.assertEqual(report["metrics"]["restart_attempts"],2)

    def test_rearm_after_recovery(self):
        report=evaluator.evaluate(*crash_fixture(rearm=11000))
        self.assertEqual(report["verdict"],"PASS",report)
        self.assertEqual(find_check(report,"explicit_rearm"),"PASS")

    def test_early_rearm_stays_rejected(self):
        report=evaluator.evaluate(*crash_fixture(rearm=5050))
        self.assertEqual(report["verdict"],"PASS",report)
        self.assertEqual(find_check(report,"premature_rearm_rejected"),"PASS")

    def test_exhaustion_preserves_recovery_failure_and_safe_hold(self):
        report=evaluator.evaluate(*crash_fixture(failed_starts=3,rearm=11000))
        self.assertEqual(report["verdict"],"FAIL",report)
        for name in ("evidence_complete","bounded_restart_policy","no_automatic_rearm","premature_rearm_rejected"):
            self.assertEqual(find_check(report,name),"PASS",report)
        self.assertEqual(find_check(report,"sensor_recovery"),"FAIL")
        self.assertTrue(report["metrics"]["restart_exhausted"])

    def test_missing_observed_exit_is_inconclusive(self):
        config,status,events=crash_fixture()
        events[:]=[e for e in events if e["event"]!="sensor_exit"]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_hung_start_is_timed_out_and_capped(self):
        report=evaluator.evaluate(*crash_fixture(failed_starts=3,mode="hang"))
        self.assertEqual(report["verdict"],"FAIL",report)
        self.assertEqual(find_check(report,"bounded_restart_policy"),"PASS")
        self.assertEqual(find_check(report,"restart_failure_injection"),"PASS")
        self.assertEqual(find_check(report,"no_automatic_rearm"),"PASS")

    def test_failure_fixture_mismatch_cannot_pass(self):
        config,status,events=crash_fixture(failed_starts=1)
        config["restart_failure_mode"]="hang"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"restart_failure_injection"),"FAIL")

    def test_recovery_deadline_is_measured(self):
        config,status,events=crash_fixture()
        validation=next(e for e in events if e["event"]=="sensor_validated")
        validation["time_ns"]=str(int(validation["time_ns"])+3000*MS)
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"sensor_recovery"),"FAIL")

    def test_rearm_using_old_generation_fails(self):
        config,status,events=crash_fixture(rearm=11000)
        next(e for e in events if e["event"]=="armed" and e["b"]=="7")["d"]="1"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"no_automatic_rearm"),"FAIL")

    def test_live_replacement_requires_final(self):
        config,status,events=crash_fixture()
        events[:]=[e for e in events if not(e["role"]=="sensor" and e["event"]=="final")]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_old_generation_cannot_confirm_recovery(self):
        config,status,events=crash_fixture()
        next(e for e in events if e["event"]=="sensor_connected")["c"]="1"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"sensor_recovery"),"FAIL")

    def test_wrong_channel_cannot_confirm_recovery(self):
        config,status,events=crash_fixture()
        next(e for e in events if e["event"]=="sensor_connected")["b"]="999"
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"sensor_recovery"),"FAIL")

    def test_ten_samples_are_required(self):
        config,status,events=crash_fixture()
        events.remove(next(e for e in events if e["event"]=="sample"))
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"sensor_recovery"),"FAIL")

    def test_early_retry_violates_backoff(self):
        config,status,events=crash_fixture()
        attempt=next(e for e in events if e["event"]=="restart_attempt")
        attempt["time_ns"]=str(int(attempt["time_ns"])-50*MS)
        attempt["d"]=str(int(attempt["d"])-50*MS)
        resequence(events)
        self.assertEqual(find_check(evaluator.evaluate(config,status,events),"bounded_restart_policy"),"FAIL")

    def test_fourth_attempt_violation_is_retained(self):
        config,status,events=crash_fixture(failed_starts=3)
        extra=copy.deepcopy(next(e for e in events if e["event"]=="restart_attempt"))
        extra.update(a="4",b="5",c="24",time_ns=str(7500*MS),d=str(7750*MS))
        events.append(extra)
        resequence(events)
        report=evaluator.evaluate(config,status,events)
        self.assertEqual(find_check(report,"bounded_restart_policy"),"FAIL",report)

    def test_missing_controller_final_is_not_excused(self):
        config,status,events=crash_fixture()
        events[:]=[e for e in events if not(e["role"]=="controller" and e["event"]=="final")]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")

    def test_missing_initial_sensor_ready_does_not_crash_evaluator(self):
        config,status,events=crash_fixture()
        events[:]=[e for e in events if not(e["role"]=="sensor" and e["generation"]==1 and e["event"]=="ready")]
        resequence(events)
        self.assertEqual(evaluator.evaluate(config,status,events)["verdict"],"INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
