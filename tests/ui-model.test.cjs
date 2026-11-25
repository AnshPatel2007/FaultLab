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
function slowRun(detect=false){
  const ev=(role,event,ms,a='0',b='0',c='0',d='0')=>({...e(role,event,ms,a,b,c),d});
  const events=[ev('runner','run_start',0),ev('sensor','ready',0,'100','5','30'),ev('controller','state',0,'1'),
    ev('plant','plant_state',0,'500000','0'),ev('runner','fault_requested',5000,'5','100'),ev('sensor','hook_delay',5001,'5000000'),
    ev('sensor','sample',5010,'501','0','1','5100000'),ev('sensor','sample',5020,'502','0','1','5300000'),
    ev('runner','fault_released',8000,'100'),ev('sensor','delay_end',8001,'300'),ev('sensor','sample',8010,'800','0','1','0'),
    ev('runner','measurement_end',15000)];
  if(detect)events.push(ev('controller','fault_detected',5012,'1','260'),ev('plant','brake_applied',5013,'5','500000','2500000'));
  return M.prepare(events);
}
test('slow reply shows the measured hold and a tolerated outcome',()=>{
  const index=slowRun();
  assert.equal(index.delays.length,2);
  const during=M.scenario(index,6000);
  assert.equal(during.sensorState,'slow');assert.equal(during.measuredDelayMs,5.3);assert.equal(during.requestedDelayMs,5);
  assert.equal(during.phase,'Slow replies · conveyor moving');assert.equal(during.reply,'⏱ Reply held 5.3 ms');
  assert.equal(during.stages[0][0],'Slow replies start');
  assert.deepEqual(M.ipcToken(during),{mode:'slow',tone:'warning',label:'Reply held 5.3 ms · answer arrives late'});
  const before=M.scenario(index,5015);
  assert.equal(before.measuredDelayMs,5.1,'only holds recorded up to this time are shown');
  const after=M.scenario(index,9000);
  assert.equal(after.sensorState,'ready');assert.equal(after.sensorTitle,'Sensor replying promptly again');
  assert.equal(after.phase,'Slow replies ended · no stop needed');assert.equal(after.reply,'✓ Replies on time');
  assert.equal(M.ipcToken(after).mode,'loop');
});
test('slow reply that trips the timeout is labelled as an injected timeout',()=>{
  const view=M.scenario(slowRun(true),5100);
  assert.equal(view.injectedTimeout,true);assert.match(view.ipcDetail,/injected slow reply \(ETIMEDOUT \/ 260\)/);
  assert.equal(view.phase,'Braking');
  assert.deepEqual(M.ipcToken(view),{mode:'timeout',tone:'fault',label:'Slow replies exceed the timeout · ETIMEDOUT'});
});
test('slow-reply lanes may keep moving: no recorded stop is not a missed deadline',()=>{
  const at=brake=>({brake:brake==null?null:{ms:5000+brake},stopped:null});
  assert.equal(M.deadlineState(at(),5000,120,50,true).state,'running');
  assert.equal(M.deadlineState(at(),5000,120,50,false).state,'missed');
  assert.equal(M.deadlineState(at(71.5),5000,120,50,true).state,'late','a recorded late brake still fails the limit');
  assert.equal(M.deadlineState(at(8.2),5000,120,50,true).state,'met');
  const one=M.raceSummary([{brakeMs:null,state:'running'},{brakeMs:8.2,state:'met'}],['Baseline','Hardened']);
  assert.equal(one.text,'Hardened stopped at +8.2 ms · Baseline still moving');
  assert.equal(M.raceSummary([{brakeMs:null,state:'missed'},{brakeMs:8.2,state:'met'}],['Baseline','Hardened']),null);
});
test('testbed summary states the measured platform service and any attribution',()=>{
  const testbed={observed:true,max_lateness_ns:'2229618',stalls:7,stall_time_ns:'6423001',per_cpu:[{cpu:0},{cpu:1}],
    stall_list:[{cpu:0,offset_ns:'2697160420',lateness_ns:'2027913'}]};
  const clean={metrics:{testbed},checks:[{name:'normal_motion',verdict:'PASS'}]};
  assert.match(M.testbedSummary(clean),/priority-60 probe on 2 CPUs saw a worst wake-up of 2\.2 ms, 7 wake-ups 2 ms or more late \(6\.4 ms/);
  assert.match(M.testbedSummary(clean),/No contract result depends on a testbed stall\.$/);
  const attributed={metrics:{testbed},checks:[{name:'normal_motion',verdict:'INCONCLUSIVE',attribution:'testbed'}]};
  assert.match(M.testbedSummary(attributed),/Attributed to the testbed, not the code: normal motion\.$/);
  assert.deepEqual(M.testbedStalls(clean),[{cpu:0,offsetMs:2697.16042,latenessMs:2.027913}]);
});
test('runs recorded before the probe say so and draw no stall markers',()=>{
  assert.match(M.testbedSummary({metrics:{},checks:[]}),/not recorded for this run/);
  assert.equal(M.testbedSummary(null),'');
  assert.deepEqual(M.testbedStalls({metrics:{}}),[]);
  const quiet={metrics:{testbed:{observed:true,max_lateness_ns:'900000',stalls:0,stall_time_ns:'0',per_cpu:[{cpu:0}],stall_list:[]}},checks:[]};
  assert.match(M.testbedSummary(quiet),/1 CPU saw a worst wake-up of 0\.9 ms, no wake-up 2 ms or more late\./);
});
