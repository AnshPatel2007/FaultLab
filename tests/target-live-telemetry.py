"""Capture live host polling during one finite QNX run; no browser rendering claim."""
import argparse
from datetime import datetime, timezone
import json
import hashlib
from pathlib import Path
import sys
import time
import traceback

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
    directory = ROOT/'artifacts'/('live-telemetry-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    directory.mkdir()
    result = {'state':'RUNNING', 'scope':'One finite no-fault run; capture actual API batch arrival and lifecycle, not visual or repeatability approval', 'polls':[]}
    result['sources']={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('host/workbench.py','ui/app.js','ui/model.js','tests/target-live-telemetry.py')}
    session = Session(args, directory)
    print(f'Evidence: {directory}', flush=True)
    try:
        session.idle()
        result['initial'] = session.snapshot('initial')
        if result['initial']['free_kib'] < 8192:
            raise RuntimeError('Less than 8 MiB free; retain completed evidence before another run')
        run = session.api('/api/runs', {'fixture':'conveyor','scenario':'normal','profile':'hardened','scheduled_rearm':False})
        result['run_id'] = run['run_id']
        cursor, events, mode = 0, [], None
        started = time.monotonic()
        while time.monotonic()-started < 70:
            poll_started = time.monotonic()
            detail = session.api('/api/runs/'+run['run_id'])
            detail_at = time.monotonic()-started
            if detail['mode'] != mode:
                cursor, events, mode = 0, [], detail['mode']
            received, page_age = 0, None
            while True:
                page = session.api(f"/api/runs/{run['run_id']}/events?after={cursor}")
                if page.get('mode') != mode:
                    break
                events.extend(page['events'])
                page_age=page.get('telemetry_age_seconds')
                received += len(page['events'])
                cursor = page['after']
                if not page['more']:
                    break
            begin = next((int(e['time_ns']) for e in events if e.get('event')=='run_start'), None)
            last = max((int(e['time_ns']) for e in events if e.get('event')=='plant_state'), default=None)
            result['polls'].append({'detail_at_seconds':round(detail_at,4),'events_at_seconds':round(time.monotonic()-started,4),
                'mode':mode,'host_state':detail['state'],'guest_state':detail.get('status',{}).get('state'),
                'telemetry_age_seconds':detail.get('telemetry_age_seconds'),'received':received,'event_count':len(events),
                'event_page_age_seconds':page_age,'request_seconds':round(time.monotonic()-poll_started,4),
                'latest_plant_ms':(last-begin)/1e6 if last is not None and begin is not None else None,
                'measurement_end_received':any(e.get('event')=='measurement_end' for e in events)})
            save(directory/'report.json', result)
            if detail['mode'] != 'live':
                result['native_verdict'] = (detail.get('report') or {}).get('verdict')
                if detail.get('recoverable'):
                    raise RuntimeError('Run needs evidence retrieval; do not launch another')
                result['final'] = session.snapshot('final')
                result['state'] = 'COMPLETE'
                break
            time.sleep(max(0, 1-(time.monotonic()-poll_started)))
        else:
            raise RuntimeError('Host collection did not finish inside the observation window')
    except Exception:
        result['state']='ERROR'
        result['error']=traceback.format_exc()
    finally:
        save(directory/'report.json', result)
        print(json.dumps({k:v for k,v in result.items() if k!='polls'}), flush=True)
    return 0 if result['state']=='COMPLETE' else 1


if __name__ == '__main__':
    raise SystemExit(main())
