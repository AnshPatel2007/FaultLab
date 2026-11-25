'use strict';
const $ = id => document.getElementById(id);
const M = globalThis.FaultLabModel;
const S = globalThis.FaultLabService;
const state = {token:'',active:null,target:null,scenarios:[],history:[],selected:null,detail:null,events:[],cursor:0,position:15000,playing:false,selection:0,busy:false,refreshing:false,connectionLost:false,explainInfo:null,explain:{run:null,data:null,pending:false,error:'',shown:null}};
Object.assign(state,{index:M.prepare([]),indexedEvents:null,indexedLength:-1,livePlayback:null,detailAt:0,animation:null,lastPanels:-Infinity,lastChart:-Infinity,replayRate:1,inspectEnd:null});
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
const ROLLER_X=[61,154,247,340,433,526,619];  // roller centres in the conveyor SVG
const titles={before:'Request not received',after:'Reply withheld',delay:'Slow reply',crash:'Crash & recovery',cpu:'CPU pressure',none:'No-fault control'};
const text=(id,value)=>{$(id).textContent=value;};
const node=(tag,content,className)=>{const e=document.createElement(tag);if(content!=null)e.textContent=content;if(className)e.className=className;return e;};
function notice(message,kind=''){$('notice').hidden=!message;$('notice').className=`notice ${kind}`;text('notice',message||'');}
/* Hosted replay (host/export_static.py): the same UI reads precomputed answers to the read-only API. */
const STATIC=globalThis.document?.documentElement?.dataset?.static==='1';
function staticPath(path){const [base,query]=path.split('?');if(base==='/api/compare'){const q=new URLSearchParams(query||'');return `api/compare/${q.get('first')}__${q.get('second')}.json`;}return `${base.slice(1)}.json`;}
function link(path){if(!STATIC)return path;const file=path.slice(1);return file.endsWith('/report')?`${file}.json`:file;}
async function api(path,body){if(STATIC){if(body!==undefined)throw new Error('This hosted page replays recorded QNX evidence. Run FaultLab with your own QNX target to launch experiments.');const response=await fetch(staticPath(path),{cache:'no-store'});if(!response.ok)throw new Error(path.startsWith('/api/compare?')?'That pair is not part of the hosted replay. Choose one of the listed matched pairs.':`Not included in the hosted replay (HTTP ${response.status}).`);return response.json();}const options={cache:'no-store'};if(body!==undefined){options.method='POST';options.headers={'Content-Type':'application/json','X-FaultLab-Token':state.token};options.body=JSON.stringify(body);}const response=await fetch(path,options);const value=await response.json();if(!response.ok)throw new Error(value.error||`HTTP ${response.status}`);return value;}
// Shareable addresses: ?run=<id> opens a saved run, ?compare=<a>,<b> a comparison. #focus is kept.
function linkState(){try{const q=new URLSearchParams(location.search);return {run:q.get('run'),compare:q.has('compare')?q.get('compare'):null};}catch{return {run:null,compare:null};}}
function setUrl(key,value){if(!globalThis.location||!globalThis.history?.replaceState)return;try{const url=new URL(location.href);url.search='';if(key)url.searchParams.set(key,value??'');history.replaceState(null,'',url.href);}catch{}}
function runTitle(row){if(row?.title)return row.title;if(S.isService(row))return S.serviceTitle(row);return titles[row?.hook]||row?.hook||'Saved run';}
function setView(comparison){$('experiment-view').hidden=comparison;$('comparison-view').hidden=!comparison;if(!comparison)stopComparison();for(const [id,active] of [['experiment-tab',!comparison],['comparison-tab',comparison]]){$(id).classList.toggle('active',active);$(id).setAttribute('aria-selected',String(active));}markTour();}
function fixtureChanged(){const service=$('fixture').value===S.fixture;$('conveyor-options').hidden=service;$('service-options').hidden=!service;$('service-iterations').disabled=!service;$('service-implementation').disabled=!service;scenarioChanged();serviceIterationsChanged();}
function serviceIterationsChanged(){const service=S.services[$('service-implementation').value];if(!service){text('service-description','No launchable service is registered.');return;}$('service-iterations').min=service.minimum;text('service-description',service.detail);const count=Number($('service-iterations').value);text('service-run-spec',Number.isInteger(count)&&count>=service.minimum&&count<=20?`${count*5} cases. Independent watchdog: ${2+2*count} seconds. Results arrive after retrieval.`:`Choose ${service.minimum} through 20 iterations to cover every input.`);}
function conveyorPlan(){const scenario=state.scenarios.find(s=>s.id===$('scenario').value);if(!scenario?.timed)return null;return S.faultPlan(scenario.hook,$('fault-at').value,scenario.hook==='crash'?3:$('fault-duration').value,$('reply-delay').value);}
function scenarioChanged(){const scenario=state.scenarios.find(s=>s.id===$('scenario').value),hook=scenario?.hook,service=$('fixture').value===S.fixture;text('scenario-detail',scenario?.detail||'');const supported=scenario&&!['none','cpu'].includes(hook);$('scheduled-rearm').disabled=service||!supported;if(!supported)$('scheduled-rearm').checked=false;
  for(const [id,enabled] of [['scenario',true],['profile',true],['fault-at',scenario?.timed],['fault-duration',scenario?.timed&&hook!=='crash'],['reply-delay',scenario?.timed&&hook==='delay']])$(id).disabled=service||!enabled;
  $('fault-plan').hidden=!scenario?.timed;$('fault-duration-label').hidden=hook==='crash';$('reply-delay-label').hidden=hook!=='delay';
  let plan=null,error='';try{plan=conveyorPlan();}catch(e){error=e.message;}
  const s=ms=>(ms/1000).toFixed(1);
  text('fault-plan-hint',error||(!plan?'':hook==='crash'?`Sensor killed at ${s(plan.fault_ms)} s.`:`Fault ${s(plan.fault_ms)}–${s(plan.fault_ms+plan.fault_duration_ms)} s${hook==='delay'?` · each reply held ${plan.delay_ms} ms`:''}.`));
  $('fault-plan-hint').className=`hint${error?' plan-error':''}`;
  text('rearm-label',plan?`Request rearm at ${s(S.rearmAt(hook,plan))} seconds`:'Request rearm at 11 seconds');}
