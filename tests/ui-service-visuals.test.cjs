// Evidence-driven service visuals: replay steps, expected-vs-returned answers and the time axis.
const test=require('node:test');
const assert=require('node:assert/strict');
const S=require('../ui/service-model.js');
S.setServices(require('./fixtures/service-catalog.json'));
// Field values copied from recorded QNX case records (adapter-boundary-bug-20261108T020606Z).
const base={type:'case',iteration:1,server_pid:976764955,request_value:'79000',timeout_ns:'50000000',reaped:1,clean_wait:1,
  start_ns:'140332696772189',finish_ns:'140332696779483'};
const recorded={
  normal_reply:{...base,case:'normal_reply',received:1,done:1,stop_signal:0,done_errno:0,errno:0,rpc_result:0,reply_value:'0',elapsed_ns:'7294',exit_code:0,exit_signal:0},
  send_blocked_timeout:{...base,case:'send_blocked_timeout',received:0,done:0,stop_signal:23,done_errno:-1,errno:260,rpc_result:-1,reply_value:'0',elapsed_ns:'50891997',exit_code:-1,exit_signal:9},
  reply_blocked_timeout:{...base,case:'reply_blocked_timeout',received:1,done:1,stop_signal:23,done_errno:3,errno:260,rpc_result:-1,reply_value:'0',elapsed_ns:'50559454',exit_code:0,exit_signal:0},
  server_crash:{...base,case:'server_crash',received:1,done:0,stop_signal:0,done_errno:-1,errno:3,rpc_result:-1,reply_value:'0',elapsed_ns:'36000',exit_code:-1,exit_signal:9},
  rejected:{...base,case:'normal_reply',request_value:'151000',received:1,done:1,stop_signal:0,done_errno:0,errno:34,rpc_result:-1,reply_value:'0',elapsed_ns:'160000',exit_code:0,exit_signal:0},
};

test('each recorded case tells only what QNX recorded',()=>{
  const story=key=>S.caseStory({...recorded[key],request:'79 C input'});
  assert.deepEqual([story('normal_reply').blocked,story('normal_reply').outcome],[null,{kind:'reply',label:'reply 0'}]);
  const send=story('send_blocked_timeout');
  assert.deepEqual([send.blocked,send.outcome.label,send.late,send.killed,send.bound],['SEND','ETIMEDOUT',false,true,50]);
  const reply=story('reply_blocked_timeout');
  assert.deepEqual([reply.blocked,reply.outcome.label,reply.late,reply.killed],['REPLY','ETIMEDOUT',true,false]);
  const crash=story('server_crash');assert.deepEqual([crash.crashed,crash.outcome],[true,{kind:'dead',label:'ESRCH'}]);
  assert.deepEqual(story('rejected').outcome,{kind:'error',label:'ERANGE'});
  // No late-reply claim without the recorded ESRCH from the service's own MsgReply.
  assert.equal(S.caseStory({...recorded.reply_blocked_timeout,done_errno:0}).late,false);
});

test('the replay clock reaches exactly the recorded duration and the token ends where the call ended',()=>{
  for(const key of Object.keys(recorded)){
    const story=S.caseStory(recorded[key]),end=S.replayDuration(story),last=S.replayAt(story,end+1);
    assert.equal(last.clockMs,story.ms,key);assert.equal(last.segment,'hold');
    assert.equal(S.replayAt(story,0).clockMs,0);assert.equal(S.replayAt(story,0).segment,'send');
    if(story.outcome.kind==='timeout')assert.equal(last.visible,false);else assert.equal(last.pos,0.05);
  }
  const send=S.caseStory(recorded.send_blocked_timeout),segs=S.replaySegments(send).map(s=>s[0]);
  assert.deepEqual(segs,['send','wait','result','hold']);
  const waiting=S.replayAt(send,800+1300);   // halfway through the wait
  assert.equal(waiting.pos,0.82);assert.equal(waiting.door,true);assert.equal(waiting.server,'frozen');assert.equal(waiting.client,'SEND-blocked');
  assert.ok(waiting.timer>0.45&&waiting.timer<0.55);assert.match(waiting.caption,/SEND-blocked.*50\.000 ms/);
  assert.equal(S.replayAt(send,S.replayDuration(send)).server,'killed');
  const reply=S.caseStory(recorded.reply_blocked_timeout);
  assert.deepEqual(S.replaySegments(reply).map(s=>s[0]),['send','enter','wait','result','late','hold']);
  const late=S.replayAt(reply,800+350+2600+800+600);
  assert.equal(late.segment,'late');assert.equal(late.server,'resumed');assert.match(late.late.label,/ESRCH/);
  assert.ok(S.replayAt(reply,800+350+2600+400).timer>=1);   // past the bound when ETIMEDOUT is shown
  const crash=S.caseStory(recorded.server_crash);
  assert.equal(S.replayAt(crash,800+350+250).server,'crashed');assert.match(S.replayAt(crash,S.replayDuration(crash)).caption,/ESRCH/);
});

