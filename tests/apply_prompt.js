'use strict';
// Runs the "Did you apply?" part of dashboard/app.js against stand-in page elements.
// tests/test_apply_prompt.py starts it; `node tests/apply_prompt.js` works too.

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const app = fs.readFileSync(path.join(__dirname, '..', 'dashboard', 'app.js'), 'utf8');
function between(start, end) {
  const from = app.indexOf(start), to = app.indexOf(end, from);
  assert.ok(from >= 0 && to > from, `dashboard/app.js no longer has "${start}" before "${end}"`);
  return app.slice(from, to);
}
const code = between('async function busy(', 'function showView(')
  + between('// "Did you apply?"', 'const resetDetailRemove');

const KEY = 'sponsorscan-pending-applications';
const job = n => ({job_key: `job:${n}`, title: `Role ${n}`, company: `Company ${n}`, description: 'x'.repeat(5000)});
const settled = () => new Promise(resolve => setImmediate(resolve));

function memoryStorage() {
  const data = new Map();
  return {getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value),
    removeItem: key => data.delete(key)};
}

// One load of the page. Pass the same storage and server again to reload it.
function load({storage = memoryStorage(), server = {records: [], fail: false}, loaded = true} = {}) {
  const elements = new Map();
  const $ = selector => {
    if (!elements.has(selector)) {
      const element = Object.assign(new EventTarget(), {hidden: selector === '#apply-prompt', textContent: '',
        disabled: false, open: false, focus() { page.focused = selector; }});
      element.close = () => { element.open = false; };
      elements.set(selector, element);
    }
    return elements.get(selector);
  };
  const page = {$, storage, server, sent: [], notices: [], focused: null};
  const window = new EventTarget();
  const document = Object.assign(new EventTarget(), {visibilityState: 'visible',
    querySelector: () => ($('#job-dialog').open ? $('#job-dialog') : null)});
  const api = async (url, data) => {
    page.sent.push(data);
    if (server.fail) throw new Error('The local server is not responding.');
    const old = server.records.find(item => item.job_key === data.job_key);
    if (data.unless_applied && old && old.status !== 'saved') return {ok: true, saved: false};
    server.records = [...server.records.filter(item => item !== old), data];
    return {ok: true, saved: true};
  };
  const inner = new Function('$', 'window', 'document', 'sessionStorage', 'api', 'page', `'use strict';
    let applications = [], recordsLoaded = false, selectedJob = null;
    const notice = message => page.notices.push(message), success = notice, paintTile = () => {};
    async function loadApplications() { applications = page.server.records; askApplied(); }
    ${code}
    return {onOpen, rememberApply, loadApplications, select: job => { selectedJob = job; },
      finishLoading: () => { applications = page.server.records; recordsLoaded = true; askApplied(); }};`)($, window, document, storage, api, page);
  const fire = (target, type, extra = {}) => target.dispatchEvent(Object.assign(new Event(type), extra));
  Object.assign(page, inner, {
    fire,
    open(item, type = 'click', button = 0) {
      const link = new EventTarget();
      inner.onOpen(link, () => inner.rememberApply(item)); fire(link, type, {button});
    },
    leave: () => fire(window, 'blur'),
    back: () => fire(window, 'focus'),
    async click(selector, detail = 1) { fire($(selector), 'click', {detail}); await settled(); },
    press: key => fire(document, 'keydown', {key}),
    asking: () => ($('#apply-prompt').hidden ? null : $('#apply-prompt-title').textContent),
    stored: () => JSON.parse(storage.getItem(KEY)),
  });
  if (loaded) inner.finishLoading(); // the page asks once its records arrive
  return page;
}
const visit = page => { page.leave(); page.back(); };
const about = n => `Did you apply at Company ${n}?`;

test('Yes saves the job once and leaves nothing stored', async () => {
  const page = load();
  page.open(job(1)); assert.equal(page.asking(), null);
  visit(page); assert.equal(page.asking(), about(1));
  await page.click('#apply-yes');
  assert.deepEqual(page.sent, [{job_key: 'job:1', status: 'applied', unless_applied: true}]); // no notes, so the server keeps its own
  assert.equal(page.asking(), null);
  assert.equal(page.storage.getItem(KEY), null);
  page.open(job(1)); visit(page); assert.equal(page.asking(), null);
});

test('Not yet and Escape save nothing and leave nothing stored', async () => {
  const page = load();
  page.open(job(1)); visit(page); await page.click('#apply-no');
  page.open(job(2)); visit(page); assert.equal(page.asking(), about(2));
  page.press('Escape');
  assert.deepEqual(page.sent, []);
  assert.equal(page.storage.getItem(KEY), null);
  visit(page); assert.equal(page.asking(), null);
});

