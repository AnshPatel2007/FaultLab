/* Optional real-browser rehearsal against saved QNX evidence. No native launches.
 * Usage: node tests/browser-review.cjs --playwright PATH_TO_PLAYWRIGHT_CORE
 *        --browser PATH_TO_CHROME --output NEW_DIRECTORY [--url http://127.0.0.1:8765]
 * Playwright is a development-only prerequisite; the product has no npm dependency.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '..');
const args = {};
for (let i = 2; i < process.argv.length; i += 2) {
  const key = process.argv[i];
  if (!['--playwright', '--browser', '--output', '--url'].includes(key) || !process.argv[i + 1])
    throw new Error('Expected --playwright, --browser, --output, or --url followed by a value');
  args[key.slice(2)] = process.argv[i + 1];
}
if (!args.output) throw new Error('--output must name a new directory');
const url = new URL(args.url || 'http://127.0.0.1:8765');
if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password || url.pathname !== '/' || url.search || url.hash)
  throw new Error('Use a loopback HTTP origin without a path or credentials');
const out = path.resolve(args.output);
fs.mkdirSync(out, {recursive:false}); // Preserve every earlier review, including failures.
const catalog = JSON.parse(fs.readFileSync(path.join(root, 'docs/demo-catalog.json')));
const runs = Object.fromEntries(catalog.runs.map(r => [r.key, r.run_id]));
const report = {schema_version:1, created_utc:new Date().toISOString(), origin:url.origin,
  scope:'Automated headless Chrome interaction and screenshots of saved, real QNX evidence. No native runs or user browser state changes.',
  checks:[], screenshots:[], page_errors:[], console_errors:[], blocked_mutations:[],
  pending:['human browser review', 'actual browser zoom at 200%', 'live controls and collection', 'finished narrated video'],
  source_sha256:Object.fromEntries(['ui/index.html','ui/app.js','ui/model.js','ui/service-model.js','ui/style.css'].map(p =>
    [p, crypto.createHash('sha256').update(fs.readFileSync(path.join(root,p))).digest('hex')]))};
let browser, page;
async function json(endpoint) {
  const response = await fetch(url.origin + endpoint);
  assert.equal(response.status, 200, endpoint);
  return response.json();
}
async function check(name, fn) {
  try { const detail = await fn(); report.checks.push({name,verdict:'PASS',detail}); console.log('PASS: '+name); }
  catch (error) {
    report.checks.push({name,verdict:'FAIL',detail:String(error)}); console.log('FAIL: '+name+': '+error.message);
    if (page) await page.screenshot({path:path.join(out, 'failure-'+report.checks.length+'.png')}).catch(()=>{});
  }
}
async function shot(name, selector) {
  const file = name+'.png';
  if (selector) await page.locator(selector).screenshot({path:path.join(out,file)});
  else await page.screenshot({path:path.join(out,file),fullPage:true});
  report.screenshots.push(file);
}
async function selectRun(id, verdict) {
  await page.locator('#history-filter').fill(id);
  assert.equal(await page.locator('.history-item').count(),1, 'exact saved run');
  await page.locator('.history-item').click();
  await page.locator('#run-view').waitFor({state:'visible'});
  assert.equal(await page.locator('#run-id').textContent(),id);
  if (verdict) assert.equal(await page.locator('#verdict').textContent(),verdict);
}
async function seek(ms) {
  await page.locator('#replay-position').evaluate((el,value)=>{
    el.value=String(value); el.dispatchEvent(new Event('input',{bubbles:true}));
  },ms);
}
async function parcelX() {
  return Number((await page.locator('#parcel').getAttribute('transform')).match(/translate\(([-\d.]+)/)[1]);
}
async function noPageOverflow() {
  const size=await page.evaluate(()=>({viewport:innerWidth,width:document.documentElement.scrollWidth}));
  assert.ok(size.width<=size.viewport+1,JSON.stringify(size));
  return size;
}
async function main() {
  const initial=await json('/api/health');
  assert.equal(initial.active_run,null,'Do not rehearse during an active experiment');
  report.target=await json('/api/target');
  const history=await json('/api/runs');
  const cpu=history.find(r=>r.hook==='cpu' && r.verdict==='PASS' && r.state==='FINISHED');
  if(cpu) runs.cpu=cpu.run_id;
  report.selected_runs=runs;
  const {chromium}=require(args.playwright || 'playwright-core');
  browser=await chromium.launch({headless:true,...(args.browser?{executablePath:args.browser}:{} )});
  report.browser={name:'Chromium',version:browser.version(),viewport:{width:1920,height:1080}};
  const context=await browser.newContext({viewport:report.browser.viewport});
  await context.route('**/*',route=>{
    const request=route.request();
    if (!['GET','HEAD'].includes(request.method())) {
      report.blocked_mutations.push({method:request.method(),url:request.url()});return route.abort();
    }
    return route.continue();
  });
  page=await context.newPage();
  page.on('pageerror',error=>report.page_errors.push(String(error)));
  page.on('console',message=>{if(message.type()==='error')report.console_errors.push(message.text());});
  await page.goto(url.origin);
  await page.locator('.history-item').first().waitFor();
  await check('Normal run: one parcel, full journey and final moving speed',async()=>{
    await selectRun(runs.normal,'PASS');
    assert.equal(await page.locator('#conveyor use').count(),1);
    await seek(0); const start=await parcelX();
    await seek(7500); const middle=await parcelX();
    await seek(15000); const end=await parcelX();
    assert.ok(start>=42&&start<46&&middle>290&&middle<320&&end>560&&end<=570,JSON.stringify({start,middle,end}));
    assert.equal(await page.locator('#speed').textContent(),'0.50 m/s');
    assert.match(await page.locator('#scene-phase').textContent(),/Observation complete/);
    await shot('normal-desktop','.conveyor-panel'); await noPageOverflow();
    return {start,middle,end};
  });
  await check('Replay advances, pauses, and keyboard seek rewinds',async()=>{
    await page.locator('#play-replay').click();
    await page.waitForFunction(()=>Number(document.querySelector('#replay-position').value)>400);
    await page.locator('#play-replay').click();
    const stopped=await parcelX(); await page.waitForTimeout(180);
    assert.equal(await parcelX(),stopped);
    await page.locator('#replay-position').focus(); await page.keyboard.press('Home');
    assert.equal(await page.locator('#replay-position').inputValue(),'0');
    await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('#replay-position').inputValue(),'10');
  });
  for(const [key,blocked,other] of [['trace-before','ipc-request','ipc-reply'],['trace-after','ipc-reply','ipc-request']]) {
    await check(key+': measured stop and distinct IPC boundary',async()=>{
      await selectRun(runs[key],'PASS'); await seek(6000);
      assert.equal(await page.locator('#speed').textContent(),'0.00 m/s');
      assert.match(await page.locator('#'+blocked).getAttribute('class'),/blocked/);
      assert.doesNotMatch(await page.locator('#'+other).getAttribute('class'),/blocked/);
      const stopped=await parcelX(); assert.ok(stopped>210&&stopped<240,String(stopped));
      await seek(7000); assert.equal(await parcelX(),stopped);
      await shot(key+'-stopped','#conveyor-view');
      await seek(1000); assert.doesNotMatch(await page.locator('#'+blocked).getAttribute('class'),/blocked/);
      const traceURL=await page.locator('#download-trace').getAttribute('href');
      const trace=await context.newPage(); await trace.goto(url.origin+traceURL);
      const text=await trace.locator('body').innerText();
      assert.match(text,key==='trace-before'?/SEND/:/REPLY/); assert.match(text,/PASS/);
      await trace.screenshot({path:path.join(out,key+'-kernel.png'),fullPage:true});
      report.screenshots.push(key+'-kernel.png');await trace.close();
      return {stopped,traceURL};
    });
  }
  await check('Crash recovery holds position until recorded rearm',async()=>{
    await selectRun(runs['crash-rearm'],'PASS'); await seek(6000); const stop=await parcelX();
    await seek(10500); assert.equal(await parcelX(),stop);
    assert.equal(await page.locator('#speed').textContent(),'0.00 m/s');
    assert.equal(await page.locator('#generation').textContent(),'2');
    await shot('crash-awaiting-rearm','#conveyor-view');
    await seek(13000); assert.ok(await parcelX()>stop+20);
    assert.equal(await page.locator('#speed').textContent(),'0.50 m/s');
    await seek(1000); assert.equal(await page.locator('#generation').textContent(),'1');
    assert.equal(await page.locator('#sensor-recovery').isVisible(),false);
  });
  await check('CPU load remains a moving conveyor when its contracts pass',async()=>{
    assert.ok(runs.cpu,'Need an actual saved CPU-pressure PASS run');
    await selectRun(runs.cpu,'PASS');await seek(6000);
    assert.ok(await page.locator('.cpu-worker.active').count()>0);
    assert.equal(await page.locator('#speed').textContent(),'0.50 m/s');
    await shot('cpu-active','#conveyor-view');
    await seek(12000);assert.equal(await page.locator('.cpu-worker.active').count(),0);
    assert.equal(await page.locator('#speed').textContent(),'0.50 m/s');
  });
  await check('Temperature defect stays FAIL; all case filters retain the verdict',async()=>{
    await selectRun(runs['temperature-bug'],'FAIL');
    assert.match(await page.locator('#service-title').textContent(),/deliberate bug/);
    assert.equal(await page.locator('#service-count').textContent(),'15 / 15');
    assert.equal(await page.locator('#conveyor-view').isVisible(),false);
    assert.equal(await page.locator('#live-controls').isVisible(),false);
    assert.equal(await page.locator('#replay-controls').isVisible(),false);
    assert.equal(await page.locator('#checks .FAIL').count(),2);
    const options=await page.locator('#service-case-filter option').evaluateAll(items=>items.map(e=>e.value));
    for (const value of options) {
      await page.locator('#service-case-filter').selectOption(value);
      assert.equal(await page.locator('#service-cases tr').count(),value==='all'?15:3);
      assert.equal(await page.locator('#verdict').textContent(),'FAIL');
    }
    await page.locator('#service-case-filter').selectOption('normal_reply');
    assert.equal(await page.locator('#service-cases .FAIL').count(),1);
    assert.match(await page.locator('#service-cases').innerText(),/80 C input/);
    await shot('temperature-bug-desktop','#service-view');
    for(const selector of ['#download-html','#download-json','#download-junit']) {
      const [download]=await Promise.all([page.waitForEvent('download'),page.locator(selector).click()]);
      await download.saveAs(path.join(out,download.suggestedFilename()));
      assert.equal(await download.failure(),null);
    }
    await selectRun(runs.temperature,'PASS');assert.equal(await page.locator('#checks .FAIL').count(),0);
  });
  await check('Matched comparison shows the delayed baseline and faster hardened stop',async()=>{
    await page.locator('#comparison-tab').click();
    assert.equal(await page.locator('#compare-pair').inputValue(),`${runs.baseline}|${runs.hardened}`);
    assert.match(await page.locator('#compare-pair option:checked').textContent(),/^Featured · Reply withheld · fault 5–8 s · /);
    await page.locator('#compare-first').selectOption(runs.baseline);
    await page.locator('#compare-second').selectOption(runs.hardened);
    await page.locator('#compare-button').click();
    await page.locator('#comparison-motion').waitFor({state:'visible'});
    const text=await page.locator('#comparison-results').innerText();
    assert.match(text,/FAIL/);assert.match(text,/PASS/);
    // Each card shows its own recorded brake time, as the evaluator measured it.
    for(const id of [runs.baseline,runs.hardened]){
      const brake=(await json(`/api/runs/${id}`)).report.metrics.fault_to_brake_ns;
      assert.ok(text.includes((Number(brake)/1e6).toFixed(1)),`recorded brake of ${id}`);
    }
    await page.locator('#compare-play').click();
    await page.waitForFunction(()=>Number(document.querySelector('#compare-position').value)>100);
    await page.locator('#compare-play').click();
    const paused=await page.locator('#compare-position').inputValue();await page.waitForTimeout(180);
    assert.equal(await page.locator('#compare-position').inputValue(),paused);
    await shot('matched-comparison','#comparison-view');await noPageOverflow();
    const options=await page.locator('#compare-first option').evaluateAll(items=>items.map(e=>e.value));
    for(const key of ['temperature','temperature-bug','trace-before','trace-after'])assert.ok(!options.includes(runs[key]));
    // Run B offers only runs that match Run A: same fault, fault plan and build, other profile.
    const partners=await page.locator('#compare-second option').evaluateAll(items=>items.map(e=>e.value));
    assert.ok(partners.includes(runs.hardened));
    for(const key of ['baseline','slow-60-hardened','slow-5-hardened'])assert.ok(!partners.includes(runs[key]));
    // A ready-made pair from the picker, with a readable label, compares directly.
    await page.locator('#compare-pair').selectOption(`${runs['slow-60-baseline']}|${runs['slow-60-hardened']}`);
    assert.match(await page.locator('#compare-pair option:checked').textContent(),/^Featured · Slow reply 60 ms · fault 5–8 s · .+ — baseline FAIL vs hardened PASS$/);
    await page.locator('#compare-button').click();await page.locator('#comparison-motion').waitFor({state:'visible'});
    const slowBrake=(await json(`/api/runs/${runs['slow-60-baseline']}`)).report.metrics.fault_to_brake_ns;
    assert.ok((await page.locator('#comparison-results').innerText()).includes((Number(slowBrake)/1e6).toFixed(1)));
    // The server still names the reason for any mismatched request.
    const mismatch=await page.evaluate(async([a,b])=>(await fetch(`/api/compare?first=${a}&second=${b}`)).json(),[runs.baseline,runs['slow-60-hardened']]);
    assert.equal(mismatch.compatible,false);assert.match(mismatch.reasons.join(' '),/Different faults: reply withheld versus slow reply/);
  });
  await check('Narrow conveyor and service layouts keep overflow inside tables',async()=>{
    await page.setViewportSize({width:390,height:844});
    await selectRun(runs.hardened,'PASS');await seek(6000);const conveyor=await noPageOverflow();
    await shot('narrow-conveyor','#conveyor-view');
    await selectRun(runs['temperature-bug'],'FAIL');const service=await noPageOverflow();
    const table=await page.locator('#service-cases').evaluate(el=>{const p=el.closest('.table-wrap');return {client:p.clientWidth,scroll:p.scrollWidth,overflow:getComputedStyle(p).overflowX};});
    assert.ok(table.scroll>table.client);assert.equal(table.overflow,'auto');
    await shot('narrow-service','#service-view');
    return {conveyor,service,table};
  });
  await check('Half-width desktop layout reflows (not a browser zoom certification)',async()=>{
    await page.setViewportSize({width:960,height:540});await selectRun(runs.hardened,'PASS');await seek(6000);
    const size=await noPageOverflow();await shot('960-conveyor','#conveyor-view');return size;
  });
  await check('Reduced-motion preference uses recorded positions',async()=>{
    await page.setViewportSize({width:1920,height:1080});await page.emulateMedia({reducedMotion:'reduce'});
    await selectRun(runs.normal,'PASS');await seek(7500);
    assert.match(await page.locator('#scene-status').textContent(),/reduced motion/);
    await shot('reduced-motion','.conveyor-panel');await page.emulateMedia({reducedMotion:'no-preference'});
  });
  await check('Keyboard navigation exposes visible focus on form and replay controls',async()=>{
    await page.locator('#fixture').focus();await page.keyboard.press('Tab');
    assert.equal(await page.locator('#scenario').evaluate(e=>e===document.activeElement),true);
    const focus=await page.locator('#scenario').evaluate(e=>({style:getComputedStyle(e).outlineStyle,width:getComputedStyle(e).outlineWidth}));
    assert.equal(focus.style,'solid');assert.equal(focus.width,'3px');
    await page.locator('#play-replay').focus();await page.keyboard.press('Tab');
    assert.equal(await page.locator('#replay-rate').evaluate(e=>e===document.activeElement),true);
    return focus;
  });
  await check('Storage gate, clean browser runtime, and no native mutation',async()=>{
    if(report.target.start_allowed===false) {
      assert.equal(await page.locator('#run-button').isDisabled(),true);
      const reason = await page.locator('#run-help').innerText();
      assert.match(reason, report.target.state === 'offline' ? /start the QNX VM/i : /storage|space|unavailable/i);
    }
    assert.deepEqual(report.page_errors,[]);assert.deepEqual(report.console_errors,[]);
    assert.deepEqual(report.blocked_mutations,[]);
    for(const [file,expected] of Object.entries(report.source_sha256)) {
      const endpoint=file==='ui/index.html'?'/':'/'+path.basename(file);
      const response=await fetch(url.origin+endpoint);assert.equal(response.status,200);
      const actual=crypto.createHash('sha256').update(Buffer.from(await response.arrayBuffer())).digest('hex');
      assert.equal(actual,expected,'Served asset matches tested checkout: '+file);
    }
    const final=await json('/api/health');assert.equal(final.active_run,null);
    report.native_runs_started=0;
  });
}
main().catch(error=>report.checks.push({name:'Review setup or completion',verdict:'FAIL',detail:String(error)})).finally(async()=>{
  if(browser)await browser.close();
  report.verdict=report.checks.length&&report.checks.every(c=>c.verdict==='PASS')?'PASS':'FAIL';
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2)+'\n',{flag:'wx'});
  console.log(report.verdict+': '+path.join(out,'report.json'));
  process.exitCode=report.verdict==='PASS'?0:1;
});
