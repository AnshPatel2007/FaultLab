/* Opt-in live QNX browser regression: starts exactly two owned conveyor runs.
 * Usage: node tests/browser-live.cjs --playwright PATH_TO_PLAYWRIGHT_CORE
 *        --browser PATH_TO_CHROME --output NEW_DIRECTORY [--url http://127.0.0.1:8765]
 * Requires an idle, connected target. No retries, threshold changes, VM shutdown,
 * or unrelated-process cleanup. Screenshots and exports wait for native completion.
 */
'use strict';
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
for (const key of ['playwright', 'browser', 'output']) assert.ok(args[key], `--${key} is required`);
const url = new URL(args.url || 'http://127.0.0.1:8765');
if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.username || url.password || url.pathname !== '/' || url.search || url.hash)
  throw new Error('Use a loopback HTTP origin without a path or credentials');
const out = path.resolve(args.output);
fs.mkdirSync(out, {recursive:false});
const report = {schema_version:1, created_utc:new Date().toISOString(), origin:url.origin,
  scope:'Isolated headless Chrome; one custom crash with manual UI rearm, then one no-fault run with UI abort. Real QNX outcomes are retained without reruns.',
  checks:[], runs:[], screenshots:[], page_errors:[], console_errors:[], mutations:[], blocked_mutations:[],
  source_sha256:Object.fromEntries(['ui/index.html','ui/app.js','ui/model.js','ui/service-model.js','ui/style.css'].map(file =>
    [file, crypto.createHash('sha256').update(fs.readFileSync(path.join(root,file))).digest('hex')]))};
