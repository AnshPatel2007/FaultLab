"""Portable exports from the same measured evidence used by the CLI."""
from html import escape
import json
from xml.etree import ElementTree as ET
from service import service_contract


def reproduce(config):
    if config.get('fixture') == 'ipc-service-v1':
        iterations = config.get('iterations')
        try:
            application = service_contract(config)
            if type(iterations) is int and len(application['vectors']) <= iterations <= 100:
                if 'validation_fixture' in config:
                    if config['validation_fixture'] == 'temperature-boundary-bug' and application['id'] == 'temperature-alarm-v1':
                        return 'python tests/target-service-adapter.py  # includes the deliberately wrong boundary implementation'
                    return 'A supported validation fixture is required to reproduce this run.'
                suffix = f" -Service {application['id']}" if 'service_contract' in config else ''
                return f".\\scripts\\run-service.ps1 -Iterations {iterations}{suffix}"
        except ValueError:
            pass
        return 'A supported service configuration is required to reproduce this run.'
    fault_ms, release_ms, delay = config.get('fault_ms', 5000), config.get('release_ms', 8000), config.get('delay_ns', '0')
    if (config.get('profile') not in {'baseline','hardened'} or
        config.get('hook') not in {'none','before','after','crash','cpu','delay'} or
        type(config.get('rearm_ms',0)) is not int or not 0 <= config.get('rearm_ms',0) < 15000 or
        type(config.get('restart_failures',0)) is not int or not 0 <= config.get('restart_failures',0) <= 3 or
        config.get('restart_failure_mode','exit') not in {'exit','hang'} or
        type(fault_ms) is not int or type(release_ms) is not int or not 1000 <= fault_ms <= 12000 or
        not fault_ms + 100 <= release_ms <= 14000 or not isinstance(delay, str) or not delay.isdigit() or
        int(delay) % 1_000_000 or int(delay) > 1_000_000_000):
        return 'A supported configuration is required to generate a reproduction command.'
    command = f".\\scripts\\run-conveyor.ps1 -Profile {config.get('profile', 'hardened')} -Hook {config.get('hook', 'none')}"
    for key, option in (("rearm_ms", "RearmAtMs"), ("restart_failures", "RestartFailures")):
        if config.get(key):
            command += f" -{option} {config[key]}"
    if (fault_ms, release_ms) != (5000, 8000):
        command += f" -FaultAtMs {fault_ms} -FaultDurationMs {release_ms - fault_ms}"
    if int(delay):
        command += f" -DelayMs {int(delay) // 1_000_000}"
    if config.get("restart_failure_mode") == "hang":
        command += " -RestartFailureMode hang"
    if config.get('diagnostic_trace') is True:
        command += ' -DiagnosticTrace'
    return command


def junit_report(run_id, report):
    checks = report.get("checks", [])
    suite = ET.Element("testsuite", name=f"FaultLab/{run_id}", tests=str(len(checks)),
                       failures=str(sum(c["verdict"] == "FAIL" for c in checks)),
                       errors=str(sum(c["verdict"] == "INCONCLUSIVE" for c in checks)), skipped="0")
    for check in checks:
        case = ET.SubElement(suite, "testcase", classname="qnx.ipc_service" if report.get("fixture") == "ipc-service-v1" else "qnx.conveyor", name=check["name"])
        if check["verdict"] == "FAIL":
            ET.SubElement(case, "failure", message=check.get("detail", "Contract failed")).text = json.dumps(check)
        elif check["verdict"] == "INCONCLUSIVE":
            ET.SubElement(case, "error", type="EvidenceIncomplete",
                          message="INCONCLUSIVE: " + check.get("detail", "Evidence unavailable")).text = json.dumps(check)
        ET.SubElement(case, "system-out").text = json.dumps(check)
    return ET.tostring(suite, encoding="utf-8", xml_declaration=True)