test('answers pair each contract input with what the service returned; the verdict is the evaluator\'s',()=>{
  const config={service_contract:{id:'temperature-alarm-v1',request_unit:'milli-degrees Celsius',
    vectors:[{request:'79000',reply:'0'},{request:'80000',reply:'1'},{request:'151000',error:'ERANGE'},{request:'90000',reply:'1'}]}};
  const rows=[recorded.normal_reply,{...recorded.normal_reply,iteration:2,request_value:'80000',reply_value:'0'},
    {...recorded.normal_reply,iteration:2,case:'fresh_server_after_crash',request_value:'80000',reply_value:'0'},
    {...recorded.rejected,iteration:3}];
  const check=(i,c,k,verdict)=>({name:`iteration_${i}/${c}/${k}`,verdict});
  const report={verdict:'FAIL',checks:[check(1,'normal_reply','reply','PASS'),check(2,'normal_reply','reply','FAIL'),
    check(2,'fresh_server_after_crash','reply','FAIL'),check(3,'normal_reply','rejection','PASS')]};
  const table=S.answerTable(rows,report,config);
  assert.deepEqual(table.map(a=>[a.request,a.expected,a.calls,a.verdict]),
    [['79 C input','reply 0',1,'PASS'],['80 C input','reply 1',2,'FAIL'],['151 C input','ERANGE (rejected)',1,'PASS'],['90 C input','reply 1',0,'INCONCLUSIVE']]);
  assert.deepEqual(table[1].returned,[{value:'reply 0',n:2,matches:false}]);
  assert.deepEqual(table[2].returned,[{value:'ERANGE (rejected)',n:1,matches:true}]);
  // A display match never overrides the evaluator.
  assert.equal(S.answerTable([recorded.normal_reply],{verdict:'FAIL',checks:[check(1,'normal_reply','reply','FAIL')]},config)[0].verdict,'FAIL');
  assert.equal(S.answerTable([recorded.normal_reply],null,config)[0].verdict,'AWAITING EVIDENCE');
  assert.deepEqual(S.answerTable(rows,report,{}),[]);
});

test('time axis is logarithmic from 1 µs to 1 s and places each call in its case lane',()=>{
  assert.equal(S.timeAxis(0.001),0);assert.equal(S.timeAxis(1000),1);assert.equal(S.timeAxis(1),0.5);assert.equal(S.timeAxis(0),0);
  const dots=S.timingDots([{...recorded.send_blocked_timeout,title:'SEND-blocked timeout',measured_verdict:'PASS'}]);
  assert.equal(dots[0].lane,1);assert.ok(Math.abs(dots[0].ms-50.891997)<1e-9);assert.match(dots[0].title,/SEND-blocked timeout · iteration 1 · 50\.892 ms · PASS/);
});

test('an early timeout never claims the recorded call lasted past its bound',()=>{
  const story=S.caseStory({...recorded.send_blocked_timeout,elapsed_ns:'10000000'});
  const end=S.replayAt(story,S.replayDuration(story));
  assert.match(end.caption,/after 10\.000 ms/);
  assert.match(end.caption,/Configured timeout bound: 50\.000 ms/);
  assert.doesNotMatch(end.caption,/past/);
});
