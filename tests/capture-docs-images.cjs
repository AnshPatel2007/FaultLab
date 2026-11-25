/* Regenerate the README images from an exported hosted replay, so they always show the featured runs.
 * Usage: node tests/capture-docs-images.cjs --playwright PATH_TO_PLAYWRIGHT_CORE --browser PATH_TO_CHROME
 *        --site EXPORTED_SITE_DIRECTORY --output EXISTING_DIRECTORY
 * The site comes from host/export_static.py; run IDs come from docs/demo-catalog.json.
 * Each image must stay a PNG of at most 1 MiB (host/package_source.py).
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
const site = path.resolve(args.site), out = path.resolve(args.output);
if (!fs.statSync(out).isDirectory()) throw new Error('--output must be an existing directory');
const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'docs', 'demo-catalog.json')));
const runs = Object.fromEntries(catalog.runs.map(r => [r.key, r.run_id]));
const types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml'};
const server = http.createServer((request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1');
  const file = path.join(site, decodeURIComponent(url.pathname.endsWith('/') ? url.pathname + 'index.html' : url.pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { response.writeHead(404); response.end(); return; }
  response.writeHead(200, {'Content-Type': types[path.extname(file)] || 'application/octet-stream'});
  fs.createReadStream(file).pipe(response);
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}/`;
  const {chromium} = require(args.playwright);
  const browser = await chromium.launch({executablePath: args.browser, headless: true});
  const written = [];
  const save = async (locator, name) => {
    const file = path.join(out, name);
    await locator.screenshot({path: file});
    const size = fs.statSync(file).size;
    assert.ok(size <= 1024 * 1024, `${name} is ${size} bytes; images must stay at most 1 MiB`);
    written.push(`${name} (${Math.round(size / 1024)} KiB)`);
  };
  try {
    const page = await browser.newPage({viewport: {width: 1680, height: 1050}});
    await page.goto(origin, {waitUntil: 'networkidle'});
    await page.waitForSelector('#history .history-item');
    const select = async id => {
      await page.locator('#history-filter').fill(id);
      await page.locator('.history-item').first().click();
      await page.locator('#run-view').waitFor({state: 'visible'});
      await page.waitForFunction(expected => document.querySelector('#run-id').textContent === expected, id);
      await page.waitForFunction(() => /PASS|FAIL|INCONCLUSIVE/.test(document.querySelector('#verdict').textContent));
    };
    const seek = async ms => {
      await page.locator('#replay-position').evaluate((element, value) => {
        element.value = String(value); element.dispatchEvent(new Event('input', {bubbles: true}));
      }, ms);
      await page.waitForTimeout(250);
    };

    // The featured matched pair, held just after the hardened run has braked.
    await page.locator('#comparison-tab').click();
    await page.waitForFunction(() => document.querySelector('#compare-pair').options.length > 0);
    await page.locator('#compare-button').click();
    await page.locator('#comparison-motion').waitFor({state: 'visible'});
    await page.locator('#compare-position').evaluate(element => {
      element.value = '100'; element.dispatchEvent(new Event('input', {bubbles: true}));
    });
    await page.waitForTimeout(300);
    await save(page.locator('#comparison-view'), 'matched-comparison.png');

    // Crash: replacement generation validated, conveyor held stopped until the explicit rearm.
    await page.locator('#experiment-tab').click();
    await select(runs['crash-rearm']);
    await seek(10500);
    await save(page.locator('#conveyor-view'), 'crash-recovery.png');

    // The deliberate 80 C defect in the service view.
    await select(runs['temperature-bug']);
    await save(page.locator('#service-view'), 'temperature-bug.png');

    // The VM paused from Windows: contract results with the testbed attribution.
    await select(runs['testbed-vm-pause']);
    await save(page.locator('#contract-table').locator('xpath=ancestor::section[1]'), 'testbed-attribution.png');
    // The same run's cycle chart: the measured stall drawn over the controller's 603 ms gap.
    await save(page.locator('#timing-chart').locator('xpath=ancestor::section[1]'), 'testbed-chart.png');

    // Kernel trace report of the SEND-blocked diagnostic run.
    const trace = await browser.newPage({viewport: {width: 1920, height: 1100}});
    await trace.goto(new URL(`api/runs/${runs['trace-before']}/trace-report.html`, origin).href, {waitUntil: 'networkidle'});
    await save(trace.locator('body'), 'kernel-trace.png');
  } finally {
    await browser.close();
    server.close();
  }
  for (const line of written) console.log('wrote ' + line);
})().catch(error => { console.error(error); process.exitCode = 1; server.close(); });
