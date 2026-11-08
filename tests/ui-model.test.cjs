const test=require('node:test');
const assert=require('node:assert/strict');
const M=require('../ui/model.js');
const start=100000000000000000n;
function e(role,event,ms,a='0',b='0',c='0',generation=1){return {role,event,time_ns:String(start+BigInt(ms)*1000000n),a,b,c,generation,receive_sequence:ms+1};}
test('nanosecond subtraction stays precise beyond JavaScript integer range',()=>{
  assert.equal(M.relativeMs({time_ns:String(start+1234567n)},String(start)),1.234567);
});
test('replay uses measured position and holds between events',()=>{
  const events=[e('runner','run_start',0),e('plant','plant_state',10,'500000','100000'),e('plant','plant_state',100,'0','120000')];
  assert.equal(M.observation(events,50).plant.b,'100000');
  assert.equal(M.observation(events,120).plant.a,'0');
  assert.equal(M.observation(events,5).plant,undefined);
});
test('old sensor exit does not mark a replacement generation exited',()=>{
  const events=[e('runner','run_start',0),e('sensor','ready',1,'100','1','30'),e('sensor','ready',10,'101','1','30',2),e('runner','child_exit',11,'1','100','-9')];
  const sensor=M.observation(events).processes[0];
  assert.equal(sensor.generation,2);assert.equal(sensor.state,'ready');
});
test('measurement charts exclude cleanup gaps and keep actual overruns',()=>{
  const events=[e('runner','run_start',0),e('controller','tick',6000,'51000000'),e('controller','tick',15100,'10000000')];
  const ticks=M.observation(events).ticks;
  assert.equal(ticks.length,1);assert.equal(M.nsMs(ticks[0].a),51);
});
test('unmeasured values never render as zero',()=>{
  assert.equal(M.metricText(null),'—');assert.equal(M.metricText('0'),'0.0 ms');
});
test('brake deadline race uses only recorded brakes and the declared limit',()=>{
  const at=(brake,stopped)=>({brake:brake==null?null:{ms:5000+brake},stopped:stopped==null?null:{ms:5000+stopped}});
  assert.deepEqual(M.deadlineState(at(),5000,-20,50),{brakeMs:null,stopMs:null,limitMs:50,state:'before',elapsedMs:0});
  assert.equal(M.deadlineState(at(),5000,30,50).state,'waiting');
  assert.equal(M.deadlineState(at(),5000,50,50).state,'waiting');
  const missed=M.deadlineState(at(),5000,60.5,50);
  assert.equal(missed.state,'missed');assert.equal(missed.elapsedMs,60.5);
  const met=M.deadlineState(at(10.4,114.3),5000,500,50);
  const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-9,`${a} ≈ ${b}`);
  assert.equal(met.state,'met');near(met.elapsedMs,10.4);near(met.stopMs,114.3);
  assert.equal(M.deadlineState(at(206.1),5000,500,50).state,'late');
  assert.equal(M.deadlineState(at(50),5000,500,50).state,'met');
});
test('race summary waits for both recorded brakes and never divides by zero',()=>{
  const s=ms=>({brakeMs:ms});
  assert.equal(M.raceSummary([s(206.1),s(null)],['Baseline','Hardened']),null);
  const won=M.raceSummary([s(206.08),s(10.4)],['Baseline','Hardened']);
  assert.equal(won.faster,'Hardened');assert.equal(won.text,'Hardened braked 19.8× sooner');
  assert.equal(M.raceSummary([s(0),s(5)],['A','B']).text,'Both braked within 5.0 ms of each other');
  assert.equal(M.raceSummary([s(10),s(10.2)],['A','B']).text,'Both braked within 0.2 ms of each other');
});
test('stopping distance comes from recorded positions at the fault and at standstill',()=>{
  const events=[e('runner','run_start',0),e('plant','plant_state',4990,'500000','2495000'),e('runner','fault_requested',5000),
    e('plant','plant_state',5000,'500000','2500000'),e('plant','brake_applied',5010,'1','500000','2505000'),
    e('plant','stationary',5110,'2530000'),e('plant','plant_state',5120,'0','2530000'),e('runner','measurement_end',6000)];
  const index=M.prepare(events),view=M.scenario(index,5200);
  const stop=M.stoppingDistance(index,5000,view);
  assert.equal(stop.faultUm,2500000);assert.equal(stop.stopUm,2530000);assert.equal(stop.distanceUm,30000);assert.equal(stop.afterMs,110);
  assert.equal(M.stoppingDistance(index,5000,M.scenario(index,5050)),null);
});
test('IPC token follows the recorded blocking state, not invented messages',()=>{
  const hook=name=>({event:{event:name}});
  assert.equal(M.ipcToken({sensorState:'unmeasured'}).mode,'hidden');
  assert.equal(M.ipcToken({sensorState:'ready'}).mode,'loop');
  assert.deepEqual(M.ipcToken({sensorState:'stalled',hook:hook('hook_before')}),{mode:'send-blocked',tone:'warning',label:'SEND-blocked · sensor is not receiving'});
  assert.equal(M.ipcToken({sensorState:'stalled',hook:hook('hook_after')}).mode,'reply-blocked');
  assert.equal(M.ipcToken({sensorState:'stalled',hook:hook('hook_crash')}).mode,'reply-blocked');
  const timeout=M.ipcToken({sensorState:'stalled',hook:hook('hook_after'),detected:{},injectedTimeout:true});
  assert.equal(timeout.mode,'timeout');assert.match(timeout.label,/REPLY-blocked requests time out · ETIMEDOUT/);
  assert.equal(M.ipcToken({sensorState:'stalled',hook:hook('hook_before'),detected:{},injectedTimeout:false}).label,'Sensor requests fail · stop latched');
  assert.equal(M.ipcToken({sensorState:'crashed'}).mode,'lost');
  assert.match(M.ipcToken({sensorState:'replacement',generation:2}).label,/generation 2/);
});
test('scenario exposes the recorded hook and the injected timeout for the IPC view',()=>{
  const events=[e('runner','run_start',0),e('sensor','ready',0,'100','5','30'),e('controller','state',0,'1'),
    e('plant','plant_state',0,'500000','0'),e('runner','fault_requested',5000,'2'),e('sensor','hook_after',5001),
    e('controller','fault_detected',5003,'1','260'),e('runner','measurement_end',6000)];
  const index=M.prepare(events);
  const before=M.scenario(index,5002);
  assert.equal(before.hook.event.event,'hook_after');assert.equal(before.detected,undefined);assert.equal(M.ipcToken(before).mode,'reply-blocked');
  const after=M.scenario(index,5004);
  assert.equal(after.injectedTimeout,true);assert.equal(M.ipcToken(after).mode,'timeout');
});