test('a middle click prompts and a right click does not', () => {
  const page = load();
  page.open(job(1), 'auxclick', 2); visit(page); assert.equal(page.asking(), null);
  page.open(job(1), 'auxclick', 1); visit(page); assert.equal(page.asking(), about(1));
});

test('a middle click in the job details closes them and prompts', () => {
  const page = load();
  page.select(job(1)); page.$('#job-dialog').open = true;
  page.fire(page.$('#open-posting'), 'auxclick', {button: 1});
  assert.equal(page.$('#job-dialog').open, false);
  visit(page); assert.equal(page.asking(), about(1));
});

test('several postings are asked about in order, each once', async () => {
  const page = load();
  page.open(job(1)); page.open(job(2), 'auxclick', 1); page.open(job(1)); visit(page);
  assert.equal(page.asking(), about(1)); assert.equal(page.focused, '#apply-yes');
  await page.click('#apply-no');
  assert.equal(page.asking(), about(2)); assert.equal(page.focused, '#apply-prompt');
  assert.equal(page.stored().length, 1); // the answered one is already gone
  await page.click('#apply-yes');
  assert.equal(page.asking(), null); assert.deepEqual(page.sent.map(item => item.job_key), ['job:2']);
});

test('a double click answers for one job only', async () => {
  const page = load();
  page.open(job(1)); page.open(job(2)); visit(page);
  await page.click('#apply-yes', 1); await page.click('#apply-yes', 2);
  assert.equal(page.sent.length, 1); assert.equal(page.asking(), about(2));
});

test('the prompt survives a reload before and after it shows', () => {
  let page = load(); page.open(job(1));
  page = load(page); assert.equal(page.asking(), null);
  visit(page); assert.equal(page.asking(), about(1));
  page = load(page); assert.equal(page.asking(), about(1));
});

test('nothing is asked until the saved applications have loaded', () => {
  let page = load(); page.open(job(1)); page.leave();
  page = load({storage: page.storage, server: {records: [{job_key: 'job:1', status: 'interview'}]}, loaded: false});
  page.back(); assert.equal(page.asking(), null);
  page.finishLoading(); assert.equal(page.asking(), null);
  assert.equal(page.storage.getItem(KEY), null);
});

test('a status set elsewhere answers the prompt', async () => {
  const page = load(); page.open(job(1)); visit(page);
  page.server.records = [{job_key: 'job:1', status: 'interview'}];
  await page.loadApplications();
  assert.equal(page.asking(), null); assert.equal(page.storage.getItem(KEY), null);
});

test('Yes leaves a job that another tab moved on', async () => {
  const page = load(); page.open(job(1)); visit(page);
  page.server.records = [{job_key: 'job:1', status: 'interview'}]; // this tab has not refreshed
  await page.click('#apply-yes');
  assert.equal(page.server.records[0].status, 'interview');
  assert.match(page.notices[0], /left as it was/);
  assert.equal(page.asking(), null); assert.equal(page.storage.getItem(KEY), null);
});

test('the prompt waits for an open dialog', async () => {
  const page = load(); page.open(job(1)); page.$('#job-dialog').open = true;
  visit(page); assert.equal(page.asking(), null);
  page.$('#job-dialog').open = false; await page.loadApplications();
  assert.equal(page.asking(), about(1));
});

test('only the newest 20 unanswered postings are kept, without their descriptions', () => {
  const page = load();
  for (let n = 1; n <= 500; n++) page.open(job(n));
  assert.equal(page.stored().length, 20);
  assert.ok(page.storage.getItem(KEY).length < 4000);
  visit(page); assert.equal(page.asking(), about(481));
});

test('a failed save keeps the prompt, so it can be tried again', async () => {
  const page = load(); page.open(job(1)); visit(page);
  page.server.fail = true; await page.click('#apply-yes');
  assert.equal(page.asking(), about(1)); assert.equal(page.stored().length, 1);
  assert.deepEqual(page.notices, ['The local server is not responding.']);
  page.server.fail = false; await page.click('#apply-yes');
  assert.equal(page.asking(), null); assert.equal(page.storage.getItem(KEY), null);
});

test('a damaged stored list is cleared', () => {
  for (const value of ['{bad', 'null', '{"a":1}', '[null,{},{"job":null}]']) {
    const storage = memoryStorage(); storage.setItem(KEY, value);
    const page = load({storage});
    assert.equal(storage.getItem(KEY), null);
    page.open(job(1)); visit(page); assert.equal(page.asking(), about(1));
  }
});

test('the prompt works when the browser blocks or fills storage', async () => {
  const refuse = () => { throw new Error('QuotaExceededError'); };
  const page = load({storage: {getItem: refuse, setItem: refuse, removeItem: refuse}});
  page.open(job(1)); page.open(job(2)); visit(page);
  await page.click('#apply-yes'); assert.equal(page.asking(), about(2));
  await page.click('#apply-no'); assert.equal(page.asking(), null);
});
