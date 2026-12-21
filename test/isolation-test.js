// Storage isolation test: Japan Ski Maps and Epic Ski Maps on ONE origin, as on GitHub Pages.
// Serves Japan's app/ (read-only clone) at /ski-tour-map/ and a copy of this app/ at /epic-ski-maps/ from one server,
// installs Japan, downloads its smallest area, snapshots everything on the origin, then in Epic: install, download two
// areas, delete one, ship a second build (service worker update), run Self-check, reload both apps, and compares
// Japan's snapshot. Japan's storage must match exactly and its Self-check must pass.
// Usage: JAPAN_APP=/path/to/ski-tour-map/app node test/isolation-test.js [outDir]
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

const ROOT = path.join(__dirname, '..');
const JAPAN_APP = process.env.JAPAN_APP || path.join(ROOT, '..', 'davidvincentadelaide-boop', 'ski-tour-map', 'app');
const OUT = process.argv[2] || path.join(__dirname, 'iso-out');
const SITE = path.join(OUT, 'site');
const PORT = 8781;
const ORIGIN = `http://127.0.0.1:${PORT}`;
const JAPAN_AREA = process.env.JAPAN_AREA || 'madarao-tangram';   // Japan's smallest area (about 85 MB)
const EPIC_KEEP = 'falls-creek', EPIC_DEL = 'twins';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const isJapanName = n => !n.startsWith('epic-') && !n.startsWith('epic:');

// ---------------------------------------------------------------- site: Japan as is, Epic as a copy we can re-version
function buildSite() {
  fs.rmSync(SITE, { recursive: true, force: true }); fs.mkdirSync(path.join(SITE, 'epic-ski-maps'), { recursive: true });
  fs.symlinkSync(path.resolve(JAPAN_APP), path.join(SITE, 'ski-tour-map'));
  const app = path.join(ROOT, 'app');
  for (const f of fs.readdirSync(app)) {
    const dst = path.join(SITE, 'epic-ski-maps', f);
    if (['sw.js', 'index.html', 'app.js', 'style.css'].includes(f)) fs.copyFileSync(path.join(app, f), dst);
    else fs.symlinkSync(path.join(app, f), dst);
  }
}
// The same edits build/bump-version.sh makes, on the served copy only.
function secondBuild() {
  const V = '20261221999999', d = path.join(SITE, 'epic-ski-maps');
  const ed = (f, fn) => fs.writeFileSync(path.join(d, f), fn(fs.readFileSync(path.join(d, f), 'utf8')));
  ed('sw.js', s => s.replace(/^const VERSION = 'epic-app-\d+';/m, `const VERSION = 'epic-app-${V}';`).replace(/^const ASSET_V = '\d+';/m, `const ASSET_V = '${V}';`));
  ed('index.html', s => s.replace(/(style\.css|app\.js)\?v=\d+/g, `$1?v=${V}`).replace(/^  var V = '\d+';/m, `  var V = '${V}';`));
  ed('style.css', s => s.replace(/--build: "\d+"/, `--build: "${V}"`));
  ed('app.js', s => s.replace(/^window.APP_BUILD = '\d+';/m, `window.APP_BUILD = '${V}';`));
  return 'epic-app-' + V;
}

