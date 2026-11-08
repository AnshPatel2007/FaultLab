"""Join bounded kernel diagnostics to exact application events, not timing qualification."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import re

LINE = re.compile(r'^cycles:0x([0-9a-fA-F]+) CPU:(\d+)\s+(\w+)\s*:\s*(\S+)(.*)$')
MARKER = re.compile(r'FL1\|([a-z0-9]+)\|(\d+)\|(\d+)\|(\d+)\|([a-z_]+)\|(\d+)\|(\d+)')
SCOPE = ('Diagnostic build with tracing overhead. Correlation checks evidence identity and '
         'observed thread states. It is not uninstrumented timing qualification or a worst-case bound.')


def parse(text):
    frequency = re.search(r'TRACE_CYCLES_PER_SEC::\s*(\d+)', text)
    if not frequency or int(frequency[1]) <= 0:
        raise ValueError('Missing trace cycle frequency')
    records, markers, upper, last_cycles, buffers = [], [], {}, {}, {}
    for number, line in enumerate(text.splitlines(), 1):
        found = LINE.match(line)
        if not found:
            if 'FL1|' in line: raise ValueError('Unrecognized marker record format')
            continue
        cycles, cpu, kind, event, rest = found.groups()
        cpu, low = int(cpu), int(cycles,16)
        if kind == 'CONTROL' and event == 'TIME':
            high = re.search(r'msb:0x([0-9a-fA-F]+)',rest)
            if not high: raise ValueError('Missing upper trace clock word')
            upper[cpu] = int(high[1],16)
        if cpu not in upper: raise ValueError('Trace event lacks CPU clock anchor')
        full_cycles = (upper[cpu]<<32) | low if low <= 0xffffffff else low
        if full_cycles < last_cycles.get(cpu,0): raise ValueError('Trace clock moved backwards on a CPU')
        last_cycles[cpu] = full_cycles
        if kind == 'CONTROL' and event == 'BUFFER':
            seq = re.search(r'sequence = (\d+)',rest)
            if not seq: raise ValueError('Missing buffer sequence')
            sequence = int(seq[1])
            if cpu in buffers and sequence != buffers[cpu]+1: raise ValueError('Missing or repeated trace buffer')
            buffers[cpu] = sequence
        record = dict(cycles=full_cycles, cpu=cpu, kind=kind,
                      event=event, line=number, raw=line)
        records.append(record)
        marker = MARKER.search(line) if kind == 'USREVENT' and event == 'EVENT:777' else None
        if 'FL1|' in line and not marker: raise ValueError('Malformed application marker')
        if marker:
            role, generation, sequence, ns, name, pid, token = marker.groups()
            markers.append(dict(record, role=role, generation=int(generation), sequence=int(sequence),
                time_ns=ns, name=name, pid=int(pid), token=int(token)))
    if not records: raise ValueError('No decoded events')
    return int(frequency[1]), records, markers


def correlate(config, status, events, text, capture, trace_bytes, run_id):
    checks, timeline, thread_rows = [], [], []
    def check(name, ok, detail):
        checks.append(dict(name=name, verdict='PASS' if ok else 'INCONCLUSIVE', detail=detail))
    check('diagnostic_configuration', config.get('diagnostic_trace') is True and
          config.get('profile') == 'hardened' and config.get('hook') in ('before','after'),
          'Separate diagnostic build; hardened before/after scenarios only.')
    check('bounded_capture', capture.get('diagnostic_only') is True and
          capture.get('logger_exit_code') == 0 and capture.get('forced_cleanup') is False and
          capture.get('seconds_limit') == 3 and capture.get('bytes_limit') == 1048576 and
          0 < trace_bytes < 1048576, 'Logger completed normally below the 1 MiB cap; 3-second limit.')
    check('trace_run_identity', bool(re.search(
        r'TRACE_FILE_NAME::\s*/data/home/root/faultlab/runs/' + re.escape(run_id) + r'/diagnostic\.kev\s*$',
        text,re.M)) and bool(events) and all(e.get('run_id') == run_id for e in events),
        'Trace header and every application event identify the same run.')
    frequency, records, markers = parse(text)
    index = {}
    for event in events:
        key = (event['role'],event['generation'],event['sequence'])
        if key in index: raise ValueError('Duplicate application identity')
        index[key] = event
    seen, identities_ok = set(), bool(markers)
    for marker in markers:
        key = (marker['role'],marker['generation'],marker['sequence'])
        event = index.get(key)
        ready = [e for e in events if e['role'] == marker['role'] and
                 e['generation'] == marker['generation'] and e['event'] == 'ready']
        pid = status.get('runner_pid') if marker['role'] == 'runner' else int(ready[0]['a']) if len(ready) == 1 else None
        identities_ok &= (key not in seen and event is not None and
            event['time_ns'] == marker['time_ns'] and event['event'] == marker['name'] and
            marker['pid'] == pid and marker['token'] > 0)
        seen.add(key)
    check('exact_marker_join', identities_ok and len({m['token'] for m in markers}) == 1,
          'All markers match role, generation, sequence, monotonic timestamp, event and owned PID; one nonzero token.')
    hook_name = 'hook_before' if config.get('hook') == 'before' else 'hook_after'
    required = [('runner','fault_requested'),('sensor',hook_name),('controller','fault_detected'),
                ('plant','brake_applied'),('plant','stationary')]
    selected = []
    for role, name in required:
        matches = [m for m in markers if m['role'] == role and m['name'] == name]
        check('marker_'+name,len(matches)==1,'Exactly one captured '+role+' / '+name)
        if len(matches)==1: selected.append(matches[0])
    if len(selected)==len(required):
        origin = selected[0]
        for marker in selected:
            app_ns = int(marker['time_ns'])-int(origin['time_ns'])
            trace_ns = (marker['cycles']-origin['cycles'])*1_000_000_000//frequency
            timeline.append(dict(event=marker['name'],role=marker['role'],pid=marker['pid'],
                sequence=marker['sequence'],generation=marker['generation'],cpu=marker['cpu'],
                application_delta_ns=str(app_ns),trace_delta_ns=str(trace_ns),
                delta_difference_ns=str(trace_ns-app_ns),trace_line=marker['line'],trace_cycles=str(marker['cycles'])))
        check('ordered_response',all(int(timeline[i]['application_delta_ns'])<=int(timeline[i+1]['application_delta_ns'])
              and int(timeline[i]['trace_delta_ns'])<=int(timeline[i+1]['trace_delta_ns'])
              for i in range(len(timeline)-1)), 'Fault request, sensor boundary, detection, brake and stationary are ordered.')
        check('clock_delta_agreement',all(abs(int(r['delta_difference_ns']))<=1_000_000 for r in timeline),
              'Relative trace/application intervals agree within a diagnostic 1 ms tolerance, not a timing contract.')
        controller = selected[2]
        expected = 'THSEND' if config.get('hook')=='before' else 'THREPLY'
        blocking = [r for r in records if r['kind']=='THREAD' and r['event'] in ('THSEND','THREPLY','THRECEIVE') and
                    re.search(r'\bpid:'+str(controller['pid'])+r'\s+tid:1\b',r['raw']) and
                    origin['cycles']<=r['cycles']<=controller['cycles']]
        last_block = max(blocking,key=lambda r:r['cycles']) if blocking else None
        hook = selected[1]
        boundary_ok = last_block is not None and (last_block['cycles'] >= hook['cycles'] if config['hook']=='before'
                                                  else last_block['cycles'] <= hook['cycles'])
        detection = index[(controller['role'],controller['generation'],controller['sequence'])]
        check('controller_blocking_state',boundary_ok and last_block['event']==expected and
              int(detection['a'])==1 and int(detection['b'])==260,
              f'Last observed controller PID {controller["pid"]}, TID 1 IPC block is {expected}, on the correct side of the sensor hook, before timeout detection.')
        owned = {m['pid']:m['role'] for m in selected}
        for record in records:
            pid_match = re.search(r'\bpid:(\d+)\s+tid:(\d+)\b',record['raw'])
            if (record['kind']=='THREAD' and pid_match and int(pid_match[1]) in owned and
                    origin['cycles']<=record['cycles']<=selected[-1]['cycles']):
                thread_rows.append(dict(role=owned[int(pid_match[1])],pid=int(pid_match[1]),tid=int(pid_match[2]),
                    state=record['event'],cpu=record['cpu'],trace_line=record['line'],
                    trace_delta_ns=str((record['cycles']-origin['cycles'])*1_000_000_000//frequency)))
    verdict = 'PASS' if checks and all(c['verdict']=='PASS' for c in checks) else 'INCONCLUSIVE'
    span = (max(r['cycles'] for r in records)-min(r['cycles'] for r in records))*1_000_000_000//frequency
    return dict(schema_version=1,run_id=run_id,diagnostic_only=True,scope=SCOPE,verdict=verdict,checks=checks,
        captured_span_ns=str(span),trace_bytes=trace_bytes,
        cycle_frequency=str(frequency),marker_count=len(markers),decoded_events=len(records),timeline=timeline,
        thread_events=thread_rows,thread_state_counts=dict(Counter(r['state'] for r in thread_rows)))


def render(report):
    esc = lambda value: html.escape(str(value))
    row = lambda values: '<tr>'+''.join('<td>'+esc(v)+'</td>' for v in values)+'</tr>'
    rows = ''.join(row((r['event'],r['role'],r['pid'],f"{int(r['application_delta_ns'])/1e6:.3f}",
        f"{int(r['trace_delta_ns'])/1e6:.3f}",r['trace_line'])) for r in report.get('timeline',[]))
    states = ''.join(row((f"{int(r['trace_delta_ns'])/1e6:.3f}",r['role'],r['pid'],r['tid'],r['state'],r['cpu'],r['trace_line']))
        for r in report.get('thread_events',[]))
    checks = ''.join(f"<li><b>{esc(c['verdict'])}</b> {esc(c['name'])}: {esc(c['detail'])}</li>" for c in report['checks'])
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>FaultLab kernel diagnostic</title><style>body{{font:16px system-ui;max-width:1100px;margin:40px auto;padding:0 24px;background:#f2f5ef;color:#213e32}}
table{{border-collapse:collapse;width:100%;background:white;margin:24px 0}}td,th{{padding:10px;border-bottom:1px solid #d4ddd4;text-align:left}}p{{line-height:1.6}}li{{margin:12px 0}}small{{overflow-wrap:anywhere}}</style>
<h1>Kernel trace / {esc(report['verdict'])}</h1><small>{esc(report.get('run_id',''))}</small><p>{esc(SCOPE)}</p>
<p>Two clocks, joined by exact event identity. Times are milliseconds after the fault-request marker. Kernel rows show observed thread states, not parcel positions.</p>
<table><tr><th>Application event</th><th>Process</th><th>PID</th><th>Application ms</th><th>Trace ms</th><th>Decoded line</th></tr>{rows}</table>
<h2>Evidence checks</h2><ul>{checks}</ul><p><a href="diagnostic.txt">Decoded kernel trace</a> · <a href="trace-report.json">Correlation JSON</a> · <a href="report.json">Application contract report</a></p>
<details><summary>Owned thread states from fault request through stationary</summary><table><tr><th>Trace ms</th><th>Process</th><th>PID</th><th>TID</th><th>State</th><th>CPU</th><th>Line</th></tr>{states}</table></details></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    directory = parser.parse_args().directory
    try:
        read = lambda name: json.loads((directory/name).read_text(encoding='utf-8-sig'))
        report = correlate(read('config.json'),read('status.json'),
            [json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()],
            (directory/'diagnostic.txt').read_text(encoding='utf-8-sig'),read('trace.json'),
            (directory/'diagnostic.kev').stat().st_size,directory.name)
        from evaluate import evaluate_directory
        application = evaluate_directory(directory)
        report['application_verdict'] = application['verdict']
        report['checks'].append(dict(name='application_evidence',verdict='PASS' if application['verdict']=='PASS' else 'INCONCLUSIVE',
            detail='Instrumented application contract result: '+application['verdict']))
        if application['verdict']!='PASS': report['verdict']='INCONCLUSIVE'
        report['sha256'] = {name:hashlib.sha256((directory/name).read_bytes()).hexdigest() for name in
            ('diagnostic.kev','diagnostic.txt','trace.json','config.json','status.json','events.jsonl')}
        report['analysis_sources'] = {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()
            for name in ('trace_correlate.py','evaluate.py','contracts.py')}
    except (OSError,ValueError,KeyError,TypeError,UnicodeError) as error:
        report = dict(schema_version=1,run_id=directory.name,verdict='INCONCLUSIVE',diagnostic_only=True,scope=SCOPE,
            checks=[dict(name='trace_evidence',verdict='INCONCLUSIVE',detail=str(error))])
    (directory/'trace-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    (directory/'trace-report.html').write_text(render(report),encoding='utf-8')
    print('Kernel correlation: '+report['verdict'])
    return 0 if report['verdict']=='PASS' else 2


if __name__=='__main__': raise SystemExit(main())
