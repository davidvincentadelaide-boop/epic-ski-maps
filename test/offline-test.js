// End-to-end offline test in headless Chromium (Playwright), adapted from Japan Ski Maps' test.
// 1. Serves app/ at /epic-ski-maps/ (as on GitHub Pages) and downloads areas through the app's own storage panel
//    (NSW Imagery tiles for Perisher come from maps.six.nsw.gov.au; everything else is this app's own files).
// 2. Stops the server AND switches the browser offline, reloads, and for each resort takes Satellite, Terrain and Blend
//    at z15 and z17 from stored tiles, counting failed tile loads and blank or grey map cells; checks contours,
//    lifts and runs from storage, that the GPS dot moves, and that the storage panel reports the areas as fully stored.
// Usage: node test/offline-test.js [outDir] [areaIds comma-separated]
const { chromium } = require('playwright');
const { spawn, execFileSync } = require('child_process');
const path = require('path');
const fs = require('fs');

const OUT = process.argv[2] || path.join(__dirname, 'out');
const AREAS = (process.argv[3] || 'hotham,falls-creek,perisher').split(',');
const PORT = 8765;
const BASEURL = `http://127.0.0.1:${PORT}/epic-ski-maps/`;
// One point per resort, at a backcountry spot pin (app/data/guide.json), inside its download area.
const VIEWS = {
  hotham: { lat: -36.994753, lon: 147.119145, name: 'Mount Hotham, H01 pin' },
  'falls-creek': { lat: -36.874727, lon: 147.243353, name: 'Falls Creek, F01 pin (Mt McKay)' },
  perisher: { lat: -36.398201, lon: 148.381227, name: 'Perisher, P02 pin (Mt Perisher)' },
};
const NSW = 'maps.six.nsw.gov.au';
fs.mkdirSync(OUT, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
function serve() {
  const site = path.join(OUT, 'site'); fs.rmSync(site, { recursive: true, force: true }); fs.mkdirSync(site, { recursive: true });
  fs.symlinkSync(path.join(__dirname, '..', 'app'), path.join(site, 'epic-ski-maps'));
  return spawn('python3', ['-m', 'http.server', String(PORT), '--bind', '127.0.0.1'], { cwd: site, stdio: 'ignore' });
}
const isTileUrl = u => u.includes(NSW) || /\/data\/(contours|dem|hillshade|s2photo|overview)\//.test(u);

let server;
(async () => {
  server = serve(); await sleep(1000);
  const args = process.env.HTTPS_PROXY ? ['--proxy-server=' + process.env.HTTPS_PROXY, '--proxy-bypass-list=127.0.0.1'] : [];
  const browser = await chromium.launch({ args });
  const first = VIEWS[AREAS[0]];
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2,
    geolocation: { latitude: first.lat, longitude: first.lon, accuracy: 6 }, permissions: ['geolocation'],
  });
  const page = await ctx.newPage();
  let log = []; const onlineLog = [];   // console errors while online (downloading) and after going offline
  page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) log.push(m.text()); });
  page.on('pageerror', e => log.push('pageerror: ' + e.message));
  await page.goto(BASEURL);
  await page.waitForFunction(() => window.__map && window.__map.loaded());
  await page.screenshot({ path: path.join(OUT, '00-first-screen.png') });
  if (await page.isVisible('#intro-ok')) await page.click('#intro-ok');   // the safety screen shows once a day
  await page.evaluate(() => navigator.serviceWorker.ready);

  // ---- download the areas via the UI
  const t0 = Date.now();
  await page.click('#btn-storage');
  for (const AREA of AREAS) {
    await page.waitForSelector(`.area[data-id="${AREA}"]`);
    await page.click(`.area[data-id="${AREA}"] [data-act=go]`);
    let last = '';
    for (;;) {
      await sleep(4000);
      const s = await page.textContent(`.area[data-id="${AREA}"] .state`);
      if (s !== last) { console.log(new Date().toISOString().slice(11, 19), AREA, s); last = s; }
      if (/Fully stored/.test(s)) break;
      if (/MISSING/.test(s) && !(await page.isVisible('#st-stop'))) { console.log('Download ended with missing tiles, retrying'); await page.click(`.area[data-id="${AREA}"] [data-act=go]`); }
      if (Date.now() - t0 > 90 * 60e3) throw new Error('download timeout');
    }
  }
  console.log(`download took ${((Date.now() - t0) / 60e3).toFixed(1)} min`);
  const usage = await page.evaluate(async () => (await navigator.storage.estimate()).usage);
  const bundles = await page.evaluate(async () => { const blocks = (await storedBlocks(true)).size;
    const db = await new Promise(r => { const q = indexedDB.open('epic-tiles'); q.onsuccess = () => r(q.result); });
    const { tiles, bytes } = await new Promise(r => { let tiles = 0, bytes = 0; const c = db.transaction('tiles').objectStore('tiles').openCursor();
      c.onsuccess = () => { const cur = c.result; if (!cur) return r({ tiles, bytes }); tiles++; bytes += cur.value.byteLength; cur.continue(); }; });
    db.close(); return { blocks, tiles, mb: +(bytes / 1e6).toFixed(1) }; });
  console.log('storage usage', (usage / 1e6).toFixed(1), 'MB; tile store', JSON.stringify(bundles));
  await page.click('[data-close=storage]');

  // ---- stale OSM copy (stored by an older build) must be replaced on the next online load
  const osmRefresh = await page.evaluate(async () => {
    const t = await caches.open('epic-files-v1');
    const keys = []; for (const a of MANIFEST.areas) for (const f of a.files || []) if (f.startsWith('data/osm/') && await t.match(BASE + f)) keys.push(BASE + f);
    for (const u of keys) await t.put(u, new Response('{"type":"FeatureCollection","features":[]}', { headers: { 'Content-Type': 'application/geo+json' } }));
    for (const u of keys) await fetch(u);
    let refreshed = 0; for (const u of keys) { const r = await t.match(u); if ((await r.json()).features.length) refreshed++; }
    return { stored: keys.length, refreshed };
  });

  // ---- go fully offline: stop the web server and cut the browser's network
  server.kill(); await sleep(500);
  await ctx.setOffline(true);
  onlineLog.push(...log); log.length = 0;
  const failed = [];
  page.on('response', r => { if (isTileUrl(r.url()) && r.status() >= 500) failed.push(r.status() + ' ' + r.url()); });
  page.on('requestfailed', r => { if (isTileUrl(r.url())) failed.push('FAILED ' + r.url()); });
  await page.reload();
  await page.waitForFunction(() => window.__map && window.__map.loaded(), null, { timeout: 30000 });
  if (await page.isVisible('#intro-ok')) await page.click('#intro-ok');
  const osm = await page.evaluate(async () => {
    const got = []; for (const a of MANIFEST.areas) if ((await storedRecord(a.id)).downloaded) got.push(a);
    const files = got.flatMap(a => a.files || []).filter(f => f.startsWith('data/osm/'));
    const out = { files: files.length, loaded: 0, lifts: 0, runs: 0, skiAreas: 0 };
    for (const f of files) { const r = await fetch(f).catch(() => null);
      if (r && r.ok) { out.loaded++; for (const x of (await r.json()).features) { const k = x.properties.kind; if (k === 'lift') out.lifts++; else if (k === 'run') out.runs++; else if (k === 'ski_area') out.skiAreas++; } } }
    return out;
  });
  // Spot zones on, so the screenshots show them.
  await page.evaluate(() => { if (!document.getElementById('btn-guide').classList.contains('on')) document.getElementById('btn-guide').click(); });

  const results = {}; const shots = [];
  for (const AREA of AREAS) {
    const V = VIEWS[AREA];
    for (const mode of ['satellite', 'terrain', 'blend']) {
      await page.evaluate((m) => document.querySelector(`#layerseg [data-layer=${m}]`).click(), mode);
      for (const z of [15, 17]) {
        failed.length = 0;
        await page.evaluate(({ lon, lat, z }) => window.__map.jumpTo({ center: [lon, lat], zoom: z }), { ...V, z });
        await page.waitForFunction(() => window.__map.loaded() && window.__map.areTilesLoaded(), null, { timeout: 30000 }).catch(() => {});
        await sleep(1200);
        const r = await page.evaluate(() => {
          const m = window.__map;
          const c = m.queryRenderedFeatures({ layers: ['contour-minor', 'contour-index'] });
          return { contourFeatures: c.length, labels: m.queryRenderedFeatures({ layers: ['contour-label'] }).length };
        });
        const shot = `${AREA}-${mode}-z${z}.png`;
        await page.screenshot({ path: path.join(OUT, shot) }); shots.push(shot);
        results[`${AREA} ${mode}@z${z}`] = { ...r, failedTiles: failed.length, failedSample: failed.slice(0, 3), screenshot: shot };
      }
    }
  }
  // Blank or grey cells: the map area of each screenshot is cut into 48 px cells; a cell that is one flat colour
  // (the map background, or plain grey) is a missing tile. Checked in Python (PIL) to keep this file dependency-free.
  const blank = JSON.parse(execFileSync('python3', [path.join(__dirname, 'blank_cells.py'), OUT, ...shots]).toString());
  for (const [k, v] of Object.entries(results)) Object.assign(v, blank[v.screenshot]);

  // ---- GPS movement while offline
  const before = await page.textContent('#ro-pos');
  await ctx.setGeolocation({ latitude: first.lat - 0.004, longitude: first.lon + 0.006, accuracy: 9 });
  await sleep(2500);
  const after = await page.textContent('#ro-pos');
  const alt = await page.textContent('#ro-map');
  await page.click('#btn-centre'); await sleep(1500);
  await page.screenshot({ path: path.join(OUT, 'gps-moved.png') });
  // ---- storage panel offline
  await page.click('#btn-storage');
  await page.click('#st-verify'); await sleep(4000);
  const states = {}; for (const AREA of AREAS) states[AREA] = await page.textContent(`.area[data-id="${AREA}"] .state`);
  await page.screenshot({ path: path.join(OUT, 'storage-panel.png') });
  // Satellite shows the photo only (no contours); Terrain and Blend must draw contours.
  const pass = Object.entries(results).every(([k, r]) => !r.failedTiles && !r.blankCells && (/satellite/.test(k) || r.contourFeatures > 0)) &&
    Object.values(states).every(s => /Fully stored/.test(s)) && before !== after && osm.loaded === osm.files && osm.lifts > 0 && !log.length;
  const summary = { pass, areas: AREAS, results, gps: { before, after, markerMoved: before !== after, mapElevation: alt }, osmRefresh, osmOffline: osm,
    storage: { usageMB: +(usage / 1e6).toFixed(1), ...bundles }, storageStates: states, consoleErrors: log.slice(0, 20), consoleErrorsWhileOnline: onlineLog.slice(0, 20) };
  fs.writeFileSync(path.join(OUT, 'results.json'), JSON.stringify(summary, null, 2));
  console.log(JSON.stringify(summary, null, 2));
  console.log(pass ? 'OFFLINE TEST PASS' : 'OFFLINE TEST FAIL');
  if (!pass) process.exitCode = 1;
  await browser.close();
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => { try { server.kill(); } catch (e) {} });
