"""Actual-QNX service guard, cross-fixture exclusion and conveyor regression checks."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from evaluate import evaluate_directory


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', default='192.168.209.128')
    parser.add_argument('--service-run', required=True, help='A completed run whose deployed service binaries will be tested')
    args=parser.parse_args()
    import ipaddress
    target=str(ipaddress.IPv4Address(args.target))
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',args.service_run): raise ValueError('Invalid run ID')
    existing=json.loads((ROOT/'artifacts'/args.service_run/'manifest.json').read_text(encoding='utf-8-sig'))
    deployment=existing['deployment_directory']
    if deployment != '/data/home/root/faultlab/deploy/'+args.service_run: raise ValueError('Unexpected deployment path')
    timestamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    batch=ROOT/'artifacts'/('service-validation-'+timestamp); batch.mkdir()
    result={'schema_version':1,'checks':[],'verdict':'INCONCLUSIVE'}
    ssh=Path(os.environ['SystemRoot'])/'System32/OpenSSH/ssh.exe'
    ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    flags={'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    options=['-o','MACs=hmac-sha2-256-etm@openssh.com','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
             '-o','ConnectTimeout=3','-o','ServerAliveInterval=2','-o','ServerAliveCountMax=2',
             '-o','IdentitiesOnly=yes','-o',f'UserKnownHostsFile={Path.home()}/QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident',
             '-i',str(Path.home()/'.ssh/faultlab_qnx_ed25519')]
    def remote(command):
        return subprocess.run([str(ssh),*options,'root@'+target,command],text=True,capture_output=True,timeout=8,**flags)
    def read_remote(run_id, filename):
        read=remote(f'cat /data/home/root/faultlab/runs/{run_id}/{filename}')
        if read.returncode: return None
        if filename=='events.jsonl':
            return [json.loads(line) for line in read.stdout.splitlines() if line.startswith('{') and line.endswith('}')]
        return json.loads(read.stdout)
    def start(script,run_id,*extra):
        log=(batch/(run_id+'.log')).open('w',encoding='utf-8')
        process=subprocess.Popen([str(ps),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'scripts'/script),
                                  '-TargetAddress',target,'-NoBuild','-RunId',run_id,*extra],stdout=log,stderr=subprocess.STDOUT,**flags)
        return process,log
    def check(name,condition,**detail):
        result['checks'].append(dict(name=name,verdict='PASS' if condition else 'FAIL',**detail))
        print(name,':',result['checks'][-1]['verdict'],flush=True)
        if not condition: raise AssertionError(name)
    active=None; log=None
    try:
        check('saved_service_matrix',evaluate_directory(ROOT/'artifacts'/args.service_run)['verdict']=='PASS',run_id=args.service_run)
        held='service-held-'+timestamp
        active,log=start('run-service.ps1',held,'-Iterations','20')
        deadline=time.monotonic()+12
        worker=None
        while time.monotonic()<deadline and active.poll() is None:
            records=read_remote(held,'events.jsonl') or []
            starts=[e for e in records if e.get('type')=='start' and e.get('run_id')==held]
            if len(starts)==1:
                worker=starts[0]['client_pid']; break
            time.sleep(.05)
        if type(worker) is not int or worker<=0: raise AssertionError('Cannot identify owned service worker to suspend')
        stopped=remote(f'kill -23 {worker}')
        check('suspend_owned_client',stopped.returncode==0,run_id=held,worker_pid=worker)
        rejected=remote(f'{deployment}/faultlab_ipc_check {deployment}/faultlab_ipc_server 1 overlap-{timestamp}')
        check('service_overlap_rejected',rejected.returncode==2 and 'owns the target' in rejected.stderr,
              stdout=rejected.stdout,stderr=rejected.stderr)
        # The configured conveyor runner must refuse the same shared target lock.
        conveyor_manifests=[]
        for path in (ROOT/'artifacts').glob('*/manifest.json'):
            try:
                manifest=json.loads(path.read_text(encoding='utf-8-sig'))
                if any(b.get('file')=='faultlab_runner' for b in manifest.get('binaries',[])):
                    conveyor_manifests.append(manifest)
            except (ValueError,OSError): pass
        conveyor=sorted(conveyor_manifests,key=lambda x:x.get('created_utc',''))[-1]['deployment_directory']
        if not re.fullmatch(r'/data/home/root/faultlab/deploy/[A-Za-z0-9_-]{1,80}',conveyor): raise ValueError('Unexpected conveyor path')
        collision='conveyor-overlap-'+timestamp
        launched=remote(f'cd {conveyor} && ./faultlab_runner start /data/home/root/faultlab/runs/{collision} hardened none 0 0 exit')
        collision_status=None
        for _ in range(15):
            collision_status=read_remote(collision,'status.json')
            if collision_status and collision_status.get('state') in {'ERROR','COMPLETE'}: break
            time.sleep(.1)
        check('conveyor_overlap_rejected',launched.returncode==0 and collision_status and collision_status.get('state')=='ERROR',
              run_id=collision,status=collision_status)
        active.wait(timeout=50); log.close(); active=None
        report=evaluate_directory(ROOT/'artifacts'/held)
        records=read_remote(held,'events.jsonl') or []
        guards=[e for e in records if e.get('type')=='supervisor']
        check('independent_watchdog',report['verdict']=='INCONCLUSIVE' and len(guards)==1 and guards[0].get('expired')==1 and
              guards[0].get('reaped')==1 and guards[0].get('group_cleaned')==1,run_id=held,guard=guards)
        conveyor_run='conveyor-service-regression-'+timestamp
        active,log=start('run-conveyor.ps1',conveyor_run,'-Profile','hardened','-Hook','after')
        deadline=time.monotonic()+12
        running=None
        while time.monotonic()<deadline and active.poll() is None:
            running=read_remote(conveyor_run,'status.json')
            if running and running.get('state')=='RUNNING': break
            time.sleep(.1)
        if not running or running.get('state')!='RUNNING': raise AssertionError('Conveyor did not start')
        rejected=remote(f'{deployment}/faultlab_ipc_check {deployment}/faultlab_ipc_server 1 reverse-{timestamp}')
        check('service_during_conveyor_rejected',rejected.returncode==2 and 'owns the target' in rejected.stderr)
        active.wait(timeout=50); log.close(); active=None
        report=evaluate_directory(ROOT/'artifacts'/conveyor_run)
        check('conveyor_regression',report['verdict']=='PASS',run_id=conveyor_run,metrics=report.get('metrics',{}))
        inventory=remote('pidin ar')
        owned=[line for line in inventory.stdout.splitlines() if re.search(r'faultlab_(ipc_check|ipc_server|runner|sensor|controller|plant|load)(?:\s|$)',line)]
        check('target_cleanup',inventory.returncode==0 and not owned,remaining=owned)
        result['verdict']='PASS'
    except Exception:
        result['verdict']='FAIL'; result['error']=traceback.format_exc(); print(result['error'],flush=True)
    finally:
        if active is not None:
            try: active.wait(timeout=50)
            except subprocess.TimeoutExpired:
                active.terminate(); result['host_process_terminated']=True
        if log is not None: log.close()
        (batch/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
        print(f"{result['verdict']}: {batch}",flush=True)
    return 0 if result['verdict']=='PASS' else 1

if __name__=='__main__': raise SystemExit(main())
