"""Finite QNX CPU-pressure and abort validation; keep every result and verified archives."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from reliability import Session, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--target', default='192.168.209.128')
    parser.add_argument('--key', type=Path, default=Path.home()/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts', type=Path, default=Path.home()/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    args = parser.parse_args()
    directory = ROOT/'artifacts'/('cpu-polling-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    directory.mkdir()
    session = Session(args, directory)
    state = {'runs': [], 'acceptance': 'INCONCLUSIVE'}
    print('Evidence: '+str(directory), flush=True)
    try:
        for name, scenario in [('cpu-pressure', 'cpu-pressure'), ('normal', 'normal')]:
            case = {'name': name, 'request': {'fixture': 'conveyor', 'scenario': scenario, 'profile': 'hardened'}}
            session.run(case, 1, state)
            retire_deployment(args, state['runs'][-1]['run_id'], directory)
        session.idle()
        run_id = session.api('/api/runs', {'scenario': 'cpu-pressure', 'profile': 'hardened'})['run_id']
        row = {'case': 'abort-active-cpu', 'run_id': run_id, 'acceptance': 'PENDING'}
        state['runs'].append(row); save(directory/'report.json', state)
        deadline, sent = time.monotonic()+100, False
        cursor, saw_load = 0, False
        while time.monotonic() < deadline:
            detail = session.api('/api/runs/'+run_id)
            if detail['recoverable']:
                raise RuntimeError(detail['error'])
            page = session.api('/api/runs/'+run_id+'/events?after='+str(cursor))
            cursor = page['after']
            saw_load = saw_load or any(e['event']=='load_sample' for e in page['events'])
            if not sent and detail['controls_available'] and saw_load:
                session.api('/api/runs/'+run_id+'/abort', {})
                sent = True
            if detail['mode'] == 'replay': break
            time.sleep(.4)
        else: raise TimeoutError('Abort test did not complete')
        final = [json.loads(line) for line in (ROOT/'artifacts'/run_id/'events.jsonl').read_text(encoding='utf-8-sig').splitlines()]
        ended = [e for e in final if e['event']=='load_end']
        config = json.loads((ROOT/'artifacts'/run_id/'config.json').read_text(encoding='utf-8-sig'))
        cleanup = session.snapshot('after-abort')
        passed = sent and detail['report']['verdict']=='INCONCLUSIVE' and any(e['event']=='aborted' for e in final) and len(ended)==config['load_workers'] and all(e['d']=='1' for e in ended)
        row.update(actual=detail['report']['verdict'], acceptance='PASS' if passed else 'FAIL',
                   load_end=ended, cleanup=cleanup)
        save(directory/'report.json', state)
        session.retire(run_id); retire_deployment(args, run_id, directory)
        print(row['case']+': '+row['acceptance'], flush=True)
        state['acceptance']='PASS' if all(r['acceptance']=='PASS' for r in state['runs']) else 'FAIL'
    finally:
        save(directory/'report.json', state)
    print(state['acceptance']+': '+str(directory), flush=True)
    return 0 if state['acceptance']=='PASS' else 1


def retire_deployment(args, run_id, directory):
    with (directory/'deployment-retention.log').open('ab') as log:
        subprocess.run([sys.executable, str(ROOT/'host/retain_deployments.py'), '--apply', '--target', args.target,
                        '--key', str(args.key), '--known-hosts', str(args.known_hosts), run_id],
                       stdout=log, stderr=log, timeout=90, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


if __name__=='__main__': raise SystemExit(main())
