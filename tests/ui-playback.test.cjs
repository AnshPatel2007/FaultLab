// Application wiring tests with a minimal DOM double. These are not browser/visual QA.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const M=require('../ui/model.js');
const S=require('../ui/service-model.js');
S.setServices(require('./fixtures/service-catalog.json'));  // what boot() loads from /api/services
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'ui/index.html'),'utf8');
const source=fs.readFileSync(path.join(root,'ui/app.js'),'utf8').replace(/\nboot\(\);\s*$/,'\n');
class Element {
  constructor(){this.children=[];this.attributes={};this.style={};this.listeners={};this.hidden=false;this.value='';this.textContent='';this.replacements=0;this.classList={toggle(){},add(){}};}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;this.replacements++;}
  setAttribute(k,v){this.attributes[k]=v;}
  addEventListener(k,fn){this.listeners[k]=fn;}
  get childElementCount(){return this.children.length;}
  get options(){return this.children;}
}
function evidence(){
  const start=100000000000000000n;
  const e=(role,event,ms,values={})=>({role,event,time_ns:String(start+BigInt(ms)*1000000n),generation:1,receive_sequence:ms+1,a:0,b:0,c:0,d:1,...values});
  const events=[e('runner','run_start',0),e('controller','state',0,{a:1}),e('sensor','ready',0,{a:100,c:30})];
  for(let ms=0;ms<=5000;ms+=10)events.push(e('plant','plant_state',ms,{a:ms<2000||ms>=4000?500000:0,b:Math.min(ms,2000)*500+Math.max(0,ms-4000)*500,c:ms>=2000&&ms<4000?1:0,d:ms>=4000?2:1}));
  events.push(e('plant','stationary',2000,{a:1000000,b:1}),e('controller','state',2000,{a:2}),e('controller','armed',4000),e('controller','state',4000,{a:1}),e('runner','measurement_end',5000));
  return events;
}
function harness(){
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  const scene=new Element(),frames=new Map();let now=0,id=0;
  const document={hidden:false,getElementById(key){assert.ok(elements.has(key),`DOM id ${key} exists`);return elements.get(key);},
    createElement:()=>new Element(),createElementNS:()=>new Element(),querySelector(selector){assert.equal(selector,'.conveyor-scene');return scene;}};
  const ctx=vm.createContext({FaultLabModel:M,FaultLabService:S,document,performance:{now:()=>now},
    matchMedia:()=>({matches:false}),requestAnimationFrame:fn=>{frames.set(++id,fn);return id;},cancelAnimationFrame:key=>frames.delete(key),
    setInterval(){},fetch(){throw new Error('Unexpected fetch');},fixture:evidence()});
  vm.runInContext(source,ctx);
  const run=code=>vm.runInContext(code,ctx);
  const startLive=()=>run(`state.selected='test';state.events=fixture.filter(e=>M.relativeMs(e,fixture[0].time_ns)<=3000);state.detail={run_id:'test',mode:'live',fixture:'conveyor',config:{hook:'after',profile:'hardened'},telemetry_age_seconds:0,controls_available:true,reproduce:''};state.detailAt=0;renderRun();`);
  const advance=time=>{now=time;const callbacks=[...frames.values()];frames.clear();for(const callback of callbacks)callback(now);};
  return {ctx,elements,frames,run,startLive,advance};
}

test('service selection sets the required vector coverage without changing conveyor options',()=>{
  const h=harness();
  h.elements.get('fixture').value=S.fixture;
  h.elements.get('service-implementation').value='temperature-alarm-v2';
  h.elements.get('service-iterations').value='3';
  h.run('fixtureChanged()');
  assert.equal(h.elements.get('service-iterations').min,4);
  assert.equal(h.elements.get('conveyor-options').hidden,true);
  assert.match(h.elements.get('service-run-spec').textContent,/Choose 4 through 20/);
  h.elements.get('service-iterations').value='4';h.run('serviceIterationsChanged()');
  assert.match(h.elements.get('service-run-spec').textContent,/20 cases/);
  h.elements.get('fixture').value='conveyor';h.run('fixtureChanged()');
  assert.equal(h.elements.get('service-implementation').disabled,true);
  assert.equal(h.elements.get('service-iterations').disabled,true);
  assert.equal(h.elements.get('conveyor-options').hidden,false);
});

