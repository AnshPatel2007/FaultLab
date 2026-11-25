(function (root) {
  'use strict';
  const label = value => String(value || '').replaceAll('_', ' ');
  const nsMs = value => value == null ? null : Number(BigInt(value)) / 1e6;
  function relativeMs(event, start) { return Number(BigInt(event.time_ns) - BigInt(start)) / 1e6; }
  const LIVE_BUFFER_MS = 2000;
  const MAX_INTERPOLATION_GAP_MS = 40;
  const JOURNEY_UM = 7500000; // 0.5 m/s for 15 s; identical scale for every run.
  function prepare(events) {
    const sorted = [...events].sort((a,b) => BigInt(a.time_ns) < BigInt(b.time_ns) ? -1 : BigInt(a.time_ns) > BigInt(b.time_ns) ? 1 : a.receive_sequence-b.receive_sequence);
    const start = sorted.find(e => e.event === 'run_start')?.time_ns ?? null;
    const end = sorted.find(e => e.event === 'measurement_end');
    const endMs = start != null && end ? Math.max(0,Math.min(15000,relativeMs(end,start))) : 15000;
    const timed = start == null ? [] : sorted.map(event=>({event,ms:relativeMs(event,start)}));
    const motion=timed.filter(p=>p.event.role==='plant'&&['plant_state','brake_applied','stationary'].includes(p.event.event)&&p.ms<=endMs).map(p=>{
      const e=p.event;
      // Brake/stationary records carry exact measured positions between periodic samples.
      if(e.event==='stationary')return {...p,position:Number(e.a),speed:0,braking:1,epoch:e.b};
      if(e.event==='brake_applied')return {...p,position:Number(e.c),speed:Number(e.b),braking:1,epoch:e.d};
      return {...p,position:Number(e.b),speed:Number(e.a),braking:Number(e.c),epoch:e.d};
    });
    // Sparse presentation evidence. Cleanup cannot masquerade as a scenario failure.
    const cleanup=timed.find(p=>p.event.event==='cleanup')?.ms??Infinity;
    const story=timed.filter(p=>p.ms<=endMs&&p.ms<cleanup&&
      !['tick','sample','plant_state','final'].includes(p.event.event));
    return {sorted,start,endMs,motion,story,ended:!!end,
      plants:timed.filter(p=>p.event.role==='plant'&&p.event.event==='plant_state'&&p.ms<=endMs),
      controllers:timed.filter(p=>p.event.role==='controller'&&p.event.event==='state'),
      sensors:timed.filter(p=>p.event.role==='sensor'&&p.event.event==='ready'),
      // Slow-reply fault: only replies the sensor actually held (measured hold in field d).
      delays:timed.filter(p=>p.event.role==='sensor'&&p.event.event==='sample'&&p.event.d!=null&&BigInt(p.event.d)>0n&&p.ms<=endMs),
      barriers:timed.filter(p=>['brake_applied','stationary','discontinuity','armed'].includes(p.event.event))};
  }
  // Upper bound: measurements are discrete facts; a future state never takes effect early.
  function upperBound(points, ms) {
    let lo=0,hi=points.length;
    while(lo<hi){const mid=(lo+hi)>>>1;if(points[mid].ms<=ms)lo=mid+1;else hi=mid;}
    return lo;
  }
  function frame(index, positionMs) {
    const atMs=Math.max(0,Math.min(index.endMs,positionMs));
    const i=upperBound(index.motion,atMs),left=index.motion[i-1],right=index.motion[i];
    let positionUm=left?.position??null,interpolated=false;
    const gap=!!(left&&right&&atMs>left.ms&&right.ms-left.ms>MAX_INTERPOLATION_GAP_MS);
    const barrier=left&&index.barriers[upperBound(index.barriers,left.ms)];
    if(left&&right&&atMs>left.ms&&!gap&&right.ms>left.ms&&
       left.event.generation===right.event.generation&&left.braking===right.braking&&left.epoch===right.epoch&&
       left.speed>0&&right.position>=positionUm&&(!barrier||barrier.ms>right.ms)){
      positionUm+=(right.position-positionUm)*(atMs-left.ms)/(right.ms-left.ms);
      interpolated=true;
    }
    return {atMs,sample:left?.event,positionUm,measuredPositionUm:left?.position??null,speedUmS:left?.speed??null,interpolated,gap,
      controller:index.controllers[upperBound(index.controllers,atMs)-1]?.event,
      sensor:index.sensors[upperBound(index.sensors,atMs)-1]?.event};
  }
  function journey(index, positionMs, discrete=false) {
    const origin=frame(index,0), current=frame(index,positionMs);
    if(!origin.sample||!current.sample||index.start==null)return null;
    const right=index.motion[upperBound(index.motion,0)];
    const exact=relativeMs(origin.sample,index.start)===0;
    const stationaryOrigin=right&&right.position===origin.positionUm&&right.ms-relativeMs(origin.sample,index.start)<=MAX_INTERPOLATION_GAP_MS;
    // Wait for a bounded origin at guest time zero. Late/missing start evidence
    // must not silently redefine the journey or stretch a fault run to the finish.
    if(!exact&&!origin.interpolated&&!stationaryOrigin)return null;
    const distanceUm=Math.max(0,(discrete?current.measuredPositionUm:current.positionUm)-origin.positionUm);
    const progress=Math.max(0,Math.min(1,distanceUm/JOURNEY_UM));
    const travelPx=distanceUm*528/JOURNEY_UM;
    return {originUm:origin.positionUm,distanceUm,progress,x:42+528*progress,beltOffset:travelPx%28};
  }
  class LivePlayback {
    constructor(){this.position=null;this.latest=null;this.lastNow=null;this.dataAt=null;this.ready=false;}
    ingest(latest,now){
      if(latest==null||latest<0)return;
      if(this.latest==null||latest>this.latest){this.latest=latest;this.dataAt=now;}
      if(this.position==null)this.position=Math.max(0,latest-LIVE_BUFFER_MS);
    }
    stale(now){return this.dataAt==null||now-this.dataAt>3000;}
    advance(now,paused=false,ended=false){
      const delta=this.lastNow==null?0:Math.max(0,Math.min(100,now-this.lastNow));this.lastNow=now;
      if(paused||(!ended&&this.stale(now))||this.position==null)return this.position;
      if(!this.ready){if(!ended&&this.latest-this.position<LIVE_BUFFER_MS)return this.position;this.ready=true;}
      this.position=Math.min(this.latest,this.position+delta);
      return this.position;
    }
  }
  function observation(events, positionMs = null) {
    const {sorted,start}=Array.isArray(events)?prepare(events):events;
    const chosen = start == null || positionMs == null ? sorted : sorted.filter(e => relativeMs(e,start) <= positionMs);
    const last = (role, event) => chosen.filter(e => e.role === role && e.event === event).at(-1);
    const plant = last('plant','plant_state');
    const controller = last('controller','state');
    const sensor = last('sensor','ready');
    const processes = new Map();
    const numbers = {1:'sensor',2:'controller',3:'plant',4:'load_0',5:'load_1',6:'load_2',7:'load_3'};
    for (const e of chosen) {
      if (e.event === 'ready') processes.set(e.role,{role:e.role,pid:e.a,generation:e.generation,priority:e.c,state:'ready'});
      if (e.event === 'fault_stopped') { const p=processes.get(numbers[e.a]); if(p && p.pid===e.b)p.state='stopped'; }
      if (e.event === 'fault_released') { const p=processes.get('sensor'); if(p && p.pid===e.a)p.state='resumed'; }
      if (e.event === 'child_exit') { const p=processes.get(numbers[e.a]); if(p && p.pid===e.b)p.state='exited'; }
    }
    const names = new Set(['fault_requested','fault_stopped','crash_killed','brake_applied','stationary','restart_attempt','restart_exhausted','sensor_validated','rearm_requested','rearm_rejected','armed','load_begin','load_end','aborted','measurement_end']);
    return {start, plant, controller, sensor, processes:[...processes.values()],
      elapsed: start == null || !chosen.length ? null : Math.max(0,relativeMs(chosen.at(-1),start)),
      timeline:chosen.filter(e=>names.has(e.event)), ticks:chosen.filter(e=>e.event==='tick' && start!=null && relativeMs(e,start)>=0 && relativeMs(e,start)<=15000)};
  }
  function metricText(value) { return value == null ? '—' : `${nsMs(value).toFixed(1)} ms`; }
  function faultAnchor(index) {
    return index.story.find(p=>p.event.event==='fault_requested')??
      index.story.find(p=>p.event.event==='load_begin')??null;
  }
  function scenario(index, positionMs) {
    const atMs=Math.max(0,Math.min(index.endMs,positionMs));
    const points=index.story.slice(0,upperBound(index.story,atMs));
    const last=(name,role)=>points.findLast(p=>p.event.event===name&&(!role||p.event.role===role));
    const first=(name,after=-Infinity)=>points.find(p=>p.event.event===name&&p.ms>=after);
    const fault=first('fault_requested'), anchor=fault?.ms??0;
    const hook=points.findLast(p=>['hook_before','hook_after','hook_crash'].includes(p.event.event));
    const killed=last('crash_killed'), released=last('fault_released');
    const ready=last('ready','sensor'), initial=points.find(p=>p.event.event==='ready'&&p.event.role==='sensor');
    const attempt=last('restart_attempt'), exhausted=last('restart_exhausted');
    const exit=points.findLast(p=>p.event.event==='child_exit'&&Number(p.event.a)===1);
    const replaced=!!(ready&&initial&&ready.event.generation>initial.event.generation);
    const validation=points.findLast(p=>p.event.event==='sensor_validated'&&p.ms>=anchor);
    const recovered=points.findLast(p=>p.event.role==='controller'&&p.event.event==='state'&&Number(p.event.a)===3&&p.ms>=anchor);
    const controller=last('state','controller'), detected=first('fault_detected',anchor);
    const brake=first('brake_applied',anchor), stopped=first('stationary',anchor);
    const rearmed=points.findLast(p=>p.event.role==='controller'&&p.event.event==='armed'&&Number(p.event.b)===7&&p.ms>=anchor);
    const rearmRequest=last('rearm_requested'), rejected=last('rearm_rejected'), aborted=last('aborted');
    const frameValue=frame(index,atMs);
    const gone=!!(ready&&exit&&exit.ms>=ready.ms&&String(exit.event.b)===String(ready.event.a));
    const stalled=!!(hook&&!killed&&(!released||released.ms<hook.ms));
    // Slow reply: recorded hold start/end, plus the latest measured hold at this time.
    const delayOn=last('hook_delay','sensor'), delayOff=last('delay_end','sensor');
    const slow=!!(delayOn&&(!delayOff||delayOff.ms<delayOn.ms));
    const lastHeld=(index.delays||[])[upperBound(index.delays||[],atMs)-1];
    const requestedDelayMs=delayOn?nsMs(delayOn.event.a):null, measuredDelayMs=lastHeld?nsMs(lastHeld.event.d):null;
    let sensorState=!ready?'unmeasured':gone||killed&&!replaced?'crashed':stalled?'stalled':slow?'slow':replaced?'replacement':released&&!delayOn?'released':'ready';
    let sensorTitle=({unmeasured:'Awaiting sensor',crashed:'Sensor lost',stalled:'Sensor suspended',slow:'Sensor replying slowly',replacement:'Replacement sensor',released:'Same sensor released',ready:delayOn?'Sensor replying promptly again':'Sensor ready'})[sensorState];
    const identity=ready?`PID ${ready.event.a} · generation ${ready.event.generation}`:'No readiness record';
    let request='Request → sensor',reply='Reply → controller',requestTone='idle',replyTone='idle';
    if(hook?.event.event==='hook_before') {request='× Held before receive';requestTone='blocked';reply='No reply available';}
    if(hook&&['hook_after','hook_crash'].includes(hook.event.event)) {request='✓ Request received';requestTone='ok';reply='× Reply withheld';replyTone='blocked';}
    if(slow) {request='✓ Request received';requestTone='ok';reply=`⏱ Reply held ${(measuredDelayMs??requestedDelayMs).toFixed(1)} ms`;replyTone='blocked';}
    if((released||replaced)&&!slow) {request=replaced?'New sensor endpoint':delayOn?'Prompt replies resumed':'Sensor released';
      reply=recovered||validation?'✓ Fresh samples validated':delayOn&&!detected?'✓ Replies on time':'Awaiting validation';
      requestTone=replyTone=recovered||validation||delayOn&&!detected?'ok':'idle';}
    if(sensorState==='crashed') {reply='× Sensor connection lost';replyTone='blocked';}
    let controllerTitle=controller?['Disarmed','Control loop running','Stop latched','Recovered · rearm required'][Number(controller.event.a)]:'Awaiting controller';
    if(stalled&&!detected)controllerTitle='Sensor held · no response yet';
    if(slow&&!detected)controllerTitle='Control loop running · replies arrive late';
    const boundary=hook?.event.event==='hook_before'?'SEND boundary':hook?'REPLY boundary':null;
    // QNX errno.h: ETIMEDOUT = 260. Only a preceding recorded stall hook
    // identifies this timeout as the injected test's expected response.
    const injectedTimeout=detected&&Number(detected.event.a)===1&&Number(detected.event.b)===260&&(
      (hook&&['hook_before','hook_after'].includes(hook.event.event)&&hook.ms<=detected.ms&&(!released||released.ms>=detected.ms))||
      (delayOn&&delayOn.ms<=detected.ms&&(!delayOff||delayOff.ms>=detected.ms)));
    const response=injectedTimeout?` · expected request timeout after the injected ${delayOn?'slow reply':'stall'} (ETIMEDOUT / 260)`:
      detected&&Number(detected.event.a)===1?` · sensor request failed (QNX error ${detected.event.b})`:
      detected&&Number(detected.event.a)===3?' · control cycle overran its 40 ms budget':'';
    const ipcDetail=detected?`Controller detected fault at ${(detected.ms/1000).toFixed(3)} s${response}.`:
      stalled?`${boundary}: the sensor hook is recorded; no controller fault response has been recorded yet.`:
      slow?`Slow reply: the sensor holds each request ${requestedDelayMs.toFixed(1)} ms before replying${measuredDelayMs!=null?` (last measured ${measuredDelayMs.toFixed(1)} ms)`:''}; no controller fault response has been recorded.`:
      fault&&!hook?'Fault requested; awaiting sensor hook evidence.':'Protocol diagram; states change only when QNX records arrive.';
    const workers=[];
    for(const p of points.filter(p=>p.event.event==='load_begin')) {
      if(workers.some(w=>w.role===p.event.role))continue;
      const end=points.findLast(q=>q.event.role===p.event.role&&q.event.event==='load_end');
      const sample=points.findLast(q=>q.event.role===p.event.role&&q.event.event==='load_sample');
      const measured=end??sample;
      workers.push({role:p.event.role,cpu:Number(p.event.a),active:!end&&!aborted&&atMs<index.endMs,
        state:end?(Number(end.event.d)===0?'Finished':'Interrupted'):aborted?'Aborted':index.ended&&atMs>=index.endMs?'End unrecorded':'Executing',
        cpuMs:measured&&!(end&&Number(end.event.d)!==0&&Number(end.event.b)===0)?nsMs(measured.event.b):null,
        iterations:sample?.event.d??null,atMs:measured?.ms??p.ms});
    }
    let phase=frameValue.sample?(frameValue.speedUmS>0?'Conveyor moving':'Conveyor stopped'):'Awaiting plant evidence';
    let tone='normal',detail='The conveyor follows measured plant positions.';
    if(workers.length){phase=workers.some(w=>w.active)?'CPU pressure active':workers.some(w=>w.state==='End unrecorded')?'CPU completion unconfirmed':'CPU pressure ended';detail='Worker CPU time is measured separately. Continued conveyor motion is the expected result.';}
    if(fault){phase='Fault requested';tone='warning';detail='Waiting for the recorded control and plant response.';}
    if(delayOn&&!brake){phase=slow?'Slow replies · conveyor moving':'Slow replies ended · no stop needed';tone=slow?'warning':'normal';
      detail=slow?`The sensor holds each request ${requestedDelayMs.toFixed(1)} ms. No brake has been recorded.`:'The controller tolerated the slow replies; the conveyor never stopped.';}
    if(brake){phase='Braking';tone='warning';detail=Number(brake.event.a)===6?'The plant lease expired; the independent plant applied its brake.':'The plant recorded a brake command.';}
    if(stopped){phase='Stopped · waiting for recovery';tone='warning';detail='The plant has recorded zero speed. Recovery does not automatically rearm it.';}
    if(recovered&&Number(controller?.event.a)===3){phase='Recovered · awaiting rearm';tone='recovered';detail='Fresh sensor samples are validated. An explicit accepted rearm is required to move again.';}
    if(rearmed&&Number(controller?.event.a)===1){phase='Rearmed · conveyor running';tone='normal';detail=`QNX accepted the rearm request${Number(rearmRequest?.event.a)===3?' written to /dev/faultlab/control':''}. Motion follows subsequent plant measurements.`;}
    if(exhausted){phase='Recovery exhausted · stop held';tone='fault';detail='The supervisor recorded that its restart budget was exhausted.';}
    if(aborted){phase='Experiment aborted';tone='fault';detail=`An abort was recorded${Number(aborted.event.a)===1?' from /dev/faultlab/control':''}. Only received plant measurements are shown.`;}
    if(rejected&&(!rearmed||rejected.ms>rearmed.ms))detail+=' The last rearm request was rejected.';
    const stages=delayOn&&!brake?[['Slow replies start',delayOn],['Prompt replies again',delayOff]]:fault||brake||detected?[
      [fault?'Fault':'Fault detected',fault??detected],['Brake',brake],['Stationary',stopped],['Recovered',recovered],['Rearmed',rearmed]
    ]:workers.length?[
      ['Load starts',first('load_begin')],['Load ends',workers.every(w=>!w.active)&&points.filter(p=>p.event.event==='load_end').length===workers.length?last('load_end'):null]
    ]:[['Running',points.find(p=>p.event.event==='armed')]];
    return {atMs,phase,tone,detail,sensorState,sensorTitle,identity,initial,generation:ready?.event.generation,replaced,attempt,exhausted,
      request,reply,requestTone,replyTone,controllerTitle,ipcDetail,workers,stages,fault,brake,stopped,recovered,rearmed,rearmRequest,
      hook,detected,injectedTimeout:!!injectedTimeout,slow,delayRun:!!delayOn,requestedDelayMs,measuredDelayMs,
      recoveryDetail:attempt?`Restart attempt ${attempt.event.a} · new PID ${attempt.event.c} · generation ${attempt.event.b}`:released?`Original PID ${released.event.a} resumed; no replacement process.`:'No replacement has been recorded.'};
  }
  function comparisonWindow(indices) {
    if(indices.length!==2) return null;
    const anchors=indices.map(faultAnchor);
    if(indices.some((index,i)=>!index.ended||!anchors[i]||anchors[i].event.event!=='fault_requested'||
      !frame(index,anchors[i].ms).sample))return null;
    const start=Math.max(-250,...anchors.map(p=>-p.ms));
    const end=Math.min(1000,...indices.map((index,i)=>index.endMs-anchors[i].ms));
    if(end<=0)return null;
    return {anchors:anchors.map(p=>p.ms),start,end};
  }
  // Brake-deadline race for one run at a time relative to its own fault request.
  // `view` is M.scenario() at that same time, so only already-recorded brake and
  // stationary events can appear; the limit is the run's declared contract.
  // `tolerant`: a slow-reply run may legitimately keep moving (the evaluator's delay_tolerated
  // outcome), so no recorded stop is "running", not a missed deadline. A recorded brake is
  // still judged against the declared limit, exactly like the evaluator's fault_to_brake.
  function deadlineState(view, anchorMs, relativeMs, limitMs, tolerant=false) {
    const brakeMs=view?.brake?view.brake.ms-anchorMs:null;
    const stopMs=view?.stopped?view.stopped.ms-anchorMs:null;
    const base={brakeMs,stopMs,limitMs};
    if(brakeMs!=null)return {...base,state:brakeMs<=limitMs?'met':'late',elapsedMs:brakeMs};
    if(relativeMs<0)return {...base,state:'before',elapsedMs:0};
    if(tolerant)return {...base,state:'running',elapsedMs:relativeMs};
    return {...base,state:relativeMs>limitMs?'missed':'waiting',elapsedMs:relativeMs};
  }
  // How many times sooner the faster lane braked; null until both brakes are recorded.
  function raceSummary(states, titles) {
    if(states.length!==2)return null;
    const braked=states.findIndex(s=>s.brakeMs!=null);
    if(braked>=0&&states[1-braked].brakeMs==null&&states[1-braked].state==='running')
      return {faster:titles[braked],slower:titles[1-braked],ratio:null,
        text:`${titles[braked]} stopped at +${states[braked].brakeMs.toFixed(1)} ms · ${titles[1-braked]} still moving`};
    if(states.some(s=>s.brakeMs==null))return null;
    const order=[0,1].sort((a,b)=>states[a].brakeMs-states[b].brakeMs);
    const fast=states[order[0]], slow=states[order[1]];
    const ratio=fast.brakeMs>0?slow.brakeMs/fast.brakeMs:null;
    return {faster:titles[order[0]],slower:titles[order[1]],ratio,
      text:ratio&&ratio>=1.05?`${titles[order[0]]} braked ${ratio.toFixed(1)}× sooner`:
        `Both braked within ${Math.abs(slow.brakeMs-fast.brakeMs).toFixed(1)} ms of each other`};
  }
  // Recorded parcel position at the fault request and, once recorded, at standstill.
  function stoppingDistance(index, anchorMs, view) {
    const atFault=frame(index,anchorMs);
    if(!atFault.sample||!view?.stopped)return null;
    const atStop=frame(index,view.stopped.ms);
    if(!atStop.sample)return null;
    return {faultUm:atFault.positionUm,stopUm:atStop.positionUm,
      distanceUm:atStop.positionUm-atFault.positionUm,afterMs:view.stopped.ms-anchorMs};
  }
  // Schematic message token for the controller↔sensor diagram. It shows the recorded
  // IPC state (one representative message), not individual 10 ms requests.
  function ipcToken(view) {
    if(!view||view.sensorState==='unmeasured')return {mode:'hidden',tone:'idle',label:''};
    if(view.sensorState==='crashed')return {mode:'lost',tone:'fault',label:'Sensor process gone · requests fail'};
    if(view.sensorState==='slow'){
      const held=(view.measuredDelayMs??view.requestedDelayMs??0).toFixed(1);
      if(!view.detected)return {mode:'slow',tone:'warning',label:`Reply held ${held} ms · answer arrives late`};
      return {mode:'timeout',tone:'fault',label:view.injectedTimeout?'Slow replies exceed the timeout · ETIMEDOUT':
        Number(view.detected.event?.a)===3?'Slow replies overran the control cycle · stop latched':'Slow replies · stop latched'};
    }
    if(view.sensorState==='stalled'){
      const send=view.hook?.event.event==='hook_before';
      if(view.detected)return {mode:'timeout',tone:'fault',label:view.injectedTimeout?
        `${send?'SEND':'REPLY'}-blocked requests time out · ETIMEDOUT`:'Sensor requests fail · stop latched'};
      return send?{mode:'send-blocked',tone:'warning',label:'SEND-blocked · sensor is not receiving'}:
        {mode:'reply-blocked',tone:'warning',label:'REPLY-blocked · received, no reply'};
    }
    if(view.sensorState==='replacement')return {mode:'loop',tone:'ok',label:`Requests to replacement · generation ${view.generation}`};
    return {mode:'loop',tone:'ok',label:'Request → reply'};
  }
  // Readable comparison choices: "Reply withheld · fault 5–8 s · Nov 8, 7:47 PM".
  const seconds=ms=>`${Number(ms)/1000}`;
  function compareFault(run,titles){
    const fault=run.hook==='delay'?`${titles.delay||'Slow reply'} ${Number(BigInt(run.delay_ns||'0'))/1e6} ms`:(titles[run.hook]||run.hook);
    return `${fault} · fault ${seconds(run.fault_ms)}–${seconds(run.release_ms)} s`;
  }
  const verdictWord=v=>['PASS','FAIL','INCONCLUSIVE'].includes(v)?v:'saved';
  function compareRunLabel(run,titles,when){
    return `${run.profile==='baseline'?'Baseline':'Hardened'} · ${compareFault(run,titles)} · ${when(run.started_utc)} · ${verdictWord(run.verdict)}`;
  }
  function comparePairLabel(pair,byId,titles,when){
    const baseline=byId.get(pair.baseline),hardened=byId.get(pair.hardened);
    if(!baseline||!hardened)return `${pair.baseline} vs ${pair.hardened}`;
    return `${pair.featured?'Featured · ':''}${compareFault(baseline,titles)} · ${when(baseline.started_utc)} — baseline ${verdictWord(baseline.verdict)} vs hardened ${verdictWord(hardened.verdict)}`;
  }
  // Runs that can be Run B for this Run A: same match key, other profile, nearest in time first.
  function compareMatches(first,runs){
    if(!first?.match)return [];
    const t=r=>Date.parse(r.started_utc);
    return runs.filter(r=>r.match===first.match&&r.profile!==first.profile&&r.run_id!==first.run_id)
      .sort((a,b)=>Math.abs(t(a)-t(first))-Math.abs(t(b)-t(first))||t(b)-t(a));
  }
  // Labels must stay distinguishable in a <select>; repeat labels get " (2)", " (3)"…
  function uniqueLabels(labels){const seen=new Map();return labels.map(l=>{const n=(seen.get(l)||0)+1;seen.set(l,n);return n>1?`${l} (${n})`:l;});}
  /* Testbed probe evidence (report.metrics.testbed): did the QNX target itself deliver
     real-time service? Runs recorded before the probe existed say so plainly. */
  function testbedSummary(report){
    const testbed=report?.metrics?.testbed;
    if(!report)return '';
    if(!testbed?.observed)return 'Testbed timing was not recorded for this run (recorded before the FaultLab probe existed).';
    const attributed=(report.checks||[]).filter(c=>c.attribution==='testbed').map(c=>label(c.name));
    const cpus=(testbed.per_cpu||[]).length;
    const stalls=testbed.stalls===0?'no wake-up 2 ms or more late':
      `${testbed.stalls} wake-up${testbed.stalls===1?'':'s'} 2 ms or more late (${metricText(testbed.stall_time_ns)} of lost service in total)`;
    return `Testbed: a priority-60 probe on ${cpus} CPU${cpus===1?'':'s'} saw a worst wake-up of ${metricText(testbed.max_lateness_ns)}, ${stalls}. `+
      (attributed.length?`Attributed to the testbed, not the code: ${attributed.join(', ')}.`:'No contract result depends on a testbed stall.');
  }
  function testbedStalls(report){
    return (report?.metrics?.testbed?.stall_list||[]).map(s=>({cpu:s.cpu,offsetMs:nsMs(s.offset_ns),latenessMs:nsMs(s.lateness_ns)}));
  }
  /* Plain-language result of a finished conveyor run. Every number comes from the run's own
     report and configuration; every mechanism from its recorded events (view = scenario()
     at the end of the run). Nothing here can change a verdict. */
  const limitText=ns=>{const v=nsMs(ns);return v==null?'—':Number.isInteger(v)?`${v} ms`:`${v.toFixed(1)} ms`;};
  const atText=ms=>`${(ms/1000).toFixed(2)} s`;
  function joinList(items){return items.length>1?`${items.slice(0,-1).join(', ')} and ${items.at(-1)}`:items[0]||'';}
  function checkList(checks){
    return joinList(checks.map(c=>c.measured_ns!=null&&c.limit_ns!=null?
      `${label(c.name)} (${metricText(c.measured_ns)}, limit ${limitText(c.limit_ns)})`:label(c.name)));
  }
  function verdictClause(report){
    const checks=report.checks||[],failed=checks.filter(c=>c.verdict==='FAIL');
    const attributed=checks.filter(c=>c.attribution==='testbed');
    const open=checks.filter(c=>c.verdict==='INCONCLUSIVE'&&c.attribution!=='testbed');
    const parts=[];
    if(failed.length)parts.push(`Failed: ${checkList(failed)}.`);
    if(attributed.length)parts.push(`Measured testbed stalls account for ${checkList(attributed)}, so ${attributed.length===1?'it reads':'they read'} INCONCLUSIVE (testbed) instead of FAIL: the platform, not the code, missed real-time service.`);
    if(open.length)parts.push(`No pass or fail claim for ${checkList(open)}.`);
    if(!parts.length&&report.verdict==='PASS')parts.push(`All ${checks.length} contract checks passed.`);
    return parts.join(' ');
  }
  function resultSummary(config, report, view){
    if(!config||!report)return '';
    const m=report.metrics||{},checks=report.checks||[];
    const evidence=checks.find(c=>c.name==='evidence_complete');
    if(evidence&&evidence.verdict!=='PASS')
      return `The recorded evidence is incomplete (${String(evidence.detail||'no detail').split(';')[0].trim()}), so FaultLab makes no pass or fail claim about this run.`;
    const brake=m.fault_to_brake_ns,stationary=m.fault_to_stationary_ns,gap=m.controller_max_gap_ns;
    const at=view?.fault?atText(view.fault.ms):Number.isFinite(config.fault_ms)?atText(config.fault_ms):null;
    const budget=limitText(config.cycle_limit_ns??'40000000');
    const response=brake!=null?`it braked ${metricText(brake)} after the fault${stationary!=null?` and the belt was stationary at ${metricText(stationary)}`:''}`:'';
    const bounded=config.rpc_timeout_ns?`${limitText(config.rpc_timeout_ns)} bounded call`:'bounded call';
    const timedOut=view?.injectedTimeout&&response?` The controller’s ${bounded} timed out, so ${response}.`:'';
    const overran=view?.detected&&Number(view.detected.event.a)===3;
    const rearm=view?.rearmed?` The belt stayed stopped until ${Number(view.rearmRequest?.event.a)===3?'a rearm written to /dev/faultlab/control':'an explicit rearm'} was accepted at ${atText(view.rearmed.ms)}.`:'';
    let story;
    if(config.hook==='before'||config.hook==='after'){
      const what=config.hook==='before'?'the sensor was frozen before it received the controller’s request':'the sensor received a request and was frozen before replying';
      story=`${at?`At ${at}`:'During the run'} ${what}.`;
      if(view?.brake&&Number(view.brake.event.a)===6)
        story+=` The unbounded call left the controller blocked for ${metricText(gap)}; the belt braked only when the plant’s own ${limitText(config.lease_ns)} command lease expired, ${metricText(brake)} after the fault.`;
      else story+=timedOut||(response?` The controller responded: ${response}.`:'');
      story+=rearm;
    }else if(config.hook==='delay'){
      story=`${at?`From ${at}`:'During the run'} the sensor held every reply ${limitText(config.delay_ns)}.`;
      if(m.delay_outcome==='tolerated')
        story+=` The controller waited for each reply and the belt kept moving; its slowest control cycle took ${metricText(gap)} against the ${budget} budget.`;
      else if(timedOut)story+=timedOut;
      else if(overran&&response)story+=` Waiting for each reply overran the ${budget} control-cycle budget (${metricText(gap)}), so the controller stopped the line: ${response}.`;
      else if(response)story+=` The controller responded: ${response}.`;
    }else if(config.hook==='crash'){
      story=`${at?`At ${at}`:'During the run'} the sensor process was killed.${response?` The controller stopped the line: ${response}.`:''}`;
      if(view?.replaced&&m.sensor_recovery_ns!=null)story+=` A replacement sensor process (generation ${view.generation}) was validated ${metricText(m.sensor_recovery_ns)} after the crash.`;
      story+=rearm;
    }else if(config.hook==='cpu'){
      const workers=Array.isArray(m.load_workers)?m.load_workers:[];
      const shares=workers.map(w=>Math.round(Number(w.cpu_fraction)*100)).filter(Number.isFinite);
      const share=shares.length?` (each received ${Math.min(...shares)===Math.max(...shares)?`${shares[0]}%`:`${Math.min(...shares)}–${Math.max(...shares)}%`} of its window as CPU time)`:'';
      const window=Number.isFinite(config.load_start_ms)&&Number.isFinite(config.load_end_ms)?`From ${atText(config.load_start_ms)} to ${atText(config.load_end_ms)}`:'During the load window';
      story=`${window} a priority-${config.load_priority??'?'} worker loaded each of the ${workers.length||config.configured_cpus||'?'} CPUs${share}. The controller kept its cycle: slowest ${metricText(gap)} against the ${budget} budget.`;
    }else{
      const worst=(m.testbed?.stall_list||[]).reduce((a,s)=>!a||BigInt(s.lateness_ns)>BigInt(a.lateness_ns)?s:a,null);
      const explained=checks.some(c=>c.attribution==='testbed')&&worst;
      story='No fault was injected';
      if(explained)story+=`, but at ${atText(nsMs(worst.offset_ns))} the testbed probe found CPU ${worst.cpu} unavailable for ${metricText(worst.lateness_ns)}.${overran?` The controller’s cycle overran its ${budget} budget (${metricText(gap)}) and it stopped the belt.`:''}`;
      else if(view?.brake)story+=`, but the controller stopped the belt at ${atText(view.brake.ms)}.`;
      else story+=`. The belt ran the whole ${Number.isFinite(config.duration_ms)?`${config.duration_ms/1000} s`:'observation'}; the controller’s slowest cycle took ${metricText(gap)} against the ${budget} budget.`;
    }
    const diagnostic=config.diagnostic_trace?' Kernel tracing was on, so this diagnostic run is excluded from timing qualification.':'';
    return `${story} ${verdictClause(report)}${diagnostic}`.replace(/\s+/g,' ').trim();
  }
  /* Guided first visit to the hosted replay: each step names demo-catalog keys and runs only
     when every run it needs is present in the saved evidence. */
  const TOUR=[
    {id:'brake',keys:['hardened'],action:'inspect',title:'Watch a bounded call stop the line',
      detail:'The sensor freezes mid-request. A TimerTimeout-bounded MsgSend trips the brake.'},
    {id:'race',keys:['baseline','hardened'],action:'compare',title:'Race it against an unbounded call',
      detail:'Same fault, same binaries. Only the timeout differs.'},
    {id:'testbed',keys:['testbed-vm-pause'],action:'select',title:'Blame the platform, not the code',
      detail:'The whole VM was frozen. The probe measured it, so the code is not blamed.'},
    {id:'service',keys:['temperature-bug'],action:'select',title:'Catch a bug with a two-file contract',
      detail:'A deliberate 80 °C boundary defect, found by native IPC cases on QNX.'},
  ];
  function tourSteps(history){
    const byKey=new Map((history||[]).filter(r=>typeof r?.featured==='string').map(r=>[r.featured,r.run_id]));
    return TOUR.filter(step=>step.keys.every(k=>byKey.has(k))).map(step=>({...step,runs:step.keys.map(k=>byKey.get(k))}));
  }
  // Short description of what kind of run a saved-evidence row is.
  function runKind(row){
    if(row?.fixture&&row.fixture!=='conveyor')return `Service contract · ${row.iterations??'?'} iteration${row.iterations===1?'':'s'}`;
    const kind=row?.profile==='baseline'?'Unbounded IPC (baseline)':row?.profile==='hardened'?'Bounded IPC (hardened)':label(row?.profile||'unknown profile');
    return row?.diagnostic_trace?`Kernel trace · ${kind}`:kind;
  }
  const api={label,nsMs,relativeMs,prepare,frame,journey,JOURNEY_UM,LivePlayback,LIVE_BUFFER_MS,observation,metricText,scenario,faultAnchor,comparisonWindow,
    deadlineState,raceSummary,stoppingDistance,ipcToken,compareRunLabel,comparePairLabel,compareMatches,uniqueLabels,testbedSummary,testbedStalls,
    resultSummary,tourSteps,runKind};
  if (typeof module==='object' && module.exports) module.exports=api; else root.FaultLabModel=api;
})(globalThis);
