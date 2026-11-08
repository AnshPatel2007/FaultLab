"""Repeat bounded QNX experiments through the workbench; preserve every outcome.

This measures a repeated-run session, not one continuously running process.
The existing evaluator and native timing limits remain authoritative.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from urllib import error, request

ROOT = Path(__file__).resolve().parents[1]
BASELINE_FAILURES = {"controller_cycle_budget", "fault_to_brake", "fault_to_stationary"}
SOURCE_FILES = ("host/reliability.py", "host/evaluate.py", "host/contracts.py", "host/service.py",
                "host/retain.py", "scripts/common.ps1", "scripts/run-conveyor.ps1", "scripts/run-service.ps1",
                "host/workbench.py", "contracts/ipc-service-v1.json")


class ApiError(RuntimeError):
    """Keep the server's reason without retrying an ambiguously accepted launch."""
    def __init__(self, path, status, detail):
        self.status = status
        super().__init__(f"{path}: HTTP {status}: {detail}")


def matrix():
    cases = []
    for name, scenario, profile, rearm in (
        ("normal", "normal", "hardened", False),
        ("stall-before-hold", "stall-before", "hardened", False),
        ("stall-after-hold", "stall-after", "hardened", False),
        ("stall-before-rearm", "stall-before", "hardened", True),
        ("stall-after-rearm", "stall-after", "hardened", True),
        ("crash-hold", "sensor-crash", "hardened", False),
        ("crash-rearm", "sensor-crash", "hardened", True),
        ("cpu-pressure", "cpu-pressure", "hardened", False),
        ("baseline-stall-after", "stall-after", "baseline", False),
    ):
        cases.append({"name": name, "request": {"fixture": "conveyor", "scenario": scenario,
                       "profile": profile, "scheduled_rearm": rearm}})
    cases.append({"name": "ipc-service", "request": {"fixture": "ipc-service-v1", "iterations": 20}})
    return cases


def assess(report, baseline=False):
    """Expected baseline faults never excuse missing evidence or unrelated failures."""
    checks = report.get("checks", [])
    names = [c.get("name") for c in checks]
    if not checks or len(names) != len(set(names)) or any(c.get("verdict") not in {"PASS", "FAIL"} for c in checks):
        return "FAIL"
    if not any(c.get("name") == "evidence_complete" and c.get("verdict") == "PASS" for c in checks):
        return "FAIL"
    failures = {c["name"] for c in checks if c["verdict"] == "FAIL"}
    if baseline:
        return "PASS" if report.get("verdict") == "FAIL" and failures == BASELINE_FAILURES else "FAIL"
    return "PASS" if report.get("verdict") == "PASS" and not failures else "FAIL"


def free_kib(text):
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[-1].rstrip("/") == "/data":
            if all(v.isdigit() for v in fields[1:4]):
                return int(fields[3])
    raise ValueError("Could not verify QNX /data free space")


def owned_processes(text):
    names = {"faultlab_" + name for name in ("runner", "sensor", "controller", "plant", "load", "ipc_check", "ipc_server")}
    found = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0].isdigit() and fields[1].rsplit("/", 1)[-1] in names:
            found.append({"pid": int(fields[0]), "command": " ".join(fields[1:])})
    return found


def observation_ns(events, fixture):
    if fixture == "ipc-service-v1":
        cases = [e for e in events if e.get("type") == "case"]
        return max(int(e["finish_ns"]) for e in cases) - min(int(e["start_ns"]) for e in cases) if cases else 0
    starts = [int(e["time_ns"]) for e in events if e.get("role") == "runner" and e.get("event") == "run_start"]
    ends = [int(e["time_ns"]) for e in events if e.get("role") == "runner" and e.get("event") == "measurement_end"]
    return max(0, ends[0] - starts[0]) if len(starts) == len(ends) == 1 else 0


def aggregate(rows):
    groups = {}
    for row in rows:
        group = groups.setdefault(row["case"], {"runs": 0, "accepted": 0, "verdicts": {}, "failed_checks": {}, "maxima_ns": {}})
        group["runs"] += 1
        group["accepted"] += row.get("acceptance") == "PASS"
        verdict = row.get("actual", "INCONCLUSIVE")
        group["verdicts"][verdict] = group["verdicts"].get(verdict, 0) + 1
        for check in row.get("nonpassing_checks", []):
            key = check["name"] + ":" + check["verdict"]
            group["failed_checks"][key] = group["failed_checks"].get(key, 0) + 1
        for name, value in row.get("metrics", {}).items():
            if name.endswith("_ns") and isinstance(value, str) and value.isdigit():
                group["maxima_ns"][name] = str(max(int(value), int(group["maxima_ns"].get(name, "0"))))
    return groups