function renderHistory(){const filter=$('history-filter').value.toLowerCase();const list=$('history');list.replaceChildren();for(const item of state.history.filter(r=>`${r.run_id} ${r.hook} ${r.profile} ${r.fixture} ${r.service_id||''} ${r.title||''} ${S.isService(r)?S.serviceTitle(r):titles[r.hook]}`.toLowerCase().includes(filter)).slice(0,100)){const button=node('button',null,'history-item'+(state.selected===item.run_id?' selected':''));if(STATIC)button.title=item.run_id;const title=node('div',null,'history-title');title.append(node('span',runTitle(item)),node('span',item.state==='NOT_STARTED'?'NOT STARTED':item.state==='RECOVERABLE'?'FETCH NEEDED':['STARTING','RUNNING','FETCHING'].includes(item.state)?item.state:item.verdict==='UNREVIEWED'?'SAVED':item.verdict,`history-verdict ${item.verdict}`));button.append(title,node('small',STATIC?M.runKind(item):`${item.diagnostic_trace?'Diagnostic / ':''}${S.isService(item)?`${item.iterations??'?'} iterations`:item.profile} / ${item.run_id}`));button.addEventListener('click',()=>selectRun(item.run_id));list.append(button);}if(!list.childElementCount)list.append(node('p','No saved runs match.','hint'));markTour();}
const compareTime=iso=>{const d=new Date(iso);return Number.isNaN(d.getTime())?'unknown time':d.toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});};
// Matched-pair picker: the server lists eligible runs and ready-made pairs; /api/compare stays the authority.
function comparisonOptions(){
  const {runs=[],pairs=[]}=state.compare||{};state.compareById=new Map(runs.map(r=>[r.run_id,r]));
  const first=$('compare-first'),priorFirst=first.value,priorSecond=$('compare-second').value;first.replaceChildren();
  const labels=M.uniqueLabels(runs.map(r=>M.compareRunLabel(r,titles,compareTime)));
  runs.forEach((r,i)=>{const o=node('option',labels[i]);o.value=r.run_id;first.append(o);});
  const pair=$('compare-pair');pair.replaceChildren();
  const pairLabels=M.uniqueLabels(pairs.map(p=>M.comparePairLabel(p,state.compareById,titles,compareTime)));
  pairs.forEach((p,i)=>{const o=node('option',pairLabels[i]);o.value=`${p.baseline}|${p.hardened}`;pair.append(o);});
  const custom=node('option',pairs.length?'Custom: choose Run A and Run B below':'No matched pairs saved yet');custom.value='custom';pair.append(custom);
  if(state.compareById.has(priorFirst)){first.value=priorFirst;fillCompareSecond(priorSecond);}
  else if(pairs.length)applyComparePair(`${pairs[0].baseline}|${pairs[0].hardened}`);
  else{if(runs.length)first.value=runs[0].run_id;fillCompareSecond();}
  syncComparePair();
}
function fillCompareSecond(preferred){
  const second=$('compare-second'),first=state.compareById?.get($('compare-first').value);
  const matches=M.compareMatches(first,state.compare?.runs||[]);second.replaceChildren();
  const labels=M.uniqueLabels(matches.map(r=>M.compareRunLabel(r,titles,compareTime)));
  matches.forEach((r,i)=>{const o=node('option',labels[i]);o.value=r.run_id;second.append(o);});
  if(!matches.length){const o=node('option','No matching run for Run A');o.value='';second.append(o);}
  if(matches.some(r=>r.run_id===preferred))second.value=preferred;
  second.disabled=!matches.length;$('compare-button').disabled=!matches.length;
  const other=first?.profile==='baseline'?'hardened':'baseline';
  text('compare-match-hint',!first?'No saved stall or slow-reply runs to compare yet.':matches.length?
    `${matches.length} matching ${other} run${matches.length===1?'':'s'}: same fault, same fault plan, same QNX binaries.`:
    `No saved ${other} run matches Run A. To make one, run the same scenario and fault plan again with the ${other} profile (on the same build). Or use compare-stall.ps1, which records a matched pair in one step.`);
}
function applyComparePair(value){const [baseline,hardened]=value.split('|');$('compare-first').value=baseline;fillCompareSecond(hardened);$('compare-pair').value=value;}
function syncComparePair(){
  const a=$('compare-first').value,b=$('compare-second').value,run=state.compareById?.get(a);
  const value=run?.profile==='baseline'?`${a}|${b}`:`${b}|${a}`;
  $('compare-pair').value=[...$('compare-pair').options].some(o=>o.value===value)?value:'custom';
}
async function refreshHistory(){state.history=await api('/api/runs');if(STATIC)state.history.sort((a,b)=>(a.featured_order??1e9)-(b.featured_order??1e9));renderHistory();try{state.compare=await api('/api/compare/candidates');}catch(e){state.compare={runs:[],pairs:[]};}comparisonOptions();}
async function selectRun(id,record=true){if(record)setUrl('run',id);state.selection++;const selection=state.selection;state.selected=id;state.events=[];state.cursor=0;state.detail=null;state.position=15000;state.livePlayback=null;state.inspectEnd=null;state.replayRate=1;$('replay-rate').value='1';stopReplay();setView(false);renderHistory();$('run-view').hidden=true;$('empty-state').hidden=true;text('run-id',id);text('run-title','');text('result-summary','');$('result-summary').hidden=true;verdictBadge($('verdict'),'AWAITING EVIDENCE');notice('');try{await loadSelected(selection);}catch(e){notice(e.message,'error');}}
async function loadSelected(selection=state.selection){
  if(state.loading?.selection===selection)return state.loading.promise;
  const promise=loadSelectedOnce(selection);state.loading={selection,promise};
  try{return await promise;}finally{if(state.loading?.promise===promise)state.loading=null;}
}
async function loadSelectedOnce(selection){const id=state.selected;if(!id)return;let detail=await api(`/api/runs/${id}`),detailAt=performance.now();if(selection!==state.selection)return;const wasLive=state.detail?.mode==='live';
  // On completion replace the preview with the final authoritative transfer.
  if(wasLive&&detail.mode!=='live'){state.events=[];state.cursor=0;await refreshHistory();}
  let more=true,pages=0;while(more&&pages++<12){const page=await api(`/api/runs/${id}/events?after=${state.cursor}`);if(selection!==state.selection)return;if(page.mode&&page.mode!==detail.mode){detail=await api(`/api/runs/${id}`);detailAt=performance.now();if(selection!==state.selection)return;state.events=[];state.cursor=0;await refreshHistory();if(selection!==state.selection)return;continue;}state.events.push(...page.events);state.cursor=page.after;more=page.more;if('telemetry_age_seconds' in page){detail.telemetry_age_seconds=page.telemetry_age_seconds;detailAt=performance.now();}if(page.error)notice(page.error,'warning');}
  if(selection!==state.selection)return;state.detail=detail;state.detailAt=detailAt;renderRun();
}
function verdictBadge(element,value){element.textContent=value;element.className=`verdict ${['PASS','FAIL','INCONCLUSIVE'].includes(value)?value:'pending'}`;}
function renderRun(){
  const d=state.detail;if(!d)return;
  const live=d.mode==='live',service=S.isService(d);if(!service)preparePlayback();const stale=live&&!service&&telemetryStale(performance.now());
  $('run-view').hidden=false;$('conveyor-view').hidden=service;$('service-view').hidden=!service;
  $('mode-badge').className=`mode ${live?(stale?'stale':'live'):''}`;
  text('mode-badge',service?(live?'QNX SERVICE / COLLECTING':'SAVED SERVICE EVIDENCE'):live?(stale?'LIVE / WAITING FOR DATA':'LIVE QNX TELEMETRY'):'SAVED RUN / REPLAY');
  const delayNs=/^\d+$/.test(d.config.delay_ns??'')?Number(BigInt(d.config.delay_ns))/1e6:0;
  const planText=`${delayNs?` ${delayNs} ms`:''}${Number.isInteger(d.config.fault_ms)&&(d.config.fault_ms!==5000||d.config.release_ms!==8000)?` · fault ${d.config.fault_ms/1000}–${d.config.release_ms/1000} s`:''}`;
  text('hook-label',service?`${S.serviceTitle(d.config)} / ${d.config.iterations??'?'} iterations`:`${titles[d.config.hook]||'Preparing experiment'}${planText} / ${d.config.profile||''}`);
  if(d.config.diagnostic_trace)text('mode-badge','KERNEL TRACE / DIAGNOSTIC');
  const row=state.history.find(r=>r.run_id===d.run_id),profileText=d.config.profile==='baseline'?'unbounded IPC (baseline)':d.config.profile==='hardened'?'bounded IPC (hardened)':String(d.config.profile||'');
  text('run-title',row?.title||(service?`${S.serviceTitle(d.config)} · ${d.config.iterations??'?'} iterations`:`${titles[d.config.hook]||'Experiment'}${planText} · ${profileText}`));
  if(!service){const summary=d.report&&state.index.ended?M.resultSummary(d.config,d.report,M.scenario(state.index,state.index.endMs)):'';$('result-summary').hidden=!summary;text('result-summary',summary);}
  text('run-id',d.run_id);verdictBadge($('verdict'),d.state==='NOT_STARTED'?'NOT STARTED':d.report?.verdict||(d.state==='STARTING'?'PREPARING':'COLLECTING EVIDENCE'));
  $('live-warning').hidden=!stale&&!d.error;
  if(d.state==='NOT_STARTED')text('mode-badge','NOT STARTED / NO MEASUREMENTS');
  if(!$('live-warning').hidden)text('live-warning',d.error||(d.telemetry_age_seconds==null?'Waiting for the first QNX measurements.':'Telemetry is delayed. The display holds the last received evidence; QNX timing and cleanup continue independently.'));
  $('replay-controls').hidden=live||service||d.state==='NOT_STARTED';$('live-controls').hidden=!live||service;
  $('rearm').disabled=service||!d.controls_available||state.busy;$('abort').disabled=service||!d.controls_available||state.busy;
  $('fetch').hidden=!d.recoverable;$('fetch-bar').hidden=!d.recoverable;$('fetch').disabled=state.busy;
  document.querySelector('.conveyor-scene').classList.toggle('stale',stale);
  $('contract-table').classList.toggle('scroll-table',service);
  for(const [id,suffix] of [['download-html','report.html'],['download-json','report'],['download-junit','junit.xml']]){$(id).href=link(`/api/runs/${d.run_id}/${suffix}`);$(id).hidden=!d.report;}
  $('download-trace').hidden=!d.trace_available;$('download-trace').href=link(`/api/runs/${d.run_id}/trace-report.html`);
  text('reproduce-command',d.reproduce);
  text('measurement-note',service?'The native client and independent watchdog own this finite experiment. Service results are collected after execution. These measured VM results do not establish worst-case timing bounds.':'The VM owns fault timing and cleanup. Live display polling adds observation overhead. These measured VM results do not establish worst-case timing bounds.');
  text('fixture-footnote',service?'Native IPC service / ipc-service-v1':'Conveyor simulation / qnx-vm-v2');
  if(d.config.diagnostic_trace)text('measurement-note','Instrumented diagnostic run. Kernel tracing adds overhead; this run is excluded from normal timing qualification.');
  renderChecks(d.report,d.state==='NOT_STARTED');
  renderExplain(d);
  if(service){renderService();return;}
  const metrics=d.report?.metrics||{};text('brake-metric',M.metricText(metrics.fault_to_brake_ns));text('stop-metric',M.metricText(metrics.fault_to_stationary_ns));text('gap-metric',M.metricText(metrics.controller_max_gap_ns));text('recovery-metric',M.metricText(metrics.sensor_recovery_ns));
  const anchor=M.faultAnchor(state.index);$('inspect-fault').disabled=live||!anchor;$('inspect-fault').textContent=d.config.hook==='cpu'?'Inspect load onset':'Inspect fault';
  renderObservation();scheduleAnimation();
}
function serviceDuration(value){return value==null?'Unmeasured':`${(Number(BigInt(value))/1e6).toFixed(3)} ms`;}
// ---- Service visuals: every value comes from the recorded case records and the report. ----
const svcReplay={story:null,key:null,run:null,frame:null};
const serviceKey=row=>`${row.iteration}/${row.case}/${row.receive_sequence}`;
const svcX=pos=>pos<=0.82?230+(pos-0.05)/0.77*225:455+(pos-0.82)/0.18*124;
function placeToken(group,box,labelId,pos,label,visible,tone){
  const width=Math.max(72,label.length*6.6+22);
  $(group).setAttribute('visibility',visible?'visible':'hidden');
  $(group).setAttribute('transform',`translate(${svcX(pos).toFixed(1)} 89)`);
  $(box).setAttribute('x',String(-width/2));$(box).setAttribute('width',String(width));
  if(tone)$(box).setAttribute('class',`svc-token ${tone}`);
  text(labelId,label);
}
const SERVER_STATES={running:'running',frozen:'frozen (SIGSTOP)',crashed:'killed (SIGKILL)',killed:'frozen, then killed',resumed:'resumed (SIGCONT)'};
function drawServiceFrame(t){
  const story=svcReplay.story;if(!story)return;const f=S.replayAt(story,t);
  placeToken('svc-token','svc-token-box','svc-token-label',f.pos,f.label,f.visible,f.tone);
  placeToken('svc-late','svc-late-box','svc-late-label',f.late?.pos??1,f.late?.label??'',!!f.late?.visible,'late');
  text('svc-clock',`${f.clockMs.toFixed(3)} ms`);
  text('svc-client-state',f.client);text('svc-server-state',SERVER_STATES[f.server]);
  $('svc-server-box').setAttribute('class',`svc-box ${f.server}`);
  $('svc-door').setAttribute('class',`svc-door${f.door?' closed':''}`);
  $('svc-timer').setAttribute('visibility',f.timer==null?'hidden':'visible');
  if(f.timer!=null){
    $('svc-timer-fill').setAttribute('width',String(Math.min(1.08,f.timer)*259));
    $('svc-timer-fill').setAttribute('class',`svc-timer-fill${f.timer>=1?' expired':''}`);
    text('svc-timer-label',`TimerTimeout bound ${story.bound.toFixed(0)} ms${f.timer>=1?' · expired':''}`);
  }
  text('svc-caption',f.caption);
}
function selectServiceCase(row){
  cancelAnimationFrame(svcReplay.frame);svcReplay.story=S.caseStory(row);svcReplay.key=serviceKey(row);
  $('svc-replay').disabled=false;
  text('svc-replay-title',`${row.title} · iteration ${row.iteration} · ${row.request}`);
  text('svc-server-pid',row.server_pid?`PID ${row.server_pid}`:'PID unmeasured');
  drawServiceFrame(reducedMotion.matches?S.replayDuration(svcReplay.story):0);
  for(const tr of $('service-cases').children)if(tr.dataset?.key)tr.className=tr.dataset.key===svcReplay.key?'replaying':'';
}
function playServiceReplay(){
  const story=svcReplay.story;if(!story)return;cancelAnimationFrame(svcReplay.frame);
  const total=S.replayDuration(story);if(reducedMotion.matches){drawServiceFrame(total);return;}
  const start=performance.now();
  const step=now=>{const t=now-start;drawServiceFrame(t);if(t<total)svcReplay.frame=requestAnimationFrame(step);};
  svcReplay.frame=requestAnimationFrame(step);
}
// When a run is first shown, preselect its most telling case: a failed one, else REPLY-blocked.
function prepareServiceReplay(view,d){
  if(svcReplay.run===d.run_id&&view.rows.some(r=>serviceKey(r)===svcReplay.key))return;
  const row=view.rows.find(r=>r.measured_verdict==='FAIL')||view.rows.find(r=>r.case==='reply_blocked_timeout')||view.rows[0];
  svcReplay.run=d.run_id;
  if(!row){
    cancelAnimationFrame(svcReplay.frame);svcReplay.frame=null;
    svcReplay.story=null;svcReplay.key=null;text('svc-replay-title','No recorded case yet');
    $('svc-replay').disabled=true;
    text('svc-clock','Unmeasured');text('svc-server-pid','PID unmeasured');
    text('svc-client-state','Awaiting evidence');text('svc-server-state','Awaiting evidence');
    $('svc-server-box').setAttribute('class','svc-box');$('svc-door').setAttribute('class','svc-door');
    text('svc-caption','Cases can be replayed once final evidence is collected.');
    $('svc-token').setAttribute('visibility','hidden');$('svc-late').setAttribute('visibility','hidden');$('svc-timer').setAttribute('visibility','hidden');
    return;
  }
  selectServiceCase(row);if(d.mode!=='live')playServiceReplay();
}
const STRIP_OUTCOME={normal_reply:'reply',send_blocked_timeout:'ETIMEDOUT while SEND-blocked',
  reply_blocked_timeout:'ETIMEDOUT, then late MsgReply: ESRCH',server_crash:'ESRCH after SIGKILL',fresh_server_after_crash:'new PID, then reply'};
