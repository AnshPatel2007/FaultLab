const test=require('node:test');
const assert=require('node:assert/strict');
const M=require('../ui/model.js');
const start=100000000000000000n;
let sequence=0;
const e=(role,event,ms,values={})=>({role,event,time_ns:String(start+BigInt(Math.round(ms*1e6))),generation:1,receive_sequence:++sequence,a:'0',b:'0',c:'0',d:'1',...values});
function fixture(hook='after'){
  return [e('sensor','ready',-200,{a:'101',c:'30'}),e('controller','armed',-100),e('controller','state',-100,{a:'1'}),
    e('runner','run_start',0),e('plant','plant_state',0,{a:'500000',b:'0'}),
    e('plant','plant_state',4990,{a:'500000',b:'2495000'}),e('runner','fault_requested',5000),
    e('sensor',`hook_${hook}`,5001),e('runner','fault_stopped',5002,{a:'1',b:'101'}),
    e('controller','fault_detected',5003,{a:'1'}),e('controller','state',5003,{a:'2'}),
    e('plant','brake_applied',5004,{a:'1',b:'500000',c:'2502000'}),
    e('plant','stationary',5104,{a:'2527000',b:'1'}),e('runner','fault_released',8000,{a:'101'}),
    e('controller','state',8100,{a:'3'}),e('runner','rearm_requested',11000),
    e('controller','armed',11010,{a:'2',b:'7'}),e('controller','state',11010,{a:'1'}),
    e('runner','measurement_end',15000),e('runner','cleanup',15001),
    e('runner','child_exit',15002,{a:'1',b:'101'})];
}
test('before/after scenarios expose different boundaries only at recorded hook time',()=>{
  for(const hook of ['before','after']){
    const index=M.prepare(fixture(hook));
    assert.equal(M.scenario(index,4999).fault,undefined);
    assert.equal(M.scenario(index,5000.9).sensorState,'ready');
    const v=M.scenario(index,5001);
    assert.equal(v.sensorState,'stalled');assert.match(v.controllerTitle,/no response yet/);
    assert.equal(v.requestTone,hook==='before'?'blocked':'ok');
    assert.equal(v.replyTone,hook==='after'?'blocked':'idle');
    assert.match(v.ipcDetail,hook==='before'?/SEND boundary/:/REPLY boundary/);
    assert.equal(M.scenario(index,5003).controllerTitle,'Stop latched');
  }
});
test('only a measured timeout after an injected stall is described as expected',()=>{
  for(const hook of ['before','after']){
    const events=fixture(hook).map(p=>p.event==='fault_detected'?{...p,b:'260'}:p);
    assert.match(M.scenario(M.prepare(events),5003).ipcDetail,/expected request timeout.*ETIMEDOUT \/ 260/);
    assert.doesNotMatch(M.scenario(M.prepare(events),5002).ipcDetail,/expected request timeout/);
    for(const altered of [
      events.map(p=>p.event==='fault_detected'?{...p,b:'5'}:p),
      events.map(p=>p.event==='fault_detected'?{...p,a:'2'}:p),
      events.filter(p=>!p.event.startsWith('hook_')),
      events.map(p=>p.event.startsWith('hook_')?{...p,event:'hook_crash'}:p),
      events.map(p=>p.event.startsWith('hook_')?{...p,time_ns:String(start+5004000000n)}:p),
      events.map(p=>p.event==='fault_released'?{...p,time_ns:String(start+5002000000n)}:p)
    ])assert.doesNotMatch(M.scenario(M.prepare(altered),9000).ipcDetail,/expected request timeout/);
  }
});
test('recovery, accepted rearm, and backward seeking cannot reveal future outcomes',()=>{
  const index=M.prepare(fixture());
  assert.equal(M.scenario(index,5103.99).phase,'Braking');
  assert.match(M.scenario(index,5104).phase,/Stopped/);
  const released=M.scenario(index,8000);assert.equal(released.sensorState,'released');assert.equal(released.recovered,undefined);
  assert.match(M.scenario(index,8100).phase,/awaiting rearm/);
  assert.match(M.scenario(index,11000).phase,/awaiting rearm/);
  assert.match(M.scenario(index,11010).phase,/Rearmed/);
  const rewound=M.scenario(index,4999);assert.equal(rewound.rearmed,undefined);assert.equal(rewound.replaced,false);
  assert.equal(rewound.stages.some(([,p])=>p&&p.ms>4999),false);
  assert.equal(M.scenario(index,20000).sensorState,'released'); // Cleanup exit excluded.
});
test('a rearm or abort written to /dev/faultlab is named only when the runner recorded that source',()=>{
  const viaDevice=fixture().map(p=>p.event==='rearm_requested'?{...p,a:'3'}:p);
  assert.match(M.scenario(M.prepare(viaDevice),11010).detail,/written to \/dev\/faultlab\/control/);
  for(const source of ['1','2'])assert.doesNotMatch(M.scenario(M.prepare(fixture().map(p=>p.event==='rearm_requested'?{...p,a:source}:p)),11010).detail,/faultlab/);
  const aborted=a=>fixture().filter(p=>BigInt(p.time_ns)<start+6000000000n).concat([e('runner','aborted',6000,{a})]);
  assert.match(M.scenario(M.prepare(aborted('1')),6000).detail,/abort was recorded from \/dev\/faultlab\/control/);
  assert.doesNotMatch(M.scenario(M.prepare(aborted('0')),6000).detail,/faultlab/);
});
test('baseline plant can brake from its lease before the controller returns',()=>{
  const events=fixture().filter(x=>!['fault_detected','brake_applied','stationary'].includes(x.event)&&!(x.event==='state'&&x.a==='2'));
  events.push(e('plant','brake_applied',5200,{a:'6',b:'500000',c:'2600000'}),e('plant','stationary',5300,{a:'2625000'}));
  const index=M.prepare(events),v=M.scenario(index,5200);
  assert.equal(v.phase,'Braking');assert.match(v.detail,/lease expired/);
  assert.match(v.controllerTitle,/no response yet/);assert.equal(M.scenario(index,5300).stopped.ms,5300);
});
test('crash replacement identity and validation appear only when recorded',()=>{
  const events=fixture('crash').filter(x=>x.event!=='fault_released');
  events.push(e('runner','crash_killed',5002,{a:'101'}),e('runner','child_exit',5005,{a:'1',b:'101'}),
    e('runner','restart_attempt',5150,{a:'1',b:'2',c:'202'}),
    e('sensor','ready',5160,{a:'202',generation:2}),
    e('controller','sensor_validated',5260,{a:'2',b:'202',c:'10'}),e('controller','state',5260,{a:'3'}));
  const index=M.prepare(events);
  assert.equal(M.scenario(index,5002).sensorState,'crashed');
  const restarting=M.scenario(index,5150);assert.match(restarting.recoveryDetail,/PID 202/);assert.equal(restarting.replaced,false);
  const fresh=M.scenario(index,5160);assert.equal(fresh.sensorState,'replacement');assert.equal(fresh.generation,2);
  assert.equal(fresh.reply,'Awaiting validation');assert.match(fresh.identity,/PID 202/);
  assert.match(M.scenario(index,5260).reply,/validated/);
  assert.match(M.scenario(index,5260).phase,/awaiting rearm/);
});
test('failed replacement and exhausted restart never imply a healthy connection',()=>{
  const events=fixture('crash').filter(x=>!['fault_released','armed'].includes(x.event)&&!(x.event==='state'&&Number(x.a)!==2));
  events.push(e('runner','crash_killed',5002),e('sensor','ready',5160,{a:'202',generation:2}),
    e('runner','child_exit',5180,{a:'1',b:'202'}),e('runner','restart_exhausted',7000));
  const v=M.scenario(M.prepare(events),7500);assert.equal(v.sensorState,'crashed');assert.equal(v.replyTone,'blocked');assert.match(v.phase,/exhausted/);
});
test('CPU workers follow measured begin/sample/end and never invent utilization',()=>{
  const events=[e('runner','run_start',0),e('load_0','ready',-100),
    e('load_0','load_begin',5007,{a:'0'}),e('load_1','load_begin',5009,{a:'1'}),
    e('load_0','load_sample',5258,{b:'123456789',d:'4096'}),
    e('load_0','load_end',10001,{b:'2800000000',d:'0'}),e('load_1','load_end',10004,{b:'2900000000',d:'0'}),
    e('runner','measurement_end',15000)];
  const index=M.prepare(events);
  assert.equal(M.scenario(index,5006).workers.length,0);
  assert.equal(M.scenario(index,5008).workers[0].cpuMs,null);
  const sample=M.scenario(index,5258);assert.equal(sample.workers[0].cpuMs,123.456789);assert.equal(sample.workers[1].cpuMs,null);
  assert.equal(M.scenario(index,10002).phase,'CPU pressure active');
  const end=M.scenario(index,10004);assert.equal(end.phase,'CPU pressure ended');assert.equal(end.workers[0].cpuMs,2800);
  assert.equal(end.stages[1][1].ms,10004);
});
test('missing load end, unexpected plant brake, and abort remain visible',()=>{
  const events=[e('runner','run_start',0),e('load_0','load_begin',5000),e('runner','measurement_end',15000)];
  const missing=M.scenario(M.prepare(events),15000);assert.equal(missing.phase,'CPU completion unconfirmed');assert.equal(missing.workers[0].state,'End unrecorded');
  events.push(e('plant','brake_applied',6000,{b:'500000'}),e('plant','stationary',6100));
  assert.match(M.scenario(M.prepare(events),6200).phase,/Stopped/);
  events.push(e('runner','aborted',6300),e('runner','cleanup',6301),e('runner','child_exit',6302,{a:'1',b:'101'}));
  assert.equal(M.scenario(M.prepare(events),6400).phase,'Experiment aborted');
});
test('comparison aligns independent recorded fault times with precise large timestamps',()=>{
  const first=M.prepare(fixture());
  const shifted=fixture().map(x=>({...x,time_ns:String(BigInt(x.time_ns)+(x.event==='fault_requested'?125000000n:0n))}));
  const window=M.comparisonWindow([first,M.prepare(shifted)]);
  assert.deepEqual(window,{anchors:[5000,5125],start:-250,end:1000});
  assert.equal(M.comparisonWindow([first,M.prepare(fixture().filter(x=>x.event!=='fault_requested'))]),null);
  assert.equal(M.comparisonWindow([first,M.prepare(fixture().filter(x=>x.event!=='measurement_end'))]),null);
  assert.equal(M.comparisonWindow([first,M.prepare(fixture().filter(x=>x.role!=='plant'))]),null);
});
