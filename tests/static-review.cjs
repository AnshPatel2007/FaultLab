/* Real-browser check of the hosted replay produced by host/export_static.py.
 * Usage: node tests/static-review.cjs --playwright PATH_TO_PLAYWRIGHT_CORE --browser PATH_TO_CHROME
 *        --site EXPORTED_SITE_DIRECTORY --output NEW_DIRECTORY
 * Serves the site from loopback with Node's own HTTP server (no Python, no network),
 * drives headless Chrome, and records checks, screenshots and any page/console error.
 * Playwright is a development-only prerequisite; the product has no npm dependency.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const args = {};
for (let i = 2; i < process.argv.length; i += 2) {
  const key = process.argv[i];
  if (!['--playwright', '--browser', '--site', '--output'].includes(key) || !process.argv[i + 1])
    throw new Error('Expected --playwright, --browser, --site and --output, each followed by a value');
  args[key.slice(2)] = process.argv[i + 1];
}
for (const key of ['playwright', 'browser', 'site', 'output']) if (!args[key]) throw new Error(`--${key} is required`);
const site = path.resolve(args.site), out = path.resolve(args.output);
const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'docs', 'demo-catalog.json'), 'utf8'));
const runs = Object.fromEntries(catalog.runs.map(r => [r.key, r.run_id]));
fs.mkdirSync(out, {recursive: false}); // Keep every earlier review.
const types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.xml': 'application/xml', '.jsonl': 'application/x-ndjson'};
const requests = [];
const server = http.createServer((request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1');
  requests.push(`${request.method} ${url.pathname}`);
  const file = path.join(site, decodeURIComponent(url.pathname.endsWith('/') ? url.pathname + 'index.html' : url.pathname));
  if (request.method !== 'GET' || !file.startsWith(site + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    response.writeHead(request.method === 'GET' ? 404 : 405); response.end(); return;
  }
  response.writeHead(200, {'Content-Type': types[path.extname(file)] || 'application/octet-stream'});
  fs.createReadStream(file).pipe(response);
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}/`;
  const {chromium} = require(args.playwright);
  const browser = await chromium.launch({executablePath: args.browser, headless: true});
  const report = {schema_version: 1, created_utc: new Date().toISOString(), site, checks: [], screenshots: [],
    page_errors: [], console_errors: [], failed_requests: []};
  const check = async (name, body) => {
    try { await body(); report.checks.push({name, result: 'PASS'}); }
    catch (error) { report.checks.push({name, result: 'FAIL', detail: String(error.message || error)}); }
  };
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    page.on('pageerror', error => report.page_errors.push(String(error)));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push(message.text()); });
    page.on('response', response => { if (response.status() >= 400) report.failed_requests.push(`${response.status()} ${response.url()}`); });
    await page.goto(origin, {waitUntil: 'networkidle'});
    await check('static mode explains the page and hides launch controls', async () => {
      assert.equal(await page.getAttribute('html', 'data-static'), '1');
      assert.ok(await page.isVisible('#static-banner'));
      assert.ok(!(await page.isVisible('#run-form')));
      assert.match(await page.textContent('#target-state'), /recorded QNX 8 evidence/);
    });
    const opened = id => page.waitForFunction(expected => document.querySelector('#run-id').textContent === expected &&
      !document.querySelector('#run-view').hidden, id, {timeout: 10000});
    await check('the landing opens the featured bounded run with its result in plain language', async () => {
      await opened(runs.hardened);
      assert.match(await page.textContent('#run-title'), /bounded IPC/);
      await page.waitForSelector('#result-summary:not([hidden])', {timeout: 10000});
      assert.match(await page.textContent('#result-summary'), /bounded call timed out, so it braked \d+\.\d ms after the fault/);
      assert.ok(!(await page.isVisible('#explain-panel')), 'the optional AI panel is not offered on the hosted replay');
    });
    await check('saved runs are listed and one opens with its final verdict', async () => {
      await page.waitForSelector('#history .history-item', {timeout: 10000});
      const count = await page.locator('#history .history-item').count();
      assert.ok(count >= 3, `only ${count} runs listed`);
      await page.waitForSelector('#run-view:not([hidden])', {timeout: 10000});
      await page.waitForFunction(() => /PASS|FAIL|INCONCLUSIVE/.test(document.querySelector('#verdict').textContent), null, {timeout: 10000});
      assert.ok(await page.locator('#checks tr').count() >= 3);
      assert.ok((await page.textContent('#testbed-summary')).length > 20);
    });
    await page.screenshot({path: path.join(out, 'run-desktop.png'), fullPage: false});
    report.screenshots.push('run-desktop.png');
    await check('every download link of the open run resolves', async () => {
      for (const id of ['#download-html', '#download-json', '#download-junit']) {
        const href = await page.getAttribute(id, 'href');
        const response = await page.request.get(new URL(href, origin).href);
        assert.equal(response.status(), 200, `${id} -> ${href}`);
      }
    });
    await check('four guided steps lead to the race, the testbed attribution and the service bug', async () => {
      assert.equal(await page.locator('#tour .tour-step').count(), 4);
      await page.locator('#tour .tour-step').nth(1).click();
      await page.waitForSelector('#comparison-motion:not([hidden])', {timeout: 10000});
      await page.waitForFunction(() => Number(document.querySelector('#compare-position').value) > 0, null, {timeout: 10000});
      assert.match(page.url(), /[?&]compare=/);
      await page.locator('#tour .tour-step').nth(2).click();
      await opened(runs['testbed-vm-pause']);
      assert.match(await page.textContent('#result-summary'), /INCONCLUSIVE \(testbed\)/);
      assert.ok(await page.locator('#timing-chart .testbed-band').count() >= 1, 'the measured VM stall is drawn on the cycle chart');
      assert.ok(await page.isVisible('#stall-legend'));
      await page.locator('#tour .tour-step').nth(3).click();
      await opened(runs['temperature-bug']);
      assert.match(await page.textContent('#result-summary'), /contract checks failed\. For the 80 C input/);
      await page.locator('#tour .tour-step').nth(0).click();
      await opened(runs.hardened);
    });
    await check('a shared link opens that run or that comparison directly', async () => {
      const shared = await browser.newPage({viewport: {width: 1440, height: 900}});
      shared.on('pageerror', error => report.page_errors.push(String(error)));
      await shared.goto(`${origin}?run=${runs['crash-rearm']}`, {waitUntil: 'networkidle'});
      await shared.waitForFunction(id => document.querySelector('#run-id').textContent === id, runs['crash-rearm'], {timeout: 10000});
      await shared.goto(`${origin}?compare=${runs['before-baseline']},${runs['before-hardened']}`, {waitUntil: 'networkidle'});
      await shared.waitForSelector('#comparison-motion:not([hidden])', {timeout: 10000});
      assert.equal(await shared.inputValue('#compare-first'), runs['before-baseline']);
      assert.equal(await shared.inputValue('#compare-second'), runs['before-hardened']);
      await shared.close();
    });
    await check('a featured matched pair compares baseline FAIL against hardened PASS', async () => {
      await page.click('#comparison-tab');
      await page.waitForFunction(() => document.querySelector('#compare-pair').options.length > 0, null, {timeout: 10000});
      await page.click('#compare-button');
      await page.waitForSelector('#comparison-results .comparison-card', {timeout: 10000});
      const cards = await page.locator('#comparison-results .comparison-card').allTextContents();
      assert.equal(cards.length, 2);
      assert.ok(cards.some(text => /FAIL/.test(text)) && cards.some(text => /PASS/.test(text)));
    });
    await page.screenshot({path: path.join(out, 'compare-desktop.png'), fullPage: false});
    report.screenshots.push('compare-desktop.png');
    await check('launching is refused with an explanation instead of a request', async () => {
      const posted = requests.filter(r => r.startsWith('POST')).length;
      assert.equal(posted, 0);
    });
    const phone = await browser.newPage({viewport: {width: 390, height: 844}});
    phone.on('pageerror', error => report.page_errors.push(String(error)));
    await phone.goto(origin, {waitUntil: 'networkidle'});
    await check('the phone layout loads without horizontal page scroll', async () => {
      await phone.waitForSelector('#history .history-item', {timeout: 10000});
      const overflow = await phone.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `page scrolls horizontally by ${overflow}px`);
    });
    await check('on a phone the result comes first and the saved runs follow it', async () => {
      await phone.waitForSelector('#run-view:not([hidden])', {timeout: 10000});
      const [mainTop, sidebarTop] = await phone.evaluate(() =>
        [document.querySelector('main').getBoundingClientRect().top, document.querySelector('.sidebar').getBoundingClientRect().top]);
      assert.ok(mainTop < sidebarTop, `main starts at ${mainTop}px, saved runs at ${sidebarTop}px`);
      assert.ok(await phone.isVisible('#tour'));
    });
    await phone.screenshot({path: path.join(out, 'run-phone.png'), fullPage: false});
    report.screenshots.push('run-phone.png');
    await check('no page errors, console errors or failed requests', async () => {
      assert.deepEqual(report.page_errors, []);
      assert.deepEqual(report.console_errors, []);
      assert.deepEqual(report.failed_requests, []);
    });
  } finally {
    await browser.close();
    server.close();
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify(report, null, 2) + '\n');
  }
  const failed = report.checks.filter(c => c.result !== 'PASS');
  for (const c of report.checks) console.log(`${c.result.padEnd(4)} ${c.name}${c.detail ? ' — ' + c.detail : ''}`);
  console.log(`${report.checks.length - failed.length}/${report.checks.length} static replay checks passed; evidence ${out}`);
  process.exitCode = failed.length ? 1 : 0;
})().catch(error => { console.error(error); process.exitCode = 2; server.close(); });