function stripDiagram(id){
  const g=svg('svg',{viewBox:'0 0 120 56','aria-hidden':'true',class:'strip-diagram'});
  const life=(x,y1)=>g.append(svg('line',{x1:x,x2:x,y1,y2:52,class:'strip-life'}));
  const arrow=(x1,x2,y,cls)=>{const d=x2>x1?-1:1;g.append(svg('line',{x1,x2,y1:y,y2:y,class:`strip-arrow ${cls}`}),svg('path',{d:`M${x2} ${y} l${6*d} -3 v6 z`,class:`strip-head ${cls}`}));};
  life(12,6);
  if(id==='fresh_server_after_crash'){life(108,16);g.append(svg('text',{x:108,y:11,'text-anchor':'middle',class:'strip-note'},'new'));}else life(108,6);
  if(id==='send_blocked_timeout'){arrow(12,96,18,'bad');g.append(svg('rect',{x:99,y:8,width:4,height:22,class:'strip-door'}));}
  else arrow(12,106,id==='fresh_server_after_crash'?24:16,'request');
  if(id==='normal_reply')arrow(108,14,36,'reply');
  if(id==='fresh_server_after_crash')arrow(108,14,42,'reply');
  if(id==='reply_blocked_timeout'){g.append(svg('rect',{x:104,y:20,width:8,height:20,rx:2,class:'strip-frozen'}));arrow(108,62,46,'late');}
  if(id==='server_crash'){g.append(svg('text',{x:108,y:35,'text-anchor':'middle',class:'strip-crash'},'✕'));arrow(102,14,44,'bad');}
  if(id==='send_blocked_timeout'||id==='reply_blocked_timeout')g.append(svg('circle',{cx:12,cy:42,r:6,class:'strip-timer'}));
  return g;
}
function renderServiceStrip(view){
  const strip=$('service-strip');strip.replaceChildren();
  for(const item of view.summary){
    const card=node('button',null,`strip-card ${item.verdict}`);card.type='button';
    card.setAttribute('aria-label',`${item.title}: ${item.verdict}. Replay this case.`);
    const median=item.timing?.p50_ns;
    card.append(node('span',item.title,'strip-title'),stripDiagram(item.id),node('span',STRIP_OUTCOME[item.id]||'','strip-outcome'),
      node('strong',median==null?'—':`median ${serviceDuration(median)}`,'strip-ms'),
      node('span',`${item.observed} / ${state.detail?.config?.iterations??'?'} · ${item.verdict}`,`strip-verdict ${item.verdict}`));
    card.addEventListener('click',()=>{
      const row=view.rows.find(r=>r.case===item.id&&r.measured_verdict==='FAIL')||view.rows.find(r=>r.case===item.id);
      $('service-case-filter').value=item.id;renderService();if(row){selectServiceCase(row);playServiceReplay();}
    });
    strip.append(card);
  }
}
function renderServiceAnswers(view,d){
  const answers=S.answerTable(view.rows,d.report,d.config),body=$('service-answers');body.replaceChildren();
  $('service-answers-panel').hidden=!answers.length;
  for(const a of answers){
    const row=node('tr'),returned=node('td');
    if(!a.returned.length)returned.append(node('span','not measured','muted'));
    for(const r of a.returned)returned.append(node('span',`${r.value}${a.calls>1?` ×${r.n}`:''}`,`answer ${r.matches?'match':'mismatch'}`));
    row.append(node('td',a.request),node('td',a.expected),returned,node('td',String(a.calls)),node('td',a.verdict,`check-verdict ${a.verdict}`));
    body.append(row);
  }
}
function renderServiceDots(view,d){
  const chart=$('service-dots');chart.replaceChildren();
  const x0=190,x1=640,X=v=>x0+v*(x1-x0),laneY=i=>28+i*34;
  for(const [ms,label] of S.AXIS_TICKS){const x=X(S.timeAxis(ms));
    chart.append(svg('line',{x1:x,x2:x,y1:14,y2:192,class:'dot-grid'}),svg('text',{x,y:212,'text-anchor':'middle',class:'dot-tick'},label));}
  const contract=d.config?.contract||{};
  for(const [ns,label,cls] of [[contract.rpc_timeout_ns,'timeout bound','dot-bound'],[contract.max_elapsed_ns,'limit','dot-limit']]){
    if(ns==null)continue;const ms=Number(BigInt(ns))/1e6,x=X(S.timeAxis(ms));
    // Bound label to the left of its line, limit label to the right, so they never collide.
    const left=cls==='dot-bound';
    chart.append(svg('line',{x1:x,x2:x,y1:10,y2:192,class:cls}),svg('text',{x:left?x-5:x+5,y:12,'text-anchor':left?'end':'start',class:`${cls}-label`},`${ms} ms ${label}`));
  }
  S.cases.forEach(([,title],i)=>chart.append(svg('text',{x:10,y:laneY(i)+4,class:'dot-lane'},title)));
  for(const dot of S.timingDots(view.rows)){
    if(dot.lane<0)continue;
    const c=svg('circle',{cx:X(dot.x).toFixed(1),cy:laneY(dot.lane)+((dot.iteration%3)-1)*6,r:5,class:`dot ${dot.verdict}`});
    c.append(svg('title',{},dot.title));chart.append(c);
  }
}
function renderService(){
  const d=state.detail;if(!d||!S.isService(d))return;
  const live=d.mode==='live',view=S.projection(state.events,d.report,d.config);
  text('service-title',S.serviceTitle(d.config));
  text('service-status',live?'Executing the finite native matrix and retrieving evidence. Case measurements and final verdicts appear when collection finishes.':d.recoverable?'Host collection was interrupted. Fetch final evidence to determine the guest outcome.':d.report?.verdict==='INCONCLUSIVE'?'Evidence is incomplete. Observed measurements are shown below; this run does not establish a complete pass.':'Saved native IPC measurements. Each case uses a separate owned service process; the verdict comes from the shared evaluator.');
  text('service-client',view.client_pid==null?'PID unmeasured':`PID ${view.client_pid}`);
  text('service-count',`${view.rows.length} / ${view.expected??'?'}`);text('service-max',serviceDuration(view.max_ns));text('service-guard',view.guard);
  $('service-summary').replaceChildren();
  for(const item of view.summary){const row=node('tr');row.append(node('td',item.title),node('td',`${item.observed} / ${d.config.iterations??'?'}`),node('td',item.verdict,`check-verdict ${item.verdict}`),node('td',serviceDuration(item.timing?.min_ns)),node('td',serviceDuration(item.timing?.p50_ns)),node('td',serviceDuration(item.timing?.max_ns)));$('service-summary').append(row);}
  $('service-cases').replaceChildren();const chosen=$('service-case-filter').value;
  for(const item of view.rows.filter(r=>chosen==='all'||r.case===chosen)){const row=node('tr');if(row.dataset)row.dataset.key=serviceKey(item);const label=node('td',item.title);label.append(node('small',`Iteration ${item.iteration} / ${item.request} / record ${item.receive_sequence}`,'service-case-name'));const replay=node('button','▶ Replay','text-link replay-row');replay.type='button';replay.addEventListener('click',()=>{selectServiceCase(item);playServiceReplay();});label.append(replay);if(svcReplay.key===serviceKey(item))row.className='replaying';row.append(label,node('td',String(item.server_pid)),node('td',serviceDuration(item.elapsed_ns)),node('td',item.response),node('td',item.exit),node('td',item.measured_verdict,`check-verdict ${item.measured_verdict}`));$('service-cases').append(row);}
  if(!$('service-cases').childElementCount){const row=node('tr'),cell=node('td',live?'Waiting for final guest evidence.':'No valid measured cases match this selection.','hint');cell.colSpan=6;row.append(cell);$('service-cases').append(row);}
  $('timeline').replaceChildren();
  for(const item of view.rows.slice(-16)){const row=node('div',null,'timeline-item');const description=node('div',`${item.title} / ${item.response}`);description.append(node('small',`Iteration ${item.iteration} / PID ${item.server_pid} / ${item.exit}`));row.append(node('time',`${(item.relative_ms/1000).toFixed(3)} s`),description);$('timeline').append(row);}
  if(!view.rows.length)$('timeline').append(node('p',live?'Final case completion times will appear here.':'No valid case completion times were recorded.','hint'));
  text('event-count',`${state.events.length} raw records / ${view.rows.length} measured cases`);
  const summary=S.resultSummary(view.rows,d.report,d.config);$('result-summary').hidden=!summary;text('result-summary',summary);
  renderServiceStrip(view);renderServiceAnswers(view,d);renderServiceDots(view,d);prepareServiceReplay(view,d);
}
// Advisory AI explanation. The server substitutes every number and verdict word;
// this view only displays text (textContent), and the verdict badge above is untouched.
function renderExplain(d){
  const e=state.explain,info=state.explainInfo,saved=!!d.report&&d.mode!=='live';
  $('explain-panel').hidden=!saved||STATIC;if(!saved||STATIC)return;
  if(e.run!==state.selected){e.run=state.selected;e.data=null;e.error='';e.pending=false;e.shown=null;loadExplanation(state.selected);}
  const ok=!!info?.available;
  $('explain-button').disabled=!ok||e.pending;
  text('explain-button',e.pending?'Asking Claude…':e.data?'Explain again':'Explain with Claude');
  text('explain-consent',!info?'Checking whether AI explanations are available…':ok?`Sends this run's contract results, metrics and fault plan to Anthropic (${info.model}). No addresses, PIDs or file paths are sent. Nothing is sent until you press the button.`:`AI explanations are optional and not set up here. ${info.detail}`);
  text('explain-status',e.error||'');
  const key=e.data?`${e.data.created_utc}|${e.data.prompt_sha256}`:null;if(key===e.shown)return;e.shown=key;
  $('explain-output').hidden=!e.data;if(!e.data)return;
  const seg=e.data.segments;
  $('explain-summary').replaceChildren(...explainParts(seg?.summary,e.data.summary));
  for(const [id,items,parts] of [['explain-points',e.data.points,seg?.points],['explain-next',e.data.next_steps,seg?.next_steps]]){$(id).replaceChildren(...items.map((item,i)=>{const li=node('li');li.append(...explainParts(parts?.[i],item));return li;}));}
  $('explain-next-title').hidden=!e.data.next_steps.length;
  text('explain-meta',`Highlighted values were inserted by FaultLab from this run's report. ${e.data.model}${e.data.fallback_used?' (server-side fallback)':''} · ${e.data.created_utc} · FaultLab verdict: ${d.report.verdict}. Advisory text; evidence and verdict are unchanged.`);
}
// Model words as plain spans; FaultLab-inserted values as marked spans (textContent only, never innerHTML).
function explainParts(parts,plain){if(!Array.isArray(parts))return [node('span',plain)];return parts.map(p=>{if(!p.faultlab)return node('span',p.text);const v=node('span',p.text,'fl-value');v.title='Inserted by FaultLab from report.json';return v;});}
async function loadExplanation(id){try{const value=await api(`/api/runs/${id}/explanation`);if(state.explain.run===id&&value.explanation){state.explain.data=value.explanation;if(state.detail)renderExplain(state.detail);}}catch(error){/* no cached explanation */}}
async function requestExplanation(){const e=state.explain,id=state.selected;if(!id||e.pending)return;e.pending=true;e.error='';renderExplain(state.detail);
  try{const value=await api(`/api/runs/${id}/explain`,{consent:true,refresh:!!e.data});if(e.run===id)e.data=value.explanation;}
  catch(error){if(e.run===id)e.error=`No explanation: ${error.message} The report is unaffected.`;}
  finally{if(e.run===id){e.pending=false;if(state.detail)renderExplain(state.detail);}}}
