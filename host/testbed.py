"""Testbed evidence: did the QNX target itself deliver real-time service during a run?

faultlab_probe runs one SCHED_FIFO 60 thread per CPU, above every conveyor process, and
asks to wake every millisecond. A late wake-up means that CPU was not available to the
highest-priority work, for example because a hypervisor descheduled the virtual CPU.

This module validates that evidence and applies one narrow, counterfactual rule:
a FAILED timing check becomes INCONCLUSIVE (attributed to the testbed) only when measured
stalls overlapping the violation are long enough to account for the whole excess over
the limit. A FAIL that the measured stalls cannot explain stays FAIL, and nothing ever
becomes PASS. Runs recorded without the probe are evaluated exactly as before.
"""
from __future__ import annotations

PROBE_ROLE_NUMBER = 8  # CV_PROBE in src/conveyor.h; appears in runner child_exit records
PROBE_CONFIG = {"priority": 60, "period_ns": "1000000", "stall_ns": "2000000",
                "window_ns": "250000000", "buckets": 10, "stall_events": 256}
# A failed or late RPC takes at least this long even on an idle target; a stall must cover
# the remainder of a bounded call for the timeout to be explained by the testbed.
RPC_SERVICE_ALLOWANCE_NS = 250_000


def validate_config(probe) -> None:
    if not isinstance(probe, dict) or probe != PROBE_CONFIG:
        raise ValueError("Unsupported testbed probe configuration")


def probe_evidence(config, select, sequences, problems) -> None:
    """Every CPU's probe thread must account for every sample it took."""
    ready, final = select("probe", "ready"), select("probe", "final")
    cpus = config.get("configured_cpus")
    if (len(ready) != 1 or ready[0]["a"] <= 0 or ready[0]["b"] != cpus or
            ready[0]["c"] != PROBE_CONFIG["priority"] or ready[0]["d"] != int(PROBE_CONFIG["period_ns"])):
        problems.append("Missing/invalid testbed probe readiness")
        return
    if (len(final) != 1 or final[0]["a"] != 0 or final[0]["b"] != 0 or
            final[0]["sequence"] != sequences.get(("probe", 1))):
        problems.append("Missing/invalid testbed probe final record")
    exits = [e for e in select("runner", "child_exit") if e["a"] == PROBE_ROLE_NUMBER]
    if len(exits) != 1 or exits[0]["b"] != ready[0]["a"] or exits[0]["c"] != 0 or exits[0]["d"] != 1:
        problems.append("Missing/invalid testbed probe owned exit")
    summaries, histogram = select("probe", "probe_summary"), select("probe", "probe_histogram")
    windows, stalls, dropped = select("probe", "probe_window"), select("probe", "probe_stall"), select("probe", "probe_dropped")
    stall_floor = int(PROBE_CONFIG["stall_ns"])
    for cpu in range(cpus):
        summary = [e for e in summaries if e["a"] == cpu]
        if len(summary) != 1 or summary[0]["c"] <= 0 or summary[0]["b"] < 0 or summary[0]["d"] < 0:
            problems.append(f"Missing/invalid testbed probe summary for CPU {cpu}")
            continue
        total = summary[0]
        buckets = sorted((e for e in histogram if e["a"] == cpu), key=lambda e: e["b"])
        if ([e["b"] for e in buckets] != list(range(PROBE_CONFIG["buckets"])) or
                sum(e["c"] for e in buckets) != total["c"] or any(e["c"] < 0 for e in buckets)):
            problems.append(f"Testbed probe histogram does not account for CPU {cpu} samples")
        cpu_windows = [e for e in windows if e["a"] == cpu]
        if (not cpu_windows or sum(e["c"] for e in cpu_windows) != total["c"] or
                sum(e["d"] for e in cpu_windows) != total["d"] or max(e["b"] for e in cpu_windows) != total["b"]):
            problems.append(f"Testbed probe windows do not account for CPU {cpu} samples")
        cpu_stalls = [e for e in stalls if e["a"] == cpu]
        lost = sum(e["b"] for e in dropped if e["a"] == cpu)
        if (len(cpu_stalls) + lost != total["d"] or any(e["c"] < stall_floor or e["b"] <= 0 for e in cpu_stalls)
                or len([e for e in dropped if e["a"] == cpu]) > 1):
            problems.append(f"Testbed probe stalls do not account for CPU {cpu}")
    if any(e["a"] not in range(cpus) for e in summaries + histogram + windows + stalls + dropped):
        problems.append("Testbed probe evidence names an unconfigured CPU")


def wake_allowance(select) -> int:
    """Ordinary wake-up latency of this run's probe: the bucket bound holding the 99th
    percentile of every CPU's samples, never more than one probe period. A stall is only
    known to have begun this long after its scheduled wake-up."""
    period = int(PROBE_CONFIG["period_ns"])
    allowance = 0
    histogram = select("probe", "probe_histogram")
    for cpu in {e["a"] for e in histogram}:
        buckets = sorted((e for e in histogram if e["a"] == cpu), key=lambda e: e["b"])
        total, running = sum(e["c"] for e in buckets), 0
        for bucket in buckets:
            running += bucket["c"]
            if total and running * 100 >= total * 99:
                allowance = max(allowance, bucket["d"] if bucket["d"] >= 0 else period)
                break
    return min(allowance, period) if histogram else period


