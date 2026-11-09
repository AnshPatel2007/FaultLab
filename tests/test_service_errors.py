"""Error-path contracts: an application may be required to reject an input with a QNX errno."""
import copy
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from service import SERVICE_CONTRACTS, QNX_ERRNO, discover_services, evaluate
from test_service import fixture

ERANGE = QNX_ERRNO['ERANGE']


def temperature_v2(mutate=None):
    """Four iterations of temperature-alarm-v2 records shaped exactly like faultlab_ipc_check output."""
    config, status, original = fixture()
    contract = copy.deepcopy(SERVICE_CONTRACTS['temperature-alarm-v2'])
    config.update(iterations=4, service_contract=contract)
    start = dict(original[0], iterations=4, service_id='temperature-alarm-v2')
    cases = []
    for iteration, vector in enumerate(contract['vectors'], 1):
        expected = QNX_ERRNO.get(vector.get('error'), 0)
        for row in original[1:6]:
            e = dict(row, iteration=iteration, ordinal=(iteration-1)*5+row['ordinal'], request_value=vector['request'],
                     server_pid=row['server_pid']+(iteration-1)*5, vector_errno=expected)
            for name in ('start_ns', 'finish_ns'):
                e[name] = str(int(e[name])+(iteration-1)*5_000_000_000)
            label = e['case']
            delivered = label in ('normal_reply', 'fresh_server_after_crash')
            e['app_errno'] = -1 if label in ('send_blocked_timeout', 'server_crash') else expected
            if delivered and expected:
                # The application's rejection arrives as the QNX error reply.
                e.update(rpc_result=-1, errno=expected, reply_valid=0, reply_magic=0, reply_version=0,
                         reply_bytes=0, reply_kind=0, reply_sequence='0', reply_value='0')
            elif delivered:
                e['reply_value'] = vector['reply']
            cases.append(e)
    events = [start, *cases, dict(original[-2], cases=20), original[-1]]
    if mutate:
        mutate(config, events)
    return config, status, events


def case(events, iteration, label):
    return next(e for e in events if e.get('iteration') == iteration and e.get('case') == label)


class RejectionTests(unittest.TestCase):
    def test_expected_rejection_passes_with_a_rejection_check(self):
        report = evaluate(*temperature_v2())
        self.assertEqual(report['verdict'], 'PASS')
        names = {c['name']: c for c in report['checks']}
        for label in ('normal_reply', 'fresh_server_after_crash'):
            self.assertEqual(names[f'iteration_4/{label}/rejection']['verdict'], 'PASS')
            self.assertNotIn(f'iteration_4/{label}/reply', names)
        self.assertIn('expected ERANGE (34), observed errno 34', names['iteration_4/normal_reply/rejection']['detail'])
        self.assertEqual(report['metrics']['case_count'], 20)

    def test_wrong_errno_or_a_reply_instead_of_a_rejection_fails(self):
        def wrong_errno(c, e):
            case(e, 4, 'normal_reply').update(errno=QNX_ERRNO['EINVAL'], app_errno=QNX_ERRNO['EINVAL'])
        def replied(c, e):
            case(e, 4, 'normal_reply').update(rpc_result=0, errno=0, app_errno=0, reply_valid=1, reply_value='1')
        def lied(c, e):  # client saw ERANGE but the server says the application answered normally
            case(e, 4, 'fresh_server_after_crash').update(app_errno=0)
        for mutate in (wrong_errno, replied, lied):
            with self.subTest(mutate=mutate.__name__):
                report = evaluate(*temperature_v2(mutate))
                self.assertEqual(report['verdict'], 'FAIL')
                self.assertTrue(any(c['verdict'] == 'FAIL' and c['name'].startswith('iteration_4/') for c in report['checks']))

    def test_rejecting_a_valid_input_fails_its_reply_check(self):
        def rejected_80(c, e):
            case(e, 2, 'normal_reply').update(rpc_result=-1, errno=ERANGE, app_errno=ERANGE, reply_valid=0, reply_value='0')
        report = evaluate(*temperature_v2(rejected_80))
        failed = [c['name'] for c in report['checks'] if c['verdict'] == 'FAIL']
        self.assertIn('iteration_2/normal_reply/reply', failed)

    def test_late_answer_after_a_reply_blocked_timeout_is_not_judged(self):
        # The resumed stub may answer anything; the timed-out client never receives it.
        def stub(c, e):
            case(e, 1, 'reply_blocked_timeout')['app_errno'] = QNX_ERRNO['ENOSYS']
        self.assertEqual(evaluate(*temperature_v2(stub))['verdict'], 'PASS')

    def test_missing_or_contradicting_native_errno_evidence_is_inconclusive(self):
        def missing(c, e):
            for record in e:
                record.pop('app_errno', None); record.pop('vector_errno', None)
        def oracle(c, e):
            case(e, 4, 'normal_reply')['vector_errno'] = QNX_ERRNO['EINVAL']
        def not_int(c, e):
            case(e, 4, 'normal_reply')['app_errno'] = '34'
        for mutate in (missing, oracle, not_int):
            with self.subTest(mutate=mutate.__name__):
                self.assertEqual(evaluate(*temperature_v2(mutate))['verdict'], 'INCONCLUSIVE')

    def test_v1_saved_runs_without_errno_fields_still_evaluate(self):
        from test_service_adapter import temperature_fixture
        self.assertEqual(evaluate(*temperature_fixture())['verdict'], 'PASS')


