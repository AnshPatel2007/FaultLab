"""Archive exact completed-run executables before retiring guest duplicates."""
import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess

from retain import ROOT, REMOTE, verify as verify_evidence
from reliability import free_kib, save

CONVEYOR = ('faultlab_runner','faultlab_sensor','faultlab_controller','faultlab_plant','faultlab_load')
CONVEYOR_PROBE = CONVEYOR + ('faultlab_probe',)  # protocol version 4 deploys the testbed probe
SERVICE = ('faultlab_ipc_check','faultlab_ipc_server')


def inventory(text):
    result = {}
    for line in text.splitlines():
        name, size, digest = line.split()
        if name in result or not size.isdigit() or int(size)<=0 or not re.fullmatch('[0-9a-f]{64}',digest):
            raise ValueError('Invalid deployment inventory')
        result[name]={'bytes':int(size),'sha256':digest}
    if tuple(result) not in (CONVEYOR,CONVEYOR_PROBE,SERVICE):
        raise ValueError('Unexpected or incomplete deployment file set/order')
    return result


def verify(directory, entries):
    if directory.is_symlink(): raise ValueError('Unsafe archive directory')
    for name, meta in entries.items():
        path=directory/name
        if path.is_symlink() or not path.is_file(): raise ValueError('Missing/unsafe executable archive')
        data=path.read_bytes()
        if len(data)!=meta['bytes'] or hashlib.sha256(data).hexdigest()!=meta['sha256']:
            raise ValueError('Executable archive mismatch; guest retained')


def verify_manifest(manifest, entries, run_id):
    if manifest.get('run_id')!=run_id or manifest.get('deployment_directory')!=f'{REMOTE}/deploy/{run_id}':
        raise ValueError('Run manifest deployment identity mismatch')
    binaries=manifest.get('binaries',[])
    if len(binaries)!=len(entries) or {r['file']:r['sha256'] for r in binaries}!={n:v['sha256'] for n,v in entries.items()}:
        raise ValueError('Guest deployment differs from recorded executables')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',default='192.168.209.128')
    parser.add_argument('--key',type=Path,default=Path.home()/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts',type=Path,default=Path.home()/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--stop-free-kib',type=int,default=0)
    parser.add_argument('run_ids',nargs='*')
    args=parser.parse_args()
    ipaddress.IPv4Address(args.target)
    if args.stop_free_kib<0: parser.error('Free-space target cannot be negative')
    options=['-o','MACs=hmac-sha2-256-etm@openssh.com','-o','BatchMode=yes','-o','ConnectTimeout=5',
             '-o','ConnectionAttempts=1','-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes',
             '-o',f'UserKnownHostsFile={args.known_hosts}','-i',str(args.key)]
    ssh=Path(os.environ['SystemRoot'])/'System32/OpenSSH'
    flags={'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    destination='root@'+args.target
    def remote(command):
        return subprocess.run([str(ssh/'ssh.exe'),*options,destination,command],capture_output=True,text=True,
                              timeout=30,check=True,**flags).stdout
    helper=REMOTE+'/tools/faultlab_storage'
    ids=args.run_ids or sorted(remote(helper+' list-deployments').splitlines())
    batch=ROOT/'artifacts'/('deployment-retention-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    batch.mkdir()
    state={'state':'RUNNING','apply':args.apply,'runs':[],'skipped':[],
           'initial_free_kib':free_kib(remote('df -k /data')),'retired_bytes':0}
    save(batch/'report.json',state)
    print('Evidence: '+str(batch),flush=True)
    try:
        for run_id in ids:
            if not re.fullmatch('[A-Za-z0-9_-]{1,80}',run_id): raise ValueError('Invalid run ID')
            run=ROOT/'artifacts'/run_id
            raw=ROOT/'artifacts/retained'/run_id
            if not (run/'manifest.json').is_file() or not (raw/'retention.json').is_file():
                state['skipped'].append({'run_id':run_id,'reason':'No direct host manifest and raw archive receipt'})
                continue
            entries=inventory(remote(f'{helper} inspect-deployment {run_id}'))
            manifest=json.loads((run/'manifest.json').read_text(encoding='utf-8-sig'))
            verify_manifest(manifest,entries,run_id)
            raw_receipt=json.loads((raw/'retention.json').read_text(encoding='utf-8'))
            if raw_receipt['state']!='retired' or raw_receipt['run_id']!=run_id or raw_receipt['target']!=args.target:
                raise ValueError('Raw archive receipt does not match completed retirement')
            verify_evidence(raw,raw_receipt['files'])
            row={'run_id':run_id,'files':entries,'state':'ELIGIBLE'}
            state['runs'].append(row);save(batch/'report.json',state)
            if not args.apply:
                print('ELIGIBLE '+run_id,flush=True)
                continue
            archive=ROOT/'artifacts/retained-deployments'/run_id
            archive.mkdir(parents=True,exist_ok=True)
            if archive.is_symlink() or archive.parent.is_symlink(): raise ValueError('Unsafe archive directory')
            for name,meta in entries.items():
                path=archive/name
                if path.exists() or path.is_symlink(): continue
                local=ROOT/'build/qnx-x86_64'/name
                if local.is_file() and hashlib.sha256(local.read_bytes()).hexdigest()==meta['sha256']:
                    with path.open('xb') as out:
                        out.write(local.read_bytes());out.flush();os.fsync(out.fileno())
                else:
                    subprocess.run([str(ssh/'scp.exe'),*options,f'{destination}:{REMOTE}/deploy/{run_id}/{name}',str(path)],
                                   capture_output=True,timeout=30,check=True,**flags)
                    with path.open('rb+') as out: os.fsync(out.fileno())
            verify(archive,entries)
            receipt={'schema_version':1,'run_id':run_id,'target':args.target,'state':'verified','files':entries,
                     'verified_utc':datetime.now(timezone.utc).isoformat()}
            save(archive/'retention.json',receipt)
            hashes=' '.join(meta['sha256'] for meta in entries.values())
            if remote(f'{helper} retire-deployment {run_id} {hashes}').strip()!='DEPLOYMENT_RETIRED':
                raise ValueError('Guest did not confirm executable retirement')
            guest_receipt=json.loads(remote(f'cat {REMOTE}/runs/{run_id}/deployment-retention.json'))
            if guest_receipt.get('files')!={n:m['sha256'] for n,m in entries.items()}:
                raise ValueError('Guest executable receipt mismatch')
            receipt.update(state='retired',guest_receipt=guest_receipt);save(archive/'retention.json',receipt)
            row['state']='RETIRED';state['retired_bytes']+=sum(v['bytes'] for v in entries.values())
            state['current_free_kib']=free_kib(remote('df -k /data'))
            save(batch/'report.json',state)
            print(f"RETIRED {run_id} free={state['current_free_kib']} KiB",flush=True)
            if args.stop_free_kib and state['current_free_kib']>=args.stop_free_kib: break
        state['state']='COMPLETE'
    except Exception as exc:
        state['state']='INTERRUPTED';state['error']=str(exc)
        raise
    finally:
        state['finished_utc']=datetime.now(timezone.utc).isoformat();save(batch/'report.json',state)
    print(f"{state['state']}: {len(state['runs'])} examined; {state['retired_bytes']} executable bytes retired",flush=True)
    return 0


if __name__=='__main__': raise SystemExit(main())
