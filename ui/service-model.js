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
  const api={fixture,services,setServices,launchable,serviceId,serviceTitle,formatRequest,cases,isService,startRequest,faultPlan,rearmAt,caseVerdict,projection};
  if (typeof module==='object' && module.exports) module.exports=api; else root.FaultLabService=api;
})(globalThis);
