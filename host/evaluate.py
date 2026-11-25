"""Evaluate measured conveyor evidence. No host clock is used for deadlines."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
import sys

# Also support existing importlib-based consumers that load this file directly.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from contracts import Contracts
import testbed

ROLES = {"runner", "sensor", "controller", "plant", "load_0", "load_1", "load_2", "load_3", "probe"}
EVENTS = {
    "ready", "tick", "sample", "state", "armed", "fault_detected", "brake_applied",
    "stationary", "plant_state", "lease_expired", "hook_before", "hook_after", "final",
    "error", "discontinuity", "run_start", "fault_requested", "fault_stopped",
    "fault_released", "rearm_requested", "rearm_rejected", "measurement_end",
    "child_exit", "cleanup", "run_end", "aborted",
    "hook_crash", "crash_killed", "sensor_exit", "restart_scheduled", "restart_attempt",
    "restart_failed", "restart_exhausted", "sensor_endpoint", "sensor_connected",
    "sensor_disconnected", "sensor_validated", "start_failed", "endpoint_rejected",
    "start_blocked", "sensor_connect_failed", "load_requested", "load_begin", "load_sample", "load_end",
    "hook_delay", "delay_end", "probe_window", "probe_stall", "probe_summary", "probe_histogram",
    "probe_dropped", "load_continuity",
}
# Controller fault_detected reasons (src/conveyor.h cv_reason) that a testbed stall can explain.
REASON_TIMEOUT, REASON_GAP, REASON_PLANT = 1, 3, 4
QNX_ETIMEDOUT = 260
MS = 1_000_000
DEFAULT_FAULT_MS, DEFAULT_RELEASE_MS = 5000, 8000


def fault_plan(config):
    """Validated fault time, release time and reply delay; defaults match the original fixed plan."""
    fault_ms, release_ms = config.get("fault_ms", DEFAULT_FAULT_MS), config.get("release_ms", DEFAULT_RELEASE_MS)
    delay = config.get("delay_ns", "0")
    if (type(fault_ms) is not int or type(release_ms) is not int or not 1000 <= fault_ms <= 12000 or
            not fault_ms + 100 <= release_ms <= 14000 or not isinstance(delay, str) or not delay.isdigit()):
        raise ValueError("Unsupported fault plan")
    delay_ns = int(delay)
    if (config["hook"] == "delay") != (delay_ns != 0) or (delay_ns and not MS <= delay_ns <= 1000 * MS):
        raise ValueError("Unsupported reply delay")
    if config["hook"] in {"none", "cpu"} and (fault_ms, release_ms) != (DEFAULT_FAULT_MS, DEFAULT_RELEASE_MS):
        raise ValueError("No-fault and CPU runs use the fixed 5 s schedule")
    return fault_ms, release_ms, delay_ns


def delay_contract(config, select, check, metrics, complete, fault, faults, start, finish):
    """Slow reply: the sensor held each request for the requested time, only inside the window."""
    _, release_ms, requested = fault_plan(config)
    hooks, ends = select("sensor", "hook_delay", start, finish), select("sensor", "delay_end", start, finish)
    released, stopped = select("runner", "fault_released", start, finish), select("runner", "fault_stopped", start, finish)
    delayed = [e for e in select("sensor", "sample", start, finish) if e["d"] != 0]
    injected = (fault is not None and len(faults) == 1 and faults[0]["a"] == 5 and len(hooks) == len(ends) == len(released) == 1
                and not stopped and fault <= hooks[0]["t"] <= fault + 100 * MS and hooks[0]["a"] == requested
                and released[0]["t"] >= start + release_ms * MS and released[0]["a"] == faults[0]["b"]
                and released[0]["t"] <= ends[0]["t"] <= released[0]["t"] + requested + 100 * MS
                and bool(delayed) and ends[0]["a"] == len(delayed)
                and all(hooks[0]["t"] < e["t"] <= ends[0]["t"] and e["d"] >= requested for e in delayed))
    measured = sorted(e["d"] for e in delayed)
    metrics["injected_delay"] = {"requested_ns": str(requested), "replies": len(measured),
                                 **({"min_ns": str(measured[0]), "p50_ns": str(measured[(len(measured) + 1) // 2 - 1]),
                                     "max_ns": str(measured[-1])} if measured else {})}
    check("deterministic_fault", "PASS" if injected and complete else "INCONCLUSIVE",
          "Requested delay, sensor hook, every delayed reply held at least the requested time, release and delay end must agree")
    return injected


def motion_loss(config, select, start, end):
    """Where the controller latched its first stop before the fault, as a violation window.

    Only a bounded RPC that timed out (ETIMEDOUT) or an overrun control cycle can be
    weighed against testbed stalls; any other cause stays the code's responsibility."""
    detections = select("controller", "fault_detected", start, end)
    if not detections:
        return None
    first = detections[0]
    ticks = select("controller", "tick", before=first["t"])
    if not ticks:
        return None
    tick = ticks[-1]
    if first["a"] in (REASON_TIMEOUT, REASON_PLANT) and first["b"] == QNX_ETIMEDOUT:
        # The bounded call began after this cycle's tick; a stall must cover all of it
        # except the time an answer takes on an idle target.
        return {"begin": tick["t"], "end": first["t"],
                "excess": int(config["rpc_timeout_ns"]) - testbed.RPC_SERVICE_ALLOWANCE_NS}
    if first["a"] == REASON_GAP:
        return {"begin": tick["t"] - tick["a"], "end": tick["t"], "excess": tick["a"] - int(config["cycle_limit_ns"])}
    return None


