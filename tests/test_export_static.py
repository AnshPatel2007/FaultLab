"""The hosted replay is produced by the real workbench code and publishes evidence only."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from test_evaluate import fixture

sys.path.insert(0, str(Path(__file__).parents[1] / "host"))
SPEC = importlib.util.spec_from_file_location("export_static", Path(__file__).parents[1] / "host" / "export_static.py")
export_static = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(export_static)


def write_run(base: Path, run_id: str, profile="hardened"):
    config, status, events = fixture(profile=profile)
    directory = base / run_id
    directory.mkdir(parents=True)
    for event in events:
        event["run_id"] = run_id
    (directory / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (directory / "status.json").write_text(json.dumps(status), encoding="utf-8")
    (directory / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    (directory / "web-job.json").write_text('{"secret":"host bookkeeping"}', encoding="utf-8")
    (directory / "workbench.log").write_text("C:\\Users\\someone\\log", encoding="utf-8")
    return directory


class ExportStaticTests(unittest.TestCase):
    def test_site_replays_saved_runs_and_publishes_no_host_bookkeeping(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence, output = Path(temporary) / "evidence", Path(temporary) / "site"
            write_run(evidence, "run-hardened")
            write_run(evidence, "run-baseline", profile="baseline")
            summary = export_static.export(["run-baseline", "run-hardened"], [evidence], output, None,
                                           "https://github.com/example/faultlab")
            self.assertEqual(summary["runs"], 2)
            page = (output / "index.html").read_text(encoding="utf-8")
            self.assertIn('data-static="1"', page)
            self.assertIn('src="app.js"', page)
            self.assertNotIn('src="/app.js"', page)
            self.assertIn('href="https://github.com/example/faultlab"', page)
            runs = json.loads((output / "api/runs.json").read_text(encoding="utf-8"))
            self.assertEqual({r["run_id"]: r["verdict"] for r in runs}, {"run-hardened": "UNREVIEWED", "run-baseline": "UNREVIEWED"})
            detail = json.loads((output / "api/runs/run-hardened.json").read_text(encoding="utf-8"))
            self.assertEqual(detail["report"]["verdict"], "PASS")
            events = json.loads((output / "api/runs/run-hardened/events.json").read_text(encoding="utf-8"))
            self.assertFalse(events["more"])
            self.assertEqual(len(events["events"]), len((output / "api/runs/run-hardened/events.jsonl").read_text().splitlines()))
            for name in ("report.json", "report.html", "junit.xml"):
                self.assertTrue((output / "api/runs/run-baseline" / name).is_file(), name)
            target = json.loads((output / "api/target.json").read_text(encoding="utf-8"))
            self.assertFalse(target["start_allowed"])
            published = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in output.rglob("*") if p.is_file())
            self.assertNotIn("host bookkeeping", published)
            self.assertNotIn("someone", published)

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence, output = Path(temporary) / "evidence", Path(temporary) / "site"
            write_run(evidence, "run-hardened")
            output.mkdir()
            (output / "keep.txt").write_text("existing", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                export_static.export(["run-hardened"], [evidence], output, None)

    def test_run_ids_and_repository_urls_are_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                export_static.stage_runs(["../outside"], [Path(temporary)], Path(temporary) / "stage")
        with self.assertRaises(ValueError):
            export_static.index_page('<html lang="en"><a href="#static-repo">', 'javascript:alert(1)')


if __name__ == "__main__":
    unittest.main()