let browser, page, expectedMutation = null;
const owned = new Set();
async function json(endpoint) {
  const response = await fetch(url.origin + endpoint, {signal:AbortSignal.timeout(15000)});
  assert.equal(response.status, 200, endpoint);
  return response.json();
}
function result(name, error, detail) {
  report.checks.push({name, verdict:error ? 'FAIL' : 'PASS', ...(detail === undefined ? {} : {detail}), ...(error ? {error:String(error.stack || error)} : {})});
  console.log(`${error ? 'FAIL' : 'PASS'}: ${name}${error ? ': ' + error.message : ''}`);
}
async function check(name, fn) {
  try { result(name, null, await fn()); } catch (error) { result(name, error); }
}
async function uiPost(endpoint, click) {
  assert.equal(expectedMutation, null);
  expectedMutation = endpoint;
  try {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === url.origin + endpoint && r.request().method() === 'POST', {timeout:45000}),
      click(),
    ]);
    const body = await response.json();
    assert.ok(response.ok(), `${endpoint}: HTTP ${response.status()}: ${JSON.stringify(body)}`);
    return body;
  } finally { expectedMutation = null; }
}
async function assertIdle() {
  const health = await json('/api/health');
  assert.equal(health.active_run, null, 'Another experiment is active; do not start or interrupt it');
  assert.deepEqual(health.recoverable_runs || [], [], 'Resolve unfinished evidence before running this regression');
}
async function start(scenario, name) {
  await assertIdle();
  await page.locator('#fixture').selectOption('conveyor');
  await page.locator('#scenario').selectOption(scenario);
  await page.locator('#profile').selectOption('hardened');
  if (scenario === 'sensor-crash') {
    await page.locator('#fault-at').fill('2');
    await page.locator('#scheduled-rearm').uncheck();
  }
  await page.waitForFunction(() => !document.querySelector('#run-button').disabled, null, {timeout:45000});
  const launched = await uiPost('/api/runs', () => page.locator('#run-button').click());
  assert.match(launched.run_id, /^web-[a-zA-Z0-9-]+$/);
  owned.add(launched.run_id);
  const run = {name, run_id:launched.run_id, scenario, expected_verdict:scenario === 'normal' ? 'INCONCLUSIVE' : 'PASS'};
  report.runs.push(run);
  await page.evaluate(id => { window.liveAudit = {id, samples:[]}; }, run.run_id);
  await page.waitForFunction(id => document.querySelector('#run-id').textContent === id && !document.querySelector('#run-view').hidden,
    run.run_id, {timeout:45000});
  return run;
}
async function savedEvents(id) {
  let after = 0; const events = [];
  for (let n = 0; n < 64; n++) {
    const batch = await json(`/api/runs/${id}/events?after=${after}`);
    assert.equal(batch.mode, 'replay'); assert.ok(!batch.error, batch.error);
    events.push(...batch.events);
    if (!batch.more) return events;
    assert.ok(batch.after > after, 'Saved evidence cursor must advance'); after = batch.after;
  }
  throw new Error('Saved evidence exceeded the display page limit');
}
async function finalEvidence(run) {
  // Even if a live interaction failed, let this finite owned experiment finish.
  // Do not start another run, fetch/retry, or send an emergency abort to conceal it.
  await page.waitForFunction(id => document.querySelector('#run-id').textContent === id &&
    document.querySelector('#live-controls').hidden &&
    ['PASS','FAIL','INCONCLUSIVE','NOT STARTED'].includes(document.querySelector('#verdict').textContent),
  run.run_id, {timeout:90000, polling:250});
  const detail = await json(`/api/runs/${run.run_id}`);
  run.actual_verdict = detail.report?.verdict || detail.state;
  run.final_state = detail.state; run.final_mode = detail.mode;
  run.final_status = detail.status; run.error = detail.error;
  fs.writeFileSync(path.join(out, `${run.name}-detail.json`), JSON.stringify(detail,null,2) + '\n', {flag:'wx'});
  assert.equal(detail.mode, 'replay');
  await assertIdle();
  const events = await savedEvents(run.run_id);
  fs.writeFileSync(path.join(out, `${run.name}-events.json`), JSON.stringify(events,null,2) + '\n', {flag:'wx'});
  run.event_count = events.length;
  // Let the authoritative final transfer finish its buffered display normally.
  await page.waitForFunction(() => document.querySelector('#play-replay').textContent.includes('Replay'), null, {timeout:15000});
  run.samples = await page.evaluate(() => window.liveAudit.samples);
  await page.evaluate(() => { window.liveAudit = null; });
  const shot = `${run.name}-final.png`;
  await page.locator('#conveyor-view').screenshot({path:path.join(out,shot)});
  report.screenshots.push(shot);
  return {detail, events};
}
async function exportEvidence(run) {
  run.exports = [];
  for (const [selector, suffix] of [['#download-html','html'],['#download-json','json'],['#download-junit','xml']]) {
    assert.equal(await page.locator(selector).isVisible(), true);
    const [download] = await Promise.all([page.waitForEvent('download', {timeout:15000}), page.locator(selector).click()]);
    const file = `${run.name}-report.${suffix}`;
    await download.saveAs(path.join(out,file)); assert.equal(await download.failure(), null);
    assert.ok(fs.statSync(path.join(out,file)).size > 0); run.exports.push(file);
  }
  const exported = JSON.parse(fs.readFileSync(path.join(out,`${run.name}-report.json`),'utf8'));
  assert.equal(exported.verdict, run.actual_verdict);
}
async function exercise(name, scenario, interact, verify) {
  const run = await start(scenario, name);
  try { await interact(run); result(name + ': live UI interaction', null); }
  catch (error) { result(name + ': live UI interaction', error); }
  let final;
  try { final = await finalEvidence(run); }
  catch (error) {
    // Keep the actual latest lifecycle snapshot even when collection or the UI fails.
    try { run.samples = await page.evaluate(() => window.liveAudit?.samples || []); }
    catch (readError) { run.sample_read_error = String(readError); }
    try {
      const detail = await json(`/api/runs/${run.run_id}`);
      run.actual_verdict = detail.report?.verdict || null; run.final_state = detail.state;
      run.final_mode = detail.mode; run.error = detail.error;
    } catch (readError) { run.read_error = String(readError); }
    result(name + ': final evidence', error); throw error;
  }
  await check(name + ': recorded outcome', async () => {
    assert.equal(final.detail.recoverable, false, 'Collection must finish without manual retry');
    assert.equal(final.detail.controls_available, false);
    assert.ok(final.events.some(e => e.event === 'cleanup'), 'Recorded cleanup');
    assert.ok(final.events.some(e => e.event === 'run_end'), 'Recorded run end');
    assert.equal(run.actual_verdict, run.expected_verdict, 'Preserve and report an unexpected verdict; do not rerun');
    await verify(run, final);
    return {run_id:run.run_id, verdict:run.actual_verdict};
  });
  await check(name + ': live animation and final control state', async () => {
    const live = run.samples.filter(s => s.live);
    assert.ok(live.length > 1, 'Observed live UI samples');
    assert.ok(live.every(s => !['PASS','FAIL','INCONCLUSIVE'].includes(s.verdict)), 'No final verdict while live');
    assert.ok(live.some(s => /Buffered motion/.test(s.status)), 'Live display identified its playback buffer');
    assert.ok(live.some((s,i) => i && s.x != null && live[i-1].x != null && s.x > live[i-1].x + 0.01), 'Parcel moved between live samples');
    assert.equal(await page.locator('#live-controls').isVisible(), false);
    assert.equal(await page.locator('#rearm').isDisabled(), true);
    assert.equal(await page.locator('#abort').isDisabled(), true);
    assert.equal(await page.locator('#fetch').isVisible(), false);
    assert.equal(await page.locator('#verdict').textContent(), run.actual_verdict);
    return {live_samples:live.length};
  });
  await check(name + ': HTML, JSON and JUnit exports', () => exportEvidence(run));
}
async function main() {
  await assertIdle(); report.target = await json('/api/target');
  assert.equal(report.target.state, 'connected'); assert.equal(report.target.start_allowed, true);
  const {chromium} = require(path.resolve(args.playwright));
  browser = await chromium.launch({headless:true, executablePath:path.resolve(args.browser)});
  report.browser = {name:'Chromium', version:browser.version(), viewport:{width:1920,height:1080}};
  const context = await browser.newContext({viewport:report.browser.viewport});
  await context.route('**/*', route => {
    const req = route.request(), parsed = new URL(req.url());
    if (['GET','HEAD'].includes(req.method())) return route.continue();
    const isLaunch = parsed.pathname === '/api/runs';
    const control = parsed.pathname.match(/^\/api\/runs\/([^/]+)\/(rearm|abort)$/);
    if (req.method() !== 'POST' || parsed.origin !== url.origin || parsed.pathname !== expectedMutation ||
        (!isLaunch && (!control || !owned.has(control[1])))) {
      report.blocked_mutations.push({method:req.method(),url:req.url()}); return route.abort();
    }
    expectedMutation = null;
    report.mutations.push({method:req.method(),path:parsed.pathname,body:req.postDataJSON()});
    return route.continue();
  });
  page = await context.newPage();
  page.on('pageerror', error => report.page_errors.push(String(error)));
  page.on('console', message => { if (message.type() === 'error') report.console_errors.push(message.text()); });
  // Lightweight passive DOM sampling; no screenshots, layout dumps or extra target
  // queries during native execution. This also spans live-to-final UI transitions.
  await page.addInitScript(() => {
    setInterval(() => {
      const audit = window.liveAudit, byId = id => document.getElementById(id);
      if (!audit || !byId('run-view') || byId('run-view').hidden || byId('run-id').textContent !== audit.id) return;
      const parcel = byId('parcel'), raw = parcel.getAttribute('transform') || '', match = raw.match(/translate\(([-\d.]+)/);
      audit.samples.push({at:performance.now(), live:!byId('live-controls').hidden,
        verdict:byId('verdict').textContent, phase:byId('scene-phase').textContent,
        status:byId('scene-status').textContent, elapsed:byId('elapsed').textContent,
        speed:byId('speed').textContent, x:parcel.style.visibility !== 'hidden' && match ? Number(match[1]) : null});
      if (audit.samples.length > 2000) audit.samples.shift();
    }, 100);
  });
  await page.goto(url.origin);
  await page.locator('#scenario option[value="sensor-crash"]').waitFor({state:'attached'});
  await exercise('crash-manual-rearm', 'sensor-crash', async run => {
    await page.waitForFunction(id => document.querySelector('#run-id').textContent === id &&
      !document.querySelector('#live-controls').hidden && /Recovered.*awaiting rearm/.test(document.querySelector('#scene-phase').textContent) &&
      document.querySelector('#speed').textContent === '0.00 m/s' && !document.querySelector('#rearm').disabled,
    run.run_id, {timeout:30000, polling:100});
    run.before_rearm = await page.locator('#scene-phase').textContent();
    assert.equal(await page.locator('#generation').textContent(), '2');
    run.rearm_response = await uiPost(`/api/runs/${run.run_id}/rearm`, () => page.locator('#rearm').click());
    await page.waitForFunction(() => /Rearmed/.test(document.querySelector('#scene-phase').textContent) &&
      document.querySelector('#speed').textContent === '0.50 m/s', null, {timeout:20000, polling:100});
  }, async (run, {detail,events}) => {
    assert.equal(detail.config.fault_ms, 2000); assert.equal(detail.config.hook, 'crash');
    assert.equal(detail.config.rearm_ms, 0, 'Manual rearm must not be satisfied by a schedule');
    const request = events.find(e => e.event === 'rearm_requested' && Number(e.a) === 3);
    assert.ok(request, 'UI rearm recorded from /dev/faultlab/control');
    assert.ok(events.some(e => e.event === 'armed' && Number(e.b) === 7 && BigInt(e.time_ns) >= BigInt(request.time_ns)), 'Recorded accepted explicit rearm');
    assert.ok(events.some(e => e.role === 'sensor' && e.event === 'ready' && Number(e.generation) === 2));
  });
  await exercise('normal-manual-abort', 'normal', async run => {
    await page.waitForFunction(id => document.querySelector('#run-id').textContent === id &&
      !document.querySelector('#live-controls').hidden && /Buffered motion/.test(document.querySelector('#scene-status').textContent) &&
      parseFloat(document.querySelector('#elapsed').textContent) >= 1 && !document.querySelector('#abort').disabled,
    run.run_id, {timeout:30000, polling:100});
    // Sample a real stretch of buffered movement before requesting the abort.
    await page.waitForTimeout(350);
    run.abort_response = await uiPost(`/api/runs/${run.run_id}/abort`, () => page.locator('#abort').click());
  }, async (run, {detail,events}) => {
    assert.equal(detail.config.hook, 'none');
    assert.ok(events.some(e => e.event === 'aborted' && Number(e.a) === 1), 'UI abort recorded from /dev/faultlab/control');
    assert.ok(detail.report.checks.some(c => c.name === 'evidence_complete' && c.verdict === 'INCONCLUSIVE'));
  });
  await check('Clean browser runtime, exactly owned mutations, and unchanged served assets', async () => {
    assert.deepEqual(report.page_errors, []); assert.deepEqual(report.console_errors, []); assert.deepEqual(report.blocked_mutations, []);
    assert.equal(report.mutations.filter(m => m.path === '/api/runs').length, 2);
    assert.equal(report.mutations.filter(m => m.path.endsWith('/rearm')).length, 1);
    assert.equal(report.mutations.filter(m => m.path.endsWith('/abort')).length, 1);
    for (const [file, expected] of Object.entries(report.source_sha256)) {
      const response = await fetch(url.origin + (file === 'ui/index.html' ? '/' : '/' + path.basename(file)), {signal:AbortSignal.timeout(15000)});
      assert.equal(response.status, 200);
      assert.equal(crypto.createHash('sha256').update(Buffer.from(await response.arrayBuffer())).digest('hex'), expected, file);
    }
    await assertIdle();
  });
}
main().catch(error => result('Live regression setup or completion', error)).finally(async () => {
  if (browser) await browser.close().catch(error => result('Close owned browser', error));
  try {
    const health = await json('/api/health');
    report.final_active_run = health.active_run; report.final_recoverable_runs = health.recoverable_runs || [];
  } catch (error) { report.final_health_error = String(error); }
  report.completed_utc = new Date().toISOString();
  report.verdict = report.checks.length && report.checks.every(c => c.verdict === 'PASS') ? 'PASS' : 'FAIL';
  fs.writeFileSync(path.join(out,'report.json'), JSON.stringify(report,null,2) + '\n', {flag:'wx'});
  console.log(`${report.verdict}: ${path.join(out,'report.json')}`);
  process.exitCode = report.verdict === 'PASS' ? 0 : 1;
});
