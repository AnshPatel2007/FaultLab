"""Launch an owned workbench and exercise both fixtures through HTTP against QNX."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from urllib import request, error
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=18765)
    parser.add_argument('--target',default='192.168.209.128')
    args=parser.parse_args()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory=ROOT/'artifacts'/('workbench-service-'+stamp);directory.mkdir()
    base=f'http://127.0.0.1:{args.port}'
    checks=[];runs={};server=None;log=None;token=''
    flags={'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    def api(path,body=None,expected=200,raw=False):
        headers={} if body is None else {'Origin':base,'Content-Type':'application/json','X-FaultLab-Token':token}
        req=request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
        try:
            with request.urlopen(req,timeout=15) as response: status,data=response.status,response.read()
        except error.HTTPError as failed: status,data=failed.code,failed.read()
        assert status==expected,(path,status,data[:500])
        return data if raw else json.loads(data)
    def check(name,condition=True,**details):
        checks.append(dict(name=name,verdict='PASS' if condition else 'FAIL',**details))
        print(f"{checks[-1]['verdict']}: {name}",flush=True)
        if not condition: raise AssertionError((name,details))
    def stop_server():
        nonlocal server,log
        if server is not None:
            server.terminate();server.wait(timeout=10);server=None
        if log is not None: log.close();log=None
    def start_server(label):
        nonlocal server,log,token
        log=(directory/(label+'-server.log')).open('ab')
        server=subprocess.Popen([sys.executable,'-u',str(ROOT/'host/workbench.py'),'--port',str(args.port),'--target',args.target],
                                stdout=log,stderr=log,cwd=ROOT,**flags)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if server.poll() is not None: raise AssertionError('Owned workbench did not start; inspect server log (another owner may already be running).')
            try:
                health=api('/api/health');token=health['session_token']
                if api('/api/target')['state']=='connected': return
            except OSError: pass
            time.sleep(.15)
        raise AssertionError('Workbench/target readiness timeout')
    def await_ready():
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            if api('/api/target')['state']=='connected':return
            time.sleep(.2)
        raise AssertionError('Target did not return to connected state')
    def finish(run_id,expected='PASS',service=True):
        deadline=time.monotonic()+100;saw_live=False
        while time.monotonic()<deadline:
            d=api(f'/api/runs/{run_id}')
            assert d['fixture']==('ipc-service-v1' if service else 'conveyor'),d
            if d['recoverable']: raise AssertionError((run_id,d['error']))
            if d['mode']=='live':
                saw_live=True;assert d['report'] is None
                if service:
                    assert not d['controls_available']
                    page=api(f'/api/runs/{run_id}/events')
                    if page['mode']=='live': assert page['events']==[]
                    else: assert api(f'/api/runs/{run_id}')['mode']=='replay'
            else:
                assert d['report']['verdict']==expected,(run_id,d['report'])
                return d,saw_live
            time.sleep(.15)
        raise AssertionError('Native run did not complete')
    try:
        start_server('initial')
        assert api('/',raw=True).startswith(b'<!doctype html>')
        assert b'FaultLabService' in api('/service-model.js',raw=True)
        check('fixture_catalog',[f['id'] for f in api('/api/fixtures')]==['conveyor','ipc-service-v1'])
        for body in [{'fixture':'ipc-service-v1','iterations':0},{'fixture':'ipc-service-v1','iterations':21},
                     {'fixture':'ipc-service-v1','iterations':True},{'fixture':'ipc-service-v1','profile':'baseline'}]:
            api('/api/runs',body,400)
        check('service_request_validation')
        for iterations in [5,20]:
            await_ready()
            run_id=api('/api/runs',{'fixture':'ipc-service-v1','iterations':iterations},202)['run_id'];runs[f'service_{iterations}']=run_id
            api('/api/runs',{'scenario':'normal','profile':'hardened'},409)
            for action in ['rearm','abort']: api(f'/api/runs/{run_id}/{action}',{},409)
            detail,saw_live=finish(run_id)
            check(f'service_{iterations}_native',saw_live and detail['report']['metrics']['case_count']==5*iterations,
                  run_id=run_id,contracts=len(detail['report']['checks']))
            page=api(f'/api/runs/{run_id}/events');records=page['events']
            assert len(records)==5*iterations+3
            assert [e['receive_sequence'] for e in records]==list(range(1,len(records)+1))
            assert api(f'/api/runs/{run_id}/events?after=2')['events']==records[2:]
            raw=api(f'/api/runs/{run_id}/events.jsonl',raw=True)
            assert raw==(ROOT/'artifacts'/run_id/'events.jsonl').read_bytes()
            assert 'receive_sequence' not in json.loads(raw.decode('utf-8-sig').splitlines()[0])
            for suffix in ['report.html','junit.xml']:
                data=api(f'/api/runs/{run_id}/{suffix}',raw=True);(directory/f'service-{iterations}-{suffix}').write_bytes(data)
                if suffix=='junit.xml':
                    xml=ET.fromstring(data);assert xml.get('errors')==xml.get('failures')=='0'
                    assert all(e.get('classname')=='qnx.ipc_service' for e in xml.findall('testcase'))
                else:
                    assert b'run-service.ps1' in data and b'reply_blocked_timeout' in data and b'conveyor is a software' not in data
            check(f'service_{iterations}_evidence_exports')
        api('/api/compare?first='+runs['service_5']+'&second='+runs['service_20'],expected=400)
        check('service_excluded_from_stall_comparison')
        # Reconnect after terminating only this test's host server. Its script is
        # already launched and the native parent owns the finite guest deadline.
        await_ready();run_id=api('/api/runs',{'fixture':'ipc-service-v1','iterations':20},202)['run_id'];runs['restart']=run_id
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if (ROOT/'artifacts'/run_id/'config.json').exists():break
            time.sleep(.05)
        else: raise AssertionError('No service configuration before restart test')
        stop_server()
        deadline=time.monotonic()+15
        while time.monotonic()<deadline and not (ROOT/'artifacts'/run_id/'report.json').exists():time.sleep(.1)
        assert (ROOT/'artifacts'/run_id/'report.json').exists(),'Background host retrieval did not finish'
        start_server('restarted')
        health=api('/api/health');assert run_id in health['recoverable_runs']
        d=api(f'/api/runs/{run_id}');assert d['fixture']=='ipc-service-v1' and d['recoverable']
        api('/api/runs',{'scenario':'normal','profile':'hardened'},409)
        api(f'/api/runs/{run_id}/fetch',{},202);finish(run_id)
        check('host_restart_service_fetch',run_id=run_id)
        # Retained incomplete native evidence must keep its original semantics.
        saved=[r for r in api('/api/runs') if r['fixture']=='ipc-service-v1' and r['run_id'].startswith('service-held-')]
        if saved:
            saved_id=saved[0]['run_id'];d=api(f'/api/runs/{saved_id}')
            assert d['report']['verdict']=='INCONCLUSIVE' and not d['controls_available']
            xml=ET.fromstring(api(f'/api/runs/{saved_id}/junit.xml',raw=True));assert int(xml.get('errors'))>0
            check('saved_incomplete_service_stays_inconclusive',run_id=saved_id)
        await_ready()
        run_id=api('/api/runs',{'fixture':'conveyor','scenario':'stall-after','profile':'hardened'},202)['run_id'];runs['conveyor']=run_id
        api('/api/runs',{'fixture':'ipc-service-v1','iterations':1},409)
        detail,saw_live=finish(run_id,service=False)
        check('conveyor_api_regression',saw_live and detail['report']['verdict']=='PASS',run_id=run_id,metrics=detail['report']['metrics'])
        history=api('/api/runs');assert all(any(r['run_id']==v for r in history) for v in runs.values())
        assert api('/api/health')['active_run'] is None
        check('mixed_history_and_idle_target')
    except Exception:
        checks.append(dict(name='integration',verdict='FAIL',detail=traceback.format_exc()));print(traceback.format_exc(),flush=True)
    finally:
        # Wait for any requested finite run to complete before stopping our host.
        if server is not None and server.poll() is None:
            try:
                deadline=time.monotonic()+55
                while api('/api/health')['active_run'] and time.monotonic()<deadline:time.sleep(.3)
            except OSError: pass
        stop_server()
        result=dict(schema_version=1,runs=runs,checks=checks,verdict='PASS' if checks and all(c['verdict']=='PASS' for c in checks) else 'FAIL')
        (directory/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
        print(f"{result['verdict']}: {directory}",flush=True)
    return 0 if result['verdict']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
