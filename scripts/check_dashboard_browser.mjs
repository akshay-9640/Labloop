// Local Chrome integration checks. No packages, external requests, or provider calls.
// From labloop/: node scripts/check_dashboard_browser.mjs runs/c06b-browser-checks-v1
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync, existsSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = path.resolve(root, process.argv[2] || 'runs/c06b-browser-checks-v1');
mkdirSync(out, { recursive: false });
const run = path.join(out, 'campaign');
const chromePath = process.env.LABLOOP_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
function cli(args) { return execFileSync('python3', ['-m', 'labloop', ...args], { cwd: root, encoding: 'utf8' }); }
cli(['run', '--run-dir', run, '--benchmark', 'snar', '--budget', '12', '--steps', '2', '--seed', '44000', '--fixed-budget']);
const children = [];
const wsPending = new Map();
let ws, nextId = 0, localUrl = '', errors = [];
async function waitFor(fn, label, timeout = 12000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) { const value = await fn(); if (value) return value; await delay(80); }
  throw new Error('Timed out: ' + label);
}
try {
  const server = spawn('python3', ['-m', 'labloop', 'dashboard', '--run-dir', run, '--port', '0'], { cwd: root, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(server);
  let serverText = '';
  server.stdout.on('data', (buf) => { serverText += buf.toString(); const m = serverText.match(/http:\/\/127\.0\.0\.1:\d+/); if (m) localUrl = m[0]; });
  await waitFor(() => localUrl, 'local viewer startup');
  const profile = path.join(out, 'chrome-profile');
  const chrome = spawn(chromePath, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--disable-component-update', '--disable-sync', '--metrics-recording-only',
    '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank'], { stdio: 'ignore' });
  children.push(chrome);
  const portFile = path.join(profile, 'DevToolsActivePort');
  await waitFor(() => existsSync(portFile), 'Chrome startup');
  const debugPort = readFileSync(portFile, 'utf8').split('\n')[0];
  const tabs = await (await fetch('http://127.0.0.1:' + debugPort + '/json')).json();
  ws = new WebSocket(tabs.find((t) => t.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.addEventListener('open', resolve); ws.addEventListener('error', reject); });
  ws.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data);
    if (message.id && wsPending.has(message.id)) {
      const { resolve, reject, timer } = wsPending.get(message.id); clearTimeout(timer); wsPending.delete(message.id);
      if (message.error) reject(new Error(JSON.stringify(message.error))); else resolve(message.result);
    }
    if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.text);
  });
  function send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++nextId;
      const timer = setTimeout(() => { wsPending.delete(id); reject(new Error('CDP timeout: ' + method)); }, 10000);
      wsPending.set(id, { resolve, reject, timer }); ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async function js(expression) {
    const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }
  await send('Page.enable'); await send('Runtime.enable'); await send('DOM.enable');
  async function go(url) { await send('Page.navigate', { url }); await waitFor(() => js('!!window.LabLoopModel'), 'page scripts'); }
  async function messageHas(text) { return waitFor(() => js('document.getElementById("message").textContent.includes(' + JSON.stringify(text) + ')'), text); }
  async function importFile(file, expected) {
    const { root: doc } = await send('DOM.getDocument');
    const { nodeId } = await send('DOM.querySelector', { nodeId: doc.nodeId, selector: '#file' });
    await send('DOM.setFileInputFiles', { nodeId, files: [file] });
    await js('document.getElementById("file").dispatchEvent(new Event("change"))');
    await messageHas(expected);
  }
  const checkZone = process.env.LABLOOP_TIME_ZONE || 'UTC';
  const results = { kind: 'local_chrome_dashboard_checks',
    date: new Intl.DateTimeFormat('en-CA', { timeZone: checkZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date()),
    timezone: checkZone, started_at_utc: new Date().toISOString(), paid_calls: 0, checks: {} };
  for (const [name, points, failures] of [['snar-empty', 0, 0], ['snar-recovery', 11, 1], ['snar-unattainable', 8, 0], ['synthetic-recovery', 9, 1]]) {
    await go(localUrl + '/?fixture=' + name); await messageHas('from example ' + name);
    assert.equal(await js('document.querySelectorAll(".pt").length'), points);
    assert.equal(await js('document.querySelectorAll(".fail").length'), failures);
    assert.match(await js('document.querySelector(".evidence-time").textContent'), /not a live view/);
    results.checks[name] = { points, failures };
  }
  for (const [name, expected] of [['test-malformed', 'not valid JSON'], ['test-unsupported', 'Unsupported schema']]) {
    await go(localUrl + '/?fixture=' + name); await messageHas(expected);
    assert.equal(await js('document.getElementById("dashboard").hidden'), true);
    results.checks[name] = 'rejected';
  }
  await go(localUrl + '/?fixture=test-hostile'); await messageHas('from example test-hostile');
  assert.equal(await js('document.querySelectorAll("img").length'), 0);
  assert.equal(await js('document.body.dataset.pwned || null'), null);
  assert.equal(await js('document.querySelectorAll("script").length'), 2);
  results.checks.hostile_strings = 'inert text';
  await go('file://' + path.join(root, 'web/index.html'));
  const recovery = path.join(root, 'web/fixtures/snar-recovery.json');
  await importFile(recovery, 'from file snar-recovery.json');
  const previousName = await js('document.getElementById("campaign-name").textContent');
  const bad = JSON.parse(readFileSync(recovery, 'utf8')); bad.campaign.domain.controls = [null];
  const nested = path.join(out, 'invalid-nested.json'); writeFileSync(nested, JSON.stringify(bad));
  for (const [file, expected] of [[nested, 'Domain controls/objectives are invalid'],
    [path.join(root, 'web/tests/fixtures/malformed.json'), 'not valid JSON']]) {
    await importFile(file, expected);
    assert.equal(await js('document.getElementById("campaign-name").textContent'), previousName);
    await messageHas('previously loaded snapshot is still shown');
  }
  results.checks.file_import_and_invalid_retention = 'passed';
  const source = readFileSync(path.join(root, 'web/fixtures/synthetic-recovery.json'), 'utf8');
  await js(`(() => { const dt = new DataTransfer(); dt.items.add(new File([${JSON.stringify(source)}], 'dropped.json', {type: 'application/json'})); document.dispatchEvent(new DragEvent('drop', {bubbles:true, dataTransfer:dt})); })()`);
  await messageHas('from file dropped.json');
  results.checks.drag_drop = 'passed';
  await importFile(recovery, 'from file snar-recovery.json');
  const downloads = path.join(out, 'downloads'); mkdirSync(downloads);
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads });
  await js('document.getElementById("download").click()');
  const download = await waitFor(() => readdirSync(downloads).find((f) => f.endsWith('.json')), 'snapshot download');
  assert.equal(readFileSync(path.join(downloads, download), 'utf8'), readFileSync(recovery, 'utf8'));
  results.checks.download_exact_content = 'passed';
  await go(localUrl + '/?campaign=current'); await messageHas('current checkpoint');
  assert.equal(await js('document.querySelector(".tile-value").textContent'), '2 / 12');
  cli(['resume', '--run-dir', run, '--steps', '4']);
  await js('document.getElementById("refresh").click()');
  await waitFor(() => js('document.querySelector(".tile-value").textContent === "6 / 12"'), 'fresh checkpoint');
  assert.equal(await js('document.querySelectorAll(".fail").length'), 1);
  assert.equal(await js('document.querySelectorAll("line.change").length'), 1);
  results.checks.campaign_refresh = { before: 2, after: 6, failures: 1, constraint_changes: 1 };
  if (process.argv[3]) {
    const recordedPath = path.resolve(root, process.argv[3]);
    const recorded = JSON.parse(readFileSync(recordedPath, 'utf8'));
    await importFile(recordedPath, 'from file ' + path.basename(recordedPath));
    assert.equal(await js('document.querySelectorAll(".pt").length'), recorded.observations.length);
    assert.equal(await js('document.querySelectorAll(".fail").length'), recorded.failures.length);
    assert.equal(await js('document.querySelectorAll(".tile-value")[5].textContent'),
      '$' + Number(recorded.model_usage.estimated_committed_usd).toFixed(4));
    assert.ok(await js('document.querySelectorAll(".tile-note")[5].textContent.includes(' +
      JSON.stringify(recorded.model_usage.estimated_committed_usd) + ')'));
    assert.match(await js('document.querySelector(".evidence-time").textContent'), /not a live view/);
    results.checks.recorded_campaign = { file: path.basename(recordedPath),
      points: recorded.observations.length, failures: recorded.failures.length,
      model_requests: recorded.model_usage.request_attempts, status: recorded.campaign.status };
  }
  for (const width of [360, 390, 768, 1280]) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: width < 600 });
    await delay(180);
    assert.ok(await js('document.documentElement.scrollWidth <= innerWidth'), 'Horizontal overflow at ' + width);
    results.checks['width_' + width] = 'no horizontal page overflow';
    if (width === 360 || width === 1280) {
      const shot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
      writeFileSync(path.join(out, 'dashboard-' + width + '.png'), Buffer.from(shot.data, 'base64'));
    }
  }
  assert.deepEqual(errors, []);
  results.checks.uncaught_browser_exceptions = errors;
  results.finished_at_utc = new Date().toISOString();
  writeFileSync(path.join(out, 'browser-results.json'), JSON.stringify(results, null, 2) + '\n');
  console.log(JSON.stringify(results, null, 2));
} finally {
  if (ws) ws.close();
  for (const item of wsPending.values()) clearTimeout(item.timer);
  for (const child of children.reverse()) child.kill('SIGTERM');
}
