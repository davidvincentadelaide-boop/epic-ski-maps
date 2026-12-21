/* Epic Ski Maps service worker: app shell precache + offline tile serving from the tile store.
   STORAGE ISOLATION. This app shares its web address (origin) with Japan Ski Maps (/ski-tour-map/), so it shares Cache
   Storage, IndexedDB and localStorage with it. Every name this app creates starts with 'epic-' (caches, databases) or
   'epic:' (localStorage keys), and every delete below is limited to names with the 'epic-app-' prefix. Never add a broad
   delete (caches.keys() then delete outside the prefix, localStorage.clear(), indexedDB.databases() then delete).
   Japan Ski Maps uses 'shell-*', 'files-v2', 'tiles-v1', 'skimap', 'skimap-tiles2', 'skimap-tiles': never touch them. */
const VERSION = 'epic-app-20261221000000';
const ASSET_V = '20261221000000';  // same value as the ?v= on style.css and app.js in index.html
const APP_PREFIX = 'epic-app-';
const FILE_CACHE = 'epic-files-v1';
const TILE_DB = 'epic-tiles';
const SHELL = [
  './', 'index.html', `app.js?v=${ASSET_V}`, `style.css?v=${ASSET_V}`, 'manifest.webmanifest',
  'vendor/maplibre-gl.js', 'vendor/maplibre-gl.css',
  'fonts/Noto Sans Regular/0-255.pbf',
  'data/areas.json', 'data/trailmaps.json', 'data/resorts.geojson', 'data/guide.json', 'data/declination.json', 'guide.html',
  'icons/epic-icon-192.png', 'icons/epic-icon-512.png', 'icons/epic-apple-touch-icon.png', 'icons/epic-maskable-192.png', 'icons/epic-maskable-512.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL.map(u => new Request(u, { cache: 'reload' })))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  // Only this app's own older shells: names starting 'epic-app-'. Nothing else on this origin is ever deleted here.
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith(APP_PREFIX) && k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

/* Map tiles: NSW Spatial Services aerial photo (Perisher) from maps.six.nsw.gov.au, and this app's own tiles under
   data/ (contours, elevation, shaded relief, Sentinel-2 photo for Victoria). */
const NSW_HOST = 'maps.six.nsw.gov.au';
const OWN = /\/data\/(contours|dem|hillshade|s2photo)\/(\d+)\/(\d+)\/(\d+)\.\w+$/;
const isTile = (u) => (u.hostname === NSW_HOST && u.pathname.includes('/NSW_Imagery/MapServer/tile/')) ||
  (u.origin === self.location.origin && (OWN.test(u.pathname) || u.pathname.includes('/data/trailmaps/') || u.pathname.includes('/data/overview/')));

// Weak mountain signal can leave a request hanging for a minute. Give the network a few seconds, then use storage.
const withTimeout = (p, ms) => Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), ms))]);

/* Tiles are stored one record per tile, bytes as an ArrayBuffer (IndexedDB database 'epic-tiles', store 'tiles', key
   'layer/z/x/y'; an empty buffer = the source has no tile there, served as 404). Same layout as Japan Ski Maps'
   17 Dec 2026 store, under this app's own name. */
function tileOf(u) {
  let m = u.hostname === NSW_HOST && /\/NSW_Imagery\/MapServer\/tile\/(\d+)\/(\d+)\/(\d+)/.exec(u.pathname);
  if (m) return { layer: 'nswphoto', z: +m[1], x: +m[3], y: +m[2] };
  m = OWN.exec(u.pathname);
  return m ? { layer: m[1], z: +m[2], x: +m[3], y: +m[4] } : null;
}
const TYPES = { jpg: 'image/jpeg', png: 'image/png', pbf: 'application/x-protobuf' };
let dbp = null;
const openDb = () => dbp || (dbp = new Promise((res, rej) => {
  const r = indexedDB.open(TILE_DB, 1);
  r.onupgradeneeded = () => { const db = r.result; db.createObjectStore('tiles'); db.createObjectStore('done', { keyPath: 'id' }); };   // same in app.js
  r.onsuccess = () => { const db = r.result; db.onversionchange = () => { db.close(); dbp = null; }; res(db); };
  r.onerror = () => { dbp = null; rej(r.error); };
}));
const dbReq = async (store, fn) => { const db = await openDb();
  return new Promise((res, rej) => { const q = fn(db.transaction(store).objectStore(store)); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); }); };
