import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
sys.path.insert(0,str(Path(__file__).parents[1]/'host'))
from prepare_submission import (check_expected, matched_pair, safe_read, snapshot_run,
                               qualification_summary, verify_packet, digest, encode, MANIFEST)
from test_evaluate import fixture, evaluator


def pair():
    binaries=[dict(file='faultlab_'+n,sha256='a'*64) for n in ('runner','sensor','controller','plant','load')]
    return [dict(config=dict(profile=p,hook='after'),manifest=dict(binaries=copy.deepcopy(binaries)))
            for p in ('baseline','hardened')]


class SubmissionTests(unittest.TestCase):
    def test_baseline_failure_is_preserved_and_extra_failure_is_refused(self):
        config,status,events=fixture('baseline');report=evaluator.evaluate(config,status,events)
        spec=dict(run_id='fixture',profile='baseline',expected_verdict='FAIL',
                  expected_failures=['controller_cycle_budget','fault_to_brake','fault_to_stationary'])
        check_expected(spec,config,report)
        report['checks'].append(dict(name='extra_failure',verdict='FAIL'))
        with self.assertRaises(ValueError): check_expected(spec,config,report)

    def test_matched_pair_rejects_different_binaries_contracts_and_trace_mode(self):
        first,second=pair();matched_pair(first,second)
        for key,value in [('hook','before'),('diagnostic_trace',True),('limit',999)]:
            changed=copy.deepcopy(second);changed['config'][key]=value
            with self.assertRaises(ValueError): matched_pair(first,changed)
        second['manifest']['binaries'][0]['sha256']='b'*64
        with self.assertRaises(ValueError): matched_pair(first,second)
        first,second=pair();first['manifest']['binaries']=second['manifest']['binaries']=[]
        with self.assertRaises(ValueError): matched_pair(first,second)

    def test_probe_deployments_pair_only_with_identical_probe_deployments(self):
        first,second=pair()
        for run in (first,second): run['manifest']['binaries'].append(dict(file='faultlab_probe',sha256='c'*64))
        matched_pair(first,second)
        second['manifest']['binaries'].pop()
        with self.assertRaises(ValueError): matched_pair(first,second)
        first,second=pair()
        for run in (first,second): run['manifest']['binaries'].append(dict(file='faultlab_other',sha256='c'*64))
        with self.assertRaises(ValueError): matched_pair(first,second)

    def test_featured_inconclusive_must_be_exactly_the_declared_testbed_attribution(self):
        report=dict(verdict='INCONCLUSIVE',checks=[dict(name='evidence_complete',verdict='PASS'),
            dict(name='normal_motion',verdict='INCONCLUSIVE',attribution='testbed'),
            dict(name='controller_cycle_budget',verdict='INCONCLUSIVE',attribution='testbed')])
        spec=dict(run_id='r',expected_verdict='INCONCLUSIVE',expected_failures=[],
                  expected_testbed_attributed=['controller_cycle_budget','normal_motion'])
        check_expected(spec,{},report)
        unattributed=copy.deepcopy(report);del unattributed['checks'][2]['attribution']
        with self.assertRaises(ValueError): check_expected(spec,{},unattributed)
        undeclared=dict(spec,expected_testbed_attributed=['normal_motion'])
        with self.assertRaises(ValueError): check_expected(undeclared,{},report)
        with self.assertRaises(ValueError): check_expected(dict(spec,expected_testbed_attributed=[]),{},report)

    def test_snapshot_reevaluates_raw_data_without_rewriting_original_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);directory=root/'artifacts/fixture';directory.mkdir(parents=True)
            config,status,events=fixture();report=evaluator.evaluate(config,status,events)
            spec=dict(run_id='fixture',expected_verdict='PASS',expected_failures=[],profile='hardened',hook='after')
            for name,data in [('config.json',config),('status.json',status),('report.json',report),('manifest.json',dict(run_id='fixture'))]:
                (directory/name).write_bytes(encode(data))
            raw='\n'.join(map(json.dumps,events))+'\n';(directory/'events.jsonl').write_text(raw)
            original=(directory/'report.json').read_bytes()
            snapshot=snapshot_run(root,spec)
            self.assertEqual(snapshot['report']['verdict'],'PASS')
            self.assertEqual((directory/'report.json').read_bytes(),original)
            (directory/'events.jsonl').write_text('\n'.join(map(json.dumps,events[:-1])))
            with self.assertRaises(ValueError): snapshot_run(root,spec)
            self.assertEqual((directory/'report.json').read_bytes(),original)

    def test_snapshot_rejects_manifest_or_directory_identity_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError): snapshot_run(Path(temp),dict(run_id='../secret'))
            root=Path(temp);directory=root/'artifacts/fixture';directory.mkdir(parents=True)
            for name in ('config.json','status.json','events.jsonl','report.json'):(directory/name).write_text('{}')
            (directory/'manifest.json').write_text('{"run_id":"wrong"}')
            with self.assertRaisesRegex(ValueError,'identity'): snapshot_run(root,dict(run_id='fixture'))

    def test_qualification_never_calls_expected_failures_actual_passes(self):
        data=dict(state='COMPLETE',acceptance='PASS',sources_unchanged=True,elapsed_wall_seconds=1873,
            native_observation_ns='1236000000000',runs=[dict(run_id=str(i),actual='PASS' if i<81 else 'FAIL',
            acceptance='PASS',metrics=dict(case_count=100 if i<9 else 0)) for i in range(90)])
        summary=qualification_summary(data)
        self.assertEqual(summary['actual_verdicts'],dict(PASS=81,FAIL=9));self.assertEqual(summary['service_cases'],900)
        for key,value in [('state','INTERRUPTED'),('sources_unchanged',False)]:
            broken=copy.deepcopy(data);broken[key]=value
            with self.assertRaises(ValueError): qualification_summary(broken)
        broken=copy.deepcopy(data);broken['runs'][0]['metrics']['case_count']=99
        with self.assertRaises(ValueError): qualification_summary(broken)
        data['runs'][0]['acceptance']='FAIL'
        with self.assertRaises(ValueError): qualification_summary(data)

    def test_batch_qualification_requires_every_expected_outcome(self):
        runs=[dict(iteration=1,name=f'case{i}',run_id=f'r{i}',expected='FAIL' if i<2 else 'PASS',
                   verdict='FAIL' if i<2 else 'PASS',matches_expected=True) for i in range(5)]
        data=dict(kind='faultlab-qualification',matrix='standard',repeat=1,runs=runs,
                  summary=dict(runs=5,matched=5,unmatched=0))
        summary=qualification_summary(data)
        self.assertEqual((summary['expected_outcomes_accepted'],summary['actual_verdicts']),(5,dict(FAIL=2,PASS=3)))
        broken=copy.deepcopy(data);broken['runs'][3]['matches_expected']=False
        with self.assertRaises(ValueError): qualification_summary(broken)
        broken=copy.deepcopy(data);broken['runs'][4]['run_id']='r0'
        with self.assertRaises(ValueError): qualification_summary(broken)
        broken=copy.deepcopy(data);broken['summary']['unmatched']=1
        with self.assertRaises(ValueError): qualification_summary(broken)

    def test_safe_read_rejects_escape_and_missing_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'ok.txt').write_text('ok')
            self.assertEqual(safe_read(root,'ok.txt'),b'ok')
            for path in ('../secret','C:/secret','/secret','folder\\secret','missing'):
                with self.assertRaises(ValueError): safe_read(root,path)

    def test_packet_verifier_rejects_changed_missing_and_extra_files(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'packet.zip'
            manifest=encode(dict(files=[dict(path='readme.txt',bytes=2,sha256=digest(b'ok'))]))
            for data,extra,valid in [(b'ok',False,True),(b'bad',False,False),(b'ok',True,False),(None,False,False)]:
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr(MANIFEST,manifest)
                    if data is not None: archive.writestr('readme.txt',data)
                    if extra: archive.writestr('unlisted.txt','bad')
                if valid:self.assertEqual(verify_packet(path)['files'],1)
                else:
                    with self.assertRaises(ValueError):verify_packet(path)

    def test_packet_verifier_rejects_case_collision_and_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            for names in [('README','readme'),('../escape',)]:
                path=Path(temp)/'packet.zip'
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr(MANIFEST,encode(dict(files=[])))
                    for name in names:archive.writestr(name,'x')
                with self.assertRaises(ValueError):verify_packet(path)


if __name__=='__main__':unittest.main()
