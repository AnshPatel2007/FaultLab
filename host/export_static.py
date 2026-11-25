"""Export recorded QNX evidence as a zero-install, read-only replay of the workbench.

The output is a static site (for example GitHub Pages): the same browser UI, served
with precomputed answers to the workbench's read-only API. Every answer is produced by
the real workbench code and evaluator from the selected evidence directories, so the
hosted page shows exactly what a local `start-workbench.ps1` would show for those runs.
Nothing on the page can launch, control or alter an experiment.

Usage:
    python host/export_static.py --evidence evidence/featured --output site
    python host/export_static.py --catalog docs/demo-catalog.json --output site   # from artifacts/
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "host") not in sys.path:
    sys.path.insert(0, str(ROOT / "host"))

import explain  # noqa: E402
from workbench import (FIXTURES, SCENARIOS, SERVICE, SERVICE_CATALOG, Workbench,  # noqa: E402
                       html_report, junit_report, read_json)

RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
UI_FILES = ("app.js", "model.js", "service-model.js", "style.css", "trace.css", "favicon.svg")
# Host-side bookkeeping that is not evidence; never published.
SKIP = {"web-job.json", "web-job.tmp", "workbench.log", "live-events.jsonl", "live-status.json",
        "live-status.tmp", "explanation.json"}


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, (bytes, bytearray)):
        path.write_bytes(value)
    elif isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")


def stage_runs(run_ids: list[str], sources: list[Path], stage: Path) -> None:
    """Copy each run directory into a private staging tree, keeping file and folder times."""
    for run_id in run_ids:
        if not RUN_ID.fullmatch(run_id):
            raise ValueError(f"Invalid run ID: {run_id!r}")
        source = next((base / run_id for base in sources if (base / run_id / "config.json").is_file()), None)
        if source is None or source.is_symlink():
            raise FileNotFoundError(f"Evidence for {run_id} not found in {', '.join(map(str, sources))}")
        target = stage / "artifacts" / run_id
        target.mkdir(parents=True)
        for item in sorted(source.iterdir()):
            if item.is_file() and not item.is_symlink() and item.name not in SKIP:
                shutil.copy2(item, target / item.name)
        stat = source.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def index_page(source: str, repo_url: str | None = None) -> str:
    """Relative asset paths (GitHub Pages serves under /<repo>/) and the static-mode flag."""
    page = source.replace('<html lang="en">', '<html lang="en" data-static="1">', 1)
    for name in UI_FILES:
        page = page.replace(f'"/{name}"', f'"{name}"')
    page = page.replace('href="/"', 'href="./"')
    if repo_url:
        if not re.fullmatch(r"https://[A-Za-z0-9./_-]+", repo_url):
            raise ValueError("Repository URL must be a plain https URL")
        page = page.replace('href="#static-repo"', f'href="{repo_url}" target="_blank" rel="noopener"')
    if 'data-static="1"' not in page:
        raise ValueError("index.html structure changed; static flag not applied")
    return page


def export(run_ids: list[str], sources: list[Path], output: Path, catalog: dict | None,
           repo_url: str | None = None) -> dict:
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"Output directory is not empty: {output}")
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary)
        stage_runs(run_ids, sources, stage)
        if catalog is not None:
            write(stage / "docs" / "demo-catalog.json", catalog)
        app = Workbench(root=stage, target="127.0.0.1", launch_threads=False)
        api = output / "api"
        write(output / "index.html", index_page((ROOT / "ui" / "index.html").read_text(encoding="utf-8"), repo_url))
        for name in UI_FILES:
            write(output / name, (ROOT / "ui" / name).read_bytes())
        write(output / ".nojekyll", "")
        write(api / "health.json", {"ok": True, "session_token": "", "active_run": None, "recoverable_runs": [],
                                    "static": True})
        write(api / "target.json", {"state": "recorded", "address": "recorded evidence", "start_allowed": False,
                                    "detail": "Hosted replay of saved QNX 8 runs. Nothing runs here; "
                                              "install FaultLab with your own QNX target to launch experiments."})
        write(api / "scenarios.json", SCENARIOS)
        write(api / "fixtures.json", FIXTURES)
        write(api / "services.json", SERVICE_CATALOG)
        write(api / "explain.json", {"available": False, "model": explain.MODEL,
                                     "detail": "AI explanations are not offered on the hosted replay."})
        history = app.history()
        write(api / "runs.json", history)
        candidates = app.comparison_candidates()
        write(api / "compare" / "candidates.json", candidates)
        for pair in candidates["pairs"]:
            write(api / "compare" / f"{pair['baseline']}__{pair['hardened']}.json",
                  app.comparison(pair["baseline"], pair["hardened"]))
        for row in history:
            run_id = row["run_id"]
            base = api / "runs" / run_id
            write(api / "runs" / f"{run_id}.json", app.run_detail(run_id))
            records, error = app.events(run_id)
            write(base / "events.json", {"events": records, "mode": "replay", "fixture": app.fixture(run_id),
                                         "telemetry_age_seconds": None,
                                         "after": records[-1]["receive_sequence"] if records else 0,
                                         "more": False, "error": error})
            write(base / "explanation.json", {"explanation": None})
            report = app.report(run_id)
            if report is None:
                continue
            directory = app.directory(run_id)
            config = read_json(directory / "config.json", {})
            config = config if isinstance(config, dict) else {}
            target = ((directory / "target.txt").read_text(encoding="utf-8-sig")
                      if (directory / "target.txt").exists() else "Target identity not present in this artifact directory.")
            write(base / "report.json", report)
            write(base / "junit.xml", junit_report(run_id, report))
            write(base / "events.jsonl", (directory / "events.jsonl").read_bytes())
            write(base / "report.html", html_report(run_id, config, report, records, target))
            if config.get("diagnostic_trace") is True and (directory / "trace-report.json").is_file():
                from trace_correlate import render
                trace = read_json(directory / "trace-report.json")
                write(base / "trace-report.html", render(trace))
        summary = {"runs": len(history), "pairs": len(candidates["pairs"]),
                   "bytes": sum(p.stat().st_size for p in output.rglob("*") if p.is_file())}
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--evidence", type=Path, help="Folder of run directories (for example evidence/featured); "
                                                       "default: artifacts/ for the runs the catalog names")
    parser.add_argument("--catalog", type=Path, default=ROOT / "docs" / "demo-catalog.json",
                        help="Demo catalog: featured pairs, and the runs to take when --evidence is not given")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repo-url", help="Public repository URL for the page's 'run it yourself' link")
    args = parser.parse_args(argv)
    catalog = json.loads(args.catalog.read_text(encoding="utf-8")) if args.catalog and args.catalog.is_file() else None
    if args.evidence:
        sources = [args.evidence]
        run_ids = sorted(p.name for p in args.evidence.iterdir() if (p / "config.json").is_file())
    else:
        sources = [ROOT / "artifacts", ROOT / "artifacts" / "retained"]
        run_ids = [row["run_id"] for row in (catalog or {}).get("runs", [])]
    if not run_ids:
        parser.error("No runs selected")
    print(json.dumps(export(run_ids, sources, args.output, catalog, args.repo_url), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