function renderChecks(report,notStarted=false){const body=$('checks');body.replaceChildren();if(!report){const row=node('tr');const td=node('td',notStarted?'This experiment did not start. There are no QNX measurements or contract results for it.':'Collecting target evidence. No final verdict is claimed while the experiment is running.','pending');td.colSpan=4;row.append(td);body.append(row);return;}for(const check of report.checks){const row=node('tr');const verdict=node('td',check.verdict,`check-verdict ${check.verdict}`);const testbed=check.attribution==='testbed';if(testbed){const tag=node('span','testbed','attribution-tag');tag.title=`Without the measured testbed stall this check reads ${check.unattributed_verdict}.`;verdict.append(' ',tag);}row.append(node('td',M.label(check.name)),verdict,node('td',check.measured_ns!=null?`${M.metricText(check.measured_ns)} / ${check.comparison==='at_least'?'>= ':'<= '}${M.metricText(check.limit_ns)}`:'—'),node('td',testbed?`${check.attribution_detail} Check: ${check.detail}`:check.detail));body.append(row);}}
function preparePlayback(){
  if(state.indexedEvents!==state.events||state.indexedLength!==state.events.length){
    state.index=M.prepare(state.events);state.indexedEvents=state.events;state.indexedLength=state.events.length;
  }
  if(state.detail.mode==='live'){
    if(!state.livePlayback){state.livePlayback=new M.LivePlayback();state.livePhase=null;}
    state.livePlayback.ingest(state.index.plants.at(-1)?.ms,performance.now());
  }else if(state.livePlayback){
    // Finish the buffered movement using the authoritative final transfer instead of jumping to its last frame.
    state.position=Math.min(state.index.endMs,state.livePlayback.position??state.index.endMs);
    state.livePlayback=null;state.playing=state.position<state.index.endMs&&state.index.plants.length>0;
    lastFrame=performance.now();text('play-replay',state.playing?'Ⅱ Pause':'▶ Replay');
  }
}
function liveStatus(now){
  const clock=state.livePlayback,d=state.detail;
  const phase=['COMPLETE','ERROR'].includes(d.status?.state)||state.index.ended?'finalizing':clock?.latest==null?'preparing':'running';
  if(state.livePhase!==phase){state.livePhase=phase;state.livePhaseAt=now;}
  if(state.connectionLost)return {phase:'stale',warning:'Workbench connection lost. Motion is held at received evidence; the guest retains its own deadline.'};
  if(d.error)return {phase:'stale',warning:d.error};
  if(phase!=='running')return {phase,warning:now-state.livePhaseAt>10000?(phase==='preparing'?'The first QNX measurements are delayed. Check the target connection.':'Final evidence retrieval is delayed. The guest run has ended; its result is still being collected.'):null};
  const age=d.telemetry_age_seconds;
  if((age!=null&&age+(now-state.detailAt)/1000>3)||!clock||clock.stale(now))return {phase:'stale',warning:'No new QNX telemetry has arrived for over 3 seconds. Motion is held at received evidence; guest timing and cleanup continue independently.'};
  return {phase:clock.ready?'running':'buffering',warning:null};
}
function telemetryStale(now){return liveStatus(now).phase==='stale';}
function displayPosition(){
  if(state.detail.mode!=='live')return Math.min(state.position,state.index.endMs);
  return (reducedMotion.matches?state.livePlayback?.latest:state.livePlayback?.position)??0;
}
function renderScene(now=performance.now()){
  const live=state.detail.mode==='live',statusInfo=live?liveStatus(now):null,stale=!!statusInfo?.warning,position=displayPosition();
  const frame=M.frame(state.index,position);
  text('speed',frame.sample?`${(frame.speedUmS/1e6).toFixed(2)} m/s`:'—');
  text('elapsed',state.index.start==null?'—':`${(position/1000).toFixed(2)} s`);
  text('generation',frame.sensor?String(frame.sensor.generation):'—');
  text('controller-state',(s=>s?`CONTROLLER · ${s}`:'UNMEASURED')(['DISARMED','RUNNING','STOP LATCHED','RECOVERING'][Number(frame.controller?.a)]));
  const journey=M.journey(state.index,position,reducedMotion.matches);
  $('parcel').style.visibility=journey?'visible':'hidden';
  if(journey){
    $('parcel').setAttribute('transform',`translate(${journey.x} 53)`);
    $('belt-pattern').setAttribute('patternTransform',`translate(${journey.beltOffset} 0)`);
    // Rollers turn with the same measured displacement as the belt (radius 13 px), so a stop is visible.
    const angle=((journey.distanceUm*528/M.JOURNEY_UM)/(2*Math.PI*13)*360)%360;
    ROLLER_X.forEach((cx,i)=>$(`roller-${i}`).setAttribute('transform',`rotate(${angle.toFixed(2)} ${cx} 129)`));
    // Left of the parcel when the text fits (~165 px); otherwise below the belt, right of the
    // FAULT label, so an early stop never runs the callout into the sensor post.
    const left=journey.x>=177;
    $('brake-callout').setAttribute('transform',left?`translate(${journey.x-12} 0)`:`translate(${journey.x+96} 98)`);
    for(const id of ['brake-callout-1','brake-callout-2'])$(id).setAttribute('text-anchor',left?'end':'start');
  }
  const braking=!!frame.sample&&frame.speedUmS>0&&(frame.sample.event==='brake_applied'||frame.sample.event==='plant_state'&&Number(frame.sample.c)===1);
  $('rollers').setAttribute('stroke',braking?'#b63d37':frame.sample&&frame.speedUmS===0?'#9b5925':'#829888');
  text('journey-distance',journey?`${(journey.distanceUm/1e6).toFixed(2)} / 7.50 m`:'— / 7.50 m');
  text('journey-progress',journey?`${(journey.progress*100).toFixed(1)}% of reference travel`:'Awaiting start-position evidence');
  let status='Recorded motion · interpolated between samples';
  if(live){
    const clock=state.livePlayback,lag=Math.max(0,(clock?.latest??position)-position)/1000;
    status=reducedMotion.matches?'Latest measurement · reduced motion':!clock?.ready?'Buffering measurements · 2 s playback buffer':
      clock.position>=clock.latest?'Waiting for measurements · motion held':`Buffered motion · ${lag.toFixed(1)} s behind received data`;
    if(statusInfo.phase==='preparing')status='Preparing QNX experiment · awaiting first measurements';
    if(statusInfo.phase==='finalizing')status='QNX run ended · collecting final evidence';
    if(statusInfo.phase==='stale')status=state.connectionLost?'Connection lost · motion held':'Telemetry delayed · motion held';
    $('mode-badge').className=`mode ${stale?'stale':statusInfo.phase==='running'?'live':''}`;
    text('mode-badge',({preparing:'QNX / PREPARING',buffering:'QNX / BUFFERING',running:'LIVE QNX / BUFFERED VIEW',finalizing:'QNX ENDED / COLLECTING',stale:'TELEMETRY DELAYED / HELD'})[statusInfo.phase]);
    $('live-warning').hidden=!statusInfo.warning;
    if(statusInfo.warning)text('live-warning',statusInfo.warning);
  }
  if(!frame.sample&&!live)status='Waiting for plant evidence';
  else if(frame.gap&&!stale&&(!live||statusInfo.phase==='running'))status='Measurement gap · holding recorded position';
  else if(!live&&reducedMotion.matches)status='Recorded position · reduced motion';
  const complete=state.index.ended&&position>=state.index.endMs;
  if(!live&&complete)status='Observation complete · final recorded position';
  text('scene-status',status);document.querySelector('.conveyor-scene').classList.toggle('stale',stale);
  const displayHeld=live&&statusInfo.phase==='stale';
  $('display-hold').hidden=!displayHeld;
  text('speed-label',displayHeld?'LAST RECEIVED SPEED':complete?'FINAL MEASURED SPEED':'MEASURED SPEED');
  if(displayHeld)text('display-hold',`Display paused · waiting for QNX measurements. ${frame.sample?`Last displayed speed: ${(frame.speedUmS/1e6).toFixed(2)} m/s.`:'No plant measurement available.'} This pause alone does not establish a conveyor stop.`);
}
function renderObservation(force=true){
  if(!state.detail||S.isService(state.detail))return;
  const live=state.detail.mode==='live',position=displayPosition(),final=!live&&position>=state.index.endMs;
  const obs=M.observation(state.index,final?null:position),plantObs=final?M.observation(state.index,state.index.endMs):obs;
  renderScene();state.lastPanels=performance.now();
  renderScenario(position);
  $('processes').replaceChildren();for(const p of obs.processes){const row=node('div',null,'process-row');const left=node('div',M.label(p.role));left.append(node('small',`PID ${p.pid} / gen ${p.generation}`));const right=node('div',p.state,`process-status ${p.state}`);right.append(node('small',`FIFO ${p.priority}`));row.append(left,right);$('processes').append(row);}if(!obs.processes.length)$('processes').append(node('p','Waiting for process readiness.','hint'));
  $('replay-position').max=String(state.index.endMs);$('replay-position').value=String(position);text('replay-time',`${(position/1000).toFixed(2)} s`);
  if(force||performance.now()-state.lastChart>=500){renderChart(plantObs);state.lastChart=performance.now();}
  $('timeline').replaceChildren();for(const event of obs.timeline.slice(-16)){const row=node('div',null,'timeline-item');row.append(node('time',obs.start==null?'—':`${(M.relativeMs(event,obs.start)/1000).toFixed(3)} s`));const cleanup=state.events.find(e=>e.event==='cleanup');const phase=cleanup&&BigInt(event.time_ns)>=BigInt(cleanup.time_ns)?' · cleanup':'';const detail=node('div',M.label(event.event)+phase);detail.append(node('small',`${event.role} · gen ${event.generation} · record ${event.receive_sequence}`));row.append(detail);$('timeline').append(row);}text('event-count',`${state.events.length.toLocaleString()} received records`);
}
const SVG='http://www.w3.org/2000/svg';function svg(tag,attrs,content){const el=document.createElementNS(SVG,tag);for(const [key,val] of Object.entries(attrs))el.setAttribute(key,String(val));if(content!=null)el.textContent=content;return el;}
function renderChart(obs){const chart=$('timing-chart');chart.replaceChildren();const max=Math.max(50,...obs.ticks.map(e=>M.nsMs(e.a)))*1.08;const x=t=>48+t/15000*570,y=v=>160-v/max*135;for(const value of [0,max/2,max]){chart.append(svg('line',{x1:48,x2:618,y1:y(value),y2:y(value),stroke:'#e8eee3'}),svg('text',{x:40,y:y(value)+3,'text-anchor':'end',fill:'#85917b','font-size':9},`${value.toFixed(0)}`));}for(const t of [0,5000,10000,15000])chart.append(svg('text',{x:x(t),y:180,'text-anchor':'middle',fill:'#85917b','font-size':9},`${t/1000}s`));
  const report=state.detail?.report,stalls=M.testbedStalls(report).filter(s=>s.offsetMs>=0&&s.offsetMs<=15000);
  for(const stall of stalls){const x0=x(stall.offsetMs),width=x(Math.min(15000,stall.offsetMs+stall.latenessMs))-x0,tip=`Testbed stall: CPU ${stall.cpu} woke ${stall.latenessMs.toFixed(1)} ms late at ${(stall.offsetMs/1000).toFixed(3)} s`;
    if(width>=2){const band=svg('rect',{x:x0.toFixed(1),y:y(max).toFixed(1),width:width.toFixed(1),height:(y(0)-y(max)).toFixed(1),class:'testbed-band'});band.append(svg('title',{},tip));chart.append(band);}
    const height=Math.min(28,6+8*Math.log10(Math.max(1,stall.latenessMs/2)));const mark=svg('line',{x1:x0,x2:x0,y1:y(0),y2:y(0)-height,class:'testbed-stall'});mark.append(svg('title',{},tip));chart.append(mark);}
  $('stall-legend').hidden=!stalls.length;
  chart.append(svg('text',{x:8,y:13,fill:'#85917b','font-size':9},'ms'),svg('line',{x1:48,x2:618,y1:y(40),y2:y(40),stroke:'#c88963','stroke-dasharray':'4 4'}),svg('text',{x:615,y:y(40)-5,'text-anchor':'end',fill:'#b47b56','font-size':9},'40 ms budget'));
  for(const [role,color] of [['plant','#608cac'],['controller','#288966']]){const ticks=obs.ticks.filter(e=>e.role===role);if(ticks.length)chart.append(svg('polyline',{points:ticks.map(e=>`${x(M.relativeMs(e,obs.start)).toFixed(1)},${y(M.nsMs(e.a)).toFixed(1)}`).join(' '),fill:'none',stroke:color,'stroke-width':1.3}));}
  $('testbed-summary').hidden=!report;text('testbed-summary',M.testbedSummary(report));
  const timing=state.detail?.report?.metrics?.controller_timing?.all;text('timing-summary',timing?`Controller p50 ${M.metricText(timing.p50_ns)} · p99 ${M.metricText(timing.p99_ns)} · ${timing.samples} ticks · ${timing.missed_periods} additional whole periods`:'Observed gaps only. Final statistics appear after evidence retrieval.');
}
function stopReplay(){state.playing=false;text('play-replay','▶ Replay');if(state.detail&&state.detail.mode!=='live'&&!S.isService(state.detail))renderScenario(displayPosition());}
let lastFrame=0;
function scheduleAnimation(){if(state.animation==null&&state.detail&&!S.isService(state.detail)&&(state.detail.mode==='live'||state.playing))state.animation=requestAnimationFrame(animationFrame);}
function animationFrame(now){
  state.animation=null;if(!state.detail||S.isService(state.detail))return;
  const live=state.detail.mode==='live',paused=document.hidden||$('experiment-view').hidden;
  if(live){const status=liveStatus(now);state.livePlayback?.advance(now,paused||status.phase==='stale',status.phase==='finalizing');}
  else if(state.playing&&!paused)state.position=Math.min(state.inspectEnd??state.index.endMs,state.position+Math.max(0,Math.min(100,now-lastFrame))*state.replayRate);
  lastFrame=now;
  if(!paused){renderScene(now);if(now-state.lastPanels>=100)renderObservation(false);}
  if(!live&&state.playing&&state.position>=(state.inspectEnd??state.index.endMs)){stopReplay();state.inspectEnd=null;renderObservation();}
  scheduleAnimation();
}
async function refresh(){if(state.refreshing)return;state.refreshing=true;try{const [health,target]=await Promise.all([api('/api/health'),api('/api/target')]);if(state.connectionLost){state.connectionLost=false;notice('Workbench connection restored.');}state.token=health.session_token;state.active=health.active_run;state.target=target;text('target-state',target.state==='recorded'?'Hosted replay · recorded QNX 8 evidence':`${target.state==='connected'?'QNX connected':target.state==='checking'?'Checking target':target.state==='busy'?'QNX job active':'QNX '+target.state} · ${target.address}`);text('target-detail',target.detail);$('target-dot').className=`dot ${target.state}`;const pending=health.recoverable_runs?.length;const disabled=state.busy||!!state.active||!!pending||target.state!=='connected'||target.start_allowed===false;$('run-button').disabled=disabled;text('run-help',state.active?'QNX owns the active run. Closing this page does not stop it.':pending?'Select the unfinished run and fetch its final evidence.':target.storage_warning?target.storage_warning:target.start_allowed===false&&target.state==='connected'?'Waiting for verified guest storage.':target.state==='connected'?'Ready. One experiment at a time.':'Start the QNX VM. Saved evidence remains available.');if(state.selected)await loadSelected();if(!state.selected&&state.active)await selectRun(state.active,false);}catch(e){state.connectionLost=true;notice(`Workbench connection unavailable: ${e.message}. Any guest experiment keeps its independent deadline.`,'warning');$('run-button').disabled=true;$('rearm').disabled=true;$('abort').disabled=true;if(state.detail?.mode==='live'){$('mode-badge').className='mode stale';text('mode-badge','CONNECTION LOST · LAST EVIDENCE');document.querySelector('.conveyor-scene').classList.add('stale');}}finally{state.refreshing=false;}}
async function act(action){if(!state.selected||state.busy)return;state.busy=true;renderRun();try{const result=await api(`/api/runs/${state.selected}/${action}`,{});notice(result.detail||'Fetching final guest evidence.');if(action==='fetch'){state.selection++;state.events=[];state.cursor=0;state.detail=null;$('run-view').hidden=true;}await refresh();}catch(e){notice(e.message,'error');}finally{state.busy=false;renderRun();}}
$('run-form').addEventListener('submit',async e=>{e.preventDefault();if(state.busy)return;state.busy=true;$('run-button').disabled=true;stopReplay();notice('Launching a finite experiment on QNX…');try{const run=await api('/api/runs',S.startRequest($('fixture').value,$('service-iterations').value,$('scenario').value,$('profile').value,$('scheduled-rearm').checked,$('service-implementation').value,$('fixture').value==='conveyor'?conveyorPlan():null));await refreshHistory();await selectRun(run.run_id);}catch(e){notice(e.message,'error');}finally{state.busy=false;await refresh();}});
for(const action of ['abort','rearm','fetch'])$(action).addEventListener('click',()=>act(action));$('fixture').addEventListener('change',fixtureChanged);$('service-iterations').addEventListener('input',serviceIterationsChanged);$('service-implementation').addEventListener('change',serviceIterationsChanged);$('service-case-filter').addEventListener('change',renderService);$('scenario').addEventListener('change',scenarioChanged);for(const id of ['fault-at','fault-duration','reply-delay'])$(id).addEventListener('input',scenarioChanged);$('history-filter').addEventListener('input',renderHistory);$('refresh-history').addEventListener('click',()=>refreshHistory().catch(e=>notice(e.message,'error')));$('experiment-tab').addEventListener('click',()=>{setView(false);if(state.selected)setUrl('run',state.selected);});$('comparison-tab').addEventListener('click',()=>openComparison());$('replay-position').addEventListener('input',e=>{stopReplay();state.inspectEnd=null;state.position=Number(e.target.value);renderObservation();});$('play-replay').addEventListener('click',()=>{if(state.playing){stopReplay();return;}if(state.position>=state.index.endMs)state.position=0;state.playing=true;lastFrame=performance.now();text('play-replay','Ⅱ Pause');renderObservation();scheduleAnimation();});
$('compare-button').addEventListener('click',()=>loadComparison(false));
$('copy-link').addEventListener('click',async()=>{
  if(!state.selected)return;let href='';
  try{const url=new URL(location.href);url.search='';url.hash='';url.searchParams.set('run',state.selected);href=url.href;await navigator.clipboard.writeText(href);text('copy-link','Link copied ✓');}
  catch{text('copy-link','Copy link');if(href)notice(`Link to this run: ${href}`);}
  setTimeout(()=>text('copy-link','Copy link'),2000);
});
// Hosted replay: guided first steps over the featured evidence (demo catalog keys).
function renderTour(){
  const steps=M.tourSteps(state.history),box=$('tour-steps');box.replaceChildren();state.tour=steps;$('tour').hidden=!steps.length;
  steps.forEach((step,i)=>{
    const button=node('button',null,'tour-step');button.type='button';if(button.dataset)button.dataset.step=step.id;
    button.append(node('span',String(i+1),'tour-number'),node('strong',step.title),node('small',step.detail));
    button.addEventListener('click',()=>runTourStep(step));box.append(button);
  });
  markTour();
}
function markTour(){
  const comparing=!$('comparison-view').hidden;
  for(const button of $('tour-steps').children||[]){
    const step=(state.tour||[]).find(s=>s.id===button.dataset?.step);if(!step)continue;
    const active=comparing?step.action==='compare':step.action!=='compare'&&step.runs[0]===state.selected;
    button.classList.toggle('active',active);button.setAttribute('aria-current',active?'step':'false');
  }
}
async function runTourStep(step){
  if(step.action==='compare'){openComparison(step.runs.join(','),true);return;}
  await selectRun(step.runs[0]);
  if(step.action==='inspect'&&state.selected===step.runs[0]&&!$('inspect-fault').disabled)$('inspect-fault').click();
}