class ContractErrorTests(unittest.TestCase):
    def test_error_vectors_validate_and_harness_errnos_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'contracts/services').mkdir(parents=True)
            path = root/'contracts/services/x-v1.json'
            base = '{"schema_version":1,"id":"x-v1","title":"X","request_unit":"u","reply_meaning":"m","vectors":[%s]}'
            path.write_text(base % '{"request":"1","error":"EINVAL"}', encoding='utf-8')
            self.assertEqual(discover_services(root)[0]['x-v1']['vectors'][0]['error'], 'EINVAL')
            for vector in ('{"request":"1","error":"ESRCH"}', '{"request":"1","error":"ETIMEDOUT"}',
                           '{"request":"1","error":"EINTR"}', '{"request":"1","error":"erange"}',
                           '{"request":"1","error":34}', '{"request":"1","reply":"0","error":"EINVAL"}'):
                with self.subTest(vector=vector):
                    path.write_text(base % vector, encoding='utf-8')
                    with self.assertRaises(ValueError):
                        discover_services(root)

    def test_errno_table_matches_qnx_cmake_and_browser(self):
        cmake = (ROOT/'cmake/faultlab_services.cmake').read_text(encoding='utf-8')
        allowed = re.search(r'set\(FAULTLAB_SERVICE_ERRNO "([^"]+)"\)', cmake).group(1).split('|')
        self.assertEqual(sorted(allowed), sorted(QNX_ERRNO))
        ui = (ROOT/'ui/service-model.js').read_text(encoding='utf-8')
        names = dict((int(n), name) for n, name in re.findall(r"(\d+):'(E[A-Z]+)'", re.search(r'ERRNO_NAMES=\{([^}]+)\}', ui).group(1)))
        for name, value in QNX_ERRNO.items():
            self.assertEqual(names.get(value), name)
        header = Path.home()/'qnx800/target/qnx/usr/include/errno.h'
        if not header.is_file():
            self.skipTest('QNX SDP errno.h not installed on this host')
        defined = dict(re.findall(r'#define\s+(E[A-Z]+)\s+(\d+)', header.read_text(encoding='utf-8', errors='replace')))
        for name, value in QNX_ERRNO.items():
            self.assertEqual(int(defined[name]), value, name)


if __name__ == '__main__':
    unittest.main()