test('unused fault controls cannot block another scenario or service launch with browser validation',()=>{
  const h=harness();
  h.run(`state.scenarios=[{id:'slow',hook:'delay',timed:true},{id:'stall',hook:'after',timed:true},{id:'crash',hook:'crash',timed:true},{id:'normal',hook:'none',timed:false}];`);
  h.elements.get('fixture').value='conveyor';h.elements.get('scenario').value='slow';
  h.elements.get('reply-delay').value='1001';h.run('scenarioChanged()');
  assert.equal(h.elements.get('reply-delay').disabled,false);
  h.elements.get('scenario').value='stall';h.run('scenarioChanged()');
  assert.equal(h.elements.get('reply-delay').disabled,true);
  assert.equal(h.elements.get('fault-duration').disabled,false);
  h.elements.get('scenario').value='crash';h.run('scenarioChanged()');
  assert.equal(h.elements.get('fault-duration').disabled,true);
  h.elements.get('fixture').value=S.fixture;h.run('fixtureChanged()');
  for(const id of ['scenario','profile','fault-at','fault-duration','reply-delay','scheduled-rearm'])assert.equal(h.elements.get(id).disabled,true,id);
  h.elements.get('fixture').value='conveyor';h.elements.get('scenario').value='normal';h.run('fixtureChanged()');
  assert.equal(h.elements.get('scenario').disabled,false);
  for(const id of ['fault-at','fault-duration','reply-delay'])assert.equal(h.elements.get(id).disabled,true,id);
});

