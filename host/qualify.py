"""Qualify the current build on a QNX target: run a scenario matrix and keep every outcome.

Each case runs through scripts/run-conveyor.ps1, the same path as the CLI, with binaries
that are already built (-NoBuild). Every report is kept, whether or not it matches its
expectation; nothing is retried, filtered or reclassified. After each run, the verified
retention tools archive that run's guest copies so the guest disk stays bounded.

An intentionally failing baseline counts as expected only when exactly its intended
contract checks fail and its evidence is complete. A baseline that never moved, or that
failed for another reason, does not qualify a comparison.

Windows host only (PowerShell and OpenSSH), like the rest of the run tooling.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STALL_BASELINE = frozenset({"controller_cycle_budget", "fault_to_brake", "fault_to_stationary"})
DELAY_BASELINE = frozenset({"controller_cycle_budget", "fault_to_brake"})

# name, profile, hook, extra run-conveyor.ps1 arguments, expected verdict, expected failing checks
STANDARD = (
    ("before-baseline", "baseline", "before", (), "FAIL", STALL_BASELINE),
    ("before-hardened", "hardened", "before", (), "PASS", frozenset()),
    ("after-baseline", "baseline", "after", (), "FAIL", STALL_BASELINE),
    ("after-hardened", "hardened", "after", (), "PASS", frozenset()),
    ("delay60-baseline", "baseline", "delay", ("-DelayMs", "60"), "FAIL", DELAY_BASELINE),
    ("delay60-hardened", "hardened", "delay", ("-DelayMs", "60"), "PASS", frozenset()),
    ("delay5-baseline", "baseline", "delay", ("-DelayMs", "5"), "PASS", frozenset()),
    ("delay5-hardened", "hardened", "delay", ("-DelayMs", "5"), "PASS", frozenset()),
    ("normal", "hardened", "none", (), "PASS", frozenset()),
    ("crash-rearm", "hardened", "crash", ("-RearmAtMs", "11000"), "PASS", frozenset()),
    ("cpu", "hardened", "cpu", (), "PASS", frozenset()),
    ("custom-plan", "hardened", "after", ("-FaultAtMs", "2000", "-FaultDurationMs", "1000",
                                          "-RearmAtMs", "6000"), "PASS", frozenset()),
    ("trace-after", "hardened", "after", ("-DiagnosticTrace",), "PASS", frozenset()),
)
MATRICES = {
    "standard": STANDARD,
    "no-fault": tuple(case for case in STANDARD if case[0] == "normal"),
    "pairs": tuple(case for case in STANDARD if case[0].split("-")[0] in {"before", "after", "delay60"}),
    "cpu": tuple(case for case in STANDARD if case[0] == "cpu"),
}


def outcome(report: dict, expected: str, expected_failures: frozenset) -> dict:
    """Return whether a report matches its expectation, and why not."""
    checks = report.get("checks") or []
    names = [c.get("name") for c in checks]
    reasons = []
    if not checks or len(names) != len(set(names)):
        reasons.append("missing or duplicated checks")
    if not any(c.get("name") == "evidence_complete" and c.get("verdict") == "PASS" for c in checks):
        reasons.append("evidence incomplete")
    failures = {c.get("name") for c in checks if c.get("verdict") == "FAIL"}
    other = {f"{c.get('name')}:{c.get('verdict')}" for c in checks if c.get("verdict") not in {"PASS", "FAIL"}}
    verdict = report.get("verdict")
    if verdict != expected:
        reasons.append(f"verdict {verdict}, expected {expected}")
    if failures != set(expected_failures):
        reasons.append("failed checks " + (",".join(sorted(failures)) or "none") +
                       ", expected " + (",".join(sorted(expected_failures)) or "none"))
    if other:
        reasons.append("non-PASS/FAIL checks " + ",".join(sorted(other)))
    return {"matches_expected": not reasons, "reasons": reasons}


def summarize(rows: list[dict]) -> dict:
    cases: dict[str, dict] = {}
    for row in rows:
        group = cases.setdefault(row["name"], {"runs": 0, "matched": 0, "verdicts": {}})
        group["runs"] += 1
        group["matched"] += bool(row.get("matches_expected"))
        verdict = row.get("verdict", "NOT_COLLECTED")
        group["verdicts"][verdict] = group["verdicts"].get(verdict, 0) + 1
    matched = sum(bool(row.get("matches_expected")) for row in rows)
    return {"runs": len(rows), "matched": matched, "unmatched": len(rows) - matched, "cases": cases}


def powershell() -> Path:
    return Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def install_storage_helper(target: str, key: Path, known_hosts: Path) -> None:
    """Copy the guest retention helper from this build, as scripts/retain-evidence.ps1 does."""
    openssh = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/OpenSSH"
    options = ["-o", "MACs=hmac-sha2-256-etm@openssh.com", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
               "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes",
               "-o", f"UserKnownHostsFile={known_hosts}", "-i", str(key)]
    tools = "/data/home/root/faultlab/tools"
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "timeout": 60, "check": True,
             "capture_output": True}
    subprocess.run([str(openssh / "ssh.exe"), *options, f"root@{target}", f"umask 077; mkdir -p {tools}"], **flags)
    subprocess.run([str(openssh / "scp.exe"), *options, str(ROOT / "build/qnx-x86_64/faultlab_storage"),
                    f"root@{target}:{tools}/"], **flags)
    subprocess.run([str(openssh / "ssh.exe"), *options, f"root@{target}", f"chmod 700 {tools}/faultlab_storage"], **flags)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", required=True, help="QNX target IPv4 address")
    parser.add_argument("--key", type=Path, default=Path.home() / ".ssh/faultlab_qnx_ed25519")
    parser.add_argument("--known-hosts", type=Path,
                        default=Path.home() / "QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident")
    parser.add_argument("--matrix", choices=sorted(MATRICES), default="standard")
    parser.add_argument("--repeat", type=int, default=1, help="Run the whole matrix this many times")
    parser.add_argument("--tag", default="qualify", help="Batch and run-ID prefix (letters, digits, dash)")
    parser.add_argument("--no-retain", action="store_true", help="Leave guest copies in place after each run")
    args = parser.parse_args(argv)
    if not 1 <= args.repeat <= 50 or not args.tag.replace("-", "").isalnum():
        parser.error("--repeat must be 1-50 and --tag alphanumeric")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    batch = ROOT / "artifacts" / f"{args.tag}-{stamp}"
    batch.mkdir(parents=True)
    rows: list[dict] = []

    def save():
        report = {"schema_version": 1, "kind": "faultlab-qualification", "matrix": args.matrix,
                  "repeat": args.repeat, "target": args.target, "summary": summarize(rows), "runs": rows}
        (batch / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("Evidence: " + str(batch), flush=True)
    if not args.no_retain:
        install_storage_helper(args.target, args.key, args.known_hosts)
    cases = MATRICES[args.matrix]
    stopped = False
    for iteration in range(1, args.repeat + 1):
        if stopped:
            break
        for name, profile, hook, extra, expected, expected_failures in cases:
            run_id = f"{args.tag}-{stamp}-{iteration:02d}-{name}"
            row = {"iteration": iteration, "name": name, "run_id": run_id, "expected": expected,
                   "expected_failures": sorted(expected_failures)}
            rows.append(row)
            save()
            with (batch / f"{iteration:02d}-{name}.log").open("wb") as log:
                try:
                    result = subprocess.run(
                        [str(powershell()), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                         str(ROOT / "scripts/run-conveyor.ps1"), "-NoBuild", "-TargetAddress", args.target,
                         "-KeyPath", str(args.key), "-KnownHostsPath", str(args.known_hosts),
                         "-PythonPath", sys.executable, "-RunId", run_id, "-Profile", profile, "-Hook", hook, *extra],
                        stdout=log, stderr=subprocess.STDOUT, timeout=180,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    row["exit_code"] = result.returncode
                except subprocess.TimeoutExpired:
                    row["exit_code"] = None
            report_path = ROOT / "artifacts" / run_id / "report.json"
            if not report_path.is_file():
                row.update(verdict="NOT_COLLECTED", matches_expected=False, reasons=["no report; see log"])
                save()
                print(f"{iteration:02d} {name}: NOT_COLLECTED (see {batch.name}/{iteration:02d}-{name}.log)", flush=True)
                stopped = True  # A collection failure needs a person; never stack runs on an unknown guest state.
                break
            report = json.loads(report_path.read_text(encoding="utf-8-sig"))
            row.update(verdict=report.get("verdict"), metrics=report.get("metrics"),
                       nonpassing_checks=[c for c in report.get("checks", []) if c.get("verdict") != "PASS"],
                       **outcome(report, expected, expected_failures))
            save()
            mark = "ok " if row["matches_expected"] else "MISMATCH "
            print(f"{iteration:02d} {name}: {mark}{row['verdict']} " + "; ".join(row["reasons"]), flush=True)
            if not args.no_retain:
                with (batch / f"{iteration:02d}-{name}-retention.log").open("wb") as log:
                    for command in (
                        ["host/retain.py", "--target", args.target, "--key", str(args.key),
                         "--known-hosts", str(args.known_hosts), "--apply", run_id],
                        ["host/retain_deployments.py", "--target", args.target, "--key", str(args.key),
                         "--known-hosts", str(args.known_hosts), "--apply", run_id]):
                        subprocess.run([sys.executable, *command], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       timeout=180, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    save()
    summary = summarize(rows)
    print(f"COMPLETE: {summary['matched']}/{summary['runs']} matched expectations; evidence {batch}", flush=True)
    return 0 if summary["runs"] and not summary["unmatched"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
