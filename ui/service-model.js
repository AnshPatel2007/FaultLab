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
  const isService = run => (run?.fixture ?? run?.config?.fixture) === fixture;
  function startRequest(selected, iterations, scenario, profile, scheduledRearm, service='increment-v1') {
    if (selected === fixture) {
      const count = Number(iterations);
      if (!Object.hasOwn(services,service) || !services[service].launchable) throw new Error('Choose a supported service.');
      if (!Number.isInteger(count) || count < services[service].minimum || count > 20 || typeof iterations === 'boolean')
        throw new Error(`Choose ${services[service].minimum} through 20 service iterations to cover every input.`);
      return {fixture, iterations:count,...(service==='increment-v1'?{}:{service_id:service})};
    }
    if (selected !== 'conveyor') throw new Error('Choose a supported application.');
    return {fixture:'conveyor', scenario, profile, scheduled_rearm:scheduledRearm};
  }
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
      response:e.rpc_result === 0 ? `reply ${e.reply_value}` : ({260:'ETIMEDOUT',3:'ESRCH'}[e.errno] || `errno ${e.errno}`),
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
  const api={fixture,services,setServices,launchable,serviceId,serviceTitle,formatRequest,cases,isService,startRequest,caseVerdict,projection};
  if (typeof module==='object' && module.exports) module.exports=api; else root.FaultLabService=api;
})(globalThis);
