/* Plain-language results, guided steps and run labels, checked against the recorded QNX evidence
 * in evidence/featured. A summary may only repeat numbers that the run's own report or
 * configuration contains; it never decides or changes a verdict. */
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const M=require('../ui/model.js');
const S=require('../ui/service-model.js');
S.setServices(require('./fixtures/service-catalog.json'));

const root=path.join(__dirname,'..');
const catalog=JSON.parse(fs.readFileSync(path.join(root,'docs','demo-catalog.json'),'utf8'));
const runs=Object.fromEntries(catalog.runs.map(r=>[r.key,r.run_id]));
const read=(id,name)=>fs.readFileSync(path.join(root,'evidence','featured',id,name),'utf8').replace(/^﻿/,'');
function summary(key){
  const id=runs[key],config=JSON.parse(read(id,'config.json')),report=JSON.parse(read(id,'report.json'));
  const index=M.prepare(read(id,'events.jsonl').split('\n').filter(Boolean).map(line=>JSON.parse(line)));
  return {text:M.resultSummary(config,report,M.scenario(index,index.endMs)),config,report};
}
// Every "<number> ms" in a summary must be a recorded value, formatted as the UI formats it.
function recordedMs(config,report){
  const values=new Set(),add=ns=>{if(typeof ns==='string'&&/^\d+$/.test(ns)){const ms=Number(BigInt(ns))/1e6;values.add(ms.toFixed(1));if(Number.isInteger(ms))values.add(String(ms));}};
  for(const value of Object.values(report.metrics||{}))add(value);
  for(const check of report.checks||[]){add(check.measured_ns);add(check.limit_ns);}
  for(const stall of report.metrics?.testbed?.stall_list||[])add(stall.lateness_ns);
  for(const [key,value] of Object.entries(config))if(key.endsWith('_ns'))add(value);
  return values;
}
function assertGrounded(key){
  const {text,config,report}=summary(key),allowed=recordedMs(config,report);
  assert.ok(text.length>40,`${key}: ${text}`);
  for(const [,number] of text.matchAll(/(\d+(?:\.\d+)?) ms/g))assert.ok(allowed.has(number),`${key}: ${number} ms is not a recorded value in "${text}"`);
  return text;
}

