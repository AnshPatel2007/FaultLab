"""Build a local review packet from verified source and selected native evidence.

This never launches a target experiment, removes evidence, or publishes anything.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

from evaluate import evaluate_directory
from package_source import collect, package, verify as verify_source
from reporting import html_report, junit_report
from reliability_report import render as render_qualification
from trace_correlate import correlate, render as render_trace

ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r'[A-Za-z0-9_-]{1,80}\Z')
CORE = ('config.json','status.json','events.jsonl','report.json','manifest.json')
TRACE = ('trace.json','trace-report.json','diagnostic.kev','diagnostic.txt')
MANIFEST = 'REVIEW_MANIFEST.json'


def digest(data): return hashlib.sha256(data).hexdigest()
def encode(value): return (json.dumps(value,indent=2)+'\n').encode('utf-8')
def decode(data): return json.loads(data.decode('utf-8-sig'))


def safe_read(root, relative):
    root = Path(root).resolve()
    parts = PurePosixPath(relative).parts
    if not parts or any(p in ('.','..') or ':' in p or '\\' in p for p in parts) or relative.startswith('/'):
        raise ValueError('Unsafe relative path')
    path = root
    for part in parts:
        path = path/part
        if path.is_symlink() or path.is_junction(): raise ValueError('Links are not accepted in review evidence')
    if not path.resolve().is_relative_to(root) or not path.is_file() or path.stat().st_size>32*1024*1024:
        raise ValueError('Missing or oversized evidence: '+relative)
    return path.read_bytes()


def check_expected(spec, config, report):
    for key in ('profile','hook','fixture','rearm_ms','diagnostic_trace','validation_fixture'):
        if key in spec and config.get(key)!=spec[key]: raise ValueError('Run configuration differs: '+key)
    failures = sorted(c['name'] for c in report['checks'] if c['verdict']=='FAIL')
    # A featured INCONCLUSIVE run is accepted only when it is exactly the declared testbed attribution.
    inconclusive = sorted(c['name'] for c in report['checks'] if c['verdict']=='INCONCLUSIVE')
    attributed = sorted(c['name'] for c in report['checks'] if c['verdict']=='INCONCLUSIVE' and c.get('attribution')=='testbed')
    if (report['verdict']!=spec['expected_verdict'] or failures!=sorted(spec['expected_failures']) or
        inconclusive!=attributed or attributed!=sorted(spec.get('expected_testbed_attributed',[]))):
        raise ValueError('Unexpected or incomplete demonstration result: '+spec['run_id'])


def matched_pair(first, second):
    configs, manifests = [v['config'] for v in (first,second)], [v['manifest'] for v in (first,second)]
    normalized = [{k:v for k,v in c.items() if k!='profile'} for c in configs]
    binaries = [sorted(m.get('binaries',[]),key=lambda b:b['file']) for m in manifests]
    conveyor={'faultlab_'+name for name in ('runner','sensor','controller','plant','load')}
    deployed={b['file'] for b in binaries[0]}
    if (normalized[0]!=normalized[1] or {c.get('profile') for c in configs}!={'baseline','hardened'} or
        configs[0].get('hook')!='after' or any(c.get('diagnostic_trace') for c in configs) or
        deployed not in (conveyor, conveyor|{'faultlab_probe'}) or len(binaries[0])!=len(deployed) or
        any(not re.fullmatch(r'[0-9a-f]{64}',b.get('sha256','')) for b in binaries[0]) or binaries[0]!=binaries[1]):
        raise ValueError('The demonstration pair is not a matched uninstrumented comparison')


def snapshot_run(root, spec):
    rid = spec['run_id']
    if not ID.fullmatch(rid): raise ValueError('Invalid run ID')
    relative = 'artifacts/'+rid+'/'
    names = list(CORE)
    if (root/relative/'transport.json').exists(): names.append('transport.json')
    if spec.get('diagnostic_trace'): names.extend(TRACE)
    files = {name:safe_read(root,relative+name) for name in names}
    config, saved, manifest = [decode(files[name]) for name in ('config.json','report.json','manifest.json')]
    if manifest.get('run_id')!=rid: raise ValueError('Wrong deployment manifest identity')
    current = evaluate_directory(root/relative)
    check_expected(spec,config,saved);check_expected(spec,config,current)
    events = [json.loads(line) for line in files['events.jsonl'].decode('utf-8-sig').splitlines() if line.strip()]
    if not events or any(e.get('run_id')!=rid for e in events): raise ValueError('Wrong native run identity')
    # Evaluation reads the original directory. Reject evidence changed while taking its snapshot.
    if any(safe_read(root,relative+name)!=data for name,data in files.items()):
        raise ValueError('Evidence changed during packaging')
    trace_result = None
    if spec.get('diagnostic_trace'):
        prior = decode(files['trace-report.json'])
        trace_result = correlate(config,decode(files['status.json']),events,files['diagnostic.txt'].decode('utf-8-sig'),
                                 decode(files['trace.json']),len(files['diagnostic.kev']),rid)
        if prior.get('verdict')!='PASS' or trace_result['verdict']!='PASS': raise ValueError('Kernel correlation does not pass')
        required = {'diagnostic.kev','diagnostic.txt','trace.json','config.json','status.json','events.jsonl'}
        if set(prior.get('sha256',{}))!=required or any(prior['sha256'][name]!=digest(files[name]) for name in required):
            raise ValueError('Kernel correlation input hash mismatch')
    return dict(spec=spec,files=files,config=config,manifest=manifest,report=current,events=events,trace=trace_result)


def qualification_summary(data):
    if data.get('kind')=='faultlab-qualification':
        # host/qualify.py batch: every run must have met its own expected outcome.
        runs=data['runs'];summary=data.get('summary',{})
        if (not runs or any(r.get('matches_expected') is not True for r in runs) or
            len({r['run_id'] for r in runs})!=len(runs) or summary.get('matched')!=len(runs) or summary.get('unmatched')!=0):
            raise ValueError('Qualification summary no longer supports the selected claim')
        return dict(expected_outcomes_accepted=len(runs),actual_verdicts=dict(Counter(r['verdict'] for r in runs)),
            matrix=data['matrix'],repeat=data['repeat'],
            scope='Finite session on its recorded binaries, not continuous uptime or a worst-case bound.')
    runs=data['runs'];counts=Counter(r['actual'] for r in runs)
    service_cases=sum(r['metrics'].get('case_count',0) for r in runs)
    if (data['state']!='COMPLETE' or data['acceptance']!='PASS' or len(runs)!=90 or
        any(r['acceptance']!='PASS' for r in runs) or counts!={'PASS':81,'FAIL':9} or
        len({r['run_id'] for r in runs})!=90 or not data.get('sources_unchanged') or service_cases!=900):
        raise ValueError('Qualification summary no longer supports the selected claim')
    return dict(expected_outcomes_accepted=90,actual_verdicts=dict(counts),
        elapsed_wall_seconds=data['elapsed_wall_seconds'],native_observation_ns=data['native_observation_ns'],
        service_cases=service_cases,
        scope='Historical finite session and its recorded binaries, not continuous uptime or qualification of all later revisions.')


def render_batch(data):
    """A host/qualify.py batch as a standalone page: every run with its expectation."""
    rows=''.join(f'<tr><td>{r["iteration"]}</td><td>{escape(r["name"])}</td><td><code>{escape(r["run_id"])}</code></td>'
                 f'<td>{escape(r["expected"])}</td><td class="{escape(str(r.get("verdict")))}">{escape(str(r.get("verdict")))}</td>'
                 f'<td>{"yes" if r.get("matches_expected") else "NO: "+escape("; ".join(r.get("reasons",[])))}</td></tr>'
                 for r in data['runs'])
    summary=data.get('summary',{})
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>FaultLab qualification</title>'
            f'<style>body{{font:15px/1.5 system-ui;margin:32px;color:#203b30}}td,th{{padding:4px 10px;border-bottom:1px solid #dde5dc;text-align:left}}'
            f'.PASS{{color:#116041}}.FAIL{{color:#aa332a}}.INCONCLUSIVE{{color:#94651a}}</style>'
            f'<h1>Qualification: {summary.get("matched")} of {summary.get("runs")} expected outcomes</h1>'
            f'<p>Matrix <code>{escape(str(data.get("matrix")))}</code>, repeated {escape(str(data.get("repeat")))} times on one build. '
            f'An intentionally unbounded baseline counts only when exactly its intended contract checks fail.</p>'
            f'<table><tr><th>#</th><th>Scenario</th><th>Run</th><th>Expected</th><th>Verdict</th><th>Matched</th></tr>{rows}</table></html>')


def index_page(catalog, runs, qualification):
    cards=[]
    for run in runs:
        spec=run['spec'];rid=spec['run_id'];report=run['report'];metrics=report['metrics']
        metrics_text=''
        for key,label in [('fault_to_brake_ns','Brake'),('fault_to_stationary_ns','Stationary')]:
            if metrics.get(key) is not None: metrics_text+=f'{label}: {int(metrics[key])/1e6:.3f} ms. '
        if spec.get('fixture')=='ipc-service-v1': metrics_text='Application replies and five native IPC cases; inspect individual failures.'
        trace_link=f'<a href="evidence/runs/{rid}/trace-report.html">Kernel correlation</a>' if run['trace'] else ''
        cards.append(f'<article><p class="eyebrow">{escape(spec["key"])}</p><h2>{escape(spec["title"])}</h2>'
            f'<strong class="{report["verdict"]}">{report["verdict"]}</strong><p>{escape(metrics_text)}</p>'
            f'<p><a href="evidence/runs/{rid}/report.html">Application report</a> · '
            f'<a href="evidence/runs/{rid}/events.jsonl">Original events</a> {trace_link}</p><code>{rid}</code></article>')
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>FaultLab / Ansh Patel / review packet</title><style>
body{{font:16px/1.6 system-ui;max-width:1120px;padding:32px;margin:auto;background:#f2f5ef;color:#203b30}}
h1{{font-size:42px;line-height:1.1}}h2{{font-size:21px}}.eyebrow{{font-size:12px;letter-spacing:.12em;text-transform:uppercase}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}}article{{padding:24px;background:white;border:1px solid #d6dfd5;border-radius:12px}}
a{{color:#246048}}code{{font-size:12px;overflow-wrap:anywhere}}.PASS{{color:#116041}}.FAIL{{color:#aa332a}}aside{{padding:16px;background:#e1e9df;margin:24px 0}}
</style><p class="eyebrow">Ansh Patel · solo · Developer Tooling &amp; Host Tools</p>
<h1>FaultLab for QNX</h1><p>Inject a failure. Measure the response. Keep the proof.</p>
<aside><strong>Recorded evidence. No live target is controlled by this page.</strong><br>
The plant is simulated on QNX. Deliberate FAIL results are preserved. Source, raw evidence and review instructions are included.</aside>
<p><a href="FaultLab-source.zip">Source ZIP</a> · <a href="docs/JUDGE_GUIDE.md">Reviewer guide</a> ·
<a href="docs/TESTBED.md">Testbed probe</a> · <a href="docs/DEMO_SCRIPT.md">Demo script</a> ·
<a href="verification.json">Packet checks</a></p>
<p><strong>Qualification:</strong> {qualification['expected_outcomes_accepted']} of {qualification['expected_outcomes_accepted']} expected outcomes
({', '.join(f'{count} {verdict}' for verdict, count in sorted(qualification['actual_verdicts'].items()))};
every FAIL is a deliberately unbounded baseline failing exactly its intended checks).
<a href="evidence/qualification/report.html">Read the full record</a>. The selected runs below are a subset.
<a href="evidence/history/index.html">Earlier failed and interrupted sessions</a> remain included.</p>
<div class="grid">{''.join(cards)}</div><h2>Scope</h2><p>Instrumented kernel diagnostics are separate from normal timing qualification.
The qualification applies to its own recorded binaries. Timings are observations on a 2-vCPU VMware guest, not worst-case bounds.</p>
<p>Open <a href="http://127.0.0.1:8765">the local workbench</a> for live operation or measured replay when it is running. Search by the exact IDs above.
Build/run instructions are in the source ZIP. This packet does not include the QNX SDK, VM image, keys or compiled applications.</p></html>'''


def verify_packet(path):
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist()
        if len(names)!=len(set(n.casefold() for n in names)): raise ValueError('Duplicate archive path')
        for name in names:
            p=PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name: raise ValueError('Unsafe archive path')
        manifest=decode(archive.read(MANIFEST));entries=manifest['files']
        if len(entries)!=len({e['path'] for e in entries}) or set(names)!={MANIFEST,*[e['path'] for e in entries]}:
            raise ValueError('Packet file list mismatch')
        if sum(e['bytes'] for e in entries)>128*1024*1024: raise ValueError('Oversized review packet')
        for e in entries:
            data=archive.read(e['path'])
            if len(data)!=e['bytes'] or digest(data)!=e['sha256']: raise ValueError('Packet hash mismatch: '+e['path'])
    return dict(files=len(entries),sha256=digest(Path(path).read_bytes()))


def build(root, output):
    root=Path(root).resolve();output=Path(output).resolve()
    if output.exists(): raise FileExistsError('Use a new output directory; existing packets are preserved')
    catalog=decode(safe_read(root,'docs/demo-catalog.json'))
    if len(catalog['runs'])!=len({r['run_id'] for r in catalog['runs']}): raise ValueError('Duplicate demo run')
    snapshots=[snapshot_run(root,spec) for spec in catalog['runs']]
    keyed={s['spec']['key']:s for s in snapshots};matched_pair(keyed['baseline'],keyed['hardened'])
    qid=catalog['qualification']
    if not ID.fullmatch(qid): raise ValueError('Invalid qualification ID')
    qbytes=safe_read(root,f'artifacts/{qid}/report.json');q=decode(qbytes);summary=qualification_summary(q)
    output.mkdir(parents=True,exist_ok=False)
    def write(name,data):
        dest=output/name;dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as stream: stream.write(data.encode('utf-8') if isinstance(data,str) else data)
    for s in snapshots:
        prefix='evidence/runs/'+s['spec']['run_id']+'/'
        for name,data in s['files'].items(): write(prefix+name,data)
        write(prefix+'evaluation-current.json',encode(s['report']))
        write(prefix+'report.html',html_report(s['spec']['run_id'],s['config'],s['report'],s['events'],
              'Recorded QNX 8.0.0 x86_64 VMware execution; deployment hashes in manifest.json'))
        write(prefix+'junit.xml',junit_report(s['spec']['run_id'],s['report']))
        if s['trace']: write(prefix+'trace-report.html',render_trace(decode(s['files']['trace-report.json'])))
    write('evidence/qualification/report.json',qbytes)
    write('evidence/qualification/report.html',render_batch(q) if q.get('kind')=='faultlab-qualification' else render_qualification(q))
    history=[]
    for rid in catalog['historical_context']:
        if not ID.fullmatch(rid): raise ValueError('Invalid historical ID')
        data=safe_read(root,f'artifacts/{rid}/report.json');record=decode(data)
        if record.get('acceptance')!='FAIL': raise ValueError('Historical failure context unexpectedly changed')
        write(f'evidence/history/{rid}.json',data);write(f'evidence/history/{rid}.html',render_qualification(record))
        history.append(f'<li><a href="{rid}.html">{rid}: {escape(record["state"])} / FAIL</a></li>')
    write('evidence/history/index.html','<!doctype html><html lang="en"><meta charset="utf-8"><title>Earlier results</title>'
        '<h1>Earlier failed and interrupted sessions</h1><p>These results remain unchanged. The cause of earlier timing violations remains unisolated.</p><ul>'+''.join(history)+'</ul></html>')
    # Also include the unpacked source so reviewer-guide source links work offline.
    source_files=collect(root)
    for name,data in source_files.items(): write(name,data)
    source=package(root,output/'FaultLab-source.zip');verify_source(output/'FaultLab-source.zip')
    write('FaultLab-source.zip.sha256',source['sha256']+'  FaultLab-source.zip\n')
    write('START_HERE.html',index_page(catalog,snapshots,summary))
    record=dict(schema_version=1,prepared_utc=datetime.now(timezone.utc).isoformat(),creator=catalog['creator'],
        entry_type=catalog['entry_type'],technical_packet='PASS',submission_ready=False,open_items=catalog['open_items'],
        source=source,qualification=summary,selected_runs=[dict(run_id=s['spec']['run_id'],verdict=s['report']['verdict'],
        exact_failures=s['spec']['expected_failures'],trace_verified=s['trace'] is not None) for s in snapshots],
        checks=['source archive hashes',f'{len(snapshots)} original evidence snapshots','selected runs re-evaluated',
                'exact expected failure sets','matching comparison binaries/configuration','trace identities and input hashes',
                'historical aggregate acceptance counts','failed historical sessions preserved'],
        analysis_sources={name:digest(safe_read(root,'host/'+name)) for name in
            ('prepare_submission.py','evaluate.py','service.py','contracts.py','trace_correlate.py','reporting.py')})
    write('verification.json',encode(record))
    files={p.relative_to(output).as_posix():p.read_bytes() for p in output.rglob('*') if p.is_file()}
    write(MANIFEST,encode(dict(schema_version=1,kind='faultlab-review',files=[dict(path=n,bytes=len(d),sha256=digest(d)) for n,d in sorted(files.items())])))
    files[MANIFEST]=(output/MANIFEST).read_bytes()
    archive=output.with_suffix('.zip')
    with archive.open('xb') as stream,zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as bundle:
        for name,data in sorted(files.items()): bundle.writestr(name,data)
    verified=verify_packet(archive)
    with archive.with_suffix('.zip.sha256').open('x',encoding='ascii') as checksum: checksum.write(verified['sha256']+'  '+archive.name+'\n')
    return dict(directory=str(output),archive=str(archive),**verified,submission_ready=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--verify',type=Path)
    args=parser.parse_args()
    if args.verify and args.output: parser.error('Choose output or verify')
    result=verify_packet(args.verify) if args.verify else build(ROOT,args.output or ROOT/'artifacts'/
        ('submission-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')))
    print(json.dumps(result,indent=2));return 0


if __name__=='__main__': raise SystemExit(main())
