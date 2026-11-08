"""Export a saved reliability session to a standalone, honest HTML report."""
import argparse
from html import escape
import json
from pathlib import Path


def ms(value):
    return 'Unmeasured' if value is None else f'{int(value) / 1_000_000:.3f} ms'


def render(data):
    rows = data.get('runs', [])
    completed = [r for r in rows if r.get('acceptance') in {'PASS', 'FAIL'}]
    accepted = sum(r['acceptance'] == 'PASS' for r in completed)
    service_cases = sum(r.get('metrics', {}).get('case_count', 0) for r in completed)
    final = data.get('state') == 'COMPLETE'
    verdict = (data.get('acceptance', 'PENDING') if final else
               'FAIL / INTERRUPTED' if data.get('state') == 'INTERRUPTED' else 'INCOMPLETE')
    esc = lambda value: escape(str(value), quote=True)
    groups = []
    for name, group in data.get('groups', {}).items():
        counts = group['verdicts']
        maxima = group['maxima_ns']
        groups.append('<tr>' + ''.join(f'<td>{esc(value)}</td>' for value in (
            name, group['runs'], f"{group['accepted']} / {group['runs']}",
            f"{counts.get('PASS', 0)} / {counts.get('FAIL', 0)} / {counts.get('INCONCLUSIVE', 0)}",
            ms(maxima.get('controller_max_gap_ns')), ms(maxima.get('plant_max_gap_ns')),
            ms(maxima.get('fault_to_brake_ns')), ms(maxima.get('fault_to_stationary_ns')))) + '</tr>')
    experiments = []
    for row in rows:
        details = '; '.join(f"{c['name']}: {c['verdict']}" for c in row.get('nonpassing_checks', [])) or 'No nonpassing checks recorded'
        experiments.append('<tr>' + ''.join(f'<td>{esc(value)}</td>' for value in (
            row['cycle'], row['case'], row['run_id'], row.get('actual', 'PENDING'), row['acceptance'], details)) + '</tr>')
    elapsed = float(data.get('elapsed_wall_seconds', 0))
    native = sum(int(r.get('native_observation_ns', '0')) for r in completed) / 1e9
    return f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>FaultLab reliability session</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f1;color:#20392d;font:15px/1.55 system-ui,sans-serif}}
main{{max-width:1450px;margin:auto;padding:32px}}h1{{font-size:32px;margin:8px 0}}h2{{font-size:21px}}
.eyebrow{{letter-spacing:.14em;font-size:12px;color:#526b58}}.verdict{{display:inline-block;padding:6px 14px;border:1px solid #b9896e;border-radius:6px;background:#fff1e6}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:24px 0}}
.cards div,section{{background:white;border:1px solid #dbe3d6;border-radius:10px;padding:18px;margin-bottom:18px}}
.cards strong{{display:block;font-size:25px}}.hint{{color:#56685b}}.table{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{padding:10px;text-align:left;border-bottom:1px solid #e0e7db;vertical-align:top}}th{{white-space:nowrap;background:#f4f7ef}}
code{{overflow-wrap:anywhere}}footer{{font-size:13px;color:#56685b}}@media print{{body{{background:white}}main{{padding:0}}.table{{overflow:visible}}td{{overflow-wrap:anywhere}}}}
</style><main><div class="eyebrow">FAULTLAB / QNX / REPEATED EXPERIMENTS</div>
<h1>Reliability session</h1><span class="verdict">Session acceptance: {esc(verdict)}</span>
<p>State: {esc(data.get('state', 'UNKNOWN'))}. Started {esc(data.get('started_utc', 'unrecorded'))}.
Finished {esc(data.get('finished_utc', 'not yet'))}.</p>
<div class="cards"><div>Completed experiments<strong>{len(completed)}</strong></div><div>Matched expectations<strong>{accepted} / {len(completed)}</strong></div>
<div>Session wall time<strong>{elapsed / 60:.2f} min</strong></div><div>Measured native windows<strong>{native / 60:.2f} min</strong></div>
<div>Observed IPC cases<strong>{service_cases}</strong></div></div>
<section><h2>Interpretation</h2><p>{esc(data.get('scope', 'Repeated finite experiments'))}.</p>
<p>The baseline intentionally uses unbounded sensor IPC. Its expected FAIL is accepted only when all three known failures occur,
evidence is complete, and no unrelated contract fails. Every other case requires a full behavioral PASS.
Unexpected failures and inconclusive runs are retained, including failures followed by later passes.</p>
<p class="hint">Native time is the sum of conveyor measurement windows and service case spans. Wall time also includes launch,
transfer, validation, archiving, and gaps between runs. These observations do not establish worst-case bounds or continuous process uptime.</p></section>
<section><h2>All attempts by scenario</h2><div class="table"><table><thead><tr><th>Scenario</th><th>Runs</th><th>Accepted</th><th>Raw PASS / FAIL / INCONCLUSIVE</th>
<th>Max controller gap</th><th>Max plant gap</th><th>Max fault to brake</th><th>Max fault to stationary</th></tr></thead><tbody>{''.join(groups)}</tbody></table></div>
<p class="hint">Maxima include failed attempts. Missing measurements remain unmeasured. IPC timings are in each original run report.</p></section>
<section><h2>Individual evidence</h2><div class="table"><table><thead><tr><th>Cycle</th><th>Scenario</th><th>Run ID</th><th>Raw verdict</th><th>Acceptance</th><th>Nonpassing contracts</th></tr></thead>
<tbody>{''.join(experiments)}</tbody></table></div></section>
<section><h2>Infrastructure errors</h2><pre>{esc(chr(10).join(data.get('errors', [])) or 'None recorded')}</pre></section>
<footer>Companion report.json contains source hashes, per-run metrics, free space, archive counts, and evidence references.
Original and hash-verified retained evidence stays in the project artifacts directory.</footer></main></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session', type=Path)
    args = parser.parse_args()
    source = args.session/'report.json' if args.session.is_dir() else args.session
    destination = source.with_suffix('.html')
    destination.write_text(render(json.loads(source.read_text(encoding='utf-8-sig'))), encoding='utf-8')
    print(destination)


if __name__ == '__main__': main()