test('saved temperature view renders measured inputs and identifies the deliberate bug',()=>{
  const h=harness();h.elements.get('service-case-filter').value='all';
  h.run(`state.selected='adapter';state.events=[{type:'case',case:'normal_reply',iteration:2,receive_sequence:7,
    server_pid:101,start_ns:'1000000000',finish_ns:'1000010000',elapsed_ns:'10000',
    request_value:'80000',reply_value:'0',rpc_result:0,reaped:1,clean_wait:1,exit_signal:0,exit_code:0}];
    state.detail={run_id:'adapter',mode:'replay',fixture:'ipc-service-v1',reproduce:'',
    config:{iterations:3,validation_fixture:'temperature-boundary-bug',contract:{rpc_timeout_ns:'50000000',max_elapsed_ns:'250000000'},
      service_contract:{id:'temperature-alarm-v1',request_unit:'milli-degrees Celsius',vectors:[{request:'79000',reply:'0'},{request:'80000',reply:'1'}]}},
    report:{verdict:'FAIL',checks:[{name:'iteration_2/normal_reply/reply',verdict:'FAIL',detail:'expected 1, observed 0'}]}};
    renderRun();`);
  assert.match(h.elements.get('service-title').textContent,/Temperature alarm \/ deliberate bug/);
  assert.equal(h.elements.get('conveyor-view').hidden,true);
  const cells=h.elements.get('service-cases').children[0].children;
  assert.match(cells[0].children[0].textContent,/80 C input/);
  assert.equal(cells[3].textContent,'reply 0');assert.equal(cells[5].textContent,'FAIL');
  // The failed call is preselected for replay, and the answers table shows the wrong reply against the contract.
  assert.match(h.elements.get('svc-replay-title').textContent,/Normal reply · iteration 2 · 80 C input/);
  assert.equal(h.elements.get('service-strip').children.length,5);
  const answers=h.elements.get('service-answers').children;
  assert.equal(answers[1].children[1].textContent,'reply 1');
  assert.equal(answers[1].children[2].children[0].textContent,'reply 0');
  assert.equal(answers[1].children[2].children[0].className,'answer mismatch');
  assert.equal(answers[1].children[4].textContent,'FAIL');
  // The replay animates to the recorded result and stops.
  h.advance(0);h.advance(5000);h.advance(9000);
  assert.equal(h.elements.get('svc-clock').textContent,'0.010 ms');
  assert.match(h.elements.get('svc-caption').textContent,/The service replies: reply 0/);
  assert.equal(h.frames.size,0);
});
test('live animation advances between HTTP polls and avoids per-frame chart rebuilds',()=>{
  const h=harness();h.startLive();h.advance(0);
  const before=h.elements.get('parcel').attributes.transform;
  for(let i=1;i<=29;i++)h.advance(i*16);
  assert.notEqual(h.elements.get('parcel').attributes.transform,before);
  assert.equal(h.elements.get('timing-chart').replacements,1);
  assert.equal(h.frames.size,1);
  assert.match(h.elements.get('scene-status').textContent,/Buffered motion/);
});
test('connection loss freezes motion and clearly marks the buffered view stale',()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(16);
  const before=h.elements.get('parcel').attributes.transform;
  h.run('state.connectionLost=true');h.advance(32);h.advance(48);
  assert.equal(h.elements.get('parcel').attributes.transform,before);
  assert.match(h.elements.get('scene-status').textContent,/Connection lost.*held/);
  assert.equal(h.elements.get('live-warning').hidden,false);
  assert.equal(h.elements.get('display-hold').hidden,false);
  assert.match(h.elements.get('display-hold').textContent,/Display paused.*0.50 m\/s/);
  assert.equal(h.elements.get('speed-label').textContent,'LAST RECEIVED SPEED');
  assert.equal(h.elements.get('speed').textContent,'0.50 m/s');
  h.run('state.connectionLost=false');h.advance(64);
  assert.equal(h.elements.get('display-hold').hidden,true);
  assert.equal(h.elements.get('speed-label').textContent,'MEASURED SPEED');
});
test('IPC schematic stops immediately on pause and holds when live evidence is stale',()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(100);
  assert.doesNotMatch(h.elements.get('ipc-track').attributes.class,/still/);
  h.run('state.connectionLost=true');h.advance(300);
  assert.match(h.elements.get('ipc-track').attributes.class,/still/);
  h.run(`state.connectionLost=false;state.events=fixture;state.livePlayback=null;state.detail={mode:'replay',config:{hook:'after'},reproduce:''};state.position=1000;renderRun();`);
  h.elements.get('play-replay').listeners.click();
  assert.doesNotMatch(h.elements.get('ipc-track').attributes.class,/still/);
  h.elements.get('play-replay').listeners.click();
  assert.match(h.elements.get('ipc-track').attributes.class,/still/);
});
test('saved replay pauses, seeks, and displays stationary and rearm states at recorded times',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={mode:'replay',config:{hook:'after'},reproduce:''};state.position=1990;renderRun();`);
  assert.equal(h.elements.get('speed').textContent,'0.50 m/s');
  h.elements.get('replay-position').listeners.input({target:{value:'2000'}});
  assert.equal(h.elements.get('speed').textContent,'0.00 m/s');
  assert.equal(h.elements.get('controller-state').textContent,'CONTROLLER · STOP LATCHED');
  const stopped=h.elements.get('parcel').attributes.transform;
  h.elements.get('replay-position').listeners.input({target:{value:'3999'}});
  assert.equal(h.elements.get('parcel').attributes.transform,stopped);
  h.elements.get('play-replay').listeners.click();h.advance(16);
  assert.equal(h.elements.get('speed').textContent,'0.50 m/s');
  h.elements.get('play-replay').listeners.click();const position=h.run('state.position');h.advance(32);
  assert.equal(h.run('state.position'),position);
});
test('final evidence is committed atomically and buffered motion finishes without a last-frame jump',async()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(16);
  let release;
  const pending=new Promise(resolve=>release=resolve);
  h.ctx.fetch=async url=>({ok:true,json:async()=>url==='/api/runs'?[]:url.includes('/events?')?pending:{run_id:'test',mode:'replay',config:{hook:'after'},reproduce:''}});
  const loading=h.run('loadSelectedOnce(state.selection)');
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.run('state.detail.mode'),'live');
  const prior=h.run('state.livePlayback.position');
  release({events:h.ctx.fixture,after:h.ctx.fixture.length,more:false,mode:'replay'});await loading;
  assert.equal(h.run('state.detail.mode'),'replay');
  assert.equal(h.run('state.position'),prior);
  assert.equal(h.run('state.playing'),true);
  h.advance(32);assert.ok(h.run('state.position')<=prior+16);
});
test('reduced-motion preference displays discrete received positions without interpolation',()=>{
  const h=harness();h.run('reducedMotion.matches=true');h.startLive();h.advance(0);h.advance(16);
  assert.match(h.elements.get('scene-status').textContent,/reduced motion/);
  const expected=42+1000000*528/7500000;
  assert.equal(h.elements.get('parcel').attributes.transform,`translate(${expected} 53)`);
});
test('normal preparation has its own status and only warns after a bounded wait',()=>{
  const h=harness();h.startLive();h.run('state.events=[];state.livePlayback=null;state.detail.telemetry_age_seconds=99;renderRun();');
  assert.equal(h.elements.get('live-warning').hidden,true);
  assert.match(h.elements.get('scene-status').textContent,/Preparing/);
  h.advance(11000);
  assert.equal(h.elements.get('live-warning').hidden,false);
  assert.match(h.elements.get('live-warning').textContent,/first QNX measurements are delayed/);
});
test('ended guest does not demand fresh telemetry while final evidence is collected',()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(16);
  h.run("state.detail.status={state:'COMPLETE'};renderRun();");
  const before=h.run('state.livePlayback.position');h.advance(4000);
  assert.equal(h.elements.get('live-warning').hidden,true);
  assert.match(h.elements.get('scene-status').textContent,/run ended.*collecting/);
  assert.ok(h.run('state.livePlayback.position')>before);
  h.advance(11000);
  assert.match(h.elements.get('live-warning').textContent,/Final evidence retrieval is delayed/);
});
test('event-page freshness supersedes an older detail snapshot',async()=>{
  const h=harness();h.startLive();h.advance(0);
  h.ctx.fetch=async url=>({ok:true,json:async()=>url.includes('/events?')?
    {events:h.ctx.fixture.filter(e=>M.relativeMs(e,h.ctx.fixture[0].time_ns)>3000&&M.relativeMs(e,h.ctx.fixture[0].time_ns)<=3500),mode:'live',more:false,after:999,telemetry_age_seconds:0}:
    {run_id:'test',mode:'live',config:{hook:'after'},telemetry_age_seconds:5,reproduce:''}});
  await h.run('loadSelectedOnce(state.selection)');
  assert.equal(h.run('telemetryStale(performance.now())'),false);
  assert.equal(h.elements.get('live-warning').hidden,true);
});
test('repeated metadata without advancing plant evidence still triggers a real stale warning',()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(3010);
  h.run('state.detail.telemetry_age_seconds=0;state.detailAt=performance.now();renderRun();');
  assert.equal(h.elements.get('live-warning').hidden,false);
  assert.match(h.elements.get('live-warning').textContent,/over 3 seconds/);
});
test('saved replay never shows a live freshness warning even if the target connection is lost',()=>{
  const h=harness();h.startLive();h.run("state.connectionLost=true;state.events=fixture;state.detail={mode:'replay',config:{hook:'after'},reproduce:''};renderRun();");
  h.advance(4000);
  assert.equal(h.elements.get('live-warning').hidden,true);
});

test('slow replay advances at selected rate while live QNX playback stays real time',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={mode:'replay',config:{hook:'after'},reproduce:''};state.position=1000;renderRun();`);
  h.elements.get('replay-rate').listeners.change({target:{value:'0.1'}});
  h.elements.get('play-replay').listeners.click();h.advance(100);
  assert.equal(h.run('state.position'),1010);
  h.startLive();h.advance(101);const start=h.run('state.livePlayback.position');h.advance(201);
  assert.equal(h.run('state.livePlayback.position'),start+100);
});
test('inspect fault starts before its recorded time and stops after the fault window',()=>{
  const h=harness();h.run(`state.events=[...fixture,{...fixture[0],event:'fault_requested',time_ns:String(BigInt(fixture[0].time_ns)+2000000000n)}];state.detail={mode:'replay',config:{hook:'after'},reproduce:''};renderRun();`);
  h.elements.get('inspect-fault').listeners.click();assert.equal(h.run('state.position'),1750);assert.equal(h.run('state.replayRate'),.1);
  assert.equal(h.elements.get('replay-rate').value,'0.1');
  for(let ms=100;ms<=13000;ms+=100)h.advance(ms);
  assert.equal(h.run('state.position'),3000);assert.equal(h.run('state.playing'),false);
  h.elements.get('replay-position').listeners.input({target:{value:'1500'}});assert.equal(h.run('state.inspectEnd'),null);
});
test('scenario evidence holds on connection loss along with conveyor motion',()=>{
  const h=harness();h.startLive();h.advance(0);h.advance(100);
  const before=h.elements.get('scenario-clock').textContent;
  h.run('state.connectionLost=true');h.advance(300);h.advance(500);
  assert.equal(h.elements.get('scenario-clock').textContent,before);
});
function comparisonFetch(h,options={}){
  const makeEvents=()=>[...h.ctx.fixture,{...h.ctx.fixture[0],event:'fault_requested',time_ns:String(BigInt(h.ctx.fixture[0].time_ns)+1000000000n)}];
  const calls=[];
  h.ctx.fetch=async url=>{calls.push(url);return {ok:true,json:async()=>url.startsWith('/api/compare')?
    {compatible:options.compatible!==false,detail:'Comparison check',runs:['a','b'].map((id,i)=>({run_id:id,mode:'replay',config:{profile:i?'hardened':'baseline'}}))}:
    {mode:options.mode||'replay',events:makeEvents(),after:999,more:false}};};
  h.elements.get('compare-first').value='a';h.elements.get('compare-second').value='b';return calls;
}
test('matched comparison loads saved evidence, aligns clocks, plays, pauses and seeks',async()=>{
  const h=harness();comparisonFetch(h);await h.run('loadComparison()');h.run('setView(true)');
  assert.equal(h.elements.get('comparison-motion').hidden,false);assert.equal(h.run('comparison.position'),-250);
  h.elements.get('compare-play').listeners.click();h.advance(100);assert.equal(h.run('comparison.position'),-240);
  h.elements.get('compare-position').listeners.input({target:{value:'104'}});
  assert.equal(h.run('comparison.position'),104);assert.equal(h.run('comparison.playing'),false);
  assert.match(h.elements.get('compare-time').textContent,/104.0 ms/);
  h.run('setView(false)');h.advance(200);assert.equal(h.run('comparison.position'),104);
});
test('incompatible comparison never offers synchronized playback',async()=>{
  const h=harness(),calls=comparisonFetch(h,{compatible:false});await h.run('loadComparison()');
  assert.equal(h.elements.get('comparison-motion').hidden,true);assert.equal(calls.length,1);
  assert.equal(h.elements.get('comparison-results').childElementCount,2);
});
test('live event pages cannot be presented as final comparison evidence',async()=>{
  const h=harness();comparisonFetch(h,{mode:'live'});await h.run('loadComparison()');
  assert.equal(h.elements.get('comparison-motion').hidden,true);assert.match(h.elements.get('compare-note').textContent,/final saved evidence/);
});
test('changing selection invalidates an in-flight comparison response',async()=>{
  const h=harness();let release;
  h.ctx.fetch=async()=>({ok:true,json:()=>new Promise(resolve=>release=resolve)});
  const pending=h.run('loadComparison()');await new Promise(resolve=>setImmediate(resolve));
  h.elements.get('compare-first').listeners.change();
  release({compatible:true,detail:'Old response',runs:[]});await pending;
  assert.equal(h.elements.get('comparison-motion').hidden,true);assert.equal(h.elements.get('comparison-results').childElementCount,0);
});

