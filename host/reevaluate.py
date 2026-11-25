"""Re-evaluate saved QNX runs with the current evaluator and report any change.

Run this before and after changing host/evaluate.py or host/service.py. Historical
evidence must keep its verdicts and contract checks unless a change is intended and
documented. Read-only: it never writes into a run directory.

Scope: every run directory directly under the artifacts folder and under its
retained/ archive that holds both config.json and events.jsonl. Copies inside
submission packets are duplicates and are not scanned.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "host") not in sys.path:
    sys.path.insert(0, str(ROOT / "host"))


def run_directories(base: Path) -> list[Path]:
    found = []
    for parent in (base, base / "retained"):
        if not parent.is_dir():
            continue
        for directory in sorted(parent.iterdir()):
            if (directory.is_dir() and not directory.is_symlink() and
                    (directory / "config.json").is_file() and (directory / "events.jsonl").is_file()):
                found.append(directory)
    return found


def signature(report: dict) -> list[tuple[str, str]]:
    """Contract checks as (name, verdict) pairs, independent of their order."""
    return sorted((str(c.get("name")), str(c.get("verdict")))
                  for c in report.get("checks", []) if isinstance(c, dict))


def compare(previous: dict, current: dict) -> dict:
    return {"verdict_unchanged": previous.get("verdict") == current.get("verdict"),
            "checks_unchanged": signature(previous) == signature(current),
            "report_unchanged": previous == current}


def reevaluate(base: Path, evaluator=None) -> dict:
    if evaluator is None:
        from evaluate import evaluate_directory as evaluator
    rows, changes, skipped = [], [], []
    counts: Counter = Counter()
    directories = run_directories(base)
    for directory in directories:
        name = directory.relative_to(base).as_posix()
        try:
            current = evaluator(directory)
        except Exception as error:  # The evaluator must never raise; a raise is itself a finding.
            skipped.append({"directory": name, "error": repr(error)})
            continue
        row = {"directory": name, "run_id": directory.name, "current_verdict": current.get("verdict")}
        counts[str(current.get("verdict"))] += 1
        saved = directory / "report.json"
        if saved.is_file():
            try:
                previous = json.loads(saved.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, UnicodeError) as error:
                skipped.append({"directory": name, "error": "saved report unreadable: " + repr(error)})
                continue
            row["previous_verdict"] = previous.get("verdict")
            row.update(compare(previous, current))
            if not (row["verdict_unchanged"] and row["checks_unchanged"]):
                changes.append(row)
        rows.append(row)
    return {"schema_version": 1, "directories_examined": len(directories), "runs_evaluated": len(rows),
            "unique_run_ids": len({row["run_id"] for row in rows}), "counts": dict(sorted(counts.items())),
            "reports_compared": sum("previous_verdict" in row for row in rows),
            "verdict_or_check_changes": changes, "skipped": skipped, "rows": rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--output", type=Path, help="Write the full result here (must not exist)")
    args = parser.parse_args(argv)
    result = reevaluate(args.artifacts)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, indent=2) + "\n")
    summary = {key: value for key, value in result.items() if key not in {"rows"}}
    summary["verdict_or_check_changes"] = len(result["verdict_or_check_changes"])
    summary["skipped"] = len(result["skipped"])
    print(json.dumps(summary, indent=2))
    return 0 if not result["verdict_or_check_changes"] and not result["skipped"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
