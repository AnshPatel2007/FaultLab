import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parents[1]/'host'))
from workbench import Workbench, RequestError, data_free_kib, data_free_files

class StoragePreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=Workbench(root=self.temp.name, launch_threads=False)
        self.path=self.app.artifacts/'blocked'
        self.path.mkdir()
        self.job={'run_id':'blocked','state':'STARTING','fixture':'conveyor','hook':'none','profile':'hardened','rearm_ms':0}
        self.app.active='blocked'

    def tearDown(self):
        self.temp.cleanup()

    def probe(self,free,files=128):
        return subprocess.CompletedProcess([],0,f'/dev/hd0t179 62592 58964 {free} 95% /data/\n Files : 3072 total {files} avail\n','')

    def test_parse_file_capacity(self):
        self.assertEqual(data_free_files(' Files : 3072 total 0 avail\n'), 0)
        for value in ('', 'Files : 3072 total unknown avail', 'Files : 10 total 1 avail\nFiles : 10 total 2 avail'):
            with self.assertRaises(ValueError): data_free_files(value)

    def test_exhausted_or_unverified_file_entries_prevent_deployment(self):
        for files in (0, 31, 'unknown'):
            with self.subTest(files=files), patch.object(self.app,'ssh_read',return_value=self.probe(22000,files)), patch('workbench.subprocess.Popen') as launch:
                self.app._execute(self.job,False)
                launch.assert_not_called()
                self.assertEqual(self.job['state'],'NOT_STARTED')

    def test_cached_file_exhaustion_refuses_start(self):
        self.app.active=None
        self.app.connection={'state':'connected','free_kib':22000,'free_files':0}
        with self.assertRaisesRegex(RequestError,'free file entries'):
            self.app.start({'scenario':'normal','profile':'hardened'})
        self.assertEqual(self.app.jobs,{})

    def test_parse_only_the_data_mount(self):
        self.assertEqual(data_free_kib('header\n/dev/hd0t179 62592 58964 3628 95% /data/'),3628)
        for value in ('', '/dev/hd0 100 50 50 50% /other', '/dev/hd0 100 50 unknown 50% /data'):
            with self.assertRaises(ValueError):data_free_kib(value)

    def test_low_space_prevents_deployment_and_is_not_recoverable(self):
        with patch.object(self.app,'ssh_read',return_value=self.probe(3628)),patch('workbench.subprocess.Popen') as launch:
            self.app._execute(self.job,False)
            launch.assert_not_called()
        self.assertEqual(self.job['state'],'NOT_STARTED')
        self.assertIsNone(self.app.active)
        self.assertIsNone(self.app.report('blocked'))
        self.assertFalse(self.app.run_detail('blocked')['recoverable'])
        self.assertEqual(json.loads((self.path/'start-failure.json').read_text())['free_kib'],3628)
        with self.assertRaises(RequestError):self.app.fetch('blocked')

    def test_unreachable_preflight_never_offers_fetch_for_an_unlaunched_job(self):
        with patch.object(self.app,'ssh_read',side_effect=subprocess.TimeoutExpired('ssh',8)),patch('workbench.subprocess.Popen') as launch:
            self.app._execute(self.job,False)
            launch.assert_not_called()
        self.assertEqual(self.job['state'],'NOT_STARTED')

    def test_storage_snapshot_refuses_start_before_creating_a_job(self):
        self.app.active=None
        self.app.connection={'state':'connected','free_kib':3628}
        with self.assertRaisesRegex(RequestError,'storage is low'):
            self.app.start({'scenario':'normal','profile':'hardened'})
        self.assertEqual(self.app.jobs,{})

    def test_old_native_storage_refusal_requires_remote_absence(self):
        (self.path/'workbench.log').write_text('At least 4 MiB guest space required; archive completed evidence first\nGuest launch failed\n')
        original=(self.path/'workbench.log').read_bytes()
        with patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],0,'ABSENT\n','')),patch('workbench.subprocess.Popen') as launch:
            self.app._execute(self.job,True)
            launch.assert_not_called()
        self.assertEqual(self.job['state'],'NOT_STARTED')
        self.assertEqual((self.path/'workbench.log').read_bytes(),original)
        self.assertTrue(json.loads((self.path/'start-failure.json').read_text())['guest_run_absent'])

    def test_guest_presence_or_local_launch_evidence_prevents_reclassification(self):
        (self.path/'workbench.log').write_text('At least 4 MiB guest space required; archive completed evidence first')
        with patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],0,'PRESENT\n','')):
            self.assertFalse(self.app.known_storage_rejection(self.job))
        (self.path/'launch.json').write_text('{}')
        with patch.object(self.app,'ssh_read') as probe:
            self.assertFalse(self.app.known_storage_rejection(self.job));probe.assert_not_called()

    def test_cli_storage_refusal_is_not_recoverable(self):
        (self.path/'workbench.log').write_text('QNX /data requires at least 8 MiB and 32 free file entries. Deployment did not start.')
        with patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],0,'ABSENT\n','')):
            self.assertTrue(self.app.known_storage_rejection(self.job))
        self.assertEqual(self.job['state'],'NOT_STARTED')

    def test_ambiguous_failure_after_launch_remains_recoverable(self):
        process=MagicMock();process.pid=123;process.wait.return_value=1
        with patch.object(self.app,'ssh_read',return_value=self.probe(9000)),patch('workbench.subprocess.Popen',return_value=process) as launch:
            self.app._execute(self.job,False);launch.assert_called_once()
        self.assertEqual(self.job['state'],'RECOVERABLE')


