const test=require('node:test');
const assert=require('node:assert/strict');
const S=require('../ui/service-model.js');
const catalog=require('./fixtures/service-catalog.json');  // tests/test_service_registry.py keeps it equal to the host catalog
S.setServices(catalog);
function record(name='normal_reply',iteration=1){return {type:'case',case:name,iteration,server_pid:101,start_ns:'9007199254740993000',finish_ns:'9007199254741003000',elapsed_ns:'10000',rpc_result:0,reply_value:'42',reaped:1,clean_wait:1,exit_code:0,exit_signal:0,verdict:'PASS'};}
function report(e,verdict='PASS'){return {verdict,checks:[{name:'evidence_complete',verdict},...['ipc_result','fault_boundary','owned_exit','reply','rpc_deadline'].map(k=>({name:`iteration_${e.iteration}/${e.case}/${k}`,verdict}))]};}
test('service request omits conveyor configuration',()=>assert.deepEqual(S.startRequest(S.fixture,'5','stall-after','baseline',true),{fixture:S.fixture,iterations:5}));
test('service browser limits are finite integers',()=>{for(const value of ['0','21','1.5','no',true])assert.throws(()=>S.startRequest(S.fixture,value));for(const value of [1,5,20])assert.equal(S.startRequest(S.fixture,value).iterations,value);});
test('conveyor request preserves profile and explicit rearm',()=>assert.deepEqual(S.startRequest('conveyor',5,'sensor-crash','hardened',true),{fixture:'conveyor',scenario:'sensor-crash',profile:'hardened',scheduled_rearm:true}));
test('saved and active service identity is recognized',()=>{assert.ok(S.isService({fixture:S.fixture}));assert.ok(S.isService({config:{fixture:S.fixture}}));assert.equal(S.isService({config:{hook:'after'}}),false);});
test('native PASS labels alone cannot make a passing service row',()=>{const e=record();assert.equal(S.caseVerdict(e,null),'AWAITING EVIDENCE');assert.equal(S.caseVerdict(e,{verdict:'PASS',checks:[]}), 'INCONCLUSIVE');});
test('final evaluator contract checks decide each case',()=>{const e=record();assert.equal(S.caseVerdict(e,report(e)),'PASS');const r=report(e);r.checks[1].verdict='FAIL';assert.equal(S.caseVerdict(e,r),'FAIL');});
test('incomplete evidence never yields a passing case',()=>{const e=record(),r=report(e);r.verdict='INCONCLUSIVE';assert.equal(S.caseVerdict(e,r),'INCONCLUSIVE');r.checks[1].verdict='FAIL';assert.equal(S.caseVerdict(e,r),'FAIL');});
test('relative timestamps subtract with BigInt before conversion',()=>{const e=record(),view=S.projection([e],report(e),{iterations:1});assert.equal(view.rows[0].relative_ms,.01);assert.equal(view.max_ns,'10000');assert.equal(view.rows[0].response,'reply 42');});
test('missing service data stays unmeasured',()=>{const v=S.projection([],null,{iterations:5});assert.equal(v.max_ns,null);assert.equal(v.client_pid,null);assert.equal(v.guard,'Unmeasured');assert.equal(v.rows.length,0);assert.equal(v.expected,25);});

test('temperature selection requires every boundary input and the rejection input',()=>{
  assert.throws(()=>S.startRequest(S.fixture,3,null,null,false,'temperature-alarm-v2'));
  assert.throws(()=>S.startRequest(S.fixture,4,null,null,false,'temperature-alarm-v1'),/supported service/,'superseded version');
  assert.throws(()=>S.startRequest(S.fixture,5,null,null,false,'unknown'));
  assert.deepEqual(S.startRequest(S.fixture,4,null,null,false,'temperature-alarm-v2'),{fixture:S.fixture,iterations:4,service_id:'temperature-alarm-v2'});
});