const empty404 = () => new Response('', { status: 404, headers: { 'x-empty': '1' } });
const typeOf = (t, url) => t.layer === 'nswphoto' ? 'image/jpeg' : (TYPES[url.pathname.split('.').pop()] || 'application/octet-stream');
async function fromTiles(t, url) {
  const v = await dbReq('tiles', s => s.get(`${t.layer}/${t.z}/${t.x}/${t.y}`));
  if (!(v instanceof ArrayBuffer)) return null;
  if (!v.byteLength) return empty404();
  return new Response(v, { headers: { 'Content-Type': typeOf(t, url) } });
}
async function stored(req, url) {
  const t = tileOf(url);
  if (t) { try { const r = await fromTiles(t, url); if (r) return r; } catch (e) {} }
  try { const r = await (await caches.open(FILE_CACHE)).match(req.url); if (r) return r; } catch (e) {}
  return undefined;
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  if (isTile(url)) {
    // The app's own downloads (cache 'no-store') go to the network: a damaged stored copy must not be stored again.
    if (req.cache === 'no-store') return;
    e.respondWith((async () => {
      const look = stored(req, url);
      // Online, a storage lookup that hangs (a busy store) mustn't leave the map blank: use the network.
      let hit = await (self.navigator.onLine ? Promise.race([look, new Promise(r => setTimeout(() => r('slow'), 2500))]) : look);
      if (hit === 'slow') { try { return await withTimeout(fetch(req), 20000); } catch (err) { hit = await look; } }
      if (hit) {
        if (hit.headers.get('x-empty') === '1') return new Response('', { status: 404, headers: { 'x-empty': '1' } });
        return hit;
      }
      try { return await withTimeout(fetch(req), 20000); }
      catch (err) { return new Response('', { status: 504, statusText: 'offline, tile not stored' }); }
    })());
    return;
  }

  // OSM lifts, runs and ski-area outlines: stored with each area in the file store. Network first, so a new build's
  // data replaces the stored copy; offline, serve the stored copy.
  if (url.origin === self.location.origin && url.pathname.includes('/data/osm/')) {
    e.respondWith((async () => {
      const f = await caches.open(FILE_CACHE);
      const have = async () => f.match(req.url, { ignoreSearch: true });
      try {
        const r = await withTimeout(fetch(req, { cache: 'no-cache' }), 4000);
        if (r.ok && await have()) await f.put(req.url, r.clone());
        return r;
      } catch (err) { return (await have()) || (await caches.match(req, { ignoreSearch: true, cacheName: VERSION })) || new Response('', { status: 504 }); }
    })());
    return;
  }

  if (url.origin === self.location.origin) {
    e.respondWith((async () => {
      if (req.mode === 'navigate') {
        // Network first for the page so updates arrive; fall back to the stored shell offline.
        try { const r = await withTimeout(fetch(req), 3000); return r; } catch (err) { const c = await caches.open(VERSION); return (await c.match(req, { ignoreSearch: true })) || (await c.match('index.html')) || (await c.match('./')); }
      }
      const cOpen = caches.open(VERSION);
      // Exact match only, so a new page never gets an old style.css or app.js; offline, fall back to any stored copy.
      const look = cOpen.then(c => c.match(req)).catch(() => undefined);
      const hit = await (self.navigator.onLine ? Promise.race([look, new Promise(r => setTimeout(() => r('slow'), 1500))]) : look);
      if (hit === 'slow') { try { const r = await withTimeout(fetch(req), 20000); if (r.ok) return r; } catch (err) {} const h2 = await look; if (h2) return h2; }
      else if (hit) return hit;
      try { return await withTimeout(fetch(req), 20000); } catch (err) { return (await (await cOpen).match(req, { ignoreSearch: true })) || new Response('', { status: 504 }); }
    })());
  }
});
