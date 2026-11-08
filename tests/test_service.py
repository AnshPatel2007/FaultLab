"""Meaningful negative evidence cases for the second native application fixture."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"host"))
from contracts import Contracts
from service import CONTRACT, CASES, evaluate
from evaluate import evaluate_directory
from reporting import html_report, junit_report, reproduce


def fixture():
    config = dict(schema_version=1, fixture="ipc-service-v1", run_id="service-test", iterations=1, contract=copy.deepcopy(CONTRACT))
    status = dict(schema_version=1, state="COMPLETE", exit_code=0)
    events = [dict(schema_version=2, run_id=config['run_id'], type="start", fixture="ipc-service-v1", client_pid=100,
                   iterations=1, clock="CLOCK_MONOTONIC", timeout_errno=260, dead_errno=3, stop_signal=23, kill_signal=9)]
    for i, label in enumerate(CASES, 1):
        stall, crash = 'timeout' in label, label == 'server_crash'
        send, late = label == 'send_blocked_timeout', label == 'reply_blocked_timeout'
        elapsed = 50_500_000 if stall else 500_000
        e = dict(schema_version=2, run_id=config['run_id'], type='case', ordinal=i, case=label, iteration=1,
                 verdict='PASS', server_pid=100+i, chid=1, ready=1, received=0 if send else 1,
                 done=0 if send or crash else 1, stop_signal=23 if stall else 0,
                 done_errno=-1 if send or crash else 3 if late else 0, errno=260 if stall else 3 if crash else 0,
                 rpc_result=-1 if stall or crash else 0, reply_valid=0 if stall or crash else 1,
                 reply_magic=0 if stall or crash else 0x464C4142, reply_version=0 if stall or crash else 1,
                 reply_bytes=0 if stall or crash else 32, reply_kind=0 if stall or crash else 2,
                 reply_sequence='0' if stall or crash else '1', reply_value='0' if stall or crash else '42',
                 start_ns=str(i*1_000_000_000), finish_ns=str(i*1_000_000_000+elapsed), elapsed_ns=str(elapsed),
                 timeout_ns='50000000', max_elapsed_ns='250000000', client_priority=40, server_priority=30,
                 reaped=1, clean_wait=1, exit_code=-1 if send or crash else 0, exit_signal=9 if send or crash else 0)
        events.append(e)
    events.extend([dict(schema_version=2, run_id=config['run_id'], type='summary', verdict='PASS', cases=5, failures=0),
                   dict(schema_version=2, run_id=config['run_id'], type='supervisor', worker_pid=100,
                        exit_code=0, expired=0, reaped=1, group_cleaned=1)])
    return config, status, events


class ServiceTests(unittest.TestCase):
    def test_complete_matrix_passes(self):
        report = evaluate(*fixture())
        self.assertEqual(report['verdict'], 'PASS')
        self.assertEqual(report['metrics']['case_count'], 5)
        self.assertEqual(len(report['checks']), 25)

    def test_deadline_violation_does_not_trust_native_pass(self):
        config, status, events = fixture()
        events[1].update(elapsed_ns='300000000', finish_ns='1300000000')
        report = evaluate(config, status, events)
        self.assertEqual(report['verdict'], 'FAIL')
        self.assertEqual(next(c for c in report['checks'] if c['name'].endswith('normal_reply/rpc_deadline'))['verdict'], 'FAIL')

    def test_observed_failure_survives_incomplete_run(self):
        config, status, events = fixture()
        events[1].update(elapsed_ns='300000000', finish_ns='1300000000')
        events.pop()
        report = evaluate(config, status, events)
        self.assertEqual(report['verdict'], 'INCONCLUSIVE')
        self.assertTrue(any(c['verdict'] == 'FAIL' for c in report['checks']))

    def test_wrong_reply_does_not_trust_native_pass(self):
        config, status, events = fixture(); events[1]['reply_value'] = '99'
        self.assertEqual(evaluate(config, status, events)['verdict'], 'FAIL')

    def test_late_reply_must_be_rejected(self):
        config, status, events = fixture(); events[3]['done_errno'] = 0
        self.assertEqual(evaluate(config, status, events)['verdict'], 'FAIL')

    def test_timeout_must_not_return_early(self):
        config, status, events = fixture(); events[2].update(elapsed_ns='1000000', finish_ns='2001000000')
        self.assertEqual(evaluate(config, status, events)['verdict'], 'FAIL')

    def test_fault_hook_and_exit_must_match(self):
        for field, value in [('stop_signal', 0), ('received', 0), ('exit_signal', 9)]:
            with self.subTest(field=field):
                config, status, events = fixture(); events[3][field] = value
                self.assertEqual(evaluate(config, status, events)['verdict'], 'FAIL')

    def test_missing_duplicate_and_reordered_evidence(self):
        for edit in (lambda e:e.pop(3), lambda e:e.insert(2,copy.deepcopy(e[1])), lambda e:e.reverse()):
            config, status, events = fixture(); edit(events)
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_nonmonotonic_or_false_elapsed(self):
        for field, value in [('start_ns', '0'), ('finish_ns', '2'), ('elapsed_ns', '3'), ('server_pid', 101), ('iteration', True)]:
            config, status, events = fixture(); events[2][field] = value
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_overflow_and_float_are_not_timestamps(self):
        for value in ('18446744073709551616', '1.5', '01', 50000000, '-1'):
            config, status, events = fixture(); events[1]['elapsed_ns'] = value
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_missing_guard_or_transfer_never_passes(self):
        config, status, events = fixture()
        self.assertEqual(evaluate(config, status, events, transport_complete=False)['verdict'], 'INCONCLUSIVE')
        for field, value in [('expired', 1), ('reaped', 0), ('group_cleaned', 0), ('worker_pid', 200)]:
            changed=copy.deepcopy(events); changed[-1][field] = value
            self.assertEqual(evaluate(config, status, changed)['verdict'], 'INCONCLUSIVE')

    def test_contract_cannot_be_relaxed_under_same_version(self):
        config, status, events = fixture(); config['contract']['max_elapsed_ns'] = '9000000000'
        self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_identity_and_unknown_schema(self):
        for field, value in [('run_id', 'different'), ('schema_version', 1), ('server_priority', 20)]:
            config, status, events = fixture(); events[2][field] = value
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_dispatch_exports_and_missing_transport(self):
        config, status, events = fixture()
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(temporary)/config['run_id']; directory.mkdir()
            for name,value in [('config.json',config), ('status.json',status), ('transport.json',{'complete':True})]:
                (directory/name).write_text(json.dumps(value),encoding='utf-8')
            (directory/'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
            report=evaluate_directory(directory)
            self.assertEqual(report['verdict'],'PASS')
            self.assertEqual(ET.fromstring(junit_report(directory.name,report))[0].get('classname'),'qnx.ipc_service')
            html=html_report('<unsafe>',config,report,events,'<target>').decode()
            self.assertIn('&lt;unsafe&gt;',html); self.assertNotIn('<unsafe>',html)
            self.assertIn('run-service.ps1 -Iterations 1',html); self.assertNotIn('conveyor is',html)
            (directory/'transport.json').unlink()
            self.assertEqual(evaluate_directory(directory)['verdict'],'INCONCLUSIVE')

    def test_reproducer_rejects_injected_options(self):
        self.assertNotIn('run-service.ps1',reproduce(dict(fixture='ipc-service-v1',iterations='1; echo injected')))

    def test_shared_bounds_preserve_evidence_semantics(self):
        checks=Contracts(); checks.bound('missing',None,10,'missing',complete=True)
        checks.bound('failed',11,10,'observed',complete=False)
        checks.bound('minimum',9,10,'too early',complete=True,minimum=True)
        self.assertEqual([c['verdict'] for c in checks.checks],['INCONCLUSIVE','FAIL','FAIL'])
        self.assertEqual(checks.report()['verdict'],'INCONCLUSIVE')
        with self.assertRaises(ValueError): checks.bound('bad',False,10,'invalid',complete=True)

if __name__ == '__main__': unittest.main()
