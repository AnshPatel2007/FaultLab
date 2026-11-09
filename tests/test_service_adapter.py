"""Application contracts must be checked independently of native PASS labels."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'host'))
from service import SERVICE_CONTRACTS, evaluate
from reporting import html_report, reproduce
from workbench import Workbench, validate_start, RequestError, SERVICE
from test_service import fixture


def temperature_fixture():
    config, status, original = fixture()
    config['iterations'] = 3
    config['service_contract'] = copy.deepcopy(SERVICE_CONTRACTS['temperature-alarm-v1'])
    start = dict(original[0], iterations=3, service_id='temperature-alarm-v1')
    cases = []
    for iteration, vector in enumerate(config['service_contract']['vectors'], 1):
        for row in original[1:6]:
            e = dict(row, iteration=iteration, ordinal=(iteration-1)*5+row['ordinal'], request_value=vector['request'])
            e['server_pid'] += (iteration-1)*5
            for name in ('start_ns', 'finish_ns'):
                e[name] = str(int(e[name])+(iteration-1)*5_000_000_000)
            if e['rpc_result'] == 0:
                e['reply_value'] = vector['reply']
            cases.append(e)
    return config, status, [start, *cases, dict(original[-2], cases=15), original[-1]]


class AdapterTests(unittest.TestCase):
    def test_all_boundary_inputs_and_five_cases_pass(self):
        result = evaluate(*temperature_fixture())
        self.assertEqual(result['verdict'], 'PASS')
        self.assertEqual(result['metrics']['request_vectors'], ['79000', '80000', '81000'])
        self.assertEqual(result['metrics']['case_count'], 15)
        self.assertEqual(len(result['checks']), 73)

    def test_strict_greater_than_bug_fails_exactly_the_boundary_replies(self):
        config, status, events = temperature_fixture()
        for e in events:
            if e.get('request_value') == '80000' and e.get('rpc_result') == 0:
                e['reply_value'] = '0'  # Leave the native PASS/reply_valid labels intact.
        result = evaluate(config, status, events)
        self.assertEqual(result['verdict'], 'FAIL')
        self.assertEqual([c['name'] for c in result['checks'] if c['verdict'] == 'FAIL'],
                         ['iteration_2/normal_reply/reply', 'iteration_2/fresh_server_after_crash/reply'])
        self.assertIn('expected 1, observed 0', next(c['detail'] for c in result['checks'] if c['verdict'] == 'FAIL'))

    def test_unknown_changed_or_mismatched_contract_never_passes(self):
        for change in (lambda c,e:c['service_contract'].update(id='arbitrary'),
                       lambda c,e:c['service_contract']['vectors'][1].update(reply='0'),
                       lambda c,e:e[0].update(service_id='increment-v1'),
                       lambda c,e:e[0].pop('service_id'),
                       lambda c,e:c.pop('service_contract'),
                       lambda c,e:c.update(service_contract={'id':[]})):
            config, status, events = temperature_fixture()
            change(config, events)
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_missing_wrong_misordered_or_noncanonical_input_never_passes(self):
        for value in (None, '41', '80000', '079000', 79000, str(2**64)):
            config, status, events = temperature_fixture()
            events[1]['request_value'] = value
            self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_complete_vector_coverage_is_required(self):
        config, status, events = temperature_fixture()
        config['iterations'] = 2
        self.assertEqual(evaluate(config, status, events)['verdict'], 'INCONCLUSIVE')

    def test_original_saved_schema_and_new_increment_contract_both_work(self):
        config, status, events = fixture()
        self.assertEqual(evaluate(config, status, events)['verdict'], 'PASS')
        config['service_contract'] = copy.deepcopy(SERVICE_CONTRACTS['increment-v1'])
        events[0]['service_id'] = 'increment-v1'
        for e in events[1:6]: e['request_value'] = '41'
        self.assertEqual(evaluate(config, status, events)['verdict'], 'PASS')

    def test_web_selection_requires_supported_service_and_input_coverage(self):
        for n in (4, 5, 20):
            self.assertEqual(validate_start(dict(fixture=SERVICE, service_id='temperature-alarm-v2', iterations=n))[0]['fixture'], SERVICE)
        # v1 stays evaluable for saved runs but is superseded by v2 for new launches.
        for name, n in [('temperature-alarm-v2',3), ('temperature-alarm-v1',4), ('unknown',5), ([],5), ('temperature-alarm-v2',True)]:
            with self.assertRaises(RequestError):
                validate_start(dict(fixture=SERVICE, service_id=name, iterations=n))

    def test_saved_workbench_and_exports_preserve_adapter_identity(self):
        config, status, events = temperature_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = Workbench(root=root, launch_threads=False)
            run = root/'artifacts'/config['run_id']; run.mkdir()
            for name, value in [('config',config), ('status',status), ('transport',{'complete':True})]:
                (run/(name+'.json')).write_text(json.dumps(value), encoding='utf-8')
            (run/'events.jsonl').write_text('\n'.join(map(json.dumps, events)), encoding='utf-8')
            detail = app.run_detail(config['run_id'])
            records, error = app.events(config['run_id'])
            self.assertIsNone(error)
            self.assertEqual(app.history()[0]['service_id'], 'temperature-alarm-v1')
            self.assertEqual(detail['report']['verdict'], 'PASS')
            self.assertIn('-Service temperature-alarm-v1', detail['reproduce'])
            html = html_report(config['run_id'],config,detail['report'],records).decode()
            self.assertIn('request 80000, expected 1, observed 1', html)
            self.assertIn('temperature-alarm-v1', html)

    def test_reproduction_does_not_accept_changed_contract_or_shell_text(self):
        config, _, _ = temperature_fixture()
        config['service_contract']['id'] = 'x; echo unsafe'
        self.assertNotIn('run-service.ps1', reproduce(config))

    def test_deliberate_bug_report_reproduces_the_negative_implementation(self):
        config, status, events = temperature_fixture()
        config['validation_fixture'] = 'temperature-boundary-bug'
        self.assertIn('target-service-adapter.py', reproduce(config))
        html = html_report(config['run_id'],config,evaluate(config,status,events),events).decode()
        self.assertIn('Deliberately incorrect', html)
        config['validation_fixture'] = 'arbitrary; command'
        self.assertNotIn('target-service-adapter.py', reproduce(config))


if __name__ == '__main__': unittest.main()
