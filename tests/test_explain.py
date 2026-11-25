"""The optional AI explainer: FaultLab writes every number and verdict word; no network or SDK needed."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1]/"host"))
import explain
from evaluate import evaluate_directory
from workbench import Workbench, Server
from test_evaluate import fixture


class FakeClient:
    """Stands in for anthropic.Anthropic(): records requests, returns a scripted answer."""
    def __init__(self, answer, stop_reason="end_turn", fallback=False, error=None):
        self.answer, self.stop_reason, self.fallback, self.error, self.requests = answer, stop_reason, fallback, error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        iterations = [SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")] if self.fallback else None
        return SimpleNamespace(stop_reason=self.stop_reason, model="claude-opus-5-5",
                               content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=900, output_tokens=200, iterations=iterations))


GOOD = {
    "summary": "The sensor froze after receiving the request, and the hardened controller stopped the conveyor within its bound. Overall: {{verdict}}.",
    "points": ["Brake: {{check:fault_to_brake}}, measured {{fact:metrics.fault_to_brake_ns}}.",
               "TimerTimeout bounded the REPLY-blocked MsgSend at {{fact:plan.rpc_timeout_ns}}."],
    "next_steps": ["Repeat with the baseline profile to compare unbounded MsgSend."],
}


class ExplainTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)/"fixture"   # must match the events run_id
        self.directory.mkdir()
        self.config, status, events = fixture()
        (self.directory/"config.json").write_text(json.dumps(self.config))
        (self.directory/"status.json").write_text(json.dumps(status))
        (self.directory/"transport.json").write_text(json.dumps({"complete": True}))
        (self.directory/"events.jsonl").write_text("\n".join(map(json.dumps, events))+"\n")
        self.report = evaluate_directory(self.directory)
        self.assertEqual(self.report["verdict"], "PASS")

    def tearDown(self):
        self.temporary.cleanup()

    def explain_with(self, answer, **kwargs):
        client = FakeClient(answer, **kwargs)
        return explain.explain(self.directory, self.report, self.config, client=client), client

    def test_values_and_verdicts_come_from_the_report(self):
        record, client = self.explain_with(GOOD)
        table = explain.build_facts(self.report, self.config)
        brake = next(c for c in self.report["checks"] if c["name"] == "fault_to_brake")
        self.assertIn(f"{int(brake['measured_ns'])/1e6:.3f} ms", record["points"][0])
        self.assertIn("fault_to_brake [PASS · ", record["points"][0])
        # Segments mark exactly what FaultLab inserted; model text never carries a digit.
        for parts in [record["segments"]["summary"], *record["segments"]["points"], *record["segments"]["next_steps"]]:
            for part in parts:
                if not part["faultlab"]:
                    self.assertNotRegex(part["text"], r"[0-9]")
        inserted = [part["text"] for part in record["segments"]["points"][0] if part["faultlab"]]
        self.assertEqual(inserted, [explain.render_check("fault_to_brake", table["checks"]["fault_to_brake"]),
                                    table["facts"]["metrics.fault_to_brake_ns"]])
        self.assertEqual("".join(part["text"] for part in record["segments"]["points"][0]), record["points"][0])
        self.assertIn(table["facts"]["plan.rpc_timeout_ns"], record["points"][1])
        self.assertTrue(record["summary"].endswith("Overall: PASS."))
        self.assertEqual((record["verdict"], record["model"], record["fallback_used"]), ("PASS", "claude-opus-5-5", False))
        self.assertEqual(record["template"], GOOD)
        saved = json.loads((self.directory/"explanation.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["points"], record["points"])

    def test_request_shape_and_privacy(self):
        for malformed in (None, [], [1], 4, 'invalid'):
            table = explain.build_facts(self.report, malformed)
            self.assertFalse(any(key.startswith('plan.') for key in table['facts']))
        _, client = self.explain_with(GOOD)
        request = client.requests[0]
        self.assertEqual(request["model"], "claude-opus-5-5")
        self.assertEqual((request["fallbacks"], request["betas"]), ("default", ["server-side-fallback-2026-07-01"]))
        self.assertEqual(request["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("thinking", request)   # adaptive thinking is always on for this model
        content = request["messages"][0]["content"]
        for private in ("pid", "token", "directory", str(self.directory)):
            self.assertNotIn(f'"{private}', content.lower() if private.islower() else content)

    def test_any_number_or_verdict_word_outside_a_placeholder_rejects_everything(self):
        for bad in ("The brake took 12 ms.", "The brake took one millisecond.", "The brake took twelve milliseconds.", "Braking took half the limit.",
                    "This run passed.", "The baseline FAILED here.", "Evidence was inconclusive.",
                    "A late reply at {{fact:metrics.nope}}.", "Unclosed {{fact:plan.rpc_timeout_ns", "Stray }} brace",
                    "{{check:not_a_check}} happened.", "{{fact}} without key.", "QNX ８ uses full-width digits."):
            for field in ("summary", "points", "next_steps"):
                answer = json.loads(json.dumps(GOOD))
                if field == "summary": answer["summary"] = bad
                else: answer[field] = [bad]
                with self.subTest(bad=bad, field=field), self.assertRaises(explain.ExplainError):
                    self.explain_with(answer)
        self.assertFalse((self.directory/"explanation.json").exists())

    def test_fault_vocabulary_is_not_mistaken_for_a_verdict(self):
        answer = {**GOOD, "next_steps": ["Inject restart failures; a passive observer sees no failure of the bypass."]}
        record, _ = self.explain_with(answer)
        self.assertIn("restart failures", record["next_steps"][0])

    def test_refusal_truncation_structure_and_sdk_errors_are_explicit(self):
        cases = [dict(answer=GOOD, stop_reason="refusal"), dict(answer=GOOD, stop_reason="max_tokens"),
                 dict(answer="not json"), dict(answer={"summary": "x"}),
                 dict(answer={**GOOD, "points": ["Fine."]*7}), dict(answer={**GOOD, "next_steps": ["Fine."]*4}),
                 dict(answer={**GOOD, "points": []}), dict(answer={**GOOD, "extra": "field"}),
                 dict(answer={**GOOD, "summary": None}), dict(answer={**GOOD, "summary": 1}),
                 dict(answer=GOOD, error=TypeError("unexpected keyword argument 'fallbacks'"))]
        for case in cases:
            with self.subTest(case=str(case)[:70]), self.assertRaises(explain.ExplainError):
                self.explain_with(case.pop("answer"), **case)
        with self.assertRaises(RuntimeError):   # unknown errors are not disguised
            self.explain_with(GOOD, error=RuntimeError("bug"))
        self.assertFalse((self.directory/"explanation.json").exists())

    def test_cache_is_bound_to_the_exact_report_and_never_overrides_the_verdict(self):
        first, client = self.explain_with(GOOD)
        again = explain.explain(self.directory, self.report, self.config, client=FakeClient({"summary": "unused"}))
        self.assertEqual(again["created_utc"], first["created_utc"])   # served from cache, no request
        tampered = json.loads((self.directory/"explanation.json").read_text(encoding="utf-8"))
        tampered["verdict"] = "FAIL"
        (self.directory/"explanation.json").write_text(json.dumps(tampered), encoding="utf-8")
        self.assertEqual(explain.cached(self.directory, self.report, self.config)["verdict"], "PASS")
        changed = json.loads(json.dumps(self.report)); changed["checks"][0]["verdict"] = "FAIL"; changed["verdict"] = "FAIL"
        self.assertIsNone(explain.cached(self.directory, changed, self.config))
        record, _ = (explain.explain(self.directory, changed, self.config, client=FakeClient(GOOD)), None)
        self.assertEqual(record["verdict"], "FAIL")
        self.assertIn("Overall: FAIL.", record["summary"])

    def test_fallback_is_recorded(self):
        record, _ = self.explain_with(GOOD, fallback=True)
        self.assertTrue(record["fallback_used"])

    def test_malformed_cache_is_ignored_and_cached_display_is_rebuilt(self):
        path = self.directory / "explanation.json"
        for value in ([], None, 1, "invalid"):
            path.write_text(json.dumps(value), encoding="utf-8")
            self.assertIsNone(explain.cached(self.directory, self.report, self.config))
        record, _ = self.explain_with(GOOD)
        record["summary"] = "Invented measurement 999 ms."
        path.write_text(json.dumps(record), encoding="utf-8")
        restored = explain.cached(self.directory, self.report, self.config)
        self.assertNotIn("999", restored["summary"])
        record["template"]["summary"] = "Invented measurement 999 ms."
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertIsNone(explain.cached(self.directory, self.report, self.config))

    def test_scrub_removes_local_identifiers(self):
        text = explain.scrub("Exit 1: C:\\Users\\someone\\qnx800\\bin failed at 192.168.209.128:22 /data/home/root/x a@b.com")
        for private in ("someone", "192.168", "/data/home", "a@b.com"):
            self.assertNotIn(private, text)


class ExplainHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.app = Workbench(root=cls.temp.name, launch_threads=False)
        directory = Path(cls.temp.name)/"artifacts/fixture"
        directory.mkdir(parents=True)
        config, status, events = fixture()
        for name, data in (("config.json", config), ("status.json", status), ("transport.json", {"complete": True})):
            (directory/name).write_text(json.dumps(data))
        (directory/"events.jsonl").write_text("\n".join(map(json.dumps, events))+"\n")
        cls.server = Server(("127.0.0.1", 0), cls.app)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(); cls.temp.cleanup()

    def request(self, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("POST" if body is not None else "GET", path,
                           json.dumps(body) if body is not None else None, headers or {})
        response = connection.getresponse()
        result = (response.status, json.loads(response.read()))
        connection.close()
        return result

    def headers(self):
        return {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}", "X-FaultLab-Token": self.app.token}

    def test_explain_requires_token_origin_and_consent(self):
        self.app.explain_client = FakeClient(GOOD)
        path = "/api/runs/fixture/explain"
        self.assertEqual(self.request(path, {"consent": True}, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.request(path, {"consent": True}, {**self.headers(), "X-FaultLab-Token": "wrong"})[0], 403)
        self.assertEqual(self.request(path, {}, self.headers())[0], 400)
        self.assertEqual(self.request(path, {"consent": "yes"}, self.headers())[0], 400)
        self.assertEqual(self.app.explain_client.requests, [])   # nothing sent without consent
        status, body = self.request(path, {"consent": True}, self.headers())
        self.assertEqual(status, 200)
        self.assertIn("Overall: PASS.", body["explanation"]["summary"])
        self.assertEqual(self.request("/api/runs/fixture/explanation")[1]["explanation"]["summary"], body["explanation"]["summary"])
        self.assertTrue(self.request("/api/explain")[1]["available"])

    def test_rejected_answer_is_an_error_not_a_saved_explanation(self):
        self.app.explain_client = FakeClient({**GOOD, "summary": "Braked in 4 ms."})
        status, body = self.request("/api/runs/fixture/explain", {"consent": True, "refresh": True}, self.headers())
        self.assertEqual(status, 502)
        self.assertIn("number outside a FaultLab placeholder", body["error"])


if __name__ == "__main__":
    unittest.main()
