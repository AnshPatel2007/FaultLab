const test=require('node:test');
const assert=require('node:assert/strict');
const M=require('../ui/model.js');
const start=100000000000000000n;
function event(role,name,ms,values={}){return {role,event:name,time_ns:String(start+BigInt(Math.round(ms*1e6))),a:0,b:0,c:0,d:1,generation:1,receive_sequence:ms+1,...values};}
const begin=()=>event('runner','run_start',0);
const plant=(ms,position,speed=500000,values={})=>event('plant','plant_state',ms,{a:speed,b:position,...values});

test('animation interpolates between received samples without changing measured records',()=>{
  const events=[begin(),plant(0,0),plant(10,5000)],before=JSON.stringify(events),index=M.prepare(events);
  assert.equal(M.frame(index,5).positionUm,2500);
  assert.equal(M.frame(index,5).speedUmS,500000);
  assert.equal(M.observation(index,5).plant.b,0);
  assert.equal(JSON.stringify(events),before);
  assert.equal(M.frame(index,10).positionUm,5000);
});
test('missing endpoints never extrapolate or invent a plant measurement',()=>{
  const index=M.prepare([begin(),plant(10,5000),plant(20,10000)]);
  assert.equal(M.frame(index,5).positionUm,null);
  assert.equal(M.frame(index,2000).positionUm,10000);
  assert.equal(M.frame(index,2000).interpolated,false);
  assert.equal(M.frame(M.prepare([]),50).positionUm,null);
});
test('a gap above the 40 ms budget is held and explicitly identified',()=>{
  const index=M.prepare([begin(),plant(0,0),plant(51,25500)]);
  assert.equal(M.frame(index,25).positionUm,0);
  assert.equal(M.frame(index,25).gap,true);
  assert.equal(M.frame(index,51).positionUm,25500);
});
test('braking, generation changes, epochs and explicit discontinuities are not blended away',()=>{
  for(const changed of [{c:1},{generation:2},{d:2}]){
    assert.equal(M.frame(M.prepare([begin(),plant(0,0),plant(10,5000,500000,changed)]),5).positionUm,0);
  }
  const index=M.prepare([begin(),plant(0,0),event('plant','discontinuity',5),plant(10,5000)]);
  assert.equal(M.frame(index,7).positionUm,0);
});
test('exact stationary position takes effect at its recorded timestamp and holds until rearm',()=>{
  const index=M.prepare([begin(),plant(0,1000,10000,{c:1}),
    event('plant','stationary',5,{a:1025,b:1}),plant(10,1025,0,{c:1}),
    event('controller','armed',18),plant(20,2025,500000,{c:0,d:2}),plant(30,7025,500000,{d:2})]);
  assert.equal(M.frame(index,4).positionUm,1000);
  assert.equal(M.frame(index,5).positionUm,1025);
  assert.equal(M.frame(index,5).speedUmS,0);
  assert.equal(M.frame(index,19).positionUm,1025);
  assert.equal(M.frame(index,25).positionUm,4525);
});
test('brake position and speed are read from their correct native fields',()=>{
  const index=M.prepare([begin(),plant(0,0),event('plant','brake_applied',5,{a:3,b:500000,c:2500}),plant(10,4937,475000,{c:1})]);
  assert.equal(M.frame(index,5).positionUm,2500);
  assert.equal(M.frame(index,5).speedUmS,500000);
  assert.ok(M.frame(index,7).positionUm>2500);
});
test('future controller states and sensor generations are not displayed early',()=>{
  const index=M.prepare([begin(),event('controller','state',0,{a:1}),event('controller','state',8,{a:2}),
    event('sensor','ready',0),event('sensor','ready',9,{generation:2}),plant(0,0),plant(10,5000)]);
  assert.equal(M.frame(index,7).controller.a,1);
  assert.equal(M.frame(index,8).controller.a,2);
  assert.equal(M.frame(index,8).sensor.generation,1);
  assert.equal(M.frame(index,9).sensor.generation,2);
});
test('cleanup positions cannot move the final measurement frame',()=>{
  const index=M.prepare([begin(),plant(0,0),plant(10,5000),event('runner','measurement_end',15),plant(20,99999)]);
  assert.equal(index.endMs,15);
  assert.equal(M.frame(index,15000).positionUm,5000);
});
test('out-of-order arrivals are sorted once with nanosecond precision',()=>{
  const index=M.prepare([plant(10,5000),begin(),plant(0,0)]);
  assert.equal(M.frame(index,2.5).positionUm,1250);
});
test('live playback buffers, runs at normal speed, and never passes available evidence',()=>{
  const clock=new M.LivePlayback();clock.ingest(1000,0);
  assert.equal(clock.advance(0),0);assert.equal(clock.advance(100),0);
  clock.ingest(2100,1000);clock.advance(1000);
  const before=clock.position;
  clock.advance(1016);assert.equal(clock.position-before,16);
  for(let now=1032;now<4000;now+=16)clock.advance(now);
  assert.equal(clock.position,2100);
  assert.ok(clock.position<=clock.latest);
});
test('stale, disconnected and hidden views hold without a resume jump',()=>{
  const clock=new M.LivePlayback();clock.ingest(4000,0);clock.advance(0);clock.advance(16);
  const before=clock.position;
  clock.advance(32,true);assert.equal(clock.position,before);
  clock.advance(4000);assert.equal(clock.position,before);
  clock.ingest(4000,5000);assert.equal(clock.stale(5000),true); // repeated data is not freshness
  clock.ingest(6000,5010);clock.advance(5016);
  assert.ok(clock.position-before<=100);
});
test('live arrival batches do not snap a running playback clock forward',()=>{
  const clock=new M.LivePlayback();clock.ingest(4000,0);clock.advance(0);clock.advance(16);
  const before=clock.position;clock.ingest(6000,17);
  assert.equal(clock.position,before);clock.advance(32);assert.equal(clock.position,before+16);
});
test('one parcel crosses the fixed reference in 15 healthy seconds, subtracting pre-run travel',()=>{
  const events=[begin(),event('runner','measurement_end',15000)];
  for(let ms=-10;ms<=15000;ms+=10)events.push(plant(ms,110000+ms*500));
  const index=M.prepare(events);let previous=42;
  for(let ms=0;ms<=15000;ms+=5){
    const j=M.journey(index,ms);
    assert.equal(j.originUm,110000);assert.equal(j.distanceUm,ms*500);
    assert.ok(j.x>=previous&&j.x>=42&&j.x+68<=638);previous=j.x;
    assert.equal(j.progress,ms/15000);
  }
  assert.equal(M.journey(index,0).x,42);assert.equal(M.journey(index,15000).x,570);
});
test('fault holds and accepted rearm use distance, never elapsed time or per-run normalization',()=>{
  const events=[begin(),event('runner','measurement_end',15000)];
  for(let ms=0;ms<=15000;ms+=10){
    const stopped=ms>=5000&&ms<11000;
    events.push(plant(ms,500*(Math.min(ms,5000)+Math.max(0,ms-11000)),stopped?0:500000,{c:stopped?1:0,d:ms>=11000?2:1}));
  }
  const index=M.prepare(events),held=M.journey(index,5000);
  assert.equal(held.progress,1/3);
  for(const ms of [6000,8000,10999,11000])assert.equal(M.journey(index,ms).x,held.x);
  assert.ok(M.journey(index,11020).x>held.x);
  assert.equal(M.journey(index,15000).distanceUm,4500000);
  assert.equal(M.journey(index,15000).progress,.6);
  const aborted=M.prepare([...events.filter(e=>e.event!=='measurement_end'),event('runner','measurement_end',8000)]);
  assert.equal(M.journey(aborted,15000).x,held.x);
});
test('a journey waits for start evidence and uses a bounded origin between measurements',()=>{
  const events=[begin(),plant(-5,100000),plant(5,105000),plant(15,110000)];
  assert.equal(M.journey(M.prepare(events.slice(0,2)),0),null);
  const index=M.prepare(events);
  assert.equal(M.journey(index,0).distanceUm,0);
  assert.equal(M.journey(index,10).originUm,102500);
  assert.equal(M.journey(index,10).distanceUm,5000);
  assert.equal(M.journey(index,10,true).distanceUm,2500);
  assert.equal(M.journey(M.prepare([begin(),plant(10,5000),plant(20,10000)]),20),null);
  assert.equal(M.journey(M.prepare([begin(),plant(-100,0),plant(100,100000)]),100),null);
  assert.equal(M.journey(M.prepare([begin(),plant(-5,100,0),plant(5,100,0)]),5).distanceUm,0);
});
test('a missing measurement holds the same parcel and end overflow never wraps it',()=>{
  const index=M.prepare([begin(),plant(0,0),plant(10,5000),plant(80,40000)]);
  assert.equal(M.journey(index,50).distanceUm,5000);
  const over=M.prepare([begin(),plant(0,0),plant(15000,8000000),event('runner','measurement_end',15000)]);
  const final=M.journey(over,15000);
  assert.equal(final.x,570);assert.equal(final.distanceUm,8000000);
  assert.equal(M.journey(over,50000).x,570);
});
