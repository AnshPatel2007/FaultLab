"""Finite QNX adapter validation: correct services, a real boundary bug, API/export compatibility.

Run from a configured Windows development host with the workbench and VM running.
Creates fresh owned runs and evidence. Does not retire or delete any files.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from evaluate import evaluate_directory
from service import SERVICE_CONTRACTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', default='192.168.209.128')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    target = str(ipaddress.IPv4Address(args.target))
    if not 1024 <= args.port <= 65535: parser.error('Invalid workbench port')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    batch = ROOT/'artifacts'/('service-adapter-validation-'+stamp); batch.mkdir()
    result = {'schema_version':1, 'verdict':'INCONCLUSIVE', 'checks':[], 'runs':{}}
    flags = {'creationflags':getattr(subprocess, 'CREATE_NO_WINDOW', 0)}
    ps = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    ssh_dir = Path(os.environ['SystemRoot'])/'System32/OpenSSH'
    options = ['-o','MACs=hmac-sha2-256-etm@openssh.com','-o','BatchMode=yes','-o','ConnectTimeout=8',
               '-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2','-o','StrictHostKeyChecking=yes',
               '-o','IdentitiesOnly=yes','-o',f'UserKnownHostsFile={Path.home()}/QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident',
               '-i',str(Path.home()/'.ssh/faultlab_qnx_ed25519')]
    base = f'http://127.0.0.1:{args.port}'
    token = ''

    def api(path, body=None, raw=False):
        request = Request(base+path, data=None if body is None else json.dumps(body).encode(),
                          headers={} if body is None else {'Content-Type':'application/json','X-FaultLab-Token':token,'Origin':base})
        with urlopen(request, timeout=15) as response: content = response.read()
        return content if raw else json.loads(content)

    def save(): (batch/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    def check(name, condition, **detail):
        result['checks'].append(dict(name=name, verdict='PASS' if condition else 'FAIL', **detail)); save()
        print(name+': '+result['checks'][-1]['verdict'], flush=True)
        if not condition: raise AssertionError(name)
    def remote(command, timeout=30):
        return subprocess.run([str(ssh_dir/'ssh.exe'),*options,'root@'+target,command],
                              capture_output=True,text=True,timeout=timeout,**flags)
    def upload(path, destination):
        subprocess.run([str(ssh_dir/'scp.exe'),*options,str(path),'root@'+target+':'+destination],
                       capture_output=True,timeout=30,check=True,**flags)
    def powershell(script, log, *arguments):
        with (batch/log).open('w',encoding='utf-8') as output:
            return subprocess.run([str(ps),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                                   '-File',str(ROOT/'scripts'/script),*arguments],stdout=output,stderr=subprocess.STDOUT,
                                  timeout=120,**flags).returncode
    def idle():
        state = api('/api/health')
        if state['active_run'] or state['recoverable_runs']: raise RuntimeError('Finish/fetch the outstanding workbench run first')

    try:
        health = api('/api/health'); token = health['session_token']; idle()
        state = api('/api/target')
        check('idle_target_with_storage',state['address']==target and state.get('start_allowed') is True, target=state)
        check('warnings_as_errors_build',powershell('build.ps1','build.log','-IncludeTestFixtures')==0)

        # temperature-alarm-v2 adds the 151 C -> ERANGE rejection vector to the three boundary inputs.
        for name, service, count in [('increment','increment-v1',1), ('temperature','temperature-alarm-v2',4)]:
            idle()
            run_id = 'adapter-'+name+'-'+stamp
            result['runs'][name] = run_id; save()
            code = powershell('run-service.ps1',name+'.log','-NoBuild','-TargetAddress',target,
                              '-Service',service,'-Iterations',str(count),'-RunId',run_id)
            report = evaluate_directory(ROOT/'artifacts'/run_id)
            check(name+'_native',code==0 and report['verdict']=='PASS' and report['metrics']['case_count']==5*count,
                  run_id=run_id, metrics=report.get('metrics'))

        # Use the same transport contract and vector oracle, but link an actual
        # incorrect application function into its own owned service process.
        idle()
        run_id = 'adapter-boundary-bug-'+stamp
        result['runs']['boundary_bug'] = run_id; save()
        directory = ROOT/'artifacts'/run_id; directory.mkdir()
        good = ROOT/'artifacts'/result['runs']['temperature']
        config = json.loads((good/'config.json').read_text(encoding='utf-8-sig'))
        # The boundary defect is validated against the unchanged v1 contract it was written for.
        config.update(run_id=run_id, validation_fixture='temperature-boundary-bug', iterations=3,
                      service_contract=SERVICE_CONTRACTS['temperature-alarm-v1'])
        (directory/'config.json').write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
        (directory/'target.txt').write_bytes((good/'target.txt').read_bytes())
        root = '/data/home/root/faultlab'
        guest, deploy = root+'/runs/'+run_id, root+'/deploy/'+run_id
        created = remote(f'umask 077; mkdir {guest} {deploy}')
        if created.returncode: raise RuntimeError(created.stderr)
        binaries = [('faultlab_ipc_check','faultlab_ipc_check'), ('faultlab_temperature_boundary_bug','faultlab_ipc_server')]
        hashes = []
        for build_name, deployed_name in binaries:
            source = ROOT/'build/qnx-x86_64'/build_name
            upload(source,deploy+'/'+deployed_name)
            hashes.append(dict(file=deployed_name,build_file=build_name,sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
        manifest = json.loads((good/'manifest.json').read_text(encoding='utf-8-sig'))
        manifest.update(run_id=run_id,guest_directory=guest,deployment_directory=deploy,binaries=hashes,
                        validation_fixture='temperature-boundary-bug',created_utc=datetime.now(timezone.utc).isoformat())
        for name in ['tests/fixtures/temperature-boundary-bug.c','tests/target-service-adapter.py']:
            manifest['sources'].append(dict(file=name,sha256=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()))
        (directory/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
        launcher = (f'chmod 700 {deploy}/faultlab_ipc_check {deploy}/faultlab_ipc_server\n'
                    f'{deploy}/faultlab_ipc_check {deploy}/faultlab_ipc_server 3 {run_id} temperature-alarm-v1 '
                    f'> {guest}/events.jsonl 2> {guest}/runner.log\n'
                    'code=$?; state=ERROR; if [ "$code" -le 1 ]; then state=COMPLETE; fi\n'
                    'printf \'{"schema_version":1,"state":"%s","exit_code":%s}\\n\' "$state" "$code" '
                    f'> {guest}/status.tmp\nmv {guest}/status.tmp {guest}/status.json\nexit "$code"\n')
        (directory/'run.sh').write_text(launcher,encoding='utf-8',newline='\n')
        upload(directory/'config.json',guest+'/config.json'); upload(directory/'run.sh',guest+'/run.sh')
        ran = remote('sh '+guest+'/run.sh')
        (directory/'launch.json').write_text(json.dumps({'ssh_exit_code':ran.returncode}),encoding='utf-8')
        fetched = powershell('run-service.ps1','boundary-bug-fetch.log','-NoBuild','-TargetAddress',target,'-FetchRunId',run_id)
        report = evaluate_directory(directory)
        failures = [c['name'] for c in report['checks'] if c['verdict']=='FAIL']
        expected = ['iteration_2/normal_reply/reply','iteration_2/fresh_server_after_crash/reply']
        check('actual_boundary_bug_detected',ran.returncode==fetched==1 and report['verdict']=='FAIL' and failures==expected,
              run_id=run_id, failed_checks=failures)
        junit = ET.fromstring((directory/'junit.xml').read_bytes())
        check('negative_export_keeps_failures',junit.get('failures')=='2' and junit.get('errors')=='0' and
              b'target-service-adapter.py' in (directory/'report.html').read_bytes())

        idle()
        run_id = api('/api/runs',dict(fixture='ipc-service-v1',service_id='temperature-alarm-v2',iterations=4))['run_id']
        result['runs']['web_temperature'] = run_id; save()
        deadline = time.monotonic()+90
        while time.monotonic()<deadline:
            detail = api('/api/runs/'+run_id)
            if detail['mode']!='live': break
            time.sleep(.25)
        else: raise TimeoutError('Service workbench collection did not finish')
        check('workbench_launches_selected_service',isinstance(detail.get('report'),dict) and detail['report']['verdict']=='PASS' and
              detail['config']['service_contract']['id']=='temperature-alarm-v2' and
              detail['report']['metrics']['case_count']==20,run_id=run_id, state=detail.get('state'), error=detail.get('error'))
        rows = api('/api/runs')
        check('history_distinguishes_service',next(r for r in rows if r['run_id']==run_id)['service_id']=='temperature-alarm-v2')
        # Exercise ordinary saved detail/reproduction for the negative native run.
        negative = api('/api/runs/'+result['runs']['boundary_bug'])
        check('saved_negative_remains_fail',negative['report']['verdict']=='FAIL' and 'target-service-adapter.py' in negative['reproduce'])

        old = []
        for path in sorted((ROOT/'artifacts').glob('*/config.json')):
            config = json.loads(path.read_text(encoding='utf-8-sig'))
            if config.get('fixture')!='ipc-service-v1' or 'service_contract' in config: continue
            saved = path.parent/'report.json'
            if not saved.exists(): continue
            original = saved.read_bytes()
            before = json.loads(original)['verdict']
            after = evaluate_directory(path.parent)['verdict']
            old.append(dict(run_id=path.parent.name,before=before,after=after))
            if before!=after or original!=saved.read_bytes(): raise AssertionError('Legacy evidence verdict changed')
        check('legacy_service_verdicts_preserved',bool(old),runs=old)
        inventory = remote('pidin ar')
        (batch/'processes-after.txt').write_text(inventory.stdout,encoding='utf-8')
        owned = [line for line in inventory.stdout.splitlines() if re.search(r'faultlab_(ipc_check|ipc_server|service_[a-z0-9_]+|temperature_service|temperature_boundary_bug)(?:\s|$)',line)]
        check('native_process_cleanup',inventory.returncode==0 and not owned,remaining=owned)
        result['verdict']='PASS'
    except Exception:
        result['verdict']='FAIL'; result['error']=traceback.format_exc(); print(result['error'],flush=True)
    finally:
        save(); print(result['verdict']+': '+str(batch),flush=True)
    return 0 if result['verdict']=='PASS' else 1


if __name__ == '__main__': raise SystemExit(main())
