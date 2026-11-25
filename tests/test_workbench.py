"""Boundary tests for local control, saved evidence, and portable reports."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).parents[1]/"host"))
from workbench import Workbench, Server, RequestError, validate_start, host_lock
from reporting import html_report, junit_report
from test_evaluate import fixture, evaluator


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.app = Workbench(root=self.root, launch_threads=False)
        self.directory = self.root/"artifacts/fixture"
        self.directory.mkdir()
        self.config, self.status, self.events = fixture()
        for name, data in (("config.json", self.config), ("status.json", self.status)):
            (self.directory/name).write_text(json.dumps(data))
        (self.directory/"events.jsonl").write_text("\n".join(map(json.dumps, self.events))+"\n")

    def tearDown(self):
        self.temporary.cleanup()

    def test_scenarios_reject_shell_and_unbounded_options(self):
        for body in ({"scenario":"crash;id","profile":"hardened"},
                     {"scenario":"cpu-pressure","profile":"hardened","scheduled_rearm":True},
                     {"scenario":"normal","profile":"hardened","command":"anything"},
                     {"scenario":"sensor-crash","profile":"hardened","scheduled_rearm":"yes"}):
            with self.assertRaises(RequestError): validate_start(body)

    def test_old_saved_run_uses_shared_evaluator(self):
        self.assertEqual(self.app.report("fixture"), evaluator.evaluate(self.config,self.status,self.events))
        detail=self.app.run_detail("fixture")
        self.assertEqual(detail["mode"], "replay")
        self.assertFalse(detail["controls_available"])

    def test_service_history_is_identified_as_a_separate_fixture(self):
        service = self.root/'artifacts/service-fixture'
        service.mkdir()
        (service/'config.json').write_text(json.dumps({'fixture':'ipc-service-v1'}))
        self.assertIn('service-fixture', self.app.directories())
        self.assertEqual(self.app.run_detail('service-fixture')['fixture'], 'ipc-service-v1')
        self.assertFalse(self.app.run_detail('service-fixture')['controls_available'])
        self.assertIn('fixture', self.app.directories())

    def test_live_run_never_claims_final_pass(self):
        self.app.active="fixture"
        self.assertIsNone(self.app.report("fixture"))
        self.assertEqual(self.app.run_detail("fixture")["mode"], "live")

    def test_diagnostic_history_and_reproduction_are_explicit(self):
        self.config['diagnostic_trace']=True
        (self.directory/'config.json').write_text(json.dumps(self.config))
        (self.directory/'trace-report.json').write_text('{"verdict":"PASS"}')
        detail=self.app.run_detail('fixture')
        self.assertTrue(detail['trace_available'])
        self.assertIn('-DiagnosticTrace',detail['reproduce'])
        self.assertTrue(next(r for r in self.app.history() if r['run_id']=='fixture')['diagnostic_trace'])

    def test_selected_run_reads_do_not_scan_the_entire_archive(self):
        with patch.object(self.app, 'directories', side_effect=AssertionError('unnecessary archive scan')):
            self.assertEqual(self.app.run_detail('fixture')['mode'], 'replay')
            self.assertEqual(len(self.app.events('fixture')[0]), len(self.events))

    def test_legacy_grouped_directory_is_discovered_once_and_revalidated(self):
        grouped = self.app.artifacts/'comparison'/'legacy'
        grouped.mkdir(parents=True)
        (grouped/'config.json').write_text('{}')
        self.assertEqual(self.app.directory('legacy'), grouped)
        with patch.object(self.app, 'directories', side_effect=AssertionError('unnecessary archive scan')):
            self.assertEqual(self.app.directory('legacy'), grouped)
        (grouped/'config.json').write_text('{"fixture":"unsupported"}')
        with self.assertRaises(RequestError): self.app.directory('legacy')

    def test_cached_directory_outside_artifacts_is_refused(self):
        outside = self.root/'outside'
        outside.mkdir()
        (outside/'config.json').write_text('{}')
        self.app.directory_cache['outside'] = outside
        with self.assertRaises(RequestError): self.app.directory('outside')

    def test_original_directory_takes_precedence_over_cached_retained_copy(self):
        retained = self.app.artifacts/'retained'/'duplicate'
        retained.mkdir(parents=True)
        (retained/'config.json').write_text('{}')
        self.assertEqual(self.app.directory('duplicate'), retained)
        original = self.app.artifacts/'duplicate'
        original.mkdir()
        (original/'config.json').write_text('{}')
        self.assertEqual(self.app.directory('duplicate'), original)

    def test_missing_evidence_is_inconclusive(self):
        (self.directory/"events.jsonl").unlink()
        self.assertEqual(self.app.report("fixture")["verdict"], "INCONCLUSIVE")

    def test_nonobject_config_displays_inconclusive_without_changing_evidence(self):
        path = self.directory/'config.json'
        for value in ([], None, "invalid", 1, True):
            with self.subTest(value=value):
                raw = json.dumps(value)
                path.write_text(raw)
                detail = self.app.run_detail('fixture')
                self.assertEqual(detail['config'], {})
                self.assertEqual(detail['report']['verdict'], 'INCONCLUSIVE')
                self.assertFalse(detail['trace_available'])
                self.assertFalse(detail['controls_available'])
                self.assertEqual(path.read_text(), raw)

    def test_nonobject_status_never_enables_live_controls(self):
        for live in (False, True):
            self.app.active = 'fixture' if live else None
            path = self.directory/('live-status.json' if live else 'status.json')
            for value in ([], None, "invalid", 1, True):
                with self.subTest(live=live, value=value):
                    raw = json.dumps(value)
                    path.write_text(raw)
                    detail = self.app.run_detail('fixture')
                    self.assertEqual(detail['status'], {})
                    self.assertFalse(detail['controls_available'])
                    if live:
                        self.assertIsNone(detail['report'])
                    else:
                        self.assertEqual(detail['report']['verdict'], 'INCONCLUSIVE')
                    self.assertEqual(path.read_text(), raw)

    def test_traversal_and_arbitrary_controls_refused(self):
        for run_id in ("../fixture", "fixture;id", "/tmp/fixture", "a"*81):
            with self.assertRaises(RequestError): self.app.directory(run_id)
        with self.assertRaises(RequestError): self.app.control("fixture", "rearm")
        with self.assertRaises(RequestError): self.app.control("fixture", "kill")

    def test_a_late_control_says_the_measurement_window_had_closed(self):
        self.app.active = "fixture"
        outcomes = {0: "delivered to QNX", 4: "measurement window had already closed", 3: "did not accept"}
        with patch.object(self.app, "run_detail", return_value={"controls_available": True}):
            for code, text in outcomes.items():
                with patch("workbench.subprocess.run", return_value=type("Done", (), {"returncode": code})()):
                    if code == 0:
                        self.assertIn(text, self.app.control("fixture", "rearm")["detail"])
                    else:
                        with self.assertRaises(RequestError) as raised:
                            self.app.control("fixture", "rearm")
                        self.assertIn(text, str(raised.exception))

    def test_malformed_payload_is_not_displayed_as_a_measurement(self):
        bad=dict(self.events[0], time_ns='not-a-timestamp')
        (self.directory/'events.jsonl').write_text(json.dumps(bad)+'\n')
        events,error=self.app.events('fixture')
        self.assertEqual(events,[])
        self.assertIsNotNone(error)
        report=self.app.report('fixture')
        self.assertEqual(report['verdict'],'INCONCLUSIVE')
        self.assertIn(b'INCONCLUSIVE',html_report('fixture',self.config,report,[bad]))

    def test_live_partial_line_retried_without_false_record(self):
        self.app.active="fixture"
        path=self.directory/"live-events.jsonl"
        path.write_text(json.dumps(self.events[0])+"\n"+'{"partial"')
        events,error=self.app.events("fixture")
        self.assertEqual(len(events),1)
        self.assertIsNone(error)
        path.write_text(json.dumps(self.events[0])+"\n"+json.dumps(self.events[1])+"\n")
        self.assertEqual(len(self.app.events("fixture")[0]),2)

    def test_overlapping_start_is_refused_before_spawn(self):
        self.app.active="fixture"
        with patch("workbench.subprocess.Popen") as spawn:
            with self.assertRaises(RequestError): self.app.start({"scenario":"normal","profile":"hardened"})
            spawn.assert_not_called()

    def test_only_one_workbench_can_own_a_project(self):
        with host_lock(self.root):
            with self.assertRaises(RuntimeError):
                with host_lock(self.root): pass
        with host_lock(self.root): pass

    def test_restarted_host_marks_unfinished_run_recoverable(self):
        (self.directory/"web-job.json").write_text(json.dumps({"run_id":"fixture","state":"RUNNING"}))
        restarted=Workbench(root=self.root, launch_threads=False)
        self.assertEqual(restarted.jobs["fixture"]["state"], "RECOVERABLE")
        with self.assertRaises(RequestError): restarted.start({"scenario":"normal","profile":"hardened"})

    def test_comparison_requires_real_matching_manifests(self):
        other=self.root/"artifacts/other"
        other.mkdir()
        config=dict(self.config, profile="baseline")
        (other/"config.json").write_text(json.dumps(config))
        self.assertFalse(self.app.comparison("fixture","other")["compatible"])
        manifest={"binaries":[{"file":"runner","sha256":"abc"}]}
        for p in (self.directory,other): (p/"manifest.json").write_text(json.dumps(manifest))
        self.assertTrue(self.app.comparison("fixture","other")["compatible"])
        (other/"manifest.json").write_text(json.dumps({"binaries":[{"file":"runner","sha256":"different"}]}))
        self.assertFalse(self.app.comparison("fixture","other")["compatible"])

    def save_run(self, run_id, manifest_hash="abc", **changes):
        path=self.root/"artifacts"/run_id
        path.mkdir()
        (path/"config.json").write_text(json.dumps(dict(self.config, **changes)))
        (path/"status.json").write_text(json.dumps(self.status))
        (path/"manifest.json").write_text(json.dumps({"binaries":[{"file":"runner","sha256":manifest_hash}]}))
        return path

    def test_offline_status_names_a_missing_vm_address(self):
        loopback=Workbench(root=self.root, target="127.0.0.1", launch_threads=False)
        self.assertIn("No VM address", loopback.offline_detail())
        self.assertIn("-TargetAddress", loopback.offline_detail())
        self.assertIn("Start the QNX VM", Workbench(root=self.root, target="192.168.120.129", launch_threads=False).offline_detail())

    def test_saved_runs_carry_the_demo_catalog_title_and_order(self):
        self.save_run("web-20261109T010000Z-base", profile="baseline")
        self.save_run("web-20261109T010100Z-unlisted")
        rows={r["run_id"]: r for r in self.app.history()}
        self.assertEqual({r["featured"] for r in rows.values()}, {None})   # no catalog: nothing is featured
        (self.root/"docs").mkdir()
        (self.root/"docs/demo-catalog.json").write_text(json.dumps({"runs":[
            {"key":"hardened","run_id":"fixture","title":"Reply withheld, bounded IPC"},
            {"key":"baseline","run_id":"web-20261109T010000Z-base","title":"Reply withheld, unbounded IPC"},
            {"key":"missing","run_id":"web-never-recorded","title":"Not in the evidence"},
            {"key":"untitled","run_id":"web-20261109T010000Z-base","title":"A second entry for the same run is ignored"},
            "not an entry"]}))
        rows={r["run_id"]: r for r in self.app.history()}
        self.assertEqual(set(rows), {"fixture", "web-20261109T010000Z-base", "web-20261109T010100Z-unlisted"})
        self.assertEqual({k: (r["featured"], r["featured_order"], r["title"]) for k, r in rows.items()}, {
            "fixture": ("hardened", 0, "Reply withheld, bounded IPC"),
            "web-20261109T010000Z-base": ("baseline", 1, "Reply withheld, unbounded IPC"),
            "web-20261109T010100Z-unlisted": (None, None, None)})
        (self.root/"docs/demo-catalog.json").write_text("{not json")
        self.assertEqual({r["featured"] for r in self.app.history()}, {None})   # a broken catalog features nothing

    def test_comparison_names_every_reason_a_pair_does_not_match(self):
        (self.directory/"manifest.json").write_text(json.dumps({"binaries":[{"file":"runner","sha256":"abc"}]}))
        self.save_run("same-profile")
        self.save_run("other-plan", profile="baseline", fault_ms=3000, release_ms=4000)
        self.save_run("rebuilt", "different", profile="baseline")
        self.save_run("other-fault", profile="baseline", hook="before")
        self.save_run("crash", profile="baseline", hook="crash")
        reasons=lambda other: " ".join(self.app.comparison("fixture", other)["reasons"])
        self.assertIn("Both runs use the hardened profile", reasons("same-profile"))
        self.assertIn("Different fault plans: fault at 5–8 s versus 3–4 s", reasons("other-plan"))
        self.assertIn("the code was rebuilt", reasons("rebuilt"))
        self.assertIn("Different faults: reply withheld versus request not received", reasons("other-fault"))
        self.assertIn("Only stall and slow-reply runs can be compared", reasons("crash"))
        self.assertIn("same run", reasons("fixture"))
        self.save_run("match", profile="baseline")
        result=self.app.comparison("fixture","match")
        self.assertEqual((result["compatible"], result["reasons"]), (True, []))

    def test_candidate_pairs_are_nearest_in_time_and_always_compatible(self):
        (self.directory/"manifest.json").write_text(json.dumps({"binaries":[{"file":"runner","sha256":"abc"}]}))
        self.save_run("web-20261109T010000Z-base", profile="baseline")
        self.save_run("web-20261109T010200Z-near")
        self.save_run("web-20261109T090000Z-far")
        self.save_run("web-20261109T010100Z-rebuilt", "different")
        self.save_run("web-20261109T010100Z-crash", profile="baseline", hook="crash")
        self.save_run("web-20261109T010100Z-trace", profile="baseline", diagnostic_trace=True)
        candidates=self.app.comparison_candidates()
        ids={r["run_id"] for r in candidates["runs"]}
        self.assertNotIn("web-20261109T010100Z-crash", ids)
        self.assertNotIn("web-20261109T010100Z-trace", ids)   # instrumented runs stay out of timing comparisons
        self.assertEqual([(p["baseline"],p["hardened"]) for p in candidates["pairs"]],
                         [("web-20261109T010000Z-base","web-20261109T010200Z-near")])
        for pair in candidates["pairs"]:
            self.assertTrue(self.app.comparison(pair["baseline"], pair["hardened"])["compatible"])
        base=next(r for r in candidates["runs"] if r["run_id"]=="web-20261109T010000Z-base")
        self.assertEqual(base["started_utc"], "2026-11-09T01:00:00+00:00")
        # Pairs cited in the demo catalog come first, even when another partner is nearer in time.
        (self.root/"docs").mkdir()
        (self.root/"docs/demo-catalog.json").write_text(json.dumps({"runs":[
            {"key":"baseline","run_id":"web-20261109T010000Z-base"},{"key":"hardened","run_id":"web-20261109T090000Z-far"},
            {"key":"x-baseline","run_id":"web-20261109T010000Z-base"},{"key":"x-hardened","run_id":"web-20261109T010100Z-rebuilt"}]}))
        pairs=self.app.comparison_candidates()["pairs"]
        self.assertEqual([(p["baseline"],p["hardened"],p.get("featured",False)) for p in pairs],
                         [("web-20261109T010000Z-base","web-20261109T090000Z-far",True),
                          ("web-20261109T010000Z-base","web-20261109T010200Z-near",False)])

    def test_exports_escape_untrusted_evidence_and_keep_failures(self):
        report=evaluator.evaluate(*fixture(profile="baseline"))
        report["checks"][0]["detail"]='<script>alert("x")</script>'
        html=html_report("fixture",self.config,report,self.events).decode()
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
        self.assertIn('OFFLINE REPORT',html)
        suite=ET.fromstring(junit_report("fixture",report))
        self.assertGreater(int(suite.attrib["failures"]),0)
        report["checks"][0]["verdict"]="INCONCLUSIVE"
        self.assertEqual(len(ET.fromstring(junit_report("fixture",report)).findall('.//error')),1)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.app=Workbench(root=cls.temp.name, launch_threads=False)
        cls.server=Server(("127.0.0.1",0),cls.app)
        cls.port=cls.server.server_address[1]
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(); cls.temp.cleanup()

    def request(self,path,body=None,headers=None):
        connection=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        connection.request("POST" if body is not None else "GET",path,
                           json.dumps(body) if body is not None else None,headers or {})
        response=connection.getresponse()
        result=(response.status,json.loads(response.read()))
        connection.close()
        return result

    def test_host_header_blocks_nonloopback_name(self):
        self.assertEqual(self.request('/api/health',headers={"Host":"attacker.invalid"})[0],403)

    def test_post_requires_origin_and_session_token(self):
        body={"scenario":"normal","profile":"hardened"}
        headers={"Content-Type":"application/json"}
        self.assertEqual(self.request('/api/runs',body,headers)[0],403)
        headers["Origin"]=f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.request('/api/runs',body,headers)[0],403)
        headers["X-FaultLab-Token"]=self.app.token
        self.assertEqual(self.request('/api/runs',body,headers)[0],409)  # target offline

    def test_target_and_scenario_metadata_available_offline(self):
        self.assertEqual(self.request('/api/target')[0],200)
        scenarios=self.request('/api/scenarios')[1]
        self.assertEqual([s['hook'] for s in scenarios],['after','before','delay','crash','cpu','none'])
        self.assertEqual([f['id'] for f in self.request('/api/fixtures')[1]], ['conveyor','ipc-service-v1'])
        ui = Path(self.temp.name)/'ui'; ui.mkdir(exist_ok=True)
        (ui/'favicon.svg').write_bytes((Path(__file__).resolve().parents[1]/'ui/favicon.svg').read_bytes())
        for icon in ('/favicon.svg', '/favicon.ico'):
            connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
            connection.request('GET', icon, headers={'Host': f'127.0.0.1:{self.port}'})
            response = connection.getresponse(); body = response.read(); connection.close()
            self.assertEqual((response.status, response.getheader('Content-Type')), (200, 'image/svg+xml; charset=utf-8'))
            self.assertTrue(body.startswith(b'<svg'))
        status, services = self.request('/api/services')
        self.assertEqual(status, 200)
        self.assertTrue({'increment-v1','temperature-alarm-v2'} <= {s['id'] for s in services if s['launchable']})

    def test_no_filesystem_or_arbitrary_command_route(self):
        for path in ('/api/run-command','/.ssh/key','/../host/workbench.py'):
            self.assertEqual(self.request(path)[0],404)

    def test_nonobject_config_returns_inconclusive_detail_instead_of_http_500(self):
        directory = self.app.artifacts/'malformed-detail'
        directory.mkdir()
        (directory/'config.json').write_text('[]')
        code, detail = self.request('/api/runs/malformed-detail')
        self.assertEqual(code, 200)
        self.assertEqual(detail['config'], {})
        self.assertEqual(detail['report']['verdict'], 'INCONCLUSIVE')
        self.assertFalse(detail['controls_available'])
        self.assertEqual(self.request('/api/runs/malformed-detail/trace-report.json')[0], 404)
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        connection.request('GET', '/api/runs/malformed-detail/report.html')
        response = connection.getresponse()
        page = response.read().decode()
        connection.close()
        self.assertEqual(response.status, 200)
        self.assertIn('INCONCLUSIVE', page)

    def test_trace_routes_require_saved_diagnostic_config_and_escape_html(self):
        directory=self.app.artifacts/'trace-http';directory.mkdir()
        config=directory/'config.json';config.write_text('{}')
        self.assertEqual(self.request('/api/runs/trace-http/trace-report.json')[0],404)
        config.write_text('{"diagnostic_trace":true}')
        report=dict(verdict='INCONCLUSIVE',run_id='<script>bad</script>',checks=[])
        (directory/'trace-report.json').write_text(json.dumps(report))
        (directory/'diagnostic.txt').write_text('kernel text')
        self.assertEqual(self.request('/api/runs/trace-http/trace-report.json')[1],report)
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        connection.request('GET','/api/runs/trace-http/trace-report.html')
        response=connection.getresponse();page=response.read().decode();connection.close()
        self.assertEqual(response.status,200);self.assertNotIn('<script>',page)
        self.assertIn('href="/trace.css"',page);self.assertNotIn('<style>',page)
        self.app.active='trace-http'
        try: self.assertEqual(self.request('/api/runs/trace-http/trace-report.json')[0],404)
        finally: self.app.active=None

    def test_service_event_response_carries_its_own_lifecycle_snapshot(self):
        from test_service import fixture as service_fixture
        config,status,events=service_fixture()
        run_id=config['run_id'];directory=self.app.artifacts/run_id;directory.mkdir()
        for name,data in [('config.json',config),('status.json',status),('transport.json',{'complete':True})]:
            (directory/name).write_text(json.dumps(data))
        (directory/'events.jsonl').write_text('\n'.join(map(json.dumps,events))+'\n')
        try:
            self.app.active=run_id
            code,page=self.request(f'/api/runs/{run_id}/events')
            self.assertEqual(code,200);self.assertEqual(page['mode'],'live');self.assertEqual(page['events'],[])
            self.assertEqual(page['fixture'],'ipc-service-v1')
            self.assertEqual(self.request(f'/api/runs/{run_id}/report')[0],409)
            self.app.active=None
            code,page=self.request(f'/api/runs/{run_id}/events')
            self.assertEqual(code,200);self.assertEqual(page['mode'],'replay');self.assertEqual(len(page['events']),8)
            self.assertEqual(self.request(f'/api/runs/{run_id}/report')[1]['verdict'],'PASS')
        finally:
            self.app.active=None

    def test_event_page_carries_freshness_of_its_own_transfer(self):
        run_id='live-freshness'
        directory=self.app.artifacts/run_id
        directory.mkdir()
        (directory/'config.json').write_text('{}')
        (directory/'live-events.jsonl').write_text('')
        try:
            self.app.active=run_id
            code,page=self.request(f'/api/runs/{run_id}/events')
            self.assertEqual(code,200)
            self.assertEqual(page['mode'],'live')
            self.assertIsInstance(page['telemetry_age_seconds'],float)
            self.assertLess(page['telemetry_age_seconds'],2)
            self.app.active=None
            self.assertIsNone(self.request(f'/api/runs/{run_id}/events')[1]['telemetry_age_seconds'])
        finally:
            self.app.active=None


if __name__=='__main__': unittest.main()