def stall_intervals(select, start: int, finish: int) -> list[dict]:
    """Lower-bound unavailability per stall: from the scheduled wake-up plus the run's
    ordinary wake-up latency, until the probe actually ran."""
    allowance = wake_allowance(select)
    found = []
    for event in select("probe", "probe_stall"):
        scheduled, lateness = event["b"], event["c"]
        begin, end = scheduled + allowance, scheduled + lateness
        if end > begin and end >= start and begin <= finish:
            found.append({"cpu": event["a"], "scheduled": scheduled, "lateness": lateness, "begin": begin, "end": end})
    return found


def overlap(intervals: list[dict], begin: int, end: int, cpu: int | None = None) -> int:
    """Total time inside [begin, end] covered by the union of the selected stalls."""
    pieces = sorted((max(i["begin"], begin), min(i["end"], end)) for i in intervals
                    if (cpu is None or i["cpu"] == cpu) and i["end"] > begin and i["begin"] < end)
    covered, cursor = 0, begin
    for low, high in pieces:
        low = max(low, cursor)
        if high > low:
            covered += high - low
            cursor = high
    return covered


def summarize(config, select, start: int, finish: int, intervals: list[dict]) -> dict:
    windows = [e for e in select("probe", "probe_window") if start <= e["t"] <= finish + int(PROBE_CONFIG["window_ns"])]
    per_cpu = []
    for cpu in range(config["configured_cpus"]):
        mine = [e for e in windows if e["a"] == cpu]
        summary = [e for e in select("probe", "probe_summary") if e["a"] == cpu]
        histogram = sorted((e for e in select("probe", "probe_histogram") if e["a"] == cpu), key=lambda e: e["b"])
        per_cpu.append({"cpu": cpu,
                        "max_lateness_ns": str(max((e["b"] for e in mine), default=0)),
                        "stalls": sum(1 for i in intervals if i["cpu"] == cpu),
                        "samples": sum(e["c"] for e in mine),
                        "lifetime_samples": summary[0]["c"] if summary else 0,
                        "histogram": [{"below_ns": str(e["d"]) if e["d"] >= 0 else None, "count": e["c"]} for e in histogram]})
    return {"observed": True, "priority": PROBE_CONFIG["priority"], "period_ns": PROBE_CONFIG["period_ns"],
            "stall_threshold_ns": PROBE_CONFIG["stall_ns"],
            "max_lateness_ns": str(max((int(c["max_lateness_ns"]) for c in per_cpu), default=0)),
            "stalls": len(intervals), "stall_time_ns": str(overlap(intervals, start, finish)),
            "per_cpu": per_cpu,
            # Every recorded stall in the window (the probe publishes at most 256 per run), so a
            # chart of them never suggests a quiet platform where stalls were simply left out.
            "stall_list": [{"cpu": i["cpu"], "offset_ns": str(i["scheduled"] - start), "lateness_ns": str(i["lateness"])}
                           for i in sorted(intervals, key=lambda i: i["scheduled"])]}


def explain(intervals: list[dict], begin: int, end: int, excess: int, cpu: int | None = None) -> dict | None:
    """Return the attribution if measured stalls inside [begin, end] cover the excess."""
    covered = overlap(intervals, begin, end, cpu)
    if excess <= 0 or covered < excess:
        return None
    involved = [i for i in intervals if (cpu is None or i["cpu"] == cpu) and i["end"] > begin and i["begin"] < end]
    worst = max(involved, key=lambda i: i["lateness"])
    return {"covered_ns": covered, "excess_ns": excess, "cpu": worst["cpu"], "lateness_ns": worst["lateness"],
            "scheduled_ns": worst["scheduled"]}


def attribute(checks: list[dict], violations: dict[str, list[dict]], intervals: list[dict], start: int) -> None:
    """Reclassify a FAIL only when every recorded violation of that check is explained."""
    for check in checks:
        found = violations.get(check["name"])
        if check["verdict"] != "FAIL" or not found:
            continue
        explanations = [explain(intervals, v["begin"], v["end"], v["excess"], v.get("cpu")) for v in found]
        if not all(explanations):
            continue
        worst = max(explanations, key=lambda e: e["lateness_ns"])
        check["verdict"] = "INCONCLUSIVE"
        check["attribution"] = "testbed"
        check["unattributed_verdict"] = "FAIL"
        check["attribution_detail"] = (
            f"Testbed stall: CPU {worst['cpu']} was unavailable to the FIFO 60 probe for "
            f"{worst['lateness_ns'] / 1e6:.1f} ms at {(worst['scheduled_ns'] - start) / 1e9:.3f} s; measured stalls cover "
            f"{worst['covered_ns'] / 1e6:.1f} ms of the {worst['excess_ns'] / 1e6:.1f} ms excess "
            f"({len(found)} violation{'s' if len(found) != 1 else ''}). The platform, not the code under test, "
            "missed real-time service.")