const candidate=(id,profile,hook,match,minute)=>({run_id:id,profile,hook,verdict:profile==='baseline'?'FAIL':'PASS',fault_ms:5000,release_ms:8000,
  delay_ns:'0',started_utc:`2026-11-09T01:${String(minute).padStart(2,'0')}:00Z`,match});
test('comparison picker defaults to the newest matched pair and offers only matching runs for Run B',()=>{
  const h=harness();
  h.run(`state.compare=${JSON.stringify({runs:[candidate('web-h-before','hardened','before','k2',9),candidate('web-b-after','baseline','after','k1',8),
    candidate('web-h-after','hardened','after','k1',7),candidate('web-h-after-rebuilt','hardened','after','k3',6)],
    pairs:[{baseline:'web-b-after',hardened:'web-h-after',started_utc:'2026-11-09T01:08:00Z'}]})};comparisonOptions();`);
  assert.equal(h.elements.get('compare-pair').value,'web-b-after|web-h-after');
  assert.match(h.elements.get('compare-pair').options[0].textContent,/^Reply withheld · fault 5–8 s · .+ — baseline FAIL vs hardened PASS$/);
  assert.equal(h.elements.get('compare-first').value,'web-b-after');assert.equal(h.elements.get('compare-second').value,'web-h-after');
  assert.deepEqual(h.elements.get('compare-second').options.map(o=>o.value),['web-h-after']);
  assert.match(h.elements.get('compare-second').options[0].textContent,/^Hardened · Reply withheld/);
  assert.equal(h.elements.get('compare-button').disabled,false);
  h.elements.get('compare-first').value='web-h-before';h.run('comparisonOptions()');
  assert.equal(h.elements.get('compare-first').value,'web-h-before');
});
test('a run without a matching partner disables Compare and says how to record one',()=>{
  const h=harness();
  h.run(`state.compare=${JSON.stringify({runs:[candidate('lonely','hardened','after','k9',5)],pairs:[]})};comparisonOptions();`);
  assert.equal(h.elements.get('compare-second').disabled,true);assert.equal(h.elements.get('compare-button').disabled,true);
  assert.match(h.elements.get('compare-match-hint').textContent,/with the baseline profile/);
  assert.equal(h.elements.get('compare-pair').value,'custom');
});

