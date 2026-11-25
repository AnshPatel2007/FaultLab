"""Service workbench boundary tests; authoritative evaluation still reads raw files."""
import copy
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'host'))
from workbench import Workbench, RequestError, validate_start, SERVICE
from reporting import html_report
from service import SERVICE_BINARIES
from test_service import fixture


class ServiceWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        self.app=Workbench(root=self.root,launch_threads=False)
        self.config,self.status,self.records=fixture(); self.run_id=self.config['run_id']
        self.path=self.root/'artifacts'/self.run_id; self.path.mkdir()
        for name,data in [('config.json',self.config),('status.json',self.status),('transport.json',{'complete':True})]:
            (self.path/name).write_text(json.dumps(data),encoding='utf-8')
        self.write_events()
    def tearDown(self): self.temp.cleanup()
    def write_events(self):
        (self.path/'events.jsonl').write_text('\n'.join(map(json.dumps,self.records))+'\n',encoding='utf-8')
    def job(self,state='STARTING'):
        return dict(run_id=self.run_id,fixture=SERVICE,iterations=1,state=state,profile=None,hook='service',rearm_ms=0)

    def test_service_request_limits_and_conveyor_field_rejection(self):
        for n in [1,5,20]: self.assertEqual(validate_start({'fixture':SERVICE,'iterations':n})[0]['fixture'],SERVICE)
        for n in [0,21,100,-1,True,5.0,'5',[],None]:
            with self.subTest(n=n),self.assertRaises(RequestError): validate_start({'fixture':SERVICE,'iterations':n})
        for field,value in [('profile','baseline'),('scheduled_rearm',True),('scenario','stall-after'),('command','anything')]:
            with self.subTest(field=field),self.assertRaises(RequestError): validate_start({'fixture':SERVICE,field:value})
        with self.assertRaises(RequestError): validate_start({'fixture':'unknown'})
        with self.assertRaises(RequestError): validate_start({'fixture':'conveyor','iterations':5,'scenario':'normal','profile':'hardened'})

    def test_saved_service_detail_and_display_cursor(self):
        raw=(self.path/'events.jsonl').read_bytes()
        detail=self.app.run_detail(self.run_id)
        self.assertEqual(detail['fixture'],SERVICE); self.assertEqual(detail['report']['verdict'],'PASS')
        self.assertFalse(detail['controls_available']); self.assertEqual(detail['mode'],'replay')
        records,error=self.app.events(self.run_id)
        self.assertIsNone(error); self.assertEqual([r['receive_sequence'] for r in records],list(range(1,9)))
        self.assertEqual((self.path/'events.jsonl').read_bytes(),raw)
        self.assertIn('run-service.ps1',detail['reproduce'])
        row=self.app.history()[0]; self.assertEqual(row['fixture'],SERVICE); self.assertEqual(row['iterations'],1)

    def test_live_service_does_not_expose_final_or_partial_measurements(self):
        self.app.active=self.run_id; self.app.jobs[self.run_id]=self.job('RUNNING')
        (self.path/'live-status.json').write_text(json.dumps({'state':'RUNNING'}))
        detail=self.app.run_detail(self.run_id)
        self.assertIsNone(detail['report']); self.assertEqual(detail['mode'],'live')
        self.assertEqual(self.app.events(self.run_id),([],None)); self.assertFalse(detail['controls_available'])
        for action in ['rearm','abort']:
            with patch('workbench.subprocess.run') as process,self.assertRaises(RequestError):
                self.app.control(self.run_id,action)
            process.assert_not_called()

    def test_corrupt_case_is_not_displayed_as_measured_and_cannot_pass(self):
        self.records[2]['elapsed_ns']='999'; self.write_events()
        records,error=self.app.events(self.run_id)
        self.assertIsNotNone(error); self.assertEqual(len(records),7)
        self.assertEqual(self.app.report(self.run_id)['verdict'],'INCONCLUSIVE')

    def test_display_cache_cannot_cross_fixture_identity(self):
        self.assertEqual(len(self.app.events(self.run_id)[0]),8)
        (self.path/'config.json').write_text(json.dumps({'fixture':'conveyor'}))
        records,error=self.app.events(self.run_id)
        self.assertEqual(records,[]);self.assertIsNotNone(error)

    def test_missing_native_supervisor_does_not_become_a_pass(self):
        self.records.pop(); self.write_events()
        self.assertEqual(self.app.report(self.run_id)['verdict'],'INCONCLUSIVE')

    def test_export_uses_service_identity_and_raw_case_timeline(self):
        report=self.app.report(self.run_id); records,_=self.app.events(self.run_id)
        html=html_report(self.run_id,self.config,report,records).decode()
        self.assertIn('run-service.ps1',html); self.assertIn('reply_blocked_timeout',html)
        self.assertNotIn('conveyor is a software',html)

    def test_service_cannot_enter_stall_comparison(self):
        with self.assertRaises(RequestError): self.app.comparison(self.run_id,self.run_id)

    def test_start_checks_service_binaries_and_reserves_shared_active_slot(self):
        self.app.connection['state']='connected'
        binary=self.root/'build/qnx-x86_64';binary.mkdir(parents=True)
        for name in ['ipc_check',SERVICE_BINARIES['increment-v1']]: (binary/('faultlab_'+name)).write_bytes(b'fixture')
        for name in ['host/workbench.py','host/reporting.py','ui/index.html','ui/style.css','ui/model.js','ui/service-model.js','ui/app.js']:
            p=self.root/name;p.parent.mkdir(exist_ok=True);p.write_text('source')
        with patch('workbench.threading.Thread') as thread:
            started=self.app.start({'fixture':SERVICE,'iterations':10})
        self.assertTrue(started['run_id'].startswith('web-service-'));self.assertEqual(self.app.active,started['run_id'])
        self.assertEqual(self.app.jobs[self.app.active]['iterations'],10);thread.return_value.start.assert_called_once()
        with self.assertRaises(RequestError): self.app.start({'scenario':'normal','profile':'hardened'})

    def execute_fake(self,fetch=False,complete=True):
        job=self.job();self.app.active=self.run_id
        def finish(*args,**kwargs):
            (self.path/'report.json').write_text(json.dumps({'verdict':'PASS','checks':[]}))
            (self.path/'transport.json').write_text(json.dumps({'complete':complete}))
            return 0
        with patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],0,'/dev/hd0t179 62592 30000 32592 48% /data/\n Files : 3072 total 128 avail\n','')), patch('workbench.subprocess.Popen') as process:
            process.return_value.pid=123;process.return_value.wait.side_effect=finish
            self.app._execute(job,fetch)
            return process.call_args.args[0]

    def test_service_execution_routes_to_its_cli(self):
        command=self.execute_fake()
        self.assertTrue(any(str(p).endswith('run-service.ps1') for p in command))
        self.assertIn('-Iterations',command);self.assertIn('-WorkbenchOwned',command)
        self.assertNotIn('-LiveEvidence',command);self.assertNotIn('-Hook',command)
        self.assertEqual(self.app.jobs[self.run_id]['state'],'FINISHED');self.assertIsNone(self.app.active)

    def test_fetch_routes_without_relaunch_parameters(self):
        command=self.execute_fake(fetch=True)
        self.assertIn('-FetchRunId',command);self.assertNotIn('-RunId',command);self.assertNotIn('-Iterations',command)

    def test_nondefault_sdk_reaches_launch_and_fetch_as_one_argument(self):
        self.app.sdp = self.root/'External SDK with spaces'
        for fetch in (False, True):
            command = self.execute_fake(fetch=fetch)
            self.assertEqual(command[command.index('-SdpPath')+1], str(self.app.sdp))

    def test_incomplete_transfer_keeps_fetch_available(self):
        self.execute_fake(complete=False)
        self.assertEqual(self.app.jobs[self.run_id]['state'],'RECOVERABLE')
        self.assertTrue(self.app.run_detail(self.run_id)['recoverable'])
        self.assertEqual(self.app.report(self.run_id)['verdict'],'INCONCLUSIVE')

    def test_restart_preserves_service_identity_before_config_exists(self):
        (self.path/'config.json').unlink()
        (self.path/'web-job.json').write_text(json.dumps(self.job('RUNNING')))
        app=Workbench(root=self.root,launch_threads=False)
        detail=app.run_detail(self.run_id)
        self.assertEqual(detail['fixture'],SERVICE);self.assertTrue(detail['recoverable'])
        with patch('workbench.threading.Thread') as thread: app.fetch(self.run_id)
        self.assertEqual(thread.call_args.kwargs['args'][0]['fixture'],SERVICE)
        self.assertTrue(thread.call_args.kwargs['args'][1])

if __name__=='__main__':unittest.main()