// ---------------------------------------------------------------- snapshot of everything stored on the origin
// Cache Storage: names, entry counts and a hash of the entry URLs. IndexedDB: names, versions, record counts per store
// and a hash of the keys. localStorage: every key and value. Opens only databases that indexedDB.databases() lists.
async function snapshot(page) {
  return page.evaluate(async () => {
    const h = (arr) => { let x = 2166136261; for (const s of arr) for (let i = 0; i < s.length; i++) { x ^= s.charCodeAt(i); x = Math.imul(x, 16777619) >>> 0; } return x.toString(16); };
    const out = { caches: {}, idb: {}, ls: {} };
    for (const k of (await caches.keys()).sort()) { const ks = (await (await caches.open(k)).keys()).map(r => r.url).sort(); out.caches[k] = { entries: ks.length, hash: h(ks) }; }
    for (const d of (await indexedDB.databases()).sort((a, b) => a.name.localeCompare(b.name))) {
      const db = await new Promise((res, rej) => { const q = indexedDB.open(d.name); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
      const stores = {};
      for (const s of [...db.objectStoreNames].sort()) {
        const keys = await new Promise((res, rej) => { const q = db.transaction(s).objectStore(s).getAllKeys(); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
        stores[s] = { records: keys.length, hash: h(keys.map(k => JSON.stringify(k)).sort()) };
      }
      db.close(); out.idb[d.name] = { version: d.version, stores };
    }
    const lsKeys = []; for (let i = 0; i < localStorage.length; i++) lsKeys.push(localStorage.key(i));   // key order is not defined: sort
    for (const k of lsKeys.sort()) out.ls[k] = localStorage.getItem(k);
    return out;
  });
}
const japanPart = (s) => ({
  caches: Object.fromEntries(Object.entries(s.caches).filter(([k]) => isJapanName(k))),
  idb: Object.fromEntries(Object.entries(s.idb).filter(([k]) => isJapanName(k))),
  ls: Object.fromEntries(Object.entries(s.ls).filter(([k]) => isJapanName(k))),
});
const flat = (s) => {   // one row per item, for the before/after table
  const rows = {};
  for (const [k, v] of Object.entries(s.caches)) rows[`Cache Storage: ${k}`] = `${v.entries} entries (#${v.hash})`;
  for (const [k, v] of Object.entries(s.idb)) for (const [st, x] of Object.entries(v.stores)) rows[`IndexedDB: ${k} v${v.version} / ${st}`] = `${x.records} records (#${x.hash})`;
  for (const [k, v] of Object.entries(s.ls)) rows[`localStorage: ${k}`] = v.length > 60 ? `${v.slice(0, 57)}… (${v.length} chars)` : v;
  return rows;
};

async function openApp(page, url) {
  const pend = new Map(); const on = r => pend.set(r, r.url()), off = r => pend.delete(r);
  page.on('request', on); page.on('requestfinished', off); page.on('requestfailed', off);
  try { await page.goto(url, { timeout: 60000 }); }
  catch (e) { throw new Error(`${e.message}; still pending: ${[...pend.values()].slice(0, 15).join(', ')}`); }
  finally { page.off('request', on); page.off('requestfinished', off); page.off('requestfailed', off); }
  await page.waitForFunction(() => window.__map && window.__map.loaded(), null, { timeout: 60000 });
  if (await page.isVisible('#intro-ok')) await page.click('#intro-ok');
  await page.evaluate(() => navigator.serviceWorker.ready);
  await sleep(1500);
}
async function download(page, id) {
  await page.click('#btn-storage');
  await page.waitForSelector(`.area[data-id="${id}"]`);
  await page.click(`.area[data-id="${id}"] [data-act=go]`);
  const t0 = Date.now(); let last = '';
  for (;;) {
    await sleep(3000);
    const s = await page.textContent(`.area[data-id="${id}"] .state`);
    if (s !== last) { console.log('   ', new Date().toISOString().slice(11, 19), id, s); last = s; }
    if (/Fully stored/.test(s)) break;
    if (/MISSING/.test(s) && !(await page.isVisible('#st-stop'))) await page.click(`.area[data-id="${id}"] [data-act=go]`);
    if (Date.now() - t0 > 60 * 60e3) throw new Error('download timeout ' + id);
  }
  await page.click('[data-close=storage]');
}
async function selfCheck(page) {
  await page.click('#btn-storage');
  await page.click('#st-selfcheck');
  await page.waitForFunction(() => /Checked \d/.test(document.getElementById('sc-out').textContent), null, { timeout: 15 * 60e3 });
  const r = await page.evaluate(() => ({ text: document.getElementById('sc-out').innerText,
    bad: [...document.querySelectorAll('#sc-out li.bad')].map(li => li.innerText) }));
  await page.click('[data-close=storage]');
  return r;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true }); buildSite();
  const server = spawn('python3', ['-m', 'http.server', String(PORT), '--bind', '127.0.0.1'], { cwd: SITE, stdio: 'ignore' });
  await sleep(1000);
  const report = { steps: [] }; const step = (s) => { console.log(s); report.steps.push(s); };
  try {
    const args = process.env.HTTPS_PROXY ? ['--proxy-server=' + process.env.HTTPS_PROXY, '--proxy-bypass-list=127.0.0.1'] : [];
    const browser = await chromium.launch({ args });
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const errs = []; const watch = (p, tag) => p.on('pageerror', e => errs.push(`${tag}: ${e.message}`));

    // ---- 1. Japan: install, download the smallest area, reload, snapshot
    const jp = await ctx.newPage(); jp.on('dialog', d => d.accept()); watch(jp, 'japan');
    await openApp(jp, `${ORIGIN}/ski-tour-map/`);
    step(`Japan installed: service worker ${await jp.evaluate(() => navigator.serviceWorker.controller?.scriptURL || (navigator.serviceWorker.getRegistration('./').then(r => r && r.active && r.active.scriptURL)))}`);
    await download(jp, JAPAN_AREA); step(`Japan: downloaded ${JAPAN_AREA}`);
    await openApp(jp, `${ORIGIN}/ski-tour-map/`);
    const before = await snapshot(jp); step('Snapshot BEFORE taken');
    const jpSelfBefore = await selfCheck(jp); step(`Japan Self-check before: ${jpSelfBefore.bad.length ? 'FAIL ' + jpSelfBefore.bad.join(' | ') : 'pass'}`);
    const beforeAfterSelf = await snapshot(jp);   // Japan's own Self-check should not change storage either

    // ---- 2. Epic: install, download two areas, delete one, second build, Self-check
    const ep = await ctx.newPage(); ep.on('dialog', d => d.accept()); watch(ep, 'epic');
    await openApp(ep, `${ORIGIN}/epic-ski-maps/`);
    const reg1 = await ep.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration('./'); return { scope: r.scope, script: r.active.scriptURL }; });
    step(`Epic installed: scope ${reg1.scope}, worker ${reg1.script}`);
    await download(ep, EPIC_KEEP); step(`Epic: downloaded ${EPIC_KEEP}`);
    await download(ep, EPIC_DEL); step(`Epic: downloaded ${EPIC_DEL}`);
    await ep.click('#btn-storage'); await ep.click(`.area[data-id="${EPIC_DEL}"] [data-act=del]`);
    await ep.waitForFunction((id) => !/Fully stored/.test(document.querySelector(`.area[data-id="${id}"] .state`).textContent), EPIC_DEL, { timeout: 120000 });
    step(`Epic: deleted ${EPIC_DEL} (${await ep.textContent(`.area[data-id="${EPIC_DEL}"] .state`)})`); await ep.click('[data-close=storage]');
    const v2 = secondBuild(); step(`Second Epic build served: ${v2}`);
    await ep.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration('./'); await r.update(); });
    // (waitForFunction can't take an async check: its promise always counts as true. Poll from here instead.)
    const shells = () => ep.evaluate(async () => (await caches.keys()).filter(k => k.startsWith('epic-app-')));
    for (let i = 0; ; i++) { const k = await shells(); if (k.length === 1 && k[0] === v2) break; if (i > 120) throw new Error('service worker update not applied: ' + k); await sleep(500); }
    await openApp(ep, `${ORIGIN}/epic-ski-maps/`);
    { const k = await shells(); if (k.length !== 1 || k[0] !== v2) throw new Error('after reload, shells: ' + k); }
    step(`Epic service worker updated: ${await ep.evaluate(async () => (await caches.keys()).filter(k => k.startsWith('epic-app-')).join(', '))}`);
    const epSelf = await selfCheck(ep); step(`Epic Self-check: ${epSelf.bad.length ? 'FAIL ' + epSelf.bad.join(' | ') : 'pass'}`);
    const epicSnap = await snapshot(ep);

    // ---- 3. reload both, snapshot, Japan Self-check
    await openApp(ep, `${ORIGIN}/epic-ski-maps/`);
    await openApp(jp, `${ORIGIN}/ski-tour-map/`);
    const after = await snapshot(jp); step('Snapshot AFTER taken (both apps reloaded)');
    const jpSelf = await selfCheck(jp); step(`Japan Self-check after: ${jpSelf.bad.length ? 'FAIL ' + jpSelf.bad.join(' | ') : 'pass'}`);
    const afterSelf = await snapshot(jp);

    // ---- compare
    const B = flat(japanPart(before)), A = flat(japanPart(after)), A2 = flat(japanPart(afterSelf));
    const keys = [...new Set([...Object.keys(B), ...Object.keys(A)])].sort();
    const rows = keys.map(k => ({ item: k, before: B[k] ?? '(absent)', after: A[k] ?? '(absent)', same: B[k] === A[k] && A[k] === A2[k] }));
    const japanSame = rows.every(r => r.same) && JSON.stringify(japanPart(before)) === JSON.stringify(japanPart(after));
    const epicNames = { caches: Object.keys(epicSnap.caches).filter(k => !isJapanName(k)), idb: Object.keys(epicSnap.idb).filter(k => !isJapanName(k)), ls: Object.keys(epicSnap.ls).filter(k => !isJapanName(k)) };
    const strayNames = [...Object.keys(after.caches), ...Object.keys(after.idb)].filter(k => isJapanName(k) && !(k in before.caches) && !(k in before.idb));
    const pass = japanSame && !jpSelf.bad.length && !jpSelfBefore.bad.length && !epSelf.bad.length && !strayNames.length;
    Object.assign(report, { pass, japanSame, japanSelfCheck: jpSelf, japanSelfCheckBefore: jpSelfBefore, epicSelfCheck: epSelf, epicNames, strayNames, rows,
      beforeSelfChangedStorage: JSON.stringify(japanPart(before)) !== JSON.stringify(japanPart(beforeAfterSelf)), pageErrors: errs, before, after });
    const md = ['| Japan storage item | Before | After | Same |', '|---|---|---|---|',
      ...rows.map(r => `| ${r.item} | ${r.before} | ${r.after} | ${r.same ? 'yes' : '**NO**'} |`)].join('\n');
    fs.writeFileSync(path.join(OUT, 'isolation-table.md'), md + '\n');
    fs.writeFileSync(path.join(OUT, 'isolation-results.json'), JSON.stringify(report, null, 2));
    console.log(md); console.log('Epic names:', JSON.stringify(epicNames)); console.log(pass ? 'ISOLATION PASS' : 'ISOLATION FAIL');
    if (!pass) process.exitCode = 1;
    await browser.close();
  } finally { server.kill(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