def html_report(run_id, config, report, events, target="Recorded QNX target"):
    config = config if isinstance(config, dict) else {}
    service = config.get('fixture') == 'ipc-service-v1'
    if service:
        converted = []
        for e in events:
            if (isinstance(e, dict) and e.get('type') == 'case' and isinstance(e.get('case'), str) and
                    type(e.get('ordinal')) is int and
                    all(isinstance(e.get(k), str) and len(e[k]) <= 20 and e[k].isdigit() for k in ('start_ns','finish_ns'))):
                if not converted:
                    converted.append(dict(time_ns=e['start_ns'], event='run_start', role='client', receive_sequence=0))
                converted.append(dict(time_ns=e['finish_ns'], event=e['case'], role='client', receive_sequence=e['ordinal']))
        events = converted
    # The evaluator has already marked malformed raw evidence inconclusive.
    # Keep the export usable without treating undecodable events as measurements.
    events = [e for e in events if isinstance(e, dict) and isinstance(e.get('time_ns'), str) and
              len(e['time_ns']) <= 20 and e['time_ns'].isdigit() and isinstance(e.get('event'), str) and
              isinstance(e.get('role'), str) and type(e.get('receive_sequence')) is int]
    def ms(value):
        return "unmeasured" if value is None else f"{int(value)/1e6:.3f} ms"
    rows = []
    for check in report.get("checks", []):
        verdict = check["verdict"]
        rows.append(f'<tr><td>{escape(check["name"])}</td><td class="{escape(verdict)}">{escape(verdict)}</td>'
                    f'<td>{ms(check.get("measured_ns"))}</td><td>{ms(check.get("limit_ns"))}</td>'
                    f'<td>{escape(check.get("detail", ""))}</td></tr>')
    start = next((int(e["time_ns"]) for e in events if e["event"] == "run_start"), None)
    names = {"fault_requested", "fault_stopped", "crash_killed", "brake_applied", "stationary",
             "sensor_validated", "restart_attempt", "restart_exhausted", "rearm_requested", "armed",
             "rearm_rejected", "load_begin", "load_end", "aborted", "measurement_end"}
    if service:
        names.update(e['event'] for e in events if e['event'] != 'run_start')
    timeline = []
    cleanup = next((int(e['time_ns']) for e in events if e['event']=='cleanup'), None)
    for event in sorted((e for e in events if e["event"] in names), key=lambda e: int(e["time_ns"])):
        relative = "unknown" if start is None else f"{(int(event['time_ns'])-start)/1e9:.3f} s"
        phase = ' (cleanup)' if cleanup is not None and int(event['time_ns']) >= cleanup else ''
        timeline.append(f'<tr><td>{relative}</td><td>{escape(event["role"])}</td>'
                        f'<td>{escape(event["event"]+phase)}</td><td>{event["receive_sequence"]}</td></tr>')
    description = ('Native QNX request/reply service: successful replies, SEND/REPLY blocking, server crash, and a fresh endpoint.'
                   if service else 'The conveyor is a software simulation.')
    if config.get('diagnostic_trace') is True:
        description += ' Instrumented diagnostic capture: tracing adds overhead. Excluded from uninstrumented timing qualification.'
    if service and config.get('validation_fixture') == 'temperature-boundary-bug':
        description += ' Deliberately incorrect validation implementation: the alarm fails to activate at exactly 80 C. Two application reply checks are expected to FAIL.'
    configuration = (f"IPC service / {config.get('iterations', 'unknown')} iterations / "
                     f"{report.get('metrics', {}).get('service_id', 'ipc-service-v1')}" if service else
                     f"{config.get('profile','unknown')} / {config.get('hook','unknown')} / {config.get('timing_profile','unknown')}")
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>FaultLab report · {escape(run_id)}</title><style>
body{{font:15px/1.6 system-ui,sans-serif;color:#192925;background:#f4f5f0;margin:40px auto;max-width:1100px;padding:0 24px}}
h1{{font-size:32px}}h2{{margin-top:36px}}.label{{letter-spacing:.12em;font-size:12px;color:#537068}}
table{{border-collapse:collapse;width:100%;background:white;font-size:13px}}th,td{{text-align:left;padding:12px;border-bottom:1px solid #dce3dd;vertical-align:top}}
pre{{background:#e4eae5;padding:18px;overflow:auto;white-space:pre-wrap}}.PASS{{color:#13734f}}.FAIL{{color:#b33030}}.INCONCLUSIVE{{color:#956a09}}
@media print{{body{{margin:0}}tr{{break-inside:avoid}}}} </style>
<p class="label">FAULTLAB / QNX · SAVED EVIDENCE · OFFLINE REPORT</p><h1>{escape(run_id)}</h1>
<h2 class="{escape(report['verdict'])}">{escape(report['verdict'])}</h2>
<p>{escape(configuration)}</p>
<p>This report uses recorded guest monotonic measurements. {escape(description)}
It is not a live target view, a safety certification, or a worst-case timing guarantee.</p>
<h2>Contract results</h2><table><thead><tr><th>Check</th><th>Result</th><th>Measured</th><th>Limit</th><th>Evidence</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table><h2>Evidence timeline</h2>
<table><thead><tr><th>Guest time</th><th>Process</th><th>Event</th><th>Record</th></tr></thead><tbody>{''.join(timeline)}</tbody></table>
<h2>Reproduce</h2><p>Start the configured QNX VM, then run from the FaultLab project directory:</p>
<pre>{escape(reproduce(config))}</pre><h2>Recorded target</h2><pre>{escape(target)}</pre>
<h2>Measured statistics</h2><pre>{escape(json.dumps(report.get('metrics',{}), indent=2))}</pre>
<p>Missing evidence stays INCONCLUSIVE. Observed failures remain FAIL. A deliberate baseline failure is not converted to PASS.</p></html>'''.encode("utf-8")