def timing_statistics(ticks, period):
    """Nearest-rank percentiles and conservative whole additional periods per gap."""
    gaps = sorted(e["a"] for e in ticks)
    if not gaps:
        return {"samples": 0, "p50_ns": None, "p95_ns": None, "p99_ns": None,
                "max_ns": None, "missed_periods": None}
    result = {"samples": len(gaps), "max_ns": str(gaps[-1]),
              "missed_periods": sum(max(0, gap // period - 1) for gap in gaps)}
    for percentile in (50, 95, 99):
        result[f"p{percentile}_ns"] = str(gaps[(len(gaps)*percentile + 99)//100 - 1])
    return result


def load_evidence(config, select, sequences, problems):
    """Require every configured worker's independent identity, CPU clock and cleanup."""
    if len(select("runner", "load_requested")) != 1:
        problems.append("Missing/duplicate CPU schedule")
    for cpu in range(config["load_workers"]):
        role = f"load_{cpu}"
        ready, final = select(role, "ready"), select(role, "final")
        begins, ends, samples = select(role, "load_begin"), select(role, "load_end"), select(role, "load_sample")
        exits = [e for e in select("runner", "child_exit") if e["a"] == 4+cpu]
        if (len(ready) != 1 or ready[0]["a"] <= 0 or ready[0]["b"] != cpu or
                ready[0]["c"] != 5 or ready[0]["d"] != 1 << cpu):
            problems.append(f"Missing/invalid {role} priority or affinity")
        if (len(final) != 1 or final[0]["a"] != 0 or final[0]["b"] != 0 or
                final[0]["sequence"] != sequences.get((role, 1))):
            problems.append(f"Missing/invalid {role} final record")
        if (len(exits) != 1 or exits[0]["c"] != 0 or len(ready) != 1 or
                exits[0]["b"] != ready[0]["a"] or len(final) != 1 or exits[0]["t"] < final[0]["t"]):
            problems.append(f"Missing/invalid {role} owned exit")
        if len(begins) != 1 or len(ends) != 1 or not samples:
            problems.append(f"Missing/duplicate {role} CPU measurement")
            continue
        begin, end = begins[0], ends[0]
        if (begin["a"] != cpu or begin["b"] < 0 or begin["d"] != 1 << cpu or end["a"] != cpu or
                end["d"] != 0 or not ready or not final or
                not ready[0]["t"] < begin["t"] < end["t"] <= final[0]["t"]):
            problems.append(f"Invalid {role} load boundaries")
        previous_cpu = previous_wall = previous_iterations = 0
        for sample in samples:
            if (sample["a"] != cpu or not begin["t"] < sample["t"] < end["t"] or
                    sample["b"] <= previous_cpu or sample["c"] <= previous_wall or
                    sample["d"] <= previous_iterations or sample["b"] > sample["c"] + 10_000_000):
                problems.append(f"Invalid {role} cumulative CPU samples")
            previous_cpu, previous_wall, previous_iterations = sample["b"], sample["c"], sample["d"]
        if (end["b"] < previous_cpu or end["c"] < previous_wall or end["b"] > end["c"] + 10_000_000 or
                abs(end["t"]-begin["t"]-end["c"]) > 10_000_000):
            problems.append(f"Invalid {role} final CPU measurement")


def load_contracts(config, select, check, metrics, complete, start, finish):
    """Returns CPU-time shortfalls only when they are the sole reason the stimulus failed."""
    requested = select("runner", "load_requested", start, finish)
    scheduled_begin = start + config["load_start_ms"] * 1_000_000
    scheduled_end = start + config["load_end_ms"] * 1_000_000
    schedule_ok = (len(requested) == 1 and requested[0]["a"] == config["load_workers"] and
                   requested[0]["b"] == scheduled_begin and requested[0]["c"] == scheduled_end and
                   requested[0]["d"] == 5 and requested[0]["t"] < scheduled_begin)
    windows_ok = True
    workers, shortfalls = [], []
    minimum = int(config["load_min_cpu_ns"])
    for cpu in range(config["load_workers"]):
        begins, ends = select(f"load_{cpu}", "load_begin"), select(f"load_{cpu}", "load_end")
        if len(begins) != 1 or len(ends) != 1:
            windows_ok = False
            continue
        begin, end = begins[0], ends[0]
        bounded = (scheduled_begin <= begin["t"] <= scheduled_begin + 100_000_000 and
                   begin["c"] == scheduled_end and scheduled_end <= end["t"] <= scheduled_end + 100_000_000 and
                   end["c"] >= 4_900_000_000)
        windows_ok = windows_ok and bounded
        if bounded and end["b"] < minimum:
            # Only a CPU-time shortfall inside a correct window can be weighed against testbed stalls.
            shortfalls.append({"begin": begin["t"], "end": end["t"], "excess": minimum - end["b"], "cpu": cpu})
        worker = {"cpu": cpu, "cpu_time_ns": str(end["b"]), "wall_time_ns": str(end["c"]),
                  "cpu_fraction": round(end["b"] / end["c"], 6) if end["c"] > 0 else None,
                  "start_offset_ns": str(begin["t"]-start), "end_offset_ns": str(end["t"]-start)}
        continuity = select(f"load_{cpu}", "load_continuity")
        if continuity and continuity[-1]["c"] > 0:
            # Time the worker was demonstrably not executing (cycle-counter gaps over 50 us).
            worker["not_executing_ns"] = str(continuity[-1]["b"])
            worker["executing_fraction"] = round(1 - continuity[-1]["b"] / continuity[-1]["c"], 6)
            worker["execution_gaps"] = continuity[-1]["d"]
        workers.append(worker)
    metrics["load_workers"] = workers
    valid = schedule_ok and windows_ok and not shortfalls
    check("cpu_pressure", ("PASS" if valid else "FAIL") if complete else "INCONCLUSIVE",
          "One priority-5 worker per configured CPU, verified affinity, 5–10 s window (100 ms boundary allowance), "
          "and at least 2.5 s measured thread CPU time each; CPU time is guest-accounted, not host utilization")
    return shortfalls if schedule_ok and windows_ok else []


def crash_evidence(config, events, select, sequences, problems):
    """A dead sensor's final tail is unknown; its owned exit must be authoritative."""
    attempts = select("runner", "restart_attempt")
    initial = [e for e in select("sensor", "ready") if e["generation"] == 1]
    if len(initial) != 1:
        problems.append("Missing/duplicate initial sensor readiness")
        return
    registrations = {1: (initial[0]["a"], initial[0]["t"])}
    for index, attempt in enumerate(attempts, 1):
        if attempt["a"] != index or attempt["b"] != index + 1 or attempt["c"] <= 0:
            problems.append("Invalid restart registration order")
        if attempt["b"] in registrations or any(pid == attempt["c"] for pid, _ in registrations.values()):
            problems.append("Reused sensor process identity")
        registrations[attempt["b"]] = (attempt["c"], attempt["t"])
    if len(attempts) > config["restart_limit"]:
        problems.append("More sensor generations than the restart cap")
    observed_exits = select("runner", "sensor_exit")
    exits = select("runner", "child_exit")
    for generation, (pid, launched) in registrations.items():
        records = [e for e in events if e["role"] == "sensor" and e["generation"] == generation]
        ready = [e for e in records if e["event"] == "ready"]
        final = [e for e in records if e["event"] == "final"]
        dead = [e for e in observed_exits if e["b"] == generation and e["a"] == pid]
        exit_records = [e for e in exits if e["a"] == 1 and e["b"] == pid]
        if len(exit_records) != 1 or exit_records[0]["t"] < launched:
            problems.append(f"Missing/duplicate sensor generation {generation} exit")
        if len(ready) > 1 or any(e["a"] != pid or e["b"] < 0 or e["c"] != 30 for e in ready):
            problems.append(f"Invalid sensor generation {generation} readiness")
        if any(e["t"] < launched for e in records):
            problems.append(f"Sensor generation {generation} predates registration")
        if dead:
            if len(dead) != 1 or not exit_records or dead[0]["c"] != exit_records[0]["c"] or exit_records[0]["d"] != 0:
                problems.append(f"Uncorroborated sensor generation {generation} death")
            if any(e["t"] > dead[0]["t"] for e in records):
                problems.append(f"Sensor generation {generation} emitted after its observed exit")
            if generation == 1 and (not ready or dead[0]["c"] != -config["kill_signal"]):
                problems.append("Initial sensor crash was not observed")
        elif (len(ready) != 1 or len(final) != 1 or final[0]["a"] != 0 or final[0]["b"] != 0 or
              not exit_records or exit_records[0]["c"] != 0 or exit_records[0]["d"] != 1):
            problems.append(f"Live sensor generation {generation} lacks clean final evidence")
        if final and (len(final) != 1 or final[0]["sequence"] != sequences.get(("sensor", generation))):
            problems.append(f"Invalid final sequence for sensor generation {generation}")
    if any(e["generation"] not in registrations for e in events if e["role"] == "sensor"):
        problems.append("Unregistered sensor generation")
    if any(e["b"] not in registrations or registrations[e["b"]][0] != e["a"] for e in observed_exits):
        problems.append("Unregistered sensor exit")
    expected_pids = {pid for pid, _ in registrations.values()}
    if {e["b"] for e in exits if e["a"] == 1} != expected_pids:
        problems.append("Sensor child-exit identities differ from registrations")


def crash_contracts(config, select, check, metrics, complete, fault, start, finish):
    hooks = select("sensor", "hook_crash", start, finish)
    stopped = select("runner", "fault_stopped", start, finish)
    killed = select("runner", "crash_killed", start, finish)
    exits = select("runner", "sensor_exit", start, finish)
    original_exits = [e for e in exits if e["b"] == 1]
    faults = select("runner", "fault_requested", start, finish)
    ready = select("sensor", "ready")
    original = [e for e in ready if e["generation"] == 1]
    original_pid = original[0]["a"] if len(original) == 1 else None
    injected = (fault is not None and len(hooks) == len(stopped) == len(killed) == len(original_exits) == len(original) == 1
                and fault <= hooks[0]["t"] <= stopped[0]["t"] <= killed[0]["t"] <= original_exits[0]["t"]
                and hooks[0]["generation"] == 1 and hooks[0]["t"] - fault <= 100_000_000
                and faults[0]["a"] == 3 and stopped[0]["a"] == 1 and killed[0]["b"] == 1
                and killed[0]["c"] == config["kill_signal"]
                and faults[0]["b"] == stopped[0]["b"] == killed[0]["a"] == original_exits[0]["a"] == original_pid
                and original_exits[0]["c"] == -config["kill_signal"]
                and not select("runner", "fault_released", start, finish))
    check("deterministic_fault", "PASS" if injected and complete else "INCONCLUSIVE",
          "Crash hook, stopped owned sensor, SIGKILL, and observed generation-1 exit must agree")
    attempts = select("runner", "restart_attempt", start, finish)
    schedules = select("runner", "restart_scheduled", start, finish)
    failures = select("runner", "restart_failed", start, finish)
    exhausted = select("runner", "restart_exhausted", start, finish)
    policy = 0 < len(attempts) <= config["restart_limit"] and len(schedules) == len(attempts)
    for index, attempt in enumerate(attempts, 1):
        schedule = [e for e in schedules if e["a"] == index and e["b"] == index + 1]
        previous = [e for e in exits if e["b"] == index]
        policy = policy and (attempt["a"] == index and attempt["b"] == index + 1 and len(schedule) == len(previous) == 1)
        if len(schedule) == len(previous) == 1:
            backoff = config["restart_backoff_ms"][min(index - 1, 2)] * 1_000_000
            policy = policy and (schedule[0]["t"] >= previous[0]["t"] and
                                  schedule[0]["c"] * 1_000_000 == backoff and
                                  attempt["t"] >= schedule[0]["d"] and
                                  attempt["t"] - previous[0]["t"] >= backoff and
                                  0 < attempt["d"] - attempt["t"] <= int(config["restart_ready_ns"]) and
                                  fault is not None and attempt["t"] - fault < int(config["restart_deadline_ns"]))
    for death in [e for e in exits if e["b"] > 1]:
        matched = [e for e in failures if e["a"] == death["b"] - 1 and e["b"] == death["b"] and e["c"] == death["c"]]
        policy = policy and len(matched) == 1
    policy = policy and len(failures) == len([e for e in exits if e["b"] > 1])
    if exhausted:
        policy = policy and (len(exhausted) == 1 and exhausted[0]["a"] == len(attempts) and
                             all(e["t"] < exhausted[0]["t"] for e in attempts) and
                             ((exhausted[0]["c"] == 1 and len(attempts) == config["restart_limit"] and len(failures) == len(attempts)) or
                              (exhausted[0]["c"] == 2 and fault is not None and exhausted[0]["t"] - fault >= int(config["restart_deadline_ns"]))))
    elif attempts and len(failures) == len(attempts):
        policy = False
    policy_verdict = ("PASS" if policy else "FAIL") if complete else "INCONCLUSIVE"
    if len(attempts) > config["restart_limit"]:
        policy_verdict = "FAIL"
    check("bounded_restart_policy", policy_verdict,
          "Every attempt follows the declared backoff and fresh registration; exhausted attempts stop at the cap")
    if config["restart_failures"]:
        mode = config.get("restart_failure_mode", "exit")
        fixture_records = select("sensor", "start_blocked" if mode == "hang" else "start_failed", start, finish)
        injected_failures = len(fixture_records) == config["restart_failures"]
        for index in range(1, config["restart_failures"] + 1):
            attempt = [e for e in attempts if e["a"] == index]
            record = [e for e in fixture_records if e["generation"] == index + 1]
            death = [e for e in exits if e["b"] == index + 1]
            injected_failures = injected_failures and len(attempt) == len(record) == len(death) == 1
            if len(attempt) == len(record) == len(death) == 1:
                injected_failures = injected_failures and (attempt[0]["t"] <= record[0]["t"] <= death[0]["t"] and
                    not any(e["generation"] == index + 1 for e in ready))
                if mode == "hang":
                    injected_failures = injected_failures and death[0]["c"] == -config["kill_signal"] and death[0]["d"] == 3 and death[0]["t"] >= attempt[0]["d"]
                else:
                    injected_failures = injected_failures and record[0]["a"] == death[0]["c"] == config["start_failure_code"]
        check("restart_failure_injection", ("PASS" if injected_failures else "FAIL") if complete else "INCONCLUSIVE",
              "Declared failed-start fixture is observed for each requested replacement generation")
    endpoints = select("runner", "sensor_endpoint", start, finish)
    connected = select("controller", "sensor_connected", start, finish)
    disconnected = select("controller", "sensor_disconnected", start, finish)
    validations = [e for e in select("controller", "sensor_validated", start, finish) if e["a"] > 1]
    confirmed = []
    for validation in validations:
        generation, pid = validation["a"], validation["b"]
        registered = [e for e in attempts if e["b"] == generation and e["c"] == pid]
        readiness = [e for e in ready if e["generation"] == generation and e["a"] == pid]
        published = [e for e in endpoints if e["c"] == generation and e["a"] == pid]
        attached = [e for e in connected if e["c"] == generation and e["a"] == pid]
        if len(registered) == len(readiness) == len(published) == len(attached) == 1:
            samples = [e for e in select("sensor", "sample") if e["generation"] == generation
                       and attached[0]["t"] <= e["b"] <= validation["t"] and e["c"] == 1]
            if (registered[0]["t"] <= readiness[0]["t"] <= published[0]["t"] <= attached[0]["t"] <= validation["t"]
                and readiness[0]["b"] == published[0]["b"] == attached[0]["b"]
                and validation["c"] >= config["valid_samples"] and len({e["a"] for e in samples}) >= config["valid_samples"]
                and any(e["c"] == 1 and e["a"] == original_pid and e["t"] <= attached[0]["t"] for e in disconnected)):
                confirmed.append(validation)
    recovered = (bool(confirmed) and len(confirmed) == len(validations) and bool(attempts) and not exhausted
                 and confirmed[-1]["a"] == attempts[-1]["b"] and not any(e["b"] == confirmed[-1]["a"] for e in exits))
    latency = confirmed[-1]["t"] - fault if recovered and fault is not None else None
    metrics["restart_attempts"] = len(attempts)
    metrics["restart_exhausted"] = bool(exhausted)
    metrics["sensor_recovery_ns"] = str(latency) if latency is not None else None
    limit = int(config["restart_deadline_ns"])
    recovery_verdict = ("FAIL" if latency is None or latency > limit else "PASS") if injected and complete else "INCONCLUSIVE"
    if injected and latency is not None and latency > limit:
        recovery_verdict = "FAIL"
    check("sensor_recovery", recovery_verdict,
          "A new owned PID/channel/generation must reconnect and provide ten fresh accepted samples",
          measured_ns=str(latency) if latency is not None else None, limit_ns=str(limit))
    continuity = all(len(select(role, "ready")) == 1 and len(select(role, "final")) == 1
                     and select(role, "final")[0]["t"] >= finish for role in ("controller", "plant"))
    check("controller_plant_continuity", ("PASS" if complete else "INCONCLUSIVE") if continuity else "INCONCLUSIVE",
          "The original controller and plant remain present through the observation and cleanly exit afterward")
    return injected, confirmed


def evaluate(config: dict, status: dict, events: list[dict]) -> dict:
    check = Contracts()
    problems: list[str] = []

    def select(role: str, name: str, after: int = -1, before: int = 2**64) -> list[dict]:
        return sorted((e for e in events if e["role"] == role and e["event"] == name
                       and after <= e["t"] <= before), key=lambda e: e["t"])

    try:
        if not isinstance(config, dict) or not isinstance(status, dict) or not isinstance(events, list):
            raise ValueError("Configuration/status must be objects and events must be a list")
        if any(not isinstance(event, dict) for event in events):
            raise ValueError("Every event must be an object")
        events = [dict(event) for event in events]
        if config["schema_version"] != 1 or config["profile"] not in {"baseline", "hardened"}:
            raise ValueError("Invalid configuration version/profile")
        if config["hook"] not in {"before", "after", "none", "crash", "cpu", "delay"} or config["duration_ms"] != 15000:
            raise ValueError("Unsupported milestone scenario")
        fault_ms, _, _ = fault_plan(config)
        for field, minimum, maximum in (("valid_samples", 1, 2**31 - 1), ("rearm_ms", 0, 14999),
                                        ("speed_um_s", 1, 2**63 - 1)):
            value = config.get(field, 0) if field == "rearm_ms" else config[field]
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"Invalid configuration field {field}")
        crash = config["hook"] == "crash"
        loaded = config["hook"] == "cpu"
        if loaded and (type(config["configured_cpus"]) is not int or not 1 <= config["configured_cpus"] <= 4 or
                       config["load_workers"] != config["configured_cpus"] or config["load_start_ms"] != 5000 or
                       config["load_end_ms"] != 10000 or config["load_priority"] != 5 or
                       config["load_min_cpu_ns"] != "2500000000" or config.get("rearm_ms", 0) != 0):
            raise ValueError("Unsupported CPU pressure policy")
        probe = config.get("platform_probe")
        if probe is not None:
            testbed.validate_config(probe)
            if type(config.get("configured_cpus")) is not int or not 1 <= config["configured_cpus"] <= 4:
                raise ValueError("Testbed probe requires the configured CPU count")
        allowed_roles = ({"runner", "sensor", "controller", "plant"} |
                         ({f"load_{i}" for i in range(config["load_workers"])} if loaded else set()) |
                         ({"probe"} if probe is not None else set()))
        if crash and (config["restart_limit"] != 3 or config["restart_backoff_ms"] != [100, 250, 500] or
                      config["restart_deadline_ns"] != "2000000000" or config["restart_ready_ns"] != "250000000" or
                      not isinstance(config["restart_failures"], int) or not 0 <= config["restart_failures"] <= 3 or
                      not isinstance(config["kill_signal"], int) or config["kill_signal"] <= 0 or
                      config["start_failure_code"] != 75 or config.get("restart_failure_mode", "exit") not in {"exit", "hang"}):
            raise ValueError("Unsupported crash recovery policy")
        for field in ("period_ns", "rpc_timeout_ns", "freshness_ns", "lease_ns", "cycle_limit_ns",
                      "discontinuity_ns", "brake_limit_ns", "stationary_limit_ns"):
            if not isinstance(config[field], str) or not config[field].isdigit() or int(config[field]) <= 0:
                raise ValueError(f"Invalid configuration field {field}")
        if not events:
            raise ValueError("Empty event stream")
        run_ids = set()
        sequences = {}
        times = {role: -1 for role in ROLES}
        for index, event in enumerate(events, 1):
            if event["schema_version"] != 1 or event["role"] not in allowed_roles or event["event"] not in EVENTS:
                raise ValueError(f"Unknown event schema/role/type at record {index}")
            generation = event["generation"]
            if (type(generation) is not int or generation < 1 or
                generation > (config["restart_limit"] + 1 if crash and event["role"] == "sensor" else 1) or
                event["receive_sequence"] != index):
                problems.append(f"Generation/receive sequence mismatch at record {index}")
            for field in ("time_ns", "a", "b", "c", "d"):
                if not isinstance(event[field], str):
                    raise ValueError(f"{field} must be a decimal string")
                value = int(event[field])
                if field == "time_ns" and not 0 <= value < 2**64:
                    raise ValueError("Timestamp out of range")
                if field != "time_ns" and not -(2**63) <= value < 2**63:
                    raise ValueError("Payload out of range")
                event["t" if field == "time_ns" else field] = value
            role = event["role"]
            if event["event"] == "tick" and event["a"] <= 0:
                problems.append("Invalid nonpositive cycle gap")
            if event["event"] == "sample" and event["d"] != 0 and config["hook"] != "delay":
                problems.append("Reply delay recorded outside a slow-reply run")
            producer = (role, generation)
            if event["sequence"] != sequences.get(producer, 0) + 1 or event["dropped"] != 0:
                problems.append(f"Lost/duplicate {role} evidence at record {index}")
            if event["t"] < times[role]:
                problems.append(f"Nonmonotonic {role} timestamp")
            sequences[producer] = event["sequence"]
            times[role] = event["t"]
            run_ids.add(event["run_id"])
        if len(run_ids) != 1:
            problems.append("Mixed run identities")
        if status.get("schema_version") != 1 or status.get("state") != "COMPLETE" or status.get("exit_code") != 0:
            problems.append("Target did not report a complete, clean run")
        for role, priority in (("sensor", 30), ("controller", 40), ("plant", 50)):
            if crash and role == "sensor":
                continue
            ready, final = select(role, "ready"), select(role, "final")
            if len(ready) != 1 or ready[0]["c"] != priority or ready[0]["a"] <= 0:
                problems.append(f"Missing/invalid {role} readiness")
            if len(final) != 1 or final[0]["a"] != 0 or final[0]["b"] != 0:
                problems.append(f"Missing/failed {role} final record")
            elif final[0]["sequence"] != sequences.get((role, 1)):
                problems.append(f"Events after {role} final record")
        exits = select("runner", "child_exit")
        probe_exit = {testbed.PROBE_ROLE_NUMBER} if probe is not None else set()
        if crash:
            crash_evidence(config, events, select, sequences, problems)
            for role, number in (("controller", 2), ("plant", 3)):
                child_exits = [e for e in exits if e["a"] == number]
                readiness = select(role, "ready")
                if (len(child_exits) != 1 or child_exits[0]["c"] != 0 or child_exits[0]["d"] != 1 or
                    len(readiness) != 1 or child_exits[0]["b"] != readiness[0]["a"]):
                    problems.append(f"{role} did not retain its original process identity through cleanup")
            if any(e["a"] not in {1, 2, 3} | probe_exit for e in exits):
                problems.append("Unknown child exit")
        else:
            expected_exits = set(range(1, 4 + (config["load_workers"] if loaded else 0))) | probe_exit
            if (len(exits) != len(expected_exits) or {e["a"] for e in exits} != expected_exits or
                    any(e["c"] != 0 for e in exits)):
                problems.append("Child cleanup was not complete and clean")
        if loaded:
            load_evidence(config, select, sequences, problems)
            for role, number in (("sensor", 1), ("controller", 2), ("plant", 3)):
                child_exits = [e for e in exits if e["a"] == number]
                readiness = select(role, "ready")
                if (len(child_exits) != 1 or len(readiness) != 1 or child_exits[0]["b"] != readiness[0]["a"] or
                        child_exits[0]["d"] != 1):
                    problems.append(f"{role} did not retain its owned process identity")
        if probe is not None:
            testbed.probe_evidence(config, select, sequences, problems)
        ends = select("runner", "run_end")
        if len(ends) != 1 or ends[0]["a"] != 0 or ends[0]["sequence"] != sequences.get(("runner", 1)):
            problems.append("Missing/failed final runner record")
        if any(e["event"] in {"error", "aborted"} for e in events):
            problems.append("Target reported an infrastructure error or abort")
        starts, finishes = select("runner", "run_start"), select("runner", "measurement_end")
        if len(starts) != 1 or len(finishes) != 1:
            raise ValueError("Missing/duplicate measurement boundaries")
        start, finish = starts[0]["t"], finishes[0]["t"]
        if finish - start < config["duration_ms"] * 1_000_000 or finishes[0]["a"] != 0:
            problems.append("Observation window ended early or failed")
        if starts[0]["b"] - starts[0]["a"] < 100_000_000 or starts[0]["c"] != config["speed_um_s"]:
            problems.append("Required stable motion was not established")
        if len(select("runner", "cleanup")) != 1:
            problems.append("Missing cleanup boundary")
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        return {"schema_version": 1, "verdict": "INCONCLUSIVE", "exit_code": 2,
                "checks": [{"name": "evidence_complete", "verdict": "INCONCLUSIVE", "detail": str(error)}],
                "metrics": {}}

    complete = not problems
    check("evidence_complete", "PASS" if complete else "INCONCLUSIVE",
          "All producer sequences, readiness, final records, and child exits verified" if complete
          else "; ".join(dict.fromkeys(problems)))
    metrics: dict[str, Any] = {"event_count": len(events), "profile": config["profile"], "hook": config["hook"]}
    faults = select("runner", "fault_requested", start, finish)
    has_fault = config["hook"] in {"before", "after", "crash", "delay"}
    fault = faults[0]["t"] if len(faults) == 1 else None
    pre_end = fault if fault is not None else finish
    before = select("plant", "plant_state", start, pre_end - 1)
    initial_arms = [e for e in select("controller", "armed", before=start) if e["b"] == 0]
    moving = bool(before) and all(e["a"] == config["speed_um_s"] and e["c"] == 0 for e in before)
    stable = moving and len(initial_arms) == 1 and initial_arms[0]["c"] >= config["valid_samples"]
    motion_check = "motion_before_fault" if has_fault else "normal_motion"
    check(motion_check,
          ("PASS" if complete else "INCONCLUSIVE") if stable else ("FAIL" if before else "INCONCLUSIVE"),
          "Conveyor reached the declared speed and remained moving before the fault" if has_fault
          else "Conveyor remained moving through the no-fault observation window")
    # Where each timing violation happened, so testbed stalls can be weighed against it.
    violations: dict[str, list[dict]] = {}
    if before and not stable:
        cause = motion_loss(config, select, start, pre_end)
        if cause:
            violations[motion_check] = [cause]

    def finalize():
        if probe is not None and select("probe", "ready"):
            intervals = testbed.stall_intervals(select, start, finish)
            metrics["testbed"] = testbed.summarize(config, select, start, finish, intervals)
            if complete:
                testbed.attribute(check.checks, violations, intervals, start)
        return check.report(run_id=events[0]["run_id"], metrics=metrics)

    for role in ("controller", "plant"):
        ticks = select(role, "tick", start, finish)
        # Five-second window from the configured fault (5–10 s by default, as before).
        phase_begin, phase_end = start + fault_ms * MS, start + min(15000, fault_ms + 5000) * MS
        phases = {"before": [], "during": [], "after": [], "boundary": []}
        for tick in ticks:
            begin, end = tick["t"] - tick["a"], tick["t"]
            phase = ("before" if start <= begin and end < phase_begin else
                     "during" if phase_begin <= begin and end < phase_end else
                     "after" if phase_end <= begin and end <= finish else "boundary")
            phases[phase].append(tick)
        metrics[f"{role}_timing"] = {"all": timing_statistics(ticks, int(config["period_ns"])),
            **{phase: timing_statistics(samples, int(config["period_ns"])) for phase, samples in phases.items()}}
        max_gap = max((e["a"] for e in ticks), default=None)
        metrics[f"{role}_max_gap_ns"] = str(max_gap) if max_gap is not None else None
        limit = int(config["cycle_limit_ns"])
        check.bound(f"{role}_cycle_budget", max_gap, limit,
                    f"Maximum observed cycle gap; {len(ticks)} ticks", complete=complete)
        violations[f"{role}_cycle_budget"] = [{"begin": e["t"] - e["a"], "end": e["t"], "excess": e["a"] - limit}
                                             for e in ticks if e["a"] > limit]

    if loaded:
        shortfalls = load_contracts(config, select, check, metrics, complete, start, finish)
        if shortfalls:
            violations["cpu_pressure"] = shortfalls
    if has_fault:
        validated = []
        if crash:
            injected, validated = crash_contracts(config, select, check, metrics, complete, fault, start, finish)
        elif config["hook"] == "delay":
            injected = delay_contract(config, select, check, metrics, complete, fault, faults, start, finish)
        else:
            hooks = select("sensor", "hook_" + config["hook"], start, finish)
            stopped = select("runner", "fault_stopped", start, finish)
            released = select("runner", "fault_released", start, finish)
            injected = (fault is not None and len(hooks) == 1 and len(stopped) == 1 and len(released) == 1
                        and fault <= hooks[0]["t"] <= stopped[0]["t"] < released[0]["t"]
                        and stopped[0]["a"] == 1 and stopped[0]["b"] == faults[0]["b"]
                        and hooks[0]["t"] - fault <= 100_000_000)
            check("deterministic_fault", "PASS" if injected and complete else "INCONCLUSIVE",
                  "Requested fault, exact sensor hook, stopped child, and release must all be observed")
        brakes = select("plant", "brake_applied", fault or finish, finish)
        stops = select("plant", "stationary", fault or finish, finish)
        discontinuities = select("plant", "discontinuity", start, finish)
        metrics["plant_discontinuities"] = len(discontinuities)
        if config["hook"] == "delay" and not brakes:
            # A slow sensor may be tolerated: then motion must continue with no fault response.
            window = select("plant", "plant_state", fault or finish, finish)
            detections = select("controller", "fault_detected", fault or finish, finish)
            moving = bool(window) and all(e["a"] == config["speed_um_s"] and e["c"] == 0 for e in window)
            metrics["delay_outcome"] = "tolerated" if moving and not detections else "unresolved"
            # Same report shape as a stopped run: no brake was recorded, so these stay unmeasured.
            metrics["fault_to_brake_ns"] = metrics["fault_to_stationary_ns"] = None
            check("delay_tolerated", ("PASS" if complete else "INCONCLUSIVE") if injected and stable and moving and not detections
                  else ("FAIL" if injected and stable else "INCONCLUSIVE"),
                  "No brake was recorded, so the conveyor must keep its declared speed with no controller fault response")
            return finalize()
        if config["hook"] == "delay":
            metrics["delay_outcome"] = "stopped"
        for name, candidates, limit_key in (("fault_to_brake", brakes, "brake_limit_ns"),
                                             ("fault_to_stationary", stops, "stationary_limit_ns")):
            limit = int(config[limit_key])
            latency = candidates[0]["t"] - fault if candidates and fault is not None else None
            metrics[name + "_ns"] = str(latency) if latency is not None else None
            if latency is not None and latency > limit:
                violations[name] = [{"begin": fault, "end": fault + latency, "excess": latency - limit}]
            if not injected or not stable:
                verdict = "INCONCLUSIVE"
            elif latency is not None and latency > limit:
                verdict = "FAIL"  # Keep observed deadline violations, even with other evidence issues.
            elif latency is None:
                verdict = "FAIL" if complete else "INCONCLUSIVE"
            elif not complete or (name == "fault_to_stationary" and discontinuities):
                verdict = "INCONCLUSIVE"
            else:
                verdict = "PASS"
            check(name, verdict, "Guest monotonic time from fault request to the plant event",
                  measured_ns=str(latency) if latency is not None else None, limit_ns=str(limit))
        requests = select("runner", "rearm_requested", fault or finish, finish)
        arms = select("controller", "armed", fault or finish, finish)
        authorization_valid = all(e["b"] == 7 and e["c"] >= config["valid_samples"]
                                  and any(r["t"] <= e["t"] for r in requests) for e in arms)
        if crash:
            authorization_valid = authorization_valid and all(
                any(v["a"] == e["d"] and v["t"] <= e["t"] for v in validated) for e in arms)
        unused_requests = list(requests)
        for arm in arms:
            eligible = [r for r in unused_requests if r["t"] <= arm["t"]]
            if not eligible:
                authorization_valid = False
            else:
                unused_requests.remove(eligible[-1])
        hold_until = arms[0]["t"] if arms else finish
        held_states = select("plant", "plant_state", stops[0]["t"] if stops else finish, hold_until - 1)
        held_stopped = bool(held_states) and all(e["a"] == 0 for e in held_states)
        detections = select("controller", "fault_detected", fault or finish, finish)
        recoveries = [e for e in select("controller", "state", fault or finish, finish) if e["a"] == 3]
        no_auto = authorization_valid and held_stopped and bool(detections) and (crash or bool(recoveries))
        check("no_automatic_rearm", ("PASS" if complete else "INCONCLUSIVE") if no_auto else
              ("FAIL" if stops and held_states else "INCONCLUSIVE"),
              "Motion remains stopped after sensor recovery until explicit authorized rearm")
        rearm_after_recovery = (bool(requests) and bool(recoveries) and requests[0]["t"] >= recoveries[0]["t"]) if crash else config.get("rearm_ms", 0) > config["release_ms"]
        if config.get("rearm_ms", 0) > 0 and rearm_after_recovery:
            restarted = bool(arms) and any(e["a"] == config["speed_um_s"] for e in
                                          select("plant", "plant_state", arms[0]["t"], finish))
            check("explicit_rearm", ("PASS" if complete else "INCONCLUSIVE") if restarted and authorization_valid
                  else ("FAIL" if complete else "INCONCLUSIVE"),
                  "The explicitly scheduled rearm requires fresh samples and produces measured motion")
        elif config.get("rearm_ms", 0) > 0 and (crash or config["rearm_ms"] < config["release_ms"]):
            rejected = bool(select("controller", "rearm_rejected", fault or finish, finish)) and not arms
            check("premature_rearm_rejected", ("PASS" if complete else "INCONCLUSIVE") if rejected else "FAIL",
                  "A rearm requested before sensor recovery must be rejected and never queued")
    elif faults:
        check("no_injected_fault", "FAIL", "No-fault scenario unexpectedly injected a fault")

    return finalize()


def evaluate_directory(directory: Path) -> dict:
    try:
        config = json.loads((directory / "config.json").read_text(encoding="utf-8-sig"))
        if not isinstance(config, dict):
            raise ValueError("Configuration must be an object")
        if isinstance(config, dict) and config.get("fixture") == "ipc-service-v1":
            from service import evaluate_directory as evaluate_service
            return evaluate_service(directory)
        if isinstance(config, dict) and config.get("fixture") not in (None, "conveyor"):
            raise ValueError("Unsupported fixture")
        status = json.loads((directory / "status.json").read_text(encoding="utf-8-sig"))
        transport_path = directory / "transport.json"
        if transport_path.exists():
            transport = json.loads(transport_path.read_text(encoding="utf-8-sig"))
            if not isinstance(transport, dict) or transport.get("complete") is not True:
                status = {"schema_version": 1, "state": "TRANSFER_ERROR", "exit_code": 2}
        lines = (directory / "events.jsonl").read_text(encoding="utf-8-sig").splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
        report = evaluate(config, status, events)
        if config.get("diagnostic_trace") is True:
            report["diagnostic_only"] = True
            report["scope"] = "Instrumented run; excluded from uninstrumented timing qualification."
        if report.get("run_id") and report["run_id"] != directory.name:
            report["verdict"], report["exit_code"] = "INCONCLUSIVE", 2
            report["checks"].append({"name": "run_identity", "verdict": "INCONCLUSIVE", "detail": "Directory and event run IDs differ"})
        return report
    except (OSError, ValueError, UnicodeError) as error:
        return {"schema_version": 1, "verdict": "INCONCLUSIVE", "exit_code": 2,
                "checks": [{"name": "evidence_complete", "verdict": "INCONCLUSIVE", "detail": str(error)}], "metrics": {}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    report = evaluate_directory(args.directory)
    (args.directory / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for check in report["checks"]:
        timing = ""
        if check.get("measured_ns") is not None:
            timing = f" ({int(check['measured_ns']) / 1e6:.3f} ms / {int(check['limit_ns']) / 1e6:.3f} ms)"
        print(f"{check['verdict']:12} {check['name']}{timing}")
    print(f"Run verdict: {report['verdict']}")
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