function renderScenario(position){
  const view=M.scenario(state.index,position), config=state.detail.config;
  const frame=M.frame(state.index,position), faulted=!!view.fault;
  const complete=state.index.ended&&position>=state.index.endMs;
  const sceneTitle=state.detail.state==='NOT_STARTED'?'Experiment not started':complete?'Observation complete':view.phase;
  const stall=['before','after'].includes(config.hook);
  const faultAt=`${+((config.fault_ms??5000)/1000).toFixed(1)} s`,planDelay=/^\d+$/.test(config.delay_ns??'')?Number(BigInt(config.delay_ns))/1e6:null;
  const explanation=stall?(view.sensorState==='stalled'?
    (config.hook==='before'?'Injected test fault: the sensor service is suspended before receiving the software request.':'Injected test fault: the sensor service received the software request and is suspended before replying.'):
    faulted?view.detail:
    (config.hook==='before'?`Test plan: at ${faultAt}, suspend the sensor service before it receives a software request.`:`Test plan: at ${faultAt}, suspend the sensor service after it receives a software request, before it replies.`)):
    config.hook==='delay'?(view.sensorState==='slow'?`Injected test fault: the sensor receives each request and holds it ${planDelay??view.requestedDelayMs} ms before replying.`:
      faulted?view.detail:`Test plan: at ${faultAt}, the sensor starts holding every request ${planDelay??'?'} ms before replying.`):
    config.hook==='crash'? (/^(Rearmed|Recovery exhausted|Experiment aborted)/.test(view.phase)?view.detail:
      view.replaced?'A replacement sensor is ready. The belt stays stopped until QNX accepts rearm.':'The sensor process is killed during the experiment; its replacement must be validated before rearm.') :
    config.hook==='cpu'?'CPU pressure tests whether control continues under load. Keeping the belt moving is the expected behavior.' :
    'Test plan: no fault is injected; the belt should keep moving for the whole 15-second observation.';
  text('scene-phase',sceneTitle);text('scene-cause',complete?`Last recorded state: ${view.phase}. ${explanation}`:explanation);
  $('scene-summary').className=`scene-summary ${state.detail.state==='NOT_STARTED'?'warning':view.tone}`;
  text('scene-boundary',faulted?`${view.request} · ${view.reply}`:config.hook==='cpu'?
    (view.workers.length?view.workers.map(w=>`CPU ${w.cpu}: ${w.state}${w.cpuMs==null?'':` · ${(w.cpuMs/1000).toFixed(2)} s CPU`}`).join(' | '):'CPU workers have not started yet'):
    config.hook==='none'?'Control run · no scheduled stop':`Timed fault at ${faultAt} · parcel position is illustrative`);
  text('scene-brake',!frame.sample?'NO MEASUREMENTS':complete?'FINAL FRAME':frame.speedUmS===0?'BELT STOPPED':frame.sample.event==='brake_applied'||frame.sample.event==='plant_state'&&Number(frame.sample.c)===1?'BRAKING':'BELT MOVING →');
  $('scene-brake').setAttribute('fill',frame.speedUmS===0?'#9b5925':'#177452');
  $('scenario-story').className=`panel scenario-story ${view.tone}`;
  text('scenario-phase',view.phase);text('scenario-explanation',view.detail);
  text('scenario-clock',`${(position/1000).toFixed(2)} s`);
  text('ipc-controller',view.controllerTitle);
  text('ipc-policy',config.profile==='baseline'?'Unbounded sensor RPC':'Bounded sensor RPC');
  for(const path of ['request','reply']){
    text(`ipc-${path}`,view[path]);$(`ipc-${path}`).className=`ipc-path ${view[path+'Tone']}`;
  }
  text('ipc-detail',view.ipcDetail);text('sensor-title',view.sensorTitle);text('sensor-identity',view.identity);
  $('sensor-node').className=`ipc-node ${view.sensorState}`;
  const color=view.sensorState==='crashed'?'#b63d37':['stalled','slow'].includes(view.sensorState)?'#b07327':view.sensorState==='unmeasured'?'#82917e':'#178258';
  $('sensor-light').setAttribute('fill',color);
  $('sensor-beam').setAttribute('stroke',color);
  $('sensor-beam').setAttribute('visibility',['stalled','crashed','unmeasured'].includes(view.sensorState)?'hidden':'visible');
  $('sensor-cross').setAttribute('visibility',view.sensorState==='crashed'?'visible':'hidden');
  text('sensor-label',view.sensorState==='stalled'?'SERVICE PAUSED':view.sensorState==='slow'?`SERVICE SLOW · +${(view.measuredDelayMs??view.requestedDelayMs).toFixed(1)} ms`:view.sensorState==='crashed'?'SERVICE LOST':view.replaced?`NEW SERVICE · GEN ${view.generation}`:'SENSOR SERVICE');
  // Schematic message token: parked at the channel (SEND-blocked) or inside the sensor
  // (REPLY-blocked); it animates only while replay is playing or the run is live.
  const token=M.ipcToken(view),moving=!document.hidden&&!$('experiment-view').hidden&&
    (state.detail.mode==='live'?!telemetryStale(performance.now())&&state.livePlayback?.ready&&state.livePlayback.position<state.livePlayback.latest:state.playing);
  text('ipc-token-label',token.label);$('ipc-token-label').className=`ipc-token-label ${token.tone}`;
  $('ipc-track').setAttribute('class',`ipc-track ${token.mode} ${token.tone}${moving&&!reducedMotion.matches?'':' still'}`);
  $('ipc-track').setAttribute('visibility',token.mode==='hidden'?'hidden':'visible');
  // Legend: highlight the meaning that applies to the sensor right now.
  const legendKey=['stalled','slow'].includes(view.sensorState)?'paused':view.sensorState==='crashed'?'lost':
    view.sensorState==='replacement'?'new':view.sensorState==='unmeasured'?null:'ready';
  for(const key of ['ready','paused','lost','new'])
    $(`legend-${key}`).setAttribute('class',`legend-item${key===legendKey?' active':''}${key===legendKey&&key==='paused'&&!reducedMotion.matches?' pulse':''}`);
  // Pulsing ring: a suspended sensor, or a replacement not yet validated by fresh samples.
  const ring=$('sensor-ring'),pulsing=['stalled','slow'].includes(view.sensorState)||view.sensorState==='replacement'&&!view.recovered;
  ring.setAttribute('visibility',pulsing?'visible':'hidden');
  ring.setAttribute('stroke',['stalled','slow'].includes(view.sensorState)?'#b07327':'#178258');
  ring.setAttribute('class',pulsing&&!reducedMotion.matches?'pulse':'');
  // Recorded fault position on the belt, and the measured brake/standstill beside the parcel.
  const journey=M.journey(state.index,position,reducedMotion.matches),faultFrame=view.fault?M.frame(state.index,view.fault.ms):null;
  const markFault=!!(journey&&faultFrame?.sample);
  $('fault-mark').setAttribute('visibility',markFault?'visible':'hidden');
  if(markFault){
    const progress=Math.max(0,Math.min(1,(faultFrame.positionUm-journey.originUm)/M.JOURNEY_UM));
    $('fault-mark').setAttribute('transform',`translate(${42+528*progress+34} 0)`);
    text('fault-mark-label',`FAULT ${(view.fault.ms/1000).toFixed(2)} s`);
  }
  const showBrake=!!(view.brake&&view.fault&&!view.rearmed);
  $('brake-callout').setAttribute('visibility',showBrake?'visible':'hidden');
  if(showBrake){
    const latency=view.brake.ms-view.fault.ms,limit=Number(config.brake_limit_ns)/1e6,onTime=limit>0&&latency<=limit;
    const lease=Number(view.brake.event.a)===6,stop=M.stoppingDistance(state.index,view.fault.ms,view);
    text('brake-callout-1',`${onTime?'✓':'✗'} ${lease?'LEASE BRAKE':'BRAKE'} +${latency.toFixed(1)} ms`);
    $('brake-callout-1').setAttribute('fill',onTime?'#177452':'#b63d37');
    text('brake-callout-2',stop?`STOPPED +${stop.afterMs.toFixed(0)} ms · ${(stop.distanceUm/1000).toFixed(1)} mm`:'braking…');
  }
  const recovery=$('sensor-recovery');
  recovery.hidden=!view.attempt&&!view.replaced&&!view.fault;
  recovery.replaceChildren();
  if(!recovery.hidden){
    recovery.append(node('span',view.initial?`Original sensor · PID ${view.initial.event.a} · gen ${view.initial.event.generation}`:'Original sensor unmeasured','recovery-original'));
    recovery.append(node('span','→','recovery-arrow'),node('strong',view.recoveryDetail));
    if(view.replaced)recovery.append(node('span',view.recovered?'✓ Validated for recovery':'Validation pending','recovery-validation'));
  }
  const cpu=$('cpu-workers');cpu.hidden=config.hook!=='cpu'&&!view.workers.length;cpu.replaceChildren();
  if(!cpu.hidden){
    if(!view.workers.length)cpu.append(node('p','CPU workers: waiting for recorded load start.','hint'));
    for(const worker of view.workers){
      const card=node('div',null,`cpu-worker ${worker.active?'active':''}`);
      card.append(node('strong',`CPU ${worker.cpu} · ${worker.state}`),
        node('span',worker.cpuMs==null?'Awaiting CPU measurement':`${(worker.cpuMs/1000).toFixed(3)} s CPU time`),
        node('small',`Last evidence ${(worker.atMs/1000).toFixed(3)} s`));
      const meter=node('div',null,'cpu-progress'),fill=node('span');
      // 5 s is the configured pressure window, not a CPU utilization percentage.
      fill.style.width=`${Math.max(0,Math.min(100,(worker.cpuMs??0)/5000*100))}%`;
      meter.append(fill);meter.setAttribute('aria-hidden','true');card.append(meter);cpu.append(card);
    }
    cpu.append(node('p','Bars show measured CPU time against the 5 s load window; they do not represent utilization.','hint cpu-note'));
  }
  $('response-stages').replaceChildren();
  for(const [label,point] of view.stages){
    const item=node('li',null,point?'observed':'pending');
    item.append(node('strong',`${point?'✓':'○'} ${label}`),node('span',point?`${(point.ms/1000).toFixed(3)} s`:'Not yet recorded'));
    $('response-stages').append(item);
  }
}
function startReplay(){
  state.playing=true;lastFrame=performance.now();text('play-replay','Ⅱ Pause');renderObservation();scheduleAnimation();
}
$('replay-rate').addEventListener('change',e=>{
  const rate=Number(e.target.value);if([1,.25,.1].includes(rate))state.replayRate=rate;
});
$('inspect-fault').addEventListener('click',()=>{
  if(state.detail?.mode==='live')return;
  const anchor=M.faultAnchor(state.index);if(!anchor)return;
  stopReplay();state.position=Math.max(0,anchor.ms-250);state.inspectEnd=Math.min(state.index.endMs,anchor.ms+1000);
  state.replayRate=.1;$('replay-rate').value='0.1';startReplay();
});