test('every featured conveyor summary repeats only recorded numbers',()=>{
  for(const entry of catalog.runs.filter(r=>!r.fixture))assertGrounded(entry.key);
});
test('bounded IPC: the timeout trips and the measured brake and stop are stated',()=>{
  const text=assertGrounded('hardened');
  assert.match(text,/received a request and was frozen before replying/);
  assert.match(text,/The controller’s 2 ms bounded call timed out, so it braked 11\.6 ms after the fault and the belt was stationary at 111\.8 ms\./);
  assert.match(text,/All \d+ contract checks passed\.$/);
});
test('unbounded IPC: the plant lease, not the controller, stopped the belt and the FAIL is kept',()=>{
  const text=assertGrounded('baseline');
  assert.match(text,/left the controller blocked for 2990\.4 ms; the belt braked only when the plant’s own 200 ms command lease expired, 206\.6 ms after the fault\./);
  assert.match(text,/Failed: controller cycle budget \(2990\.4 ms, limit 40 ms\), fault to brake \(206\.6 ms, limit 50 ms\) and fault to stationary \(316\.4 ms, limit 250 ms\)\./);
});
test('the SEND-side stall is described as a request never received',()=>{
  assert.match(assertGrounded('before-hardened'),/frozen before it received the controller’s request\. The controller’s 2 ms bounded call timed out/);
});
test('slow replies: tolerated, timed out, or overrunning the cycle budget',()=>{
  assert.match(assertGrounded('slow-5-baseline'),/held every reply 5 ms\. The controller waited for each reply and the belt kept moving/);
  assert.match(assertGrounded('slow-5-hardened'),/held every reply 5 ms\. The controller’s 2 ms bounded call timed out/);
  assert.match(assertGrounded('slow-60-baseline'),/Waiting for each reply overran the 40 ms control-cycle budget \(71\.0 ms\), so the controller stopped the line: it braked 68\.7 ms after the fault/);
});
test('crash recovery names the replacement generation and the accepted rearm',()=>{
  const scheduled=assertGrounded('crash-rearm');
  assert.match(scheduled,/the sensor process was killed\. The controller stopped the line: it braked 11\.6 ms after the fault/);
  assert.match(scheduled,/A replacement sensor process \(generation 2\) was validated 231\.1 ms after the crash\. The belt stayed stopped until an explicit rearm was accepted at 1\d\.\d\d s\./);
  assert.match(assertGrounded('resmgr-rearm'),/until a rearm written to \/dev\/faultlab\/control was accepted at \d+\.\d\d s\./);
});
test('CPU pressure, the control run, a custom plan and a kernel-trace diagnostic',()=>{
  assert.match(assertGrounded('cpu'),/a priority-5 worker loaded each of the 2 CPUs \(each received 88% of its window as CPU time\)\. The controller kept its cycle/);
  assert.match(assertGrounded('normal'),/^No fault was injected\. The belt ran the whole 15 s; the controller’s slowest cycle took 11\.5 ms against the 40 ms budget\./);
  assert.match(assertGrounded('custom-plan'),/^At 2\.\d\d s the sensor received a request.*The belt stayed stopped until an explicit rearm was accepted at 6\.\d\d s\./);
  assert.match(assertGrounded('trace-before'),/Kernel tracing was on, so this diagnostic run is excluded from timing qualification\.$/);
});
test('a measured VM freeze is attributed to the testbed and never called a pass',()=>{
  const text=assertGrounded('testbed-vm-pause');
  assert.match(text,/^No fault was injected, but at 8\.10 s the testbed probe found CPU \d unavailable for 59\d\.\d ms\./);
  assert.match(text,/read INCONCLUSIVE \(testbed\) instead of FAIL: the platform, not the code, missed real-time service\./);
  assert.doesNotMatch(text,/contract checks passed/);
});
test('incomplete evidence makes no claim, and nothing is said before a report exists',()=>{
  const {config,report}=summary('hardened');
  const broken={...report,verdict:'INCONCLUSIVE',checks:[{name:'evidence_complete',verdict:'INCONCLUSIVE',detail:'Missing final record; more'},...report.checks.slice(1)]};
  assert.equal(M.resultSummary(config,broken,null),'The recorded evidence is incomplete (Missing final record), so FaultLab makes no pass or fail claim about this run.');
  assert.equal(M.resultSummary(config,null,null),'');
});
test('service runs: a pass counts its checks, a failure names the input and the wrong answer',()=>{
  const contract={id:'temperature-alarm-v1',title:'Temperature alarm',request_unit:'milli-degrees Celsius',reply_meaning:'0 = below 80 C; 1 = at or above 80 C',
    vectors:[{request:'79000',reply:'0'},{request:'80000',reply:'1'}]};
  const config={fixture:S.fixture,iterations:2,service_contract:contract};
  const rows=[{case:'normal_reply',iteration:1,request_value:'79000',rpc_result:0,reply_value:'0'},{case:'normal_reply',iteration:2,request_value:'80000',rpc_result:0,reply_value:'0'}];
  const checks=[{name:'iteration_1/normal_reply/reply',verdict:'PASS'},{name:'iteration_2/normal_reply/reply',verdict:'FAIL'},{name:'evidence_complete',verdict:'PASS'}];
  const metrics={case_count:10,iterations:2,service_title:'Temperature alarm'};
  assert.equal(S.resultSummary(rows,{verdict:'FAIL',checks,metrics},config),
    '10 native IPC cases (2 iterations of the five fault cases) against Temperature alarm: 1 of 3 contract checks failed. '+
    'For the 80 C input the contract expects reply 1 (0 = below 80 C; 1 = at or above 80 C) and the service returned reply 0.');
  const passed=checks.map(c=>({...c,verdict:'PASS'}));
  assert.equal(S.resultSummary(rows,{verdict:'PASS',checks:passed,metrics},config),
    '10 native IPC cases (2 iterations of the five fault cases) against Temperature alarm: every one of its 3 contract checks passed.');
  assert.equal(S.resultSummary(rows,null,config),'');
});
test('guided steps use only catalog runs that are present, in a fixed order',()=>{
  const history=catalog.runs.map(r=>({run_id:r.run_id,featured:r.key}));
  assert.deepEqual(M.tourSteps(history).map(s=>[s.id,s.action,s.runs]),[
    ['brake','inspect',[runs.hardened]],['race','compare',[runs.baseline,runs.hardened]],
    ['testbed','select',[runs['testbed-vm-pause']]],['service','select',[runs['temperature-bug']]]]);
  assert.deepEqual(M.tourSteps(history.filter(r=>r.featured!=='baseline')).map(s=>s.id),['brake','testbed','service']);
  assert.deepEqual(M.tourSteps([{run_id:'x',featured:null}]),[]);
});
test('saved-run rows describe their kind without the run ID',()=>{
  assert.equal(M.runKind({fixture:'conveyor',profile:'baseline'}),'Unbounded IPC (baseline)');
  assert.equal(M.runKind({fixture:'conveyor',profile:'hardened',diagnostic_trace:true}),'Kernel trace · Bounded IPC (hardened)');
  assert.equal(M.runKind({fixture:'ipc-service-v1',iterations:1}),'Service contract · 1 iteration');
});
