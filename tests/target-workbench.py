"""Exercise the real loopback API against QNX. Server must already be running."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import traceback
from urllib import request, error
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    base=f'http://127.0.0.1:{args.port}'
    token=''
    def api(path,body=None,expected=200):
        headers={}
        if body is not None: headers={'Origin':base,'Content-Type':'application/json','X-FaultLab-Token':token}
        req=request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with request.urlopen(req,timeout=30) as response:
                status,data=response.status,response.read()
        except error.HTTPError as failed:
            status,data=failed.code,failed.read()
        assert status==expected,(path,status,data[:500])
        return json.loads(data)
    token=api('/api/health')['session_token']
    assert api('/api/target')['state']=='connected','QNX target must be connected'
    test_id='workbench-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory=ROOT/'artifacts'/test_id
    directory.mkdir()
    checks=[]
    runs={}
    try:
        for name,scenario,profile in [('baseline','stall-after','baseline'),('hardened','stall-after','hardened'),
                                      ('crash','sensor-crash','hardened'),('cpu','cpu-pressure','hardened'),
                                      ('abort','cpu-pressure','hardened')]:
            run_id=api('/api/runs',{'scenario':scenario,'profile':profile,'scheduled_rearm':False},202)['run_id']
            runs[name]=run_id
            print(f'START {name}: {run_id}',flush=True)
            if name=='baseline':
                api('/api/runs',{'scenario':'normal','profile':'hardened'},409)
                checks.append({'name':'overlapping_api_start_rejected','verdict':'PASS'})
                # Close the HTTP client and reconnect later; the guest remains detached.
                time.sleep(3)
            records=[]; cursor=0; saw_live=False; action_sent=False; started=time.monotonic()
            while time.monotonic()-started<100:
                detail=api(f'/api/runs/{run_id}')
                if detail['recoverable']:
                    raise AssertionError((run_id,detail['error'],(ROOT/'artifacts'/run_id/'workbench.log').read_text(errors='replace')[-2000:]))
                if detail['mode']=='live': assert detail['report'] is None, 'Live mode incorrectly exposed a final report'
                page=api(f'/api/runs/{run_id}/events?after={cursor}')
                if page['events']:
                    assert all(e['receive_sequence']>cursor for e in page['events'])
                    records.extend(page['events']);cursor=page['after']
                    if detail['mode']=='live': saw_live=True
                if not action_sent and detail['controls_available']:
                    if name=='crash' and any(e['event']=='state' and e['role']=='controller' and e['a']=='3' for e in records):
                        api(f'/api/runs/{run_id}/rearm',{});action_sent=True
                    if name=='abort' and any(e['event']=='load_sample' for e in records):
                        api(f'/api/runs/{run_id}/abort',{});action_sent=True
                if detail['mode']=='replay': break
                time.sleep(.45)
            else: raise AssertionError('Workbench run did not finish')
            assert saw_live,(name,'No incremental live evidence was seen')
            # Re-read authoritative evidence from cursor zero after final transfer.
            final_events=[]; cursor=0
            while True:
                page=api(f'/api/runs/{run_id}/events?after={cursor}')
                final_events.extend(page['events']);cursor=page['after']
                if not page['more']: break
            assert [e['receive_sequence'] for e in final_events]==list(range(1,len(final_events)+1))
            report=api(f'/api/runs/{run_id}/report')
            expected='FAIL' if name=='baseline' else 'INCONCLUSIVE' if name=='abort' else 'PASS'
            # Record actual timing failures; do not turn them into expected successes.
            check={'name':name,'run_id':run_id,'verdict':'PASS' if report['verdict']==expected else 'FAIL',
                   'expected_run_verdict':expected,'actual_run_verdict':report['verdict'],'live_events_seen':saw_live,
                   'final_event_count':len(final_events),'control_sent':action_sent}
            if name in {'crash','abort'}: assert action_sent
            if name=='crash': assert any(e['event']=='armed' and e['b']=='7' for e in final_events),'Manual rearm not observed'
            if name=='abort': assert any(e['event']=='aborted' for e in final_events)
            api(f'/api/runs/{run_id}/rearm',{},409)
            for suffix in ['report.html','junit.xml']:
                with request.urlopen(base+f'/api/runs/{run_id}/{suffix}') as response: content=response.read()
                (directory/f'{name}-{suffix}').write_bytes(content)
                if suffix=='junit.xml': ET.fromstring(content)
                else: assert b'OFFLINE REPORT' in content and b'<script' not in content
            checks.append(check)
            print(f"{check['verdict']} {name}: actual={report['verdict']}, live evidence and exports verified",flush=True)
        comparison=api('/api/compare?first='+runs['baseline']+'&second='+runs['hardened'])
        assert comparison['compatible']
        checks.append({'name':'matched_stall_comparison','verdict':'PASS'})
    except Exception as exception:
        checks.append({'name':'integration','verdict':'FAIL','detail':str(exception),'traceback':traceback.format_exc()})
        print(traceback.format_exc(),flush=True)
    result={'schema_version':1,'test_id':test_id,'runs':runs,'checks':checks,
            'verdict':'PASS' if len(checks)==7 and all(c['verdict']=='PASS' for c in checks) else 'FAIL'}
    (directory/'report.json').write_text(json.dumps(result,indent=2)+'\n')
    print(f"Workbench integration: {result['verdict']} · {directory}",flush=True)
    return 0 if result['verdict']=='PASS' else 1


if __name__=='__main__': raise SystemExit(main())