const comparison={revision:0,lanes:[],window:null,position:0,playing:false,animation:null,lastNow:0,loading:false};
function stopComparison(){comparison.playing=false;text('compare-play','▶ Play fault window');}
function invalidateComparison(){
  comparison.revision++;stopComparison();comparison.lanes=[];comparison.window=null;comparison.loading=false;
  $('comparison-motion').hidden=true;$('comparison-results').replaceChildren();$('compare-note').hidden=true;
}
$('compare-pair').addEventListener('change',e=>{if(e.target.value==='custom'){invalidateComparison();return;}applyComparePair(e.target.value);loadComparison(true);});
$('compare-first').addEventListener('change',()=>{fillCompareSecond($('compare-second').value);syncComparePair();invalidateComparison();});
$('compare-second').addEventListener('change',()=>{syncComparePair();invalidateComparison();});
async function savedEvents(id){
  const events=[];let after=0;
  for(let pageNumber=0;pageNumber<64;pageNumber++){
    const page=await api(`/api/runs/${encodeURIComponent(id)}/events?after=${after}`);
    if(page.error||page.mode!=='replay')throw new Error(page.error||'Comparison requires final saved evidence.');
    events.push(...page.events);
    if(!page.more)return events;
    if(page.after<=after)throw new Error('Comparison event cursor did not advance.');
    after=page.after;
  }
  throw new Error('Comparison evidence exceeded the display page limit.');
}
function comparisonCard(run){
  const card=node('article',null,'comparison-card'),badge=node('span');
  verdictBadge(badge,run.report?.verdict||'PENDING');
  card.append(badge,node('h3',run.config.profile==='baseline'?'Unbounded sensor IPC':'Bounded sensor IPC'),node('p',run.run_id));
  const dl=node('dl');
  for(const [name,key] of [['Brake response','fault_to_brake_ns'],['Stationary','fault_to_stationary_ns'],['Maximum controller gap','controller_max_gap_ns']])
    dl.append(node('dt',name),node('dd',M.metricText(run.report?.metrics?.[key])));
  card.append(dl);
  const checks=node('div',null,'checks-mini');
  for(const c of run.report?.checks||[])checks.append(node('div',`${c.verdict} · ${M.label(c.name)}${c.attribution==='testbed'?' (testbed stall)':''}`,c.verdict));
  card.append(checks);
  const button=node('button','Inspect this run','secondary small');button.addEventListener('click',()=>selectRun(run.run_id));card.append(button);
  return card;
}
// Opening the comparison shows the selected (featured) pair straight away and plays its fault window.
function openComparison(link,reveal=false){
  stopReplay();setView(true);
  const [first,second]=String(link||'').split(',');
  if(first&&state.compareById?.has(first)){$('compare-first').value=first;fillCompareSecond(second);syncComparePair();invalidateComparison();}
  if(comparison.window){setUrl('compare',[$('compare-first').value,$('compare-second').value].join(','));if(reveal)revealComparison();}
  else if(!comparison.loading&&$('compare-second').value)loadComparison(true,reveal);
}
// Bring the synchronized race into view (guided step), below the pair pickers.
function revealComparison(){try{$('comparison-motion').scrollIntoView({behavior:reducedMotion.matches?'auto':'smooth',block:'start'});}catch{}}
async function loadComparison(autoplay=false,reveal=false){
  invalidateComparison();const revision=comparison.revision;comparison.loading=true;
  $('compare-note').hidden=false;text('compare-note','Loading saved comparison evidence…');
  try{
    const result=await api(`/api/compare?first=${encodeURIComponent($('compare-first').value)}&second=${encodeURIComponent($('compare-second').value)}`);
    if(revision!==comparison.revision)return;
    const note=$('compare-note');note.className=`notice ${result.compatible?'':'warning'}`;note.replaceChildren(node('span',result.detail));
    if(result.reasons?.length){const list=node('ul',null,'compare-note-reasons');for(const reason of result.reasons)list.append(node('li',reason));note.append(list);}
    $('comparison-results').replaceChildren(...result.runs.map(comparisonCard));
    if(!result.compatible)return;
    if(result.runs.some(run=>run.mode==='live'||run.recoverable))throw new Error('Fetch final evidence before comparing these runs.');
    const batches=await Promise.all(result.runs.map(run=>savedEvents(run.run_id)));
    if(revision!==comparison.revision)return;
    const indices=batches.map(M.prepare),window=M.comparisonWindow(indices);
    if(!window)throw new Error('The synchronized view requires a recorded fault, plant position, and measurement end in both runs.');
    comparison.window=window;comparison.position=window.start;$('comparison-lanes').replaceChildren();
    comparison.lanes=indices.map((index,i)=>{
      const lane=node('article',null,'comparison-lane');
      const title=node('h4',result.runs[i].config.profile==='baseline'?'BASELINE · UNBOUNDED IPC':'HARDENED · BOUNDED IPC');
      const stage=node('strong',null,'comparison-stage'),measure=node('p',null,'comparison-measure'),ipc=node('p',null,'hint');
      const chart=svg('svg',{viewBox:'0 0 680 105',role:'img','aria-label':'Measured travel relative to the fault request'});
      const track=svg('line',{x1:20,x2:660,y1:72,y2:72,stroke:'#bed0c0','stroke-width':12,'stroke-linecap':'round'});
      const origin=svg('line',{y1:12,y2:86,stroke:'#82917e','stroke-dasharray':'3 3'});
      const originText=svg('text',{y:101,'text-anchor':'middle',fill:'#6e7f74','font-size':10},'FAULT POSITION');
      const parcel=svg('rect',{y:34,width:30,height:30,rx:3,fill:'#d6a36c',stroke:'#9f7047'});
      // Recorded standstill: marker plus a bracket back to the fault position.
      const stopLine=svg('line',{y1:22,y2:86,stroke:'#b63d37','stroke-width':2,visibility:'hidden'});
      const stopSpan=svg('line',{y1:22,y2:22,stroke:'#b63d37','stroke-width':2,visibility:'hidden'});
      const stopText=svg('text',{y:15,fill:'#b63d37','font-size':12,'font-weight':600,visibility:'hidden'});
      chart.append(track,origin,originText,stopSpan,stopLine,stopText,parcel);
      // Brake-deadline race against this run's declared contract.
      const run=result.runs[i],limitMs=Number(run.config.brake_limit_ns)/1e6;
      const race=node('div',null,'race'),raceLabel=node('div',null,'race-label'),bar=node('div',null,'race-bar');
      const fill=node('div',null,'race-fill'),limitLine=node('div',null,'race-limit'),status=node('strong',null,'race-status');
      raceLabel.append(node('span','FAULT → BRAKE'),node('span',`contract ≤ ${limitMs} ms`));
      bar.append(fill,limitLine);race.append(raceLabel,bar,status);race.hidden=!(limitMs>0);
      lane.append(title,race,stage,chart,measure,ipc);$('comparison-lanes').append(lane);
      return {index,anchor:window.anchors[i],originUm:M.frame(index,window.anchors[i]).positionUm,stage,measure,ipc,parcel,origin,originText,
        lane,fill,limitLine,status,limitMs,stopLine,stopSpan,stopText,title:run.config.profile==='baseline'?'Baseline':'Hardened',
        tolerant:run.config.hook==='delay'};
    });
    // Bar scale: room for the slower final brake (from saved reports) and twice the contract.
    const finals=result.runs.map(r=>Number(r.report?.metrics?.fault_to_brake_ns)/1e6).filter(Number.isFinite);
    const contractLimits=comparison.lanes.map(l=>l.limitMs).filter(v=>v>0);
    comparison.raceScaleMs=Math.min(window.end,Math.ceil(Math.max(2*Math.max(50,...contractLimits),...finals.map(v=>v*1.15))/50)*50);
    const limits=comparison.lanes.flatMap(lane=>[window.start,window.end].map(t=>M.frame(lane.index,lane.anchor+t).positionUm-lane.originUm));
    comparison.min=Math.min(-20000,...limits);comparison.max=Math.max(20000,...limits);
    $('compare-position').min=String(window.start);$('compare-position').max=String(window.end);
    $('comparison-motion').hidden=false;renderComparison();
    if(!$('comparison-view').hidden)setUrl('compare',result.runs.map(r=>r.run_id).join(','));
    if(reveal&&!$('comparison-view').hidden)revealComparison();
    if(autoplay){if(reducedMotion.matches){comparison.position=window.end;renderComparison();}else startComparison();}
  }catch(e){if(revision===comparison.revision){$('compare-note').className='notice warning';text('compare-note',e.message);}}
  finally{if(revision===comparison.revision)comparison.loading=false;}
}
function renderComparison(){
  if(!comparison.window)return;
  const relative=comparison.position,x=um=>40+(um-comparison.min)/(comparison.max-comparison.min)*600;
  const stamp=`${relative>=0?'+':''}${relative.toFixed(1)} ms`;
  text('compare-time',stamp);$('compare-position').value=String(relative);
  text('compare-playback-note','Saved evidence at one-tenth speed. The vertical line marks each run’s position when its fault was requested.');
  for(const lane of comparison.lanes){
    const time=lane.anchor+relative,frame=M.frame(lane.index,time),view=M.scenario(lane.index,time);
    lane.stage.textContent=view.phase;lane.stage.className=`comparison-stage ${view.tone}`;
    const position=reducedMotion.matches?frame.measuredPositionUm:frame.positionUm;
    lane.parcel.setAttribute('x',x(position-lane.originUm)-15);
    lane.parcel.setAttribute('visibility',frame.sample?'visible':'hidden');
    lane.parcel.setAttribute('fill',frame.speedUmS===0?'#a9bbb0':'#d6a36c');
    lane.origin.setAttribute('x1',x(0));lane.origin.setAttribute('x2',x(0));lane.originText.setAttribute('x',x(0));
    lane.measure.textContent=frame.sample?`${((position-lane.originUm)/1000).toFixed(1)} mm from fault position · ${(frame.speedUmS/1e6).toFixed(2)} m/s${frame.gap?' · measurement gap: held':''}`:'Plant position unmeasured';
    const observed=[['Brake',view.brake],['Stationary',view.stopped]].map(([name,p])=>`${name}: ${p?`+${(p.ms-lane.anchor).toFixed(3)} ms`:'not yet recorded'}`).join(' · ');
    lane.ipc.textContent=`${view.controllerTitle}. ${observed}`;
    const race=M.deadlineState(view,lane.anchor,relative,lane.limitMs,lane.tolerant);lane.race=race;
    const scale=comparison.raceScaleMs||250;
    lane.fill.style.width=`${Math.min(100,race.elapsedMs/scale*100)}%`;
    lane.fill.className=`race-fill ${race.state==='met'?'met':['missed','late'].includes(race.state)?'missed':''}`;
    lane.limitLine.style.left=`${Math.min(100,lane.limitMs/scale*100)}%`;
    lane.status.className=`race-status ${race.state}`;
    lane.status.textContent=({before:'Fault not yet requested',
      waiting:`No brake yet · ${Math.max(0,relative).toFixed(1)} ms`,
      running:'No stop · control loop running',
      missed:`✗ ${lane.limitMs} ms deadline missed · still moving`,
      met:`✓ Braked at +${race.brakeMs?.toFixed(1)} ms`,
      late:`✗ Braked late at +${race.brakeMs?.toFixed(1)} ms`})[race.state];
    lane.lane.className=`comparison-lane race-${race.state}`;
    const stop=M.stoppingDistance(lane.index,lane.anchor,view);
    for(const item of [lane.stopLine,lane.stopSpan,lane.stopText])item.setAttribute('visibility',stop?'visible':'hidden');
    if(stop){
      const sx=x(stop.stopUm-lane.originUm),ox=x(0);
      lane.stopLine.setAttribute('x1',sx);lane.stopLine.setAttribute('x2',sx);
      lane.stopSpan.setAttribute('x1',Math.min(ox,sx));lane.stopSpan.setAttribute('x2',Math.max(ox,sx));
      lane.stopText.setAttribute('x',sx);lane.stopText.setAttribute('text-anchor',sx>480?'end':'start');
      lane.stopText.textContent=`Stopped ${(stop.distanceUm/1000).toFixed(1)} mm past fault · +${stop.afterMs.toFixed(0)} ms`;
    }
  }
  const races=comparison.lanes.map(l=>l.race),summary=M.raceSummary(races,comparison.lanes.map(l=>l.title));
  const limit=Math.max(...comparison.lanes.map(l=>l.limitMs));
  text('race-clock',`${relative>=0?'+':'−'}${Math.abs(relative).toFixed(1)} ms`);
  text('race-summary',relative<0?`Fault requested in ${Math.abs(relative).toFixed(0)} ms in both runs`:
    summary?summary.text:races.every(r=>r.state==='running')?'Both lines still moving under slow replies':races.some(r=>r.state==='missed')?`Still moving after the ${limit} ms brake deadline`:`Racing to brake within ${limit} ms`);
  $('race-summary').className=`race-summary ${summary&&summary.ratio>=1.05?'won':races.some(r=>['missed','late'].includes(r.state))?'missed':''}`;
}
function scheduleComparison(){
  if(comparison.playing&&comparison.animation==null)comparison.animation=requestAnimationFrame(comparisonFrame);
}
function comparisonFrame(now){
  comparison.animation=null;if(!comparison.playing||!comparison.window)return;
  if(!document.hidden&&!$('comparison-view').hidden){
    comparison.position=Math.min(comparison.window.end,comparison.position+Math.max(0,Math.min(100,now-comparison.lastNow))*.1);
    renderComparison();
  }
  comparison.lastNow=now;
  if(comparison.position>=comparison.window.end)stopComparison();else scheduleComparison();
}
function startComparison(){
  if(!comparison.window)return;
  if(comparison.position>=comparison.window.end)comparison.position=comparison.window.start;
  comparison.playing=true;comparison.lastNow=performance.now();text('compare-play','Ⅱ Pause');renderComparison();scheduleComparison();
}
$('compare-play').addEventListener('click',()=>{
  if(!comparison.window)return;
  if(comparison.playing){stopComparison();return;}
  startComparison();
});
$('compare-position').addEventListener('input',e=>{
  if(!comparison.window)return;
  stopComparison();comparison.position=Math.max(comparison.window.start,Math.min(comparison.window.end,Number(e.target.value)));renderComparison();
});

