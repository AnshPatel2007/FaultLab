"""Actual-QNX guard injection and interrupted host collector recovery.

Low space is simulated at statvfs, not by filling the VM disk. Disconnect means
terminating this harness's host collector, not disabling networking or the VM.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
from reliability import Session, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--target', default='192.168.209.128')
    parser.add_argument('--key', type=Path, default=Path.home()/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts', type=Path, default=Path.home()/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    args = parser.parse_args()
    if not args.library.is_file(): parser.error('Build the test injection library first')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory = ROOT/'artifacts'/('boundaries-'+stamp)
    directory.mkdir()
    session = Session(args, directory)
    checks, collector = [], None
    run_id = 'collector-loss-'+stamp
    deployment = '/data/home/root/faultlab/deploy/boundaries-'+stamp
    native = ROOT/'build/qnx-x86_64'
    powershell = session.openssh.parent/'WindowsPowerShell/v1.0/powershell.exe'
    common = ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT/'scripts/run-conveyor.ps1'),
              '-NoBuild', '-TargetAddress', args.target, '-KeyPath', str(args.key), '-KnownHostsPath', str(args.known_hosts),
              '-PythonPath', sys.executable]

    def record(name, passed, **details):
        checks.append({'name': name, 'acceptance': 'PASS' if passed else 'FAIL', **details})
        print(f"{checks[-1]['acceptance']}: {name}", flush=True)
        if not passed: raise AssertionError(name)

    def status():
        return json.loads(session.remote('cat /data/home/root/faultlab/runs/'+run_id+'/status.json'))

    try:
        session.idle()
        initial = session.snapshot('initial')
        session.remote('umask 077; mkdir '+deployment)
        binaries = [native/('faultlab_'+name) for name in ['runner', 'ipc_check', 'ipc_server']]
        files = binaries+[args.library]
        subprocess.run([str(session.openssh/'scp.exe'), *session.options, *map(str, files),
                        'root@'+args.target+':'+deployment+'/'], capture_output=True, timeout=30, check=True, **session.flags)
        session.remote('chmod 700 '+deployment+'/faultlab_*')
        save(directory/'manifest.json', {'files': [{'file': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in files],
                                         'test_sources': [{'file': str(p.relative_to(ROOT)), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                                                          for p in [Path(__file__), ROOT/'tests/lowspace_inject.c']]})
        for fixture in ['conveyor', 'ipc-service']:
            for mode in ['3mib', 'no-files', 'error']:
                probe_id = 'space-'+stamp+'-'+fixture+'-'+mode
                invocation = (deployment+'/faultlab_runner start /data/home/root/faultlab/runs/'+probe_id+' hardened none 0 0 exit'
                              if fixture == 'conveyor' else deployment+'/faultlab_ipc_check '+deployment+'/faultlab_ipc_server 1 '+probe_id)
                command = 'LD_PRELOAD='+deployment+'/'+args.library.name+' FAULTLAB_TEST_STATVFS='+mode+' '+invocation
                result = subprocess.run([str(session.openssh/'ssh.exe'), *session.options, 'root@'+args.target, command],
                                        capture_output=True, text=True, timeout=12, **session.flags)
                output = result.stdout+result.stderr
                (directory/(probe_id+'.log')).write_text(output, encoding='utf-8')
                marker = 'FAULTLAB_TEST statvfs '+{'3mib': '3 MiB', 'no-files': 'no file entries', 'error': 'EIO'}[mode]+' injected'
                record(fixture+'-'+mode+'-guard', result.returncode == 2 and marker in output and
                       'At least 4 MiB guest space required' in output, exit_code=result.returncode,
                       scope='statvfs API fault injection; actual disk is not filled')
                session.remote('test ! -e /data/home/root/faultlab/runs/'+probe_id)
                session.snapshot(probe_id)
        after_guards = session.snapshot('after-guards')
        record('guard-tests-did-not-fill-disk', after_guards['free_kib'] >= initial['free_kib'] - 1024,
               before_kib=initial['free_kib'], after_kib=after_guards['free_kib'])

        session.idle()
        with (directory/'collector.log').open('wb') as log:
            collector = subprocess.Popen([str(powershell), *common, '-RunId', run_id, '-Hook', 'after', '-Profile', 'hardened', '-LiveEvidence'],
                                         cwd=ROOT, stdout=log, stderr=log, **session.flags)
            started = time.monotonic()
            deadline = started+12
            live = ROOT/'artifacts'/run_id/'live-events.jsonl'
            while time.monotonic() < deadline:
                if collector.poll() is not None: raise RuntimeError('Collector exited before interruption')
                if live.exists() and live.stat().st_size > 100:
                    before_loss = status()
                    if before_loss.get('state') == 'RUNNING': break
                time.sleep(.1)
            else: raise RuntimeError('No live native run available for interruption')
            collector_pid = collector.pid
            collector.terminate()
            collector.wait(timeout=10)
            collector = None
            time.sleep(1)
            after_loss = status()
            record('guest-survives-host-collector-loss', after_loss.get('state') == 'RUNNING' and
                   after_loss.get('runner_pid') == before_loss.get('runner_pid'),
                   collector_pid=collector_pid, native_before=before_loss, native_after=after_loss)
            deadline = started+35
            while time.monotonic() < deadline:
                final = status()
                if final.get('state') in {'COMPLETE', 'ERROR'}: break
                time.sleep(.5)
            else: raise RuntimeError('Native terminal status not observed by bounded deadline')
        record('guest-completes-without-collector', final.get('state') == 'COMPLETE' and final.get('exit_code') == 0,
               native=final, run_id=run_id)
        with (directory/'fetch.log').open('wb') as log:
            fetched = subprocess.run([str(powershell), *common, '-FetchRunId', run_id], cwd=ROOT,
                                     stdout=log, stderr=log, timeout=60, **session.flags)
        artifact = ROOT/'artifacts'/run_id
        report = json.loads((artifact/'report.json').read_text(encoding='utf-8-sig'))
        transport = json.loads((artifact/'transport.json').read_text(encoding='utf-8-sig'))
        complete = next(c for c in report['checks'] if c['name'] == 'evidence_complete')
        record('final-evidence-recovered', fetched.returncode in {0, 1, 2} and transport.get('complete') is True and complete['verdict'] == 'PASS',
               run_id=run_id, behavioral_verdict=report['verdict'], nonpassing_checks=[c for c in report['checks'] if c['verdict'] != 'PASS'])
        session.retire(run_id)
        session.snapshot('final')
        session.idle()
    except Exception:
        checks.append({'name': 'integration', 'acceptance': 'FAIL', 'detail': traceback.format_exc()})
        print(traceback.format_exc(), flush=True)
    finally:
        if collector is not None and collector.poll() is None:
            collector.terminate(); collector.wait(timeout=10)
        result = {'schema_version': 1, 'acceptance': 'PASS' if checks and all(c['acceptance'] == 'PASS' for c in checks) else 'FAIL',
                  'checks': checks, 'collector_run_id': run_id,
                  'limits': ['Storage is simulated at statvfs, not physical disk exhaustion.',
                             'Collector loss is not a VM power failure or network-interface disconnect.']}
        save(directory/'report.json', result)
        print(f"{result['acceptance']}: {directory}", flush=True)
    return 0 if result['acceptance'] == 'PASS' else 1


if __name__ == '__main__': raise SystemExit(main())