test('main conveyor describes the timed test plan and displays exactly one measured parcel',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={mode:'replay',config:{hook:'before'},reproduce:''};state.position=2500;renderRun();`);
  assert.match(h.elements.get('scene-cause').textContent,/Test plan: at 5 s.*before it receives a software request/);
  assert.equal(h.elements.get('scene-brake').textContent,'BELT STOPPED');
  assert.equal(h.elements.get('parcel').style.visibility,'visible');
  assert.match(h.elements.get('parcel').attributes.transform,/translate/);
  assert.equal([...html.matchAll(/href="#parcel-shape"/g)].length,1);
  assert.equal(h.elements.get('journey-distance').textContent,'1.00 / 7.50 m');
  h.run(`state.detail.config.hook='after';renderRun()`);assert.match(h.elements.get('scene-cause').textContent,/Test plan: at 5 s.*before it replies/);
  h.run(`state.detail.config.hook='cpu';renderRun()`);assert.match(h.elements.get('scene-cause').textContent,/moving is the expected behavior/);
});
test('custom fault timing is consistent in the plan and scene boundary',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={mode:'replay',config:{hook:'before',fault_ms:3000},reproduce:''};state.position=1000;renderRun();`);
  assert.match(h.elements.get('scene-cause').textContent,/Test plan: at 3 s/);
  assert.match(h.elements.get('scene-boundary').textContent,/Timed fault at 3 s/);
});