// Focus view for screen recording: hides the sidebar and enlarges the scene. Toggle with F or #focus.
function setFocus(on){
  document.body.classList.toggle('focus',on);
  $('focus-toggle').setAttribute('aria-pressed',String(on));text('focus-toggle',on?'Exit focus':'Focus view');
  try{history.replaceState(null,'',on?'#focus':location.pathname+location.search);}catch{}
}
function bindFocus(){
  $('focus-toggle').addEventListener('click',()=>setFocus(!document.body.classList.contains('focus')));
  document.addEventListener('keydown',e=>{
    if(e.key.toLowerCase()!=='f'||e.ctrlKey||e.metaKey||e.altKey||['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName))return;
    e.preventDefault();setFocus(!document.body.classList.contains('focus'));
  });
  setFocus(location.hash==='#focus');
}
async function boot(){bindFocus();if(STATIC){const heading=document.querySelector('.sidebar .section-label');if(heading)heading.textContent='01 / ABOUT THIS PAGE';}$('svc-replay').addEventListener('click',playServiceReplay);$('explain-button').addEventListener('click',requestExplanation);api('/api/explain').then(info=>{state.explainInfo=info;if(state.detail)renderExplain(state.detail);}).catch(()=>{state.explainInfo={available:false,detail:'Availability unknown.'};});try{const fixtures=await api('/api/fixtures');for(const fixture of fixtures){const option=node('option',fixture.title);option.value=fixture.id;$('fixture').append(option);}S.setServices(await api('/api/services'));for(const service of S.launchable()){const option=node('option',service.title);option.value=service.id;$('service-implementation').append(option);}for(const [value,title] of S.cases){const option=node('option',title);option.value=value;$('service-case-filter').append(option);}state.scenarios=await api('/api/scenarios');for(const scenario of state.scenarios){const option=node('option',scenario.title);option.value=scenario.id;$('scenario').append(option);}fixtureChanged();await refreshHistory();await refresh();if(STATIC)renderTour();const link=linkState();if(!state.selected){const preferred=state.history.find(r=>r.run_id===link.run)||(STATIC?state.history.find(r=>r.featured==='hardened'):null)||state.history.find(r=>r.state==='RECOVERABLE')||state.history.find(r=>r.verdict==='PASS'&&r.hook==='after'&&r.profile==='hardened'&&!r.diagnostic_trace)||state.history.find(r=>r.verdict==='PASS');if(preferred)await selectRun(preferred.run_id,false);}if(link.compare!=null)openComparison(link.compare);if(!STATIC)setInterval(refresh,1000);}catch(e){notice(`Could not initialize workbench: ${e.message}`,'error');}}
boot();
