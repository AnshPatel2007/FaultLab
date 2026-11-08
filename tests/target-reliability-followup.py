"""Finish only an interrupted matrix cycle in a separate evidence record.

The parent report is never rewritten or relabeled complete. Time between
sessions is not counted as test runtime.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from reliability import Session, aggregate, matrix, save, sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parent', type=Path)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--target', default='192.168.209.128')
    parser.add_argument('--key', type=Path, default=Path.home()/'.ssh/faultlab_qnx_ed25519')
    parser.add_argument('--known-hosts', type=Path, default=Path.home()/'QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident')
    args = parser.parse_args()
    parent_path = args.parent/'report.json'
    parent_bytes = parent_path.read_bytes()
    parent = json.loads(parent_bytes)
    if parent['state'] != 'INTERRUPTED' or not parent['runs']:
        parser.error('Parent must contain an interrupted partial matrix cycle')
    cycle = parent['runs'][-1]['cycle']
    existing = [r for r in parent['runs'] if r['cycle'] == cycle]
    cases = matrix()
    if (len(existing) >= len(cases) or [r['case'] for r in existing] != [c['name'] for c in cases[:len(existing)]] or
            any(r['acceptance'] not in {'PASS', 'FAIL'} for r in existing)):
        parser.error('Cannot infer an unambiguous completed prefix; inspect parent evidence')
    changed = [s['file'] for s in parent['sources'] if hashlib.sha256((ROOT/s['file']).read_bytes()).hexdigest() != s['sha256']]
    # Only the recorded HTTP error-diagnostics update is allowed between these sessions.
    if set(changed) - {'host/reliability.py'}:
        parser.error('Production sources or native binaries changed; start a distinct validation instead')
    directory = ROOT/'artifacts'/('reliability-followup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    directory.mkdir()
    state = {'schema_version': 1, 'state': 'RUNNING', 'acceptance': 'PENDING', 'runs': [], 'errors': [],
             'started_utc': datetime.now(timezone.utc).isoformat(), 'parent': args.parent.name,
             'parent_sha256': hashlib.sha256(parent_bytes).hexdigest(), 'changed_sources_since_parent': changed,
             'scope': 'Separate follow-up for remaining cases; parent stays interrupted/FAIL and the gap is not runtime',
             'sources': sources(), 'matrix': cases[len(existing):]}
    session, started = Session(args, directory), time.monotonic()
    print(f'Evidence: {directory}', flush=True)
    try:
        session.idle()
        state['initial'] = session.snapshot('initial')
        for case in state['matrix']:
            session.run(case, cycle, state)
            state['groups'] = aggregate(state['runs'])
            save(directory/'report.json', state)
        state['sources_unchanged'] = sources() == state['sources']
        if not state['sources_unchanged'] or parent_path.read_bytes() != parent_bytes:
            raise RuntimeError('Source/parent provenance changed during follow-up')
        state['final'] = session.snapshot('final')
        state['state'] = 'COMPLETE'
    except (Exception, KeyboardInterrupt):
        state['state'] = 'INTERRUPTED'
        state['errors'].append(traceback.format_exc())
        print(state['errors'][-1], flush=True)
    finally:
        state['finished_utc'] = datetime.now(timezone.utc).isoformat()
        state['elapsed_wall_seconds'] = round(time.monotonic()-started, 3)
        state['native_observation_ns'] = str(sum(int(r.get('native_observation_ns', '0')) for r in state['runs']))
        state['groups'] = aggregate(state['runs'])
        state['acceptance'] = 'PASS' if state['state'] == 'COMPLETE' and all(r['acceptance'] == 'PASS' for r in state['runs']) else 'FAIL'
        save(directory/'report.json', state)
        print(f"{state['acceptance']}: {directory}", flush=True)
    return 0 if state['acceptance'] == 'PASS' else 1


if __name__ == '__main__': raise SystemExit(main())