test('an empty service run clears the previous replay measurements and pending frames',()=>{
  const h=harness();h.elements.get('service-case-filter').value='all';
  h.run(`state.selected='old';state.events=[{type:'case',case:'normal_reply',iteration:1,receive_sequence:1,server_pid:101,start_ns:'1000000000',finish_ns:'1000010000',elapsed_ns:'10000',request_value:'41',reply_value:'42',rpc_result:0,reaped:1,clean_wait:1,exit_signal:0,exit_code:0}];state.detail={run_id:'old',mode:'replay',fixture:'ipc-service-v1',reproduce:'',config:{iterations:1}};renderRun();`);
  h.advance(500);assert.match(h.elements.get('svc-server-pid').textContent,/101/);
  h.run(`state.selected='new';state.events=[];state.detail={run_id:'new',mode:'live',fixture:'ipc-service-v1',reproduce:'',config:{iterations:1}};renderRun();`);
  assert.equal(h.elements.get('svc-clock').textContent,'Unmeasured');
  assert.equal(h.elements.get('svc-server-pid').textContent,'PID unmeasured');
  assert.equal(h.elements.get('svc-client-state').textContent,'Awaiting evidence');
  assert.equal(h.elements.get('svc-server-state').textContent,'Awaiting evidence');
  assert.equal(h.elements.get('svc-replay').disabled,true);
  assert.equal(h.frames.size,0);
});
test('finishing an observation preserves the measured partial journey and identifies the final frame',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={mode:'replay',config:{hook:'after'},reproduce:''};state.position=5000;renderRun();`);
  assert.equal(h.elements.get('scene-phase').textContent,'Observation complete');
  assert.equal(h.elements.get('scene-brake').textContent,'FINAL FRAME');
  assert.equal(h.elements.get('speed-label').textContent,'FINAL MEASURED SPEED');
  assert.equal(h.elements.get('speed').textContent,'0.50 m/s');
  assert.equal(h.elements.get('journey-distance').textContent,'1.50 / 7.50 m');
  assert.equal(h.elements.get('journey-progress').textContent,'20.0% of reference travel');
  h.elements.get('play-replay').listeners.click();
  assert.equal(h.elements.get('parcel').attributes.transform,'translate(42 53)');
  assert.equal(h.elements.get('scene-brake').textContent,'BELT MOVING →');
  assert.equal(h.elements.get('speed-label').textContent,'MEASURED SPEED');
});
test('stall explanation follows observed hook, recovery and rearm, including backward seeking',()=>{
  for(const hook of ['before','after']){
    const h=harness();h.ctx.hook=hook;
    h.run(`
      const event=(role,name,ms,a=0,b=0)=>({...fixture[0],role,event:name,time_ns:String(BigInt(fixture[0].time_ns)+BigInt(ms)*1000000n),a,b});
      state.events=[...fixture.map(e=>e.event==='armed'?{...e,b:7}:e),
        event('runner','fault_requested',1900),event('sensor','hook_'+hook,1910),
        event('controller','fault_detected',1911,1,260),event('runner','fault_released',3000),
        event('controller','state',3100,3)];
      state.detail={mode:'replay',config:{hook},reproduce:''};state.position=1800;renderRun();
    `);
    assert.match(h.elements.get('scene-cause').textContent,/Test plan/);
    h.run('state.position=1905;renderObservation()');
    assert.match(h.elements.get('scene-cause').textContent,/Waiting for the recorded/);
    h.run('state.position=2500;renderObservation()');
    assert.match(h.elements.get('scene-cause').textContent,/Injected test fault/);
    assert.equal(h.elements.get('sensor-label').textContent,'SERVICE PAUSED');
    h.run('state.position=3500;renderObservation()');
    assert.match(h.elements.get('scene-cause').textContent,/Fresh sensor samples.*rearm/);
    assert.doesNotMatch(h.elements.get('scene-cause').textContent,/suspended/);
    h.run('state.position=4500;renderObservation()');
    assert.match(h.elements.get('scene-cause').textContent,/QNX accepted the rearm/);
    h.run('state.position=1800;renderObservation()');
    assert.match(h.elements.get('scene-cause').textContent,/Test plan/);
    assert.equal(h.elements.get('sensor-label').textContent,'SENSOR SERVICE');
  }
});
test('crash explanation follows replacement and the accepted rearm, naming /dev/faultlab when recorded',()=>{
  const h=harness();
  h.run(`
    const event=(role,name,ms,values={})=>({...fixture[0],role,event:name,time_ns:String(BigInt(fixture[0].time_ns)+BigInt(ms)*1000000n),a:0,b:0,c:0,...values});
    state.events=[...fixture.filter(e=>!(e.event==='armed'&&e.time_ns!==fixture[0].time_ns)&&!(e.event==='state'&&e.a===1&&e.time_ns!==fixture[0].time_ns)),
      event('runner','fault_requested',1900),event('runner','crash_killed',1902,{a:100}),event('runner','child_exit',1905,{a:1,b:100}),
      event('runner','restart_attempt',2050,{a:1,b:2,c:202}),event('sensor','ready',2060,{a:202,generation:2}),
      event('controller','sensor_validated',2160,{a:2,b:202,c:10}),event('controller','state',2160,{a:3}),
      event('runner','rearm_requested',4000,{a:3}),event('controller','armed',4010,{a:2,b:7}),event('controller','state',4010,{a:1})];
    state.detail={mode:'replay',config:{hook:'crash'},reproduce:''};state.position=3000;renderRun();
  `);
  assert.match(h.elements.get('scene-cause').textContent,/replacement sensor is ready.*until QNX accepts rearm/);
  h.run('state.position=4500;renderObservation()');
  assert.match(h.elements.get('scene-phase').textContent,/Rearmed/);
  assert.match(h.elements.get('scene-cause').textContent,/QNX accepted the rearm request written to \/dev\/faultlab\/control/);
  assert.doesNotMatch(h.elements.get('scene-cause').textContent,/stays stopped/);
});
test('a rejected launch is shown as not started, without replay or misleading collection text',()=>{
  const h=harness();h.run(`state.events=[];state.detail={state:'NOT_STARTED',mode:'replay',config:{hook:'none'},report:null,error:'Storage is low',reproduce:''};renderRun();`);
  assert.equal(h.elements.get('verdict').textContent,'NOT STARTED');assert.equal(h.elements.get('replay-controls').hidden,true);
  assert.equal(h.elements.get('mode-badge').textContent,'NOT STARTED / NO MEASUREMENTS');
  assert.equal(h.elements.get('scene-phase').textContent,'Experiment not started');
  assert.match(h.elements.get('checks').children[0].children[0].textContent,/did not start/);
});

test('diagnostic run identifies trace overhead and offers its saved kernel report',()=>{
  const h=harness();h.run(`state.events=fixture;state.detail={run_id:'trace-test',mode:'replay',config:{hook:'after',diagnostic_trace:true},trace_available:true,reproduce:''};renderRun();`);
  assert.equal(h.elements.get('mode-badge').textContent,'KERNEL TRACE / DIAGNOSTIC');
  assert.equal(h.elements.get('download-trace').hidden,false);
  assert.equal(h.elements.get('download-trace').href,'/api/runs/trace-test/trace-report.html');
  assert.match(h.elements.get('measurement-note').textContent,/excluded from normal timing qualification/);
  h.run('state.detail.config.diagnostic_trace=false;state.detail.trace_available=false;renderRun();');
  assert.equal(h.elements.get('download-trace').hidden,true);
});

test('sensor legend highlights the meaning that applies at the replay time',()=>{
  const h=harness();
  const start=100000000000000000n,ev=(role,event,ms,a='0',b='0',c='0',generation=1)=>({role,event,time_ns:String(start+BigInt(ms)*1000000n),generation,receive_sequence:ms+1,a,b,c,d:'0'});
  const events=[ev('runner','run_start',0),ev('sensor','ready',0,'100','5','30'),ev('controller','state',0,'1'),ev('plant','plant_state',0,'500000','0'),
    ev('runner','fault_requested',5000,'2','100'),ev('sensor','hook_after',5001),ev('runner','fault_released',8000,'100'),ev('runner','measurement_end',15000)];
  h.ctx.legendEvents=events;
  h.run(`state.selected='legend';state.events=legendEvents;state.detail={run_id:'legend',mode:'replay',fixture:'conveyor',config:{hook:'after',profile:'hardened'},reproduce:''};`);
  const classes=()=>Object.fromEntries(['ready','paused','lost','new'].map(k=>[k,h.elements.get(`legend-${k}`).attributes.class]));
  h.run(`state.index=M.prepare(state.events);renderScenario(2000);`);
  assert.equal(classes().ready,'legend-item active');assert.equal(classes().paused,'legend-item');
  h.run(`renderScenario(6000);`);
  assert.equal(classes().paused,'legend-item active pulse');assert.equal(classes().ready,'legend-item');
});
