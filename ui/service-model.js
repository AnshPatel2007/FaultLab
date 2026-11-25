(function (root) {
  'use strict';
  const fixture = 'ipc-service-v1';
  // Filled from /api/services, which reads contracts/services/*.json on the host.
  const services = {};
  function setServices(catalog) {
    for (const id of Object.keys(services)) delete services[id];
    for (const item of Array.isArray(catalog) ? catalog : []) {
      if (!item || typeof item.id !== 'string' || typeof item.title !== 'string' || !Number.isInteger(item.minimum)) continue;
      services[item.id] = {title:item.title, minimum:item.minimum, detail:String(item.detail ?? ''),
        launchable:item.launchable === true, request_unit:item.request_unit};
    }
    return services;
  }
  const launchable = () => Object.entries(services).filter(([, s]) => s.launchable).map(([id, s]) => ({id, ...s}));
  const serviceId = config => config?.service_contract?.id ?? config?.service_id ?? 'increment-v1';
  const serviceTitle = config => (services[serviceId(config)]?.title ?? config?.service_contract?.title ?? 'Unknown service')+
    (config?.validation_fixture==='temperature-boundary-bug'?' / deliberate bug':'');
  function formatRequest(value, unit) {
    if (unit === 'milli-degrees Celsius') return `${Number(BigInt(value))/1000} C input`;
    return `Request ${value}${unit && unit !== 'unsigned integer' ? ` ${unit}` : ''}`;
  }
  const cases = [
    ['normal_reply', 'Normal reply', 5],
    ['send_blocked_timeout', 'SEND-blocked timeout', 5],
    ['reply_blocked_timeout', 'REPLY-blocked timeout', 5],
    ['server_crash', 'Server crash', 4],
    ['fresh_server_after_crash', 'Fresh endpoint', 5],
  ];
  // QNX errno names (SDP errno.h). Harness outcomes plus the errors a contract may expect;
  // tests/test_service_errors.py keeps this equal to host/service.py QNX_ERRNO.
  const ERRNO_NAMES={1:'EPERM',3:'ESRCH',5:'EIO',11:'EAGAIN',13:'EACCES',16:'EBUSY',22:'EINVAL',33:'EDOM',34:'ERANGE',47:'ECANCELED',48:'ENOTSUP',61:'ENODATA',71:'EPROTO',77:'EBADMSG',79:'EOVERFLOW',89:'ENOSYS',103:'EOPNOTSUPP',260:'ETIMEDOUT'};
  const isService = run => (run?.fixture ?? run?.config?.fixture) === fixture;
  function startRequest(selected, iterations, scenario, profile, scheduledRearm, service='increment-v1', plan=null) {
    if (selected === fixture) {
      const count = Number(iterations);
      if (!Object.hasOwn(services,service) || !services[service].launchable) throw new Error('Choose a supported service.');
      if (!Number.isInteger(count) || count < services[service].minimum || count > 20 || typeof iterations === 'boolean')
        throw new Error(`Choose ${services[service].minimum} through 20 service iterations to cover every input.`);
      return {fixture, iterations:count,...(service==='increment-v1'?{}:{service_id:service})};
    }
    if (selected !== 'conveyor') throw new Error('Choose a supported application.');
    return {fixture:'conveyor', scenario, profile, scheduled_rearm:scheduledRearm, ...(plan||{})};
  }
  // Fault plan from the form (seconds/ms as typed). Only fields the scenario uses are sent;
  // the host, runner and evaluator enforce the same bounds.
  function faultPlan(hook, faultSeconds, durationSeconds, delayMs) {
    if (!['before','after','delay','crash'].includes(hook)) return {};
    const fault_ms=Math.round(Number(faultSeconds)*1000), fault_duration_ms=Math.round(Number(durationSeconds)*1000);
    if (!Number.isInteger(fault_ms) || fault_ms<1000 || fault_ms>12000) throw new Error('Start the fault between 1 and 12 seconds.');
    if (!Number.isInteger(fault_duration_ms) || fault_duration_ms<100 || fault_duration_ms>9000 || fault_ms+fault_duration_ms>14000)
      throw new Error('The fault must last 0.1–9 s and end by 14 s.');
    const plan={fault_ms, fault_duration_ms};
    if (hook==='delay') {
      const delay=Number(delayMs);
      if (!Number.isInteger(delay) || delay<1 || delay>1000) throw new Error('Choose a whole reply delay of 1–1000 ms.');
      plan.delay_ms=delay;
    }
    return plan;
  }
  // Scheduled rearm time the host will use for this plan (matches workbench.validate_start).
  const rearmAt = (hook, plan) => hook==='crash' ? Math.min(14500,plan.fault_ms+6000) : Math.min(14500,plan.fault_ms+plan.fault_duration_ms+3000);
  function caseVerdict(record, report) {
    if (!report) return 'AWAITING EVIDENCE';
    const prefix = `iteration_${record.iteration}/${record.case}/`;
    const checks = (report.checks || []).filter(c => c.name.startsWith(prefix));
    if (checks.some(c => c.verdict === 'FAIL')) return 'FAIL';
    const required = cases.find(c => c[0] === record.case)?.[2];
    if (report.verdict === 'INCONCLUSIVE' || checks.length !== required || checks.some(c => c.verdict !== 'PASS'))
      return 'INCONCLUSIVE';
    return 'PASS';
  }
  function projection(events, report, config={}) {
    const records = events.filter(e => e.type === 'case');
    const start = records[0]?.start_ns;
    const rows = records.map(e => ({...e, title:cases.find(c => c[0]===e.case)?.[1] || e.case,
      measured_verdict:caseVerdict(e, report),
      relative_ms:start == null ? null : Number(BigInt(e.finish_ns)-BigInt(start))/1e6,
      response:e.rpc_result === 0 ? `reply ${e.reply_value}` : `${ERRNO_NAMES[e.errno] || `errno ${e.errno}`}`+
        (e.vector_errno && e.errno === e.vector_errno && ['normal_reply','fresh_server_after_crash'].includes(e.case) ? ' · expected rejection' : ''),
      request:e.request_value == null ? 'Request 41 (legacy fixture)'
        : formatRequest(e.request_value, config?.service_contract?.request_unit ?? services[serviceId(config)]?.request_unit),
      exit:e.reaped === 1 && e.clean_wait === 1 ? (e.exit_signal === 9 ? 'SIGKILL observed' : e.exit_code === 0 ? 'Clean exit' : `Exit ${e.exit_code}`) : 'Unverified exit',
    }));
    const max = records.reduce((value, e) => value == null || BigInt(e.elapsed_ns)>value ? BigInt(e.elapsed_ns) : value, null);
    const summary = cases.map(([id, title]) => {
      const observed = rows.filter(e => e.case === id);
      const verdict = !report ? 'AWAITING EVIDENCE' : observed.some(e => e.measured_verdict === 'FAIL') ? 'FAIL'
        : observed.length !== config.iterations || observed.some(e => e.measured_verdict !== 'PASS') ? 'INCONCLUSIVE' : 'PASS';
      return {id,title,observed:observed.length,verdict,timing:report?.metrics?.cases?.[id]};
    });
    const guard = events.find(e => e.type === 'supervisor');
    return {rows,summary,max_ns:max?.toString() ?? null,expected:Number.isInteger(config.iterations)?config.iterations*5:null,
      client_pid:events.find(e=>e.type==='start')?.client_pid ?? null,
      guard:!guard ? 'Unmeasured' : guard.expired === 1 ? 'Watchdog expired'
        : report?.checks?.some(c=>c.name==='evidence_complete'&&c.verdict==='PASS') ? 'Cleanup confirmed' : 'Evidence incomplete'};
  }
  // ---- Visuals for recorded cases. Every fact below comes from the case record or the report. ----
  const errnoName = e => ERRNO_NAMES[e] || `errno ${e}`;
  const msText = ms => `${ms.toFixed(3)} ms`;
  // What QNX recorded for one call, as the replay tells it.
  function caseStory(row) {
    const ms = Number(BigInt(row.elapsed_ns ?? '0')) / 1e6, bound = Number(BigInt(row.timeout_ns ?? '0')) / 1e6;
    const received = row.received === 1, frozen = Number(row.stop_signal) > 0;
    const blocked = frozen ? (received ? 'REPLY' : 'SEND') : null;
    const crashed = row.case === 'server_crash' && received && row.exit_signal === 9;
    const outcome = row.rpc_result === 0 ? {kind:'reply', label:`reply ${row.reply_value}`}
      : row.errno === 260 ? {kind:'timeout', label:'ETIMEDOUT'}
      : row.errno === 3 ? {kind:'dead', label:'ESRCH'}
      : {kind:'error', label:errnoName(row.errno)};          // MsgError from the service, e.g. ERANGE
    return {case:row.case, ms, bound, received, blocked, crashed, outcome, pid:row.server_pid ?? null,
      late:blocked === 'REPLY' && row.done === 1 && row.done_errno === 3, killed:row.exit_signal === 9,
      request:row.request ?? `request ${row.request_value ?? ''}`.trim()};
  }
  // Display timeline (slowed, not to scale). The guest clock shown is the recorded duration.
  const REPLAY = {send:800, enter:350, wait:2600, crash:500, result:800, late:1300, hold:1500};
  function replaySegments(story) {
    const s = [['send', REPLAY.send]];
    if (story.blocked === 'SEND') s.push(['wait', REPLAY.wait]);
    else {
      s.push(['enter', REPLAY.enter]);
      if (story.blocked === 'REPLY') s.push(['wait', REPLAY.wait]);
      if (story.crashed) s.push(['crash', REPLAY.crash]);
    }
    s.push(['result', REPLAY.result]);
    if (story.late) s.push(['late', REPLAY.late]);
    s.push(['hold', REPLAY.hold]);
    return s;
  }
  const replayDuration = story => replaySegments(story).reduce((t, [, d]) => t + d, 0);
  // Token position: 0 client, 0.82 the service's channel (its "door"), 1 inside the service.
  function replayAt(story, t) {
    const segs = replaySegments(story);
    let start = 0, name = 'hold', p = 1;
    for (const [segment, d] of segs) { if (t < start + d) { name = segment; p = Math.max(0, (t - start) / d); break; } start += d; }
    const timeline = Object.fromEntries(segs.reduce((acc, [n, d]) => (acc.push([n, (acc.at(-1)?.[1] ?? 0) + d]), acc), []));
    // The measured call ends with the result arriving (or the timeout firing). A blocked call spends
    // its time waiting, so the clock runs during the wait; delivery to the frozen service takes microseconds.
    const clockEnd = story.blocked ? timeline.wait : timeline.result;
    const clockStart = story.blocked ? timeline.wait - REPLAY.wait : 0;
    const clockMs = story.ms * Math.min(1, Math.max(0, t - clockStart) / (clockEnd - clockStart));
    const result = story.outcome.kind;
    let pos = 1, label = story.request, tone = 'request', visible = true;
    if (name === 'send') pos = 0.05 + 0.77 * p;
    else if (name === 'enter') pos = 0.82 + 0.18 * p;
    else if (name === 'wait') pos = story.blocked === 'SEND' ? 0.82 : 1;
    else if (name === 'crash') pos = 1;
    else if (name === 'result' || name === 'late' || name === 'hold') {
      if (result === 'timeout') { pos = story.blocked === 'SEND' ? 0.82 : 1; visible = name === 'result'; tone = 'timeout'; label = 'ETIMEDOUT'; }
      else { pos = name === 'result' ? 1 - 0.95 * p : 0.05; label = story.outcome.label; tone = result; }
    }
    let late = null;
    if (name === 'late') late = {pos:1 - 0.45 * p, label:'late MsgReply: ESRCH', visible:p < 0.95};
    const after = n => t >= (timeline[n] ?? Infinity);
    const server = story.crashed && (name === 'crash' || after('crash')) ? 'crashed'
      : story.blocked && (name === 'wait' || name === 'result') ? 'frozen'
      : story.blocked === 'SEND' && name === 'hold' ? (story.killed ? 'killed' : 'frozen')
      : name === 'late' ? 'resumed' : 'running';
    const client = name === 'wait' ? `${story.blocked}-blocked`
      : ['send', 'enter', 'crash'].includes(name) ? 'waiting for the reply' : story.outcome.label;
    const timer = story.blocked ? Math.min(1.08, clockMs / (story.bound || 1)) : null;
    return {segment:name, pos, label, tone, visible, late, server, client, timer, clockMs,
      door:story.blocked === 'SEND' && name !== 'send', caption:replayCaption(story, name)};
  }
  function replayCaption(story, name) {
    const bound = msText(story.bound);
    if (name === 'send') return `The client calls MsgSend with the ${story.request}.`;
    if (name === 'enter') return 'The service receives the request with MsgReceive.';
    if (name === 'wait') return story.blocked === 'SEND'
      ? `The service is frozen with SIGSTOP before MsgReceive. The client is SEND-blocked, and TimerTimeout bounds the wait at ${bound}.`
      : `The service is frozen with SIGSTOP after receiving the request. The client is REPLY-blocked, and TimerTimeout bounds the wait at ${bound}.`;
    if (name === 'crash') return 'The service is killed with SIGKILL while it holds the request.';
    if (name === 'late') return 'The service resumes. Its late MsgReply fails with ESRCH, because the client has already given up.';
    const k = story.outcome.kind, measured = msText(story.ms);
    const text = k === 'reply' ? `The service replies: ${story.outcome.label}. Measured ${measured}.`
      : k === 'error' ? `The service rejects the request with MsgError ${story.outcome.label}. Measured ${measured}.`
      : k === 'timeout' ? `MsgSend fails with ETIMEDOUT after ${measured}. Configured timeout bound: ${bound}.`
      : `The kernel fails the call with ESRCH after ${measured}, because the service is gone.`;
    return name === 'hold' && story.blocked === 'SEND' && story.killed ? `${text} The frozen service is then killed and reaped.` : text;
  }
  // Contract inputs, the required answer, what the service returned, and the evaluator's verdict.
  function answerTable(rows, report, config) {
    const vectors = config?.service_contract?.vectors;
    if (!Array.isArray(vectors) || !vectors.length) return [];
    const unit = config.service_contract.request_unit ?? services[serviceId(config)]?.request_unit;
    const answering = ['normal_reply', 'fresh_server_after_crash'];
    return vectors.map(vector => {
      const calls = rows.filter(r => answering.includes(r.case) && String(r.request_value) === String(vector.request));
      const expected = vector.error ? `${vector.error} (rejected)` : `reply ${vector.reply}`;
      const counts = new Map();
      for (const r of calls) {
        const got = r.rpc_result === 0 ? `reply ${r.reply_value}` : `${errnoName(r.errno)} (rejected)`;
        counts.set(got, (counts.get(got) || 0) + 1);
      }
      const returned = [...counts].map(([value, n]) => ({value, n, matches:value === expected}));
      const checks = calls.map(r => (report?.checks || []).find(c =>
        c.name === `iteration_${r.iteration}/${r.case}/reply` || c.name === `iteration_${r.iteration}/${r.case}/rejection`));
      const verdict = !report ? 'AWAITING EVIDENCE' : !calls.length || checks.some(c => !c) ? 'INCONCLUSIVE'
        : checks.some(c => c.verdict === 'FAIL') ? 'FAIL' : checks.every(c => c.verdict === 'PASS') ? 'PASS' : 'INCONCLUSIVE';
      return {request:formatRequest(String(vector.request), unit), expected, returned, calls:calls.length, verdict};
    });
  }
  // Plain-language result of a finished service run, from its report and recorded cases only.
  function resultSummary(rows, report, config) {
    if (!report || !config) return '';
    const checks = report.checks || [], failed = checks.filter(c => c.verdict === 'FAIL');
    const iterations = report.metrics?.iterations ?? config.iterations;
    const count = report.metrics?.case_count ?? rows.length;
    const title = report.metrics?.service_title ?? serviceTitle(config);
    const lead = `${count} native IPC cases (${iterations} iteration${iterations === 1 ? '' : 's'} of the five fault cases) against ${title}:`;
    if (report.verdict === 'PASS' && !failed.length) return `${lead} every one of its ${checks.length} contract checks passed.`;
    if (failed.length) {
      let text = `${lead} ${failed.length} of ${checks.length} contract checks failed.`;
      const wrong = answerTable(rows, report, config).find(a => a.verdict === 'FAIL');
      if (wrong) {
        const got = wrong.returned.filter(r => !r.matches).map(r => r.value);
        const meaning = config.service_contract?.reply_meaning;
        const input = /^Request /.test(wrong.request) ? wrong.request.replace(/^Request/, 'request') : `the ${wrong.request}`;
        if (got.length) text += ` For ${input} the contract expects ${wrong.expected}${meaning ? ` (${meaning})` : ''} and the service returned ${got.join(' or ')}.`;
      }
      return text;
    }
    const open = checks.filter(c => c.verdict === 'INCONCLUSIVE').length;
    return `${lead} ${open} of ${checks.length} contract checks could not be decided from the recorded evidence, so FaultLab makes no pass or fail claim.`;
  }
  // Log time axis from 1 µs to 1 s, for the every-call strip plot.
  const timeAxis = ms => Math.min(1, Math.max(0, (Math.log10(Math.max(ms, 1e-3)) + 3) / 6));
  const AXIS_TICKS = [[1e-3, '1 µs'], [1e-2, '10 µs'], [0.1, '0.1 ms'], [1, '1 ms'], [10, '10 ms'], [100, '100 ms'], [1000, '1 s']];
  function timingDots(rows) {
    return rows.map(r => {
      const ms = Number(BigInt(r.elapsed_ns ?? '0')) / 1e6;
      return {case:r.case, lane:cases.findIndex(c => c[0] === r.case), ms, x:timeAxis(ms), verdict:r.measured_verdict,
        iteration:r.iteration, title:`${r.title ?? r.case} · iteration ${r.iteration} · ${msText(ms)} · ${r.measured_verdict ?? ''}`.trim()};
    });
  }
  const api={fixture,services,setServices,launchable,serviceId,serviceTitle,formatRequest,cases,isService,startRequest,faultPlan,rearmAt,caseVerdict,projection,
    caseStory,replaySegments,replayDuration,replayAt,answerTable,resultSummary,timeAxis,AXIS_TICKS,timingDots};
  if (typeof module==='object' && module.exports) module.exports=api; else root.FaultLabService=api;
})(globalThis);
