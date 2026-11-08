// Read-only integration against preserved QNX runs and the local HTTP asset server.
// Does not launch native experiments or constitute browser visual verification.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {spawnSync}=require('node:child_process');
const M=require('../ui/model.js');
const root=path.join(__dirname,'..');
const digest=value=>crypto.createHash('sha256').update(value).digest('hex');
async function main(){
  const stamp=new Date().toISOString().replace(/[-:]/g,'').replace(/\.\d+Z$/,'Z');
  const directory=path.join(root,'artifacts',`motion-ui-${stamp}`);fs.mkdirSync(directory);
  const report={started_utc:new Date().toISOString(),scope:'Host playback/model and HTTP asset checks against preserved QNX evidence; no new native run or browser visual pass',state:'RUNNING',runs:[],assets:[],checks:[]};
  const save=()=>fs.writeFileSync(path.join(directory,'report.json'),JSON.stringify(report,null,2)+'\n');save();
  try{
    const files=['ui-model.test.cjs','ui-service.test.cjs','ui-motion.test.cjs','ui-playback.test.cjs','ui-scenario.test.cjs'];
    const result=spawnSync(process.execPath,['--test',...files.map(file=>path.join(__dirname,file))],{encoding:'utf8'});
    fs.writeFileSync(path.join(directory,'node-tests.log'),result.stdout+result.stderr);
    assert.equal(result.status,0);const count=Number(result.stdout.match(/(?:#|ℹ) tests (\d+)/)?.[1]);assert.ok(count>0);report.checks.push({name:'node_model_and_application_tests',result:'PASS',tests:count});
    const sessionFile=path.join(root,'artifacts/reliability-20261106T033704Z/report.json');
    const sessionBytes=fs.readFileSync(sessionFile),session=JSON.parse(sessionBytes);
    report.original_reliability_sha256=digest(sessionBytes);
    const chosen=['normal','stall-after-hold','stall-after-rearm','crash-rearm'].map(name=>session.runs.find(r=>r.case===name&&r.actual==='PASS'));
    chosen.push(session.runs.find(r=>r.case==='stall-before-hold'&&r.actual!=='PASS'));
    for(const run of chosen){
      assert.ok(run);const file=path.join(root,'artifacts',run.run_id,'events.jsonl');
      const bytes=fs.readFileSync(file),events=bytes.toString('utf8').trim().split(/\r?\n/).map(JSON.parse),index=M.prepare(events);
      let count=0,interpolated=0,gaps=0,previous=-Infinity;
      for(let time=0;time<=index.endMs;time+=1000/60){
        const frame=M.frame(index,time);if(frame.positionUm==null)continue;
        assert.ok(frame.positionUm>=previous,`${run.run_id}: no reversal`);previous=frame.positionUm;
        const left=index.motion.findLast(p=>p.ms<=time),right=index.motion.find(p=>p.ms>time);
        assert.ok(frame.positionUm>=left.position,`${run.run_id}: no backward extrapolation`);
        if(frame.interpolated){assert.ok(right&&frame.positionUm<=right.position,`${run.run_id}: bounded interpolation`);interpolated++;}
        else assert.equal(frame.positionUm,left.position);
        if(frame.gap)gaps++;count++;
      }
      let stops=0;
      for(const point of index.motion.filter(p=>p.event.event==='stationary')){
        const frame=M.frame(index,point.ms);assert.equal(frame.positionUm,point.position);assert.equal(frame.speedUmS,0);stops++;
      }
      assert.equal(M.frame(index,50000).positionUm,M.frame(index,index.endMs).positionUm);
      // Stream real records into the same playback clock in one-second batches.
      const clock=new M.LivePlayback();let liveIndex=M.prepare([]),batch=-1,liveFrames=0,movingFrames=0,lastPosition=null;
      for(let now=0;now<=18000;now+=1000/60){
        const nextBatch=Math.floor(now/1000);
        if(nextBatch!==batch){batch=nextBatch;const cutoff=now-500;liveIndex=M.prepare(events.filter(e=>M.relativeMs(e,index.start)<=cutoff));clock.ingest(liveIndex.plants.at(-1)?.ms,now);}
        const time=clock.advance(now);if(time==null)continue;
        const frame=M.frame(liveIndex,time);if(frame.positionUm==null)continue;
        assert.ok(time<=clock.latest);if(lastPosition!=null&&frame.positionUm>lastPosition)movingFrames++;
        lastPosition=frame.positionUm;liveFrames++;
      }
      assert.ok(interpolated>0&&movingFrames>0);
      assert.equal(digest(fs.readFileSync(file)),digest(bytes));
      report.runs.push({run_id:run.run_id,case:run.case,native_verdict_unchanged:run.actual,events:events.length,frames:count,interpolated_frames:interpolated,gap_frames:gaps,exact_stops_checked:stops,batched_live_frames:liveFrames,live_moving_frames:movingFrames,events_sha256:digest(bytes)});save();
    }

    // Scenario projections use the actual nine conveyor cases in the completed qualification.
    const qualificationFile=path.join(root,'artifacts/reliability-20261107T013301Z/report.json');
    const qualificationBytes=fs.readFileSync(qualificationFile),qualification=JSON.parse(qualificationBytes);
    report.qualification_sha256=digest(qualificationBytes);report.scenarios=[];
    const indices=new Map();
    for(const run of qualification.runs.filter(r=>r.cycle===1&&r.request.fixture==='conveyor')){
      const file=path.join(root,'artifacts',run.run_id,'events.jsonl'),bytes=fs.readFileSync(file);
      const events=bytes.toString('utf8').trim().split(/\r?\n/).map(JSON.parse),index=M.prepare(events);
      indices.set(run.case,{index,run});
      let boundaries=0;
      for(const p of index.story.filter(p=>p.ms>=0)){
        for(const time of [Math.max(0,p.ms-.000001),p.ms]){
          const v=M.scenario(index,time);
          for(const fact of [v.fault,v.brake,v.stopped,v.recovered,v.rearmed,v.attempt,...v.stages.map(s=>s[1])].filter(Boolean))
            assert.ok(fact.ms<=time,`${run.run_id}: future event hidden`);
          for(const worker of v.workers)assert.ok(worker.atMs<=time);
          boundaries++;
        }
      }
      const final=M.scenario(index,index.endMs),anchor=M.faultAnchor(index);
      if(run.request.scenario==='normal'){assert.equal(final.sensorState,'ready');assert.equal(final.fault,undefined);}
      if(run.request.scenario.startsWith('stall')){
        const held=M.scenario(index,5500);assert.equal(held.sensorState,'stalled');
        assert.equal(run.request.scenario==='stall-before'?held.requestTone:held.replyTone,'blocked');
        assert.equal(final.sensorState,'released');
      }
      if(run.request.scenario==='sensor-crash'){
        const crash=index.story.find(p=>p.event.event==='crash_killed');
        assert.equal(M.scenario(index,crash.ms).sensorState,'crashed');
        assert.equal(final.sensorState,'replacement');assert.ok(final.generation>1);
      }
      if(anchor?.event.event==='fault_requested'){
        assert.equal(!!final.rearmed,run.request.scheduled_rearm);
        const rawReport=JSON.parse(fs.readFileSync(path.join(root,'artifacts',run.run_id,'report.json')));
        const delta=BigInt(final.brake.event.time_ns)-BigInt(anchor.event.time_ns);
        assert.equal(String(delta),String(rawReport.metrics.fault_to_brake_ns));
        assert.equal(String(BigInt(final.stopped.event.time_ns)-BigInt(anchor.event.time_ns)),String(rawReport.metrics.fault_to_stationary_ns));
      }
      if(run.request.scenario==='cpu-pressure'){
        assert.ok(M.scenario(index,7500).workers.every(w=>w.active));
        assert.equal(final.workers.length,2);assert.ok(final.workers.every(w=>w.state==='Finished'&&w.cpuMs>0));
        assert.equal(final.brake,undefined);
      }
      const initialJourney=M.journey(index,0),finalJourney=M.journey(index,index.endMs);
      assert.ok(initialJourney&&finalJourney);assert.equal(initialJourney.x,42);
      let lastX=42,journeyFrames=0;
      for(let ms=0;ms<=index.endMs;ms+=1000/60){
        const j=M.journey(index,ms);assert.ok(j);assert.ok(j.x>=lastX&&j.x>=42&&j.x+68<=638);
        assert.equal(j.distanceUm,Math.max(0,M.frame(index,ms).positionUm-initialJourney.originUm));
        lastX=j.x;journeyFrames++;
      }
      if(['normal','cpu-pressure'].includes(run.request.scenario))assert.ok(finalJourney.progress>.99);
      else{
        const stoppedJourney=M.journey(index,final.stopped.ms);
        assert.ok(stoppedJourney.progress>.3&&stoppedJourney.progress<.4);
        assert.equal(M.journey(index,8000).x,stoppedJourney.x);
        if(run.request.scheduled_rearm)assert.ok(finalJourney.progress>.55&&finalJourney.progress<.65);
        else assert.equal(finalJourney.x,stoppedJourney.x);
      }
      assert.equal(digest(fs.readFileSync(file)),digest(bytes));
      report.scenarios.push({case:run.case,run_id:run.run_id,native_verdict:run.actual,events_sha256:digest(bytes),boundaries,final_phase:final.phase,
        journey_frames:journeyFrames,origin_um:initialJourney.originUm,distance_um:finalJourney.distanceUm,final_progress:finalJourney.progress,final_x:finalJourney.x});
    }
    assert.equal(report.scenarios.length,9);
    const pair=[indices.get('baseline-stall-after'),indices.get('stall-after-hold')];
    const compatible=await(await fetch(`http://127.0.0.1:8765/api/compare?first=${pair[0].run.run_id}&second=${pair[1].run.run_id}`)).json();
    assert.equal(compatible.compatible,true);
    const window=M.comparisonWindow(pair.map(p=>p.index));assert.ok(window);
    const at100=pair.map((p,i)=>M.scenario(p.index,window.anchors[i]+100));
    assert.equal(at100[0].brake,undefined);assert.ok(at100[1].brake);
    // Check the actual paginated browser path against preserved evidence, including final mode.
    for(const p of pair){
      let after=0,count=0,pages=0,more=true;
      while(more){
        assert.ok(++pages<=64);
        const page=await(await fetch(`http://127.0.0.1:8765/api/runs/${p.run.run_id}/events?after=${after}`)).json();
        assert.equal(page.mode,'replay');assert.equal(page.error,null);count+=page.events.length;
        for(const event of page.events)assert.ok(event.receive_sequence>after);
        more=page.more;if(more)assert.ok(page.after>after);after=page.after;
      }
      assert.equal(count,p.index.sorted.length);
    }
    report.comparison={compatible:true,run_ids:pair.map(p=>p.run.run_id),window,
      brake_ms:pair.map((p,i)=>M.scenario(p.index,p.index.endMs).brake.ms-window.anchors[i]),
      observed_at_100ms:at100.map(v=>v.phase)};
    assert.equal(digest(fs.readFileSync(qualificationFile)),report.qualification_sha256);
    report.checks.push({name:'scenario_boundaries_and_native_metrics',result:'PASS',runs:report.scenarios.length},
      {name:'matched_comparison_and_final_event_pagination',result:'PASS'},
      {name:'fixed_single_parcel_journey_preserves_stops_and_rearm',result:'PASS',runs:report.scenarios.length});

    report.screenshot_runs=[];
    for(const id of ['web-20261107T150115Z-fccd9a68','web-20261107T150243Z-fea2f8b0','web-20261107T150303Z-91c0116d']){
      const file=path.join(root,'artifacts',id,'events.jsonl'),bytes=fs.readFileSync(file);
      const events=bytes.toString('utf8').trim().split(/\r?\n/).map(JSON.parse),index=M.prepare(events);
      const stopped=index.motion.find(p=>p.event.event==='stationary'&&p.ms>0);assert.ok(stopped);
      const j=M.journey(index,stopped.ms);assert.ok(j&&j.x>=42&&j.x+68<=638);
      assert.equal(M.frame(index,stopped.ms).speedUmS,0);
      report.screenshot_runs.push({run_id:id,stationary_position_um:stopped.position,parcel_x:j.x,whole_parcels_at_stop:1,events_sha256:digest(bytes)});
      assert.equal(digest(fs.readFileSync(file)),digest(bytes));
    }
    report.checks.push({name:'user_screenshot_stops_keep_single_parcel_visible',result:'PASS',runs:3});
    for(const [url,file] of [['/','index.html'],['/app.js','app.js'],['/model.js','model.js'],['/service-model.js','service-model.js'],['/style.css','style.css']]){
      const response=await fetch(`http://127.0.0.1:8765${url}`);assert.equal(response.status,200);assert.equal(response.headers.get('cache-control'),'no-store');
      const bytes=Buffer.from(await response.arrayBuffer()),local=fs.readFileSync(path.join(root,'ui',file));assert.equal(digest(bytes),digest(local));
      report.assets.push({url,status:response.status,sha256:digest(local),matches_local:true});
    }
    report.checks.push({name:'preserved_runs_and_batched_delivery',result:'PASS',runs:report.runs.length},{name:'http_serves_current_uncached_assets',result:'PASS',assets:report.assets.length});
    report.sources=Object.fromEntries(['host/workbench.py','ui/app.js','ui/model.js','ui/index.html','ui/style.css',...files.map(f=>`tests/${f}`),'tests/check-conveyor-motion.cjs'].map(file=>[file,digest(fs.readFileSync(path.join(root,file)))]));
    assert.equal(digest(fs.readFileSync(sessionFile)),report.original_reliability_sha256);
    const health=await (await fetch('http://127.0.0.1:8765/api/health')).json();
    report.final_health={ok:health.ok,active_run:health.active_run,recoverable_runs:health.recoverable_runs};
    report.browser_visual_verification='PENDING: native Computer Use pipe unavailable';report.state='PASS';
  }catch(error){report.state='FAIL';report.error=error.stack;process.exitCode=1;}
  finally{report.finished_utc=new Date().toISOString();save();console.log(JSON.stringify({state:report.state,directory,runs:report.runs.length,checks:report.checks,error:report.error}));}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