test('temperature rows show recorded input independently from reply and verdict',()=>{
  const e={...record(),request_value:'80000',reply_value:'0'};
  const config={iterations:3,service_contract:{id:'temperature-alarm-v1'}};
  assert.equal(S.serviceTitle(config),'Temperature alarm');
  const row=S.projection([e],report(e,'FAIL'),config).rows[0];
  assert.equal(row.request,'80 C input');assert.equal(row.response,'reply 0');assert.equal(row.measured_verdict,'FAIL');
  assert.equal(S.serviceTitle({service_id:'temperature-alarm-v1'}),'Temperature alarm');
});
test('host catalog decides which services can launch',()=>{
  try {
    S.setServices([...catalog,{id:'pressure-limit-v1',title:'Pressure limit',minimum:2,detail:'x',launchable:true,request_unit:'kPa'},
      {id:'pressure-limit-v0',title:'Old pressure',minimum:1,detail:'x',launchable:false},{id:'broken'}]);
    assert.deepEqual(S.launchable().map(s=>s.id),['increment-v1','temperature-alarm-v2','pressure-limit-v1']);
    assert.deepEqual(S.startRequest(S.fixture,2,null,null,false,'pressure-limit-v1'),{fixture:S.fixture,iterations:2,service_id:'pressure-limit-v1'});
    assert.throws(()=>S.startRequest(S.fixture,5,null,null,false,'pressure-limit-v0'),/supported service/);
    assert.throws(()=>S.startRequest(S.fixture,5,null,null,false,'broken'),/supported service/);
    assert.equal(S.serviceTitle({service_id:'pressure-limit-v0'}),'Old pressure');
    const row=S.projection([{...record(),request_value:'1200'}],null,{iterations:2,service_contract:{id:'pressure-limit-v1'}}).rows[0];
    assert.equal(row.request,'Request 1200 kPa');
  } finally { S.setServices(catalog); }
});
test('saved runs keep their recorded contract title and unit without a catalog entry',()=>{
  const config={iterations:1,service_contract:{id:'retired-v3',title:'Retired service',request_unit:'milli-degrees Celsius'}};
  assert.equal(S.serviceTitle(config),'Retired service');
  assert.equal(S.projection([{...record(),request_value:'80000'}],null,config).rows[0].request,'80 C input');
  assert.equal(S.formatRequest('41','unsigned integer'),'Request 41');
});
test('case grouping cannot pass missing iterations',()=>{const e=record();assert.equal(S.projection([e],report(e),{iterations:2}).summary[0].verdict,'INCONCLUSIVE');});
test('measured errno and owned exit are displayed without simulated motion',()=>{const e={...record('server_crash'),rpc_result:-1,errno:3,exit_signal:9,exit_code:-1};const v=S.projection([e],null,{iterations:1});assert.equal(v.rows[0].response,'ESRCH');assert.equal(v.rows[0].exit,'SIGKILL observed');assert.equal(v.plant,undefined);});
test('expired supervisor is distinct from confirmed complete cleanup',()=>{const e=record(),r=report(e);assert.equal(S.projection([e,{type:'supervisor',expired:1}],r,{iterations:1}).guard,'Watchdog expired');assert.equal(S.projection([e,{type:'supervisor',expired:0}],r,{iterations:1}).guard,'Cleanup confirmed');});
test('fault plan form values become host fault-plan fields with the same bounds',()=>{
  assert.deepEqual(S.faultPlan('after','5','3','5'),{fault_ms:5000,fault_duration_ms:3000});
  assert.deepEqual(S.faultPlan('delay','3','1.5','60'),{fault_ms:3000,fault_duration_ms:1500,delay_ms:60});
  assert.deepEqual(S.faultPlan('crash','4','3'),{fault_ms:4000,fault_duration_ms:3000});
  for(const hook of ['none','cpu'])assert.deepEqual(S.faultPlan(hook,'9','9','9'),{});
  for(const [hook,f,d,delay] of [['after','0.5','3'],['after','12.5','1'],['after','5','0.05'],['after','12','2.5'],
    ['after','x','3'],['delay','5','3','0'],['delay','5','3','1.5'],['delay','5','3','1001']])
    assert.throws(()=>S.faultPlan(hook,f,d,delay),undefined,`${hook} ${f} ${d} ${delay}`);
});
test('scheduled rearm time matches the host rule and the original 11 s default',()=>{
  assert.equal(S.rearmAt('after',{fault_ms:5000,fault_duration_ms:3000}),11000);
  assert.equal(S.rearmAt('crash',{fault_ms:5000,fault_duration_ms:3000}),11000);
  assert.equal(S.rearmAt('delay',{fault_ms:3000,fault_duration_ms:1000}),7000);
  assert.equal(S.rearmAt('after',{fault_ms:12000,fault_duration_ms:2000}),14500);
});
test('conveyor launch request carries the fault plan only when one is given',()=>{
  assert.deepEqual(S.startRequest('conveyor',5,'slow-reply','baseline',false,undefined,{fault_ms:3000,fault_duration_ms:1000,delay_ms:60}),
    {fixture:'conveyor',scenario:'slow-reply',profile:'baseline',scheduled_rearm:false,fault_ms:3000,fault_duration_ms:1000,delay_ms:60});
  assert.deepEqual(S.startRequest('conveyor',5,'normal','hardened',false,undefined,null),{fixture:'conveyor',scenario:'normal',profile:'hardened',scheduled_rearm:false});
});
test('rejections are shown by QNX errno name and marked when the contract expected them',()=>{
  const rejected={...record(),rpc_result:-1,errno:34,reply_value:'0',request_value:'151000',vector_errno:34};
  assert.equal(S.projection([rejected],null,{iterations:4,service_contract:{id:'temperature-alarm-v2'}}).rows[0].response,'ERANGE · expected rejection');
  assert.equal(S.projection([{...rejected,vector_errno:0}],null,{iterations:4}).rows[0].response,'ERANGE');
  assert.equal(S.projection([{...rejected,errno:999}],null,{iterations:4}).rows[0].response,'errno 999');
});
