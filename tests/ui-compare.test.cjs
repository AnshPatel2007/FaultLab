const test=require('node:test');
const assert=require('node:assert/strict');
const M=require('../ui/model.js');
const titles={before:'Request not received',after:'Reply withheld',delay:'Slow reply'};
const when=iso=>iso.slice(5,16).replace('T',' ');
const run=(id,profile,extra={})=>({run_id:id,profile,hook:'after',verdict:profile==='baseline'?'FAIL':'PASS',fault_ms:5000,release_ms:8000,
  delay_ns:'0',started_utc:'2026-11-09T01:47:06+00:00',match:'k1',...extra});

test('comparison labels read as fault, plan, time and verdict',()=>{
  assert.equal(M.compareRunLabel(run('a','baseline'),titles,when),'Baseline · Reply withheld · fault 5–8 s · 11-09 01:47 · FAIL');
  assert.equal(M.compareRunLabel(run('b','hardened',{hook:'delay',delay_ns:'60000000',fault_ms:3000,release_ms:4500,verdict:'UNREVIEWED'}),titles,when),
    'Hardened · Slow reply 60 ms · fault 3–4.5 s · 11-09 01:47 · saved');
  const byId=new Map([['a',run('a','baseline')],['b',run('b','hardened')]]);
  assert.equal(M.comparePairLabel({baseline:'a',hardened:'b'},byId,titles,when),'Reply withheld · fault 5–8 s · 11-09 01:47 — baseline FAIL vs hardened PASS');
  assert.equal(M.comparePairLabel({baseline:'a',hardened:'gone'},byId,titles,when),'a vs gone');
  assert.match(M.comparePairLabel({baseline:'a',hardened:'b',featured:true},byId,titles,when),/^Featured · Reply withheld/);
});

test('Run B offers only same-key runs of the other profile, nearest in time first',()=>{
  const a=run('a','baseline',{started_utc:'2026-11-09T01:00:00Z'});
  const runs=[a,
    run('far','hardened',{started_utc:'2026-11-09T05:00:00Z'}),
    run('near','hardened',{started_utc:'2026-11-09T01:02:00Z'}),
    run('same-profile','baseline',{started_utc:'2026-11-09T01:01:00Z'}),
    run('other-build','hardened',{match:'k2',started_utc:'2026-11-09T01:00:30Z'}),
    run('no-manifest','hardened',{match:null})];
  assert.deepEqual(M.compareMatches(a,runs).map(r=>r.run_id),['near','far']);
  assert.deepEqual(M.compareMatches({...a,match:null},runs),[]);
  assert.deepEqual(M.compareMatches(undefined,runs),[]);
});

test('repeated labels stay distinguishable',()=>{
  assert.deepEqual(M.uniqueLabels(['x','y','x','x']),['x','y','x (2)','x (3)']);
});