def sources():
    paths = list(SOURCE_FILES) + [str(p.relative_to(ROOT)).replace("\\", "/") for p in sorted((ROOT / "build/qnx-x86_64").glob("faultlab_*")) if p.is_file()]
    return [{"file": path, "sha256": hashlib.sha256((ROOT / path).read_bytes()).hexdigest()} for path in paths]


def save(path, data):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    temporary.replace(path)


class Session:
    def __init__(self, args, directory):
        self.args, self.directory = args, directory
        self.base, self.token = f"http://127.0.0.1:{args.port}", ""
        self.openssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH"
        self.options = ["-o", "MACs=hmac-sha2-256-etm@openssh.com", "-o", "BatchMode=yes",
                        "-o", "ConnectTimeout=5", "-o", "ConnectionAttempts=1", "-o", "StrictHostKeyChecking=yes",
                        "-o", "IdentitiesOnly=yes", "-o", f"UserKnownHostsFile={args.known_hosts}", "-i", str(args.key)]
        self.flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}

    def api(self, path, body=None):
        headers = {} if body is None else {"Origin": self.base, "Content-Type": "application/json", "X-FaultLab-Token": self.token}
        req = request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with request.urlopen(req, timeout=15) as response:
                return json.load(response)
        except error.HTTPError as failed:
            with failed:
                detail = failed.read(2048).decode('utf-8', errors='replace')
            raise ApiError(path, failed.code, detail) from failed

    def remote(self, command):
        return subprocess.run([str(self.openssh / "ssh.exe"), *self.options, "root@" + self.args.target, command],
                              capture_output=True, text=True, timeout=15, check=True, **self.flags).stdout

    def idle(self):
        health = self.api("/api/health")
        if health["active_run"] or health["recoverable_runs"]:
            raise RuntimeError("Workbench has an active/recoverable job; session will not take it over")
        self.token = health["session_token"]
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            target = self.api("/api/target")
            if target.get("address") != self.args.target:
                raise RuntimeError("Workbench target differs from reliability target")
            if target["state"] == "connected":
                return
            time.sleep(.5)
        raise RuntimeError("QNX connection did not become ready")

    def snapshot(self, label):
        disk, processes = self.remote("df -k /data"), self.remote("pidin ar")
        (self.directory / (label + "-target.txt")).write_text(disk + "\n" + processes, encoding="utf-8")
        result = {"free_kib": free_kib(disk), "remaining_processes": owned_processes(processes)}
        if result["remaining_processes"]:
            raise RuntimeError("FaultLab processes remain after a completed run; inspect target snapshot")
        return result

    def retire(self, run_id):
        with (self.directory / "retention.log").open("ab") as log:
            subprocess.run([sys.executable, str(ROOT / "host/retain.py"), "--target", self.args.target,
                            "--key", str(self.args.key), "--known-hosts", str(self.args.known_hosts), "--apply", run_id],
                           stdout=log, stderr=log, timeout=90, check=True, **self.flags)
        receipt = json.loads((ROOT / "artifacts/retained" / run_id / "retention.json").read_text(encoding="utf-8"))
        if receipt["state"] != "retired":
            raise RuntimeError("Archive retirement was not confirmed")
        return receipt

    def run(self, case, cycle, state):
        self.idle()
        before = self.snapshot(f"{len(state['runs']) + 1:03d}-before")
        if before["free_kib"] < 8192:
            raise RuntimeError("Less than 8 MiB free; preserve evidence and stop before native 4 MiB guard")
        start = time.monotonic()
        state['pending_request'] = {'case': case['name'], 'cycle': cycle, 'request': case['request'],
                                    'requested_utc': datetime.now(timezone.utc).isoformat()}
        save(self.directory / 'report.json', state)
        run_id = self.api("/api/runs", case["request"])["run_id"]
        state.pop('pending_request', None)
        row = {"case": case["name"], "cycle": cycle, "run_id": run_id, "request": case["request"],
               "started_utc": datetime.now(timezone.utc).isoformat(), "before": before, "acceptance": "PENDING"}
        state["runs"].append(row)
        save(self.directory / "report.json", state)
        print(f"START cycle={cycle} {case['name']} {run_id}", flush=True)
        deadline = start + 125
        while time.monotonic() < deadline:
            detail = self.api(f"/api/runs/{run_id}")
            if detail["recoverable"]:
                raise RuntimeError(f"{run_id} needs evidence fetch: {detail['error']}")
            if detail["mode"] == "replay":
                break
            if detail["report"] is not None:
                raise RuntimeError("Active run exposed a final report")
            time.sleep(1)
        else:
            raise RuntimeError(f"Bounded host wait expired for {run_id}; native watchdog still owns cleanup")
        report = detail["report"]
        if detail["state"] != "FINISHED" or not isinstance(report, dict):
            raise RuntimeError("Run did not finish with an evaluated report")
        run_directory = ROOT / "artifacts" / run_id
        events = [json.loads(line) for line in (run_directory / "events.jsonl").read_text(encoding="utf-8-sig").splitlines()]
        row.update(actual=report["verdict"], acceptance=assess(report, case["name"].startswith("baseline-")),
                   metrics=report["metrics"], nonpassing_checks=[c for c in report["checks"] if c["verdict"] != "PASS"],
                   native_observation_ns=str(observation_ns(events, case["request"]["fixture"])),
                   host_run_seconds=round(time.monotonic() - start, 3),
                   report_sha256=hashlib.sha256((run_directory / "report.json").read_bytes()).hexdigest())
        # Evaluate first, archive failures as well as passes, never retry away a failure.
        save(self.directory / "report.json", state)
        receipt = self.retire(run_id)
        row["retained_bytes"] = sum(v["bytes"] for v in receipt["files"].values())
        row["after"] = self.snapshot(f"{len(state['runs']):03d}-after")
        print(f"RESULT {case['name']} actual={row['actual']} acceptance={row['acceptance']} free={row['after']['free_kib']} KiB", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--target", default="192.168.209.128")
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--min-cycles", type=int, default=3)
    parser.add_argument("--key", type=Path, default=Path.home() / ".ssh/faultlab_qnx_ed25519")
    parser.add_argument("--known-hosts", type=Path, default=Path.home() / "QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident")
    args = parser.parse_args()
    ipaddress.IPv4Address(args.target)
    if not 0 <= args.minutes <= 60 or not 1 <= args.min_cycles <= 12 or not 1024 <= args.port <= 65535:
        parser.error("Use 0..60 minutes, 1..12 minimum cycles, and a valid local port")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = ROOT / "artifacts" / ("reliability-" + stamp)
    directory.mkdir()
    state = {"schema_version": 1, "state": "RUNNING", "acceptance": "PENDING", "started_utc": datetime.now(timezone.utc).isoformat(),
             "requested_wall_seconds": args.minutes * 60, "minimum_cycles": args.min_cycles,
             "scope": "Repeated finite experiments, including deployment and verified retention gaps; not continuous process uptime or worst-case proof",
             "matrix": matrix(), "sources": sources(), "runs": [], "completed_cycles": 0, "errors": []}
    session, start = Session(args, directory), time.monotonic()
    print(f"Evidence: {directory}", flush=True)
    try:
        session.idle()
        state["initial"] = session.snapshot("initial")
        for cycle in range(1, 13):
            for case in matrix():
                session.run(case, cycle, state)
                state["elapsed_wall_seconds"] = round(time.monotonic() - start, 3)
                state["groups"] = aggregate(state["runs"])
                save(directory / "report.json", state)
            state["completed_cycles"] = cycle
            print(f"CYCLE {cycle} elapsed={time.monotonic() - start:.1f}s", flush=True)
            if cycle >= args.min_cycles and time.monotonic() - start >= args.minutes * 60:
                break
        else:
            raise RuntimeError("120-run bound reached before requested duration")
        state["sources_unchanged"] = sources() == state["sources"]
        if not state["sources_unchanged"]:
            raise RuntimeError("Experiment sources or binaries changed during the session")
        state["final"] = session.snapshot("final")
        session.idle()
        state["state"] = "COMPLETE"
    except (Exception, KeyboardInterrupt):
        state["state"] = "INTERRUPTED"
        state["errors"].append(traceback.format_exc())
        print(state["errors"][-1], flush=True)
    finally:
        state["finished_utc"] = datetime.now(timezone.utc).isoformat()
        state["elapsed_wall_seconds"] = round(time.monotonic() - start, 3)
        state["native_observation_ns"] = str(sum(int(r.get("native_observation_ns", "0")) for r in state["runs"]))
        state["groups"] = aggregate(state["runs"])
        state["acceptance"] = "PASS" if state["state"] == "COMPLETE" and state["runs"] and all(r["acceptance"] == "PASS" for r in state["runs"]) else "FAIL"
        save(directory / "report.json", state)
        print(f"{state['acceptance']}: {directory} ({len(state['runs'])} runs; {state['elapsed_wall_seconds']} seconds)", flush=True)
    return 0 if state["acceptance"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
