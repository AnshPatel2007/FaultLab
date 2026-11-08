"""Matched finite QNX runs with final-only versus live-preview host collection.

This diagnoses observed variability. It does not change contracts, attribute a
cause from correlation, or replace the full repeatability acceptance matrix.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback

from reliability import ROOT, Session, assess, observation_ns, save, sources


def plan(rounds=4):
    cases = [('normal', 'none', 0), ('stall-after-rearm', 'after', 11000), ('cpu-pressure', 'cpu', 0)]
    rows = []
    for cycle in range(rounds):
        for index, (name, hook, rearm) in enumerate(cases):
            modes = ['final-only', 'live-preview'] if (cycle+index) % 2 == 0 else ['live-preview', 'final-only']
            for mode in modes:
                rows.append({'round': cycle+1, 'case': name, 'hook': hook, 'rearm_ms': rearm, 'collection': mode})
    return rows


def timing_context(events, limit_ns=40_000_000):
    """Timestamp neighborhoods are observations, not scheduler/VM causal proof."""
    starts = [int(e['time_ns']) for e in events if e.get('role')=='runner' and e.get('event')=='run_start']
    ends = [int(e['time_ns']) for e in events if e.get('role')=='runner' and e.get('event')=='measurement_end']
    if len(starts)!=1 or len(ends)!=1:
        return {'complete_window': False, 'overruns': []}
    start, end = starts[0], ends[0]
    ticks = {role: sorted((e for e in events if e.get('role')==role and e.get('event')=='tick' and
                          start<=int(e['time_ns'])<=end), key=lambda e:int(e['time_ns'])) for role in ('controller','plant')}
    times = {role: [int(e['time_ns']) for e in points] for role,points in ticks.items()}
    overruns = []
    for role, points in ticks.items():
        other = 'plant' if role=='controller' else 'controller'
        for e in points:
            if int(e['a'])<=limit_ns: continue
            when=int(e['time_ns'])
            neighbors=ticks[other][bisect_left(times[other],when-100_000_000):bisect_right(times[other],when+100_000_000)]
            peer=max(neighbors,key=lambda p:int(p['a']),default=None)
            overruns.append({'role':role,'at_ns':str(when-start),'gap_ns':e['a'],
                'peer_role':other,'peer_max_gap_ns':peer['a'] if peer else None,
                'peer_end_delta_ns':str(int(peer['time_ns'])-when) if peer else None,
                'near_simultaneous_large_peer':bool(peer and int(peer['a'])>=30_000_000 and abs(int(peer['time_ns'])-when)<=1_000_000)})
    return {'complete_window':True,'window_ns':str(end-start),'overruns':overruns,
            'faults':[{'at_ns':str(int(e['time_ns'])-start),'reason':e['a'],'errno':e['b']} for e in events
                      if e.get('role')=='controller' and e.get('event')=='fault_detected' and start<=int(e['time_ns'])<=end]}


def groups(rows):
    result={}
    for row in rows:
        if 'report' not in row: continue
        key=row['case']+'/'+row['collection']
        group=result.setdefault(key,{'runs':0,'accepted':0,'verdicts':{},'controller_max_gap_ns':None,'plant_max_gap_ns':None,'nonpassing_checks':{}})
        group['runs']+=1
        group['accepted']+=row['acceptance']=='PASS'
        verdict=row['report']['verdict'];group['verdicts'][verdict]=group['verdicts'].get(verdict,0)+1
        for key in ('controller_max_gap_ns','plant_max_gap_ns'):
            measured=row['report'].get('metrics',{}).get(key)
            if measured is not None: group[key]=str(max(int(measured),int(group[key] or '0')))
        for check in row['report'].get('checks',[]):
            if check['verdict']!='PASS':
                name=check['name']+':'+check['verdict'];group['nonpassing_checks'][name]=group['nonpassing_checks'].get(name,0)+1
    return result


def fingerprints():
    prior={p['file']:p['sha256'] for p in sources()}
    paths=[Path(__file__),*sorted((ROOT/'src').glob('*.[ch]')),*sorted((ROOT/'ui').glob('*'))]
    for path in paths:
        if path.is_file(): prior[path.relative_to(ROOT).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    return prior


def validate_run(case, config, manifest, recorded_sources):
    expected={'timing_profile':'qnx-vm-v2','profile':'hardened','hook':case['hook'],
              'rearm_ms':case['rearm_ms'],'cycle_limit_ns':'40000000','period_ns':'10000000',
              'rpc_timeout_ns':'2000000','brake_limit_ns':'50000000','stationary_limit_ns':'250000000','duration_ms':15000}
    if any(config.get(key)!=value for key,value in expected.items()):
        raise ValueError('Run configuration differs from the fixed study contract')
    if manifest.get('live_evidence') is not (case['collection']=='live-preview'):
        raise ValueError('Collector mode differs from the fixed plan')
    expected_binaries={f'faultlab_{name}':recorded_sources[f'build/qnx-x86_64/faultlab_{name}'] for name in ('runner','sensor','controller','plant','load')}
    actual={item['file']:item['sha256'] for item in manifest.get('binaries',[])}
    if actual!=expected_binaries:
        raise ValueError('Deployed binaries differ from the recorded study binaries')


def historical_context():
    file=ROOT/'artifacts/reliability-20261106T033704Z/report.json'
    data=file.read_bytes();report=json.loads(data)
    rows=[]
    for row in report['runs']:
        if row['acceptance']=='PASS': continue
        raw=ROOT/'artifacts'/row['run_id']/'events.jsonl'
        events=[json.loads(line) for line in raw.read_text(encoding='utf-8-sig').splitlines()]
        rows.append({'run_id':row['run_id'],'case':row['case'],'acceptance':row['acceptance'],
                     'raw_verdict':row['actual'],'events_sha256':hashlib.sha256(raw.read_bytes()).hexdigest(),
                     'timing':timing_context(events)})
    return {'file':file.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(data).hexdigest(),'unexpected_runs':rows,
            'interpretation':'Some long controller and plant gaps end together; some do not. Event timestamps alone cannot determine host descheduling, guest scheduling, or the blocking API involved.'}


def write_report(directory, state):
    state['groups']=groups(state['runs']);save(directory/'report.json',state)
    esc=lambda v:html.escape(str(v))
    ms=lambda v:'Unmeasured' if v is None else f'{int(v)/1e6:.3f} ms'
    rows=''.join('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in [name,f"{g['accepted']} / {g['runs']}",ms(g['controller_max_gap_ns']),ms(g['plant_max_gap_ns']),json.dumps(g['verdicts'])])+'</tr>' for name,g in state['groups'].items())
    attempts=''.join('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in [r['run_id'],r['case'],r['collection'],r.get('acceptance','PENDING'),r.get('report',{}).get('verdict','PENDING')])+'</tr>' for r in state['runs'])
    content=f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>FaultLab timing collection study</title>
<style>body{{font:16px/1.5 system-ui;max-width:1150px;margin:40px auto;padding:0 20px;color:#193829}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{text-align:left;border-bottom:1px solid #ccd8ce;padding:10px}}h1{{font-size:27px}}.note{{background:#f1f5eb;padding:16px}}pre{{white-space:pre-wrap}}</style>
<h1>Timing collection study: {esc(state['state'])}</h1><p class="note">Acceptance: {esc(state['acceptance'])}. Fixed 40 ms cycle budget. All attempts included; failed evidence retained. This is a diagnostic comparison, not the complete reliability qualification.</p>
<p>Host condition: {esc(state['host_condition'])}. Same QNX executables and case parameters; both modes use the CLI collector. Live-preview adds the existing live event transfer. This does not measure browser rendering overhead.</p>
<table><tr><th>Scenario / collection</th><th>Accepted / attempts</th><th>Maximum controller gap</th><th>Maximum plant gap</th><th>Native verdicts</th></tr>{rows}</table>
<h2>Recorded attempts</h2><table><tr><th>Run</th><th>Scenario</th><th>Collection</th><th>Acceptance</th><th>Native verdict</th></tr>{attempts}</table>
<h2>Limits</h2><p>Finite samples cannot establish worst-case timing. Correlated gaps do not establish a cause. The original failed repeatability session is preserved. No contract or VM/host setting is changed by this study.</p><pre>{esc(state.get('error',''))}</pre><p>Complete details: <a href="report.json">report.json</a>.</p></html>'''
    (directory/'report.html').write_text(content,encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds',type=int,choices=range(1,5),default=4)
    parser.add_argument('--host-condition',required=True)
    parser.add_argument('--target',default='192.168.209.128')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--key',type=Path,default=Path.home()/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts',type=Path,default=Path.home()/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    args=parser.parse_args()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory=ROOT/'artifacts'/('timing-study-'+stamp);directory.mkdir()
    state={'state':'RUNNING','acceptance':'PENDING','started_utc':datetime.now(timezone.utc).isoformat(),
           'host_condition':args.host_condition,'plan':plan(args.rounds),'sources':fingerprints(),
           'historical':historical_context(),'runs':[],'configurations':{},
           'scope':'Counterbalanced CLI collection comparison. No browser rendering load or hard real-time guarantee.'}
    write_report(directory,state)
    session=Session(args,directory);started=time.monotonic()
    powershell=session.openssh.parent/'WindowsPowerShell/v1.0/powershell.exe'
    common=['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'scripts/run-conveyor.ps1'),
            '-NoBuild','-TargetAddress',args.target,'-KeyPath',str(args.key),'-KnownHostsPath',str(args.known_hosts),'-PythonPath',sys.executable]
    print(f'Evidence: {directory}',flush=True)
    try:
        session.idle();state['initial']=session.snapshot('initial')
        for ordinal,case in enumerate(state['plan'],1):
            session.idle();before=session.snapshot(f'{ordinal:02d}-before')
            if before['free_kib']<8192: raise RuntimeError('Guest free space below 8 MiB; preserve logs before continuing')
            if fingerprints()!=state['sources']: raise RuntimeError('Sources changed; cannot continue the fixed comparison')
            run_id=f'timing-{stamp}-{ordinal:02d}'
            row={**case,'run_id':run_id,'before':before,'acceptance':'PENDING'};state['runs'].append(row);write_report(directory,state)
            print(f"START {ordinal}/{len(state['plan'])} {case['case']} {case['collection']} {run_id}",flush=True)
            command=[str(powershell),*common,'-RunId',run_id,'-Hook',case['hook'],'-Profile','hardened','-RearmAtMs',str(case['rearm_ms'])]
            if case['collection']=='live-preview': command.append('-LiveEvidence')
            wall=time.monotonic()
            with (directory/f'{ordinal:02d}-collector.log').open('wb') as log:
                result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=log,timeout=110,**session.flags)
            run=ROOT/'artifacts'/run_id
            report=json.loads((run/'report.json').read_text(encoding='utf-8-sig'))
            config=json.loads((run/'config.json').read_text(encoding='utf-8-sig'))
            transfer=json.loads((run/'transport.json').read_text(encoding='utf-8-sig'))
            if transfer.get('complete') is not True: raise RuntimeError('Final evidence transfer incomplete')
            manifest=json.loads((run/'manifest.json').read_text(encoding='utf-8-sig'))
            validate_run(case,config,manifest,state['sources'])
            reference=state['configurations'].setdefault(case['case'],config)
            if config!=reference: raise RuntimeError('Configuration changed between matched runs')
            events=[json.loads(line) for line in (run/'events.jsonl').read_text(encoding='utf-8-sig').splitlines()]
            row.update(report=report,acceptance=assess(report),host_exit_code=result.returncode,
                       wall_seconds=round(time.monotonic()-wall,3),native_observation_ns=str(observation_ns(events,'conveyor')),
                       timing=timing_context(events),report_sha256=hashlib.sha256((run/'report.json').read_bytes()).hexdigest())
            write_report(directory,state)
            receipt=session.retire(run_id);row['retained_bytes']=sum(v['bytes'] for v in receipt['files'].values())
            row['after']=session.snapshot(f'{ordinal:02d}-after')
            session.idle()
            print(f"RESULT {ordinal}: {row['acceptance']} native={report['verdict']} controller={report['metrics'].get('controller_max_gap_ns')} plant={report['metrics'].get('plant_max_gap_ns')}",flush=True)
            write_report(directory,state)
        state['sources_unchanged']=fingerprints()==state['sources']
        original=ROOT/state['historical']['file']
        state['historical_unchanged']=hashlib.sha256(original.read_bytes()).hexdigest()==state['historical']['sha256']
        if not state['sources_unchanged'] or not state['historical_unchanged']: raise RuntimeError('Source/historical provenance changed')
        state['final']=session.snapshot('final');state['state']='COMPLETE'
        state['acceptance']='PASS' if all(r['acceptance']=='PASS' for r in state['runs']) else 'FAIL'
    except (Exception,KeyboardInterrupt):
        state['state']='INTERRUPTED';state['acceptance']='FAIL';state['error']=traceback.format_exc()
    finally:
        state['finished_utc']=datetime.now(timezone.utc).isoformat();state['wall_seconds']=round(time.monotonic()-started,3)
        state['native_observation_ns']=str(sum(int(r.get('native_observation_ns','0')) for r in state['runs']))
        write_report(directory,state)
        print(f"{state['state']} / {state['acceptance']}: {directory}",flush=True)
    return 0 if state['acceptance']=='PASS' else 1


if __name__=='__main__': raise SystemExit(main())