class RunnerNotStartedTests(unittest.TestCase):
    """The guest watchdog wrote ERROR/runner_pid 0: the target lock was held, so nothing ran."""
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=Workbench(root=self.temp.name, launch_threads=False)
        self.path=self.app.artifacts/'locked'; self.path.mkdir()
        self.job={'run_id':'locked','state':'RECOVERABLE','fixture':'conveyor','hook':'none','profile':'baseline','rearm_ms':0}
        self.app.jobs['locked']=self.job; self.app.active='locked'
        (self.path/'launch.json').write_text('{"state":"STARTING","watchdog_pid":1}')
        (self.path/'status.json').write_text('{"schema_version":1,"state":"ERROR","exit_code":2,"runner_pid":0}')
        (self.path/'transport.json').write_text('{"complete":false}')

    def tearDown(self):
        self.temp.cleanup()

    def guest(self,answer):
        return patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],0,answer+'\n',''))

    def test_fetch_resolves_lock_refusal_without_another_download(self):
        with self.guest('NOT_STARTED') as probe, patch('workbench.subprocess.Popen') as launch:
            self.app._execute(self.job,True)
            launch.assert_not_called()
        self.assertIn('events.jsonl', probe.call_args.args[0])
        self.assertEqual(self.job['state'],'NOT_STARTED')
        self.assertIsNone(self.app.active)
        self.assertFalse(self.app.run_detail('locked')['recoverable'])
        record=json.loads((self.path/'start-failure.json').read_text())
        self.assertEqual((record['reason'],record['guest_events_absent']),('native_runner_not_started',True))
        with self.assertRaises(RequestError): self.app.fetch('locked')

    def test_launch_that_ran_or_unconfirmed_guest_stays_recoverable(self):
        for answer in ('PRESENT',''):
            with self.subTest(answer=answer), self.guest(answer):
                self.assertFalse(self.app.known_runner_not_started(self.job))
        with patch.object(self.app,'ssh_read',return_value=subprocess.CompletedProcess([],255,'','unreachable')):
            self.assertFalse(self.app.known_runner_not_started(self.job))
        for status in ('{"state":"ERROR","exit_code":2,"runner_pid":4242}','{"state":"COMPLETE","exit_code":0,"runner_pid":0}',
                       '{"state":"STARTING","exit_code":-1,"runner_pid":0}'):
            with self.subTest(status=status):
                (self.path/'status.json').write_text(status)
                with patch.object(self.app,'ssh_read') as probe:
                    self.assertFalse(self.app.known_runner_not_started(self.job)); probe.assert_not_called()
        (self.path/'status.json').write_text('{"schema_version":1,"state":"ERROR","exit_code":2,"runner_pid":0}')
        (self.path/'events.jsonl').write_text('{}\n')
        with patch.object(self.app,'ssh_read') as probe:
            self.assertFalse(self.app.known_runner_not_started(self.job)); probe.assert_not_called()

    def test_retrieval_after_lock_refusal_is_not_left_recoverable(self):
        process=MagicMock();process.pid=123;process.wait.return_value=2
        (self.path/'report.json').write_text('{"verdict":"INCONCLUSIVE"}')
        # The workbench detects a fresh report by its modification time; two writes within one
        # file-system clock tick can share a time, so date the earlier report clearly in the past.
        old=(self.path/'report.json').stat().st_mtime_ns-10_000_000_000
        os.utime(self.path/'report.json',ns=(old,old))
        def fetched(*args,**kwargs):
            (self.path/'report.json').write_text('{"verdict":"INCONCLUSIVE","checks":[]}');return process
        with self.guest('NOT_STARTED'), patch.object(self.app,'known_runner_not_started',side_effect=[False,True]) as check, \
                patch('workbench.subprocess.Popen',side_effect=fetched):
            self.app._execute(self.job,True)
        self.assertEqual(check.call_count,2)
        self.assertNotEqual(self.job['state'],'RECOVERABLE')
