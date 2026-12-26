# Epic Ski Maps: Mount Hotham, Falls Creek and Perisher (offline)

An offline backcountry map for the Australian Alps, installed on an iPhone Home Screen. It covers Mount Hotham (with
Razorback, Feathertop and The Twins), Falls Creek and Perisher. It is built from Japan Ski Maps
(`davidvincentadelaide-boop/ski-tour-map`) as a fresh copy, not a fork, and keeps that app's 17 Dec 2026 tile store,
seam fix and iOS white-screen designs. The two apps live on the same web address (`davidvincentadelaide-boop.github.io`)
and keep their stored data strictly apart: see [Storage names](#storage-names-isolation-from-japan-ski-maps).

**This is a map, not a safety tool.** It shows no avalanche ratings, snowpack, hazard or route advice. Before heading
out, read the [Mountain Safety Collective backcountry conditions report](https://mountainsafetycollective.org/backcountry-conditions-reports).
In an emergency call **000** first.

Live address (once the repository is pushed and Pages is on): https://davidvincentadelaide-boop.github.io/epic-ski-maps/

## What's in the repo

| Path | What it is |
|---|---|
| `app/` | The web app (static files): `index.html`, `app.js`, `style.css`, `sw.js` (service worker), `manifest.webmanifest`, `guide.html`, icons, MapLibre and pdf.js in `vendor/` |
| `app/data/` | Built map data: elevation (`dem`), shaded relief (`hillshade`), contours (`contours`, vector tiles), Sentinel-2 photo for Victoria (`s2photo`), the opening-flight overview (`overview`), OSM lifts and runs (`osm`), trail maps, spot zones (`guide.json`), declination grid, `areas.json` |
| `areas.config.json` | The one config file for the five download areas: spots, points and access roads, buffer |
| `build/` | Build scripts. `build_au.py` (terrain, contours, imagery, `areas.json`), `osm.py` (lifts and runs), `zones.py` (39 spot pins and zones), `spot_check.py` (every pin 150 m inside its zone, every zone inside an area), `declination.py` (WMM2025), `trailmaps.py`, `dem.py`; `spots.md` is the spot list |
| `trailmaps-src/` | The resorts' own trail map files, as received |
| `test/` | `offline-test.js` (download, offline, screenshots), `isolation-test.js` (Japan and Epic on one origin), `blank_cells.py` |
| `.github/workflows/` | `pages.yml` publishes `app/` on every push; `osm.yml` rebuilds lifts and runs from the Geofabrik Australia extract (run by hand) |

## Hosting (free, HTTPS)

The app is static files in `app/`. Service workers and GPS need HTTPS.

1. Create the **public** repository `davidvincentadelaide-boop/epic-ski-maps` (no README) and push this repo to `main`.
2. On GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. The workflow `.github/workflows/pages.yml` publishes `app/` on every push. Open **Actions** and wait for the green tick.
4. The address is https://davidvincentadelaide-boop.github.io/epic-ski-maps/

The whole site, map data included, is about 66 MB (the Perisher aerial photo comes straight from NSW Spatial Services
to the phone), far below GitHub Pages' 1 GB limit.

To refresh lifts and runs from the Geofabrik extract: **Actions → Build OSM lifts & runs → Run workflow**. The current
files came from OpenStreetMap API map downloads on 21 Dec 2026, because this build machine could not reach Geofabrik.

## Install on iPhone (Home Screen)

Do this **at home on wifi**, before you head to the mountains. It installs next to Japan Ski Maps and does not change it.

1. Open https://davidvincentadelaide-boop.github.io/epic-ski-maps/ in **Safari** (not Chrome, and not an in-app browser).
2. Tap **Share** (square with an up arrow) → **Add to Home Screen** → **Add**. The icon is a green square with an orange sun and white mountains, named **Epic Ski Maps**.
3. Open **Epic Ski Maps** from the Home Screen (not from Safari: a Home Screen app keeps its own storage).
4. Read the first screen and tap **I understand, start GPS**. Allow **location** ("While Using the App"). When asked about motion and orientation, allow it too: that turns on the compass heading cone.
5. In **Settings → Privacy & Security → Location Services**, make sure **Precise Location** is on for Safari Websites (or the Epic Ski Maps entry).
6. Tap **Offline** (bottom of the right-hand strip). Tick the areas you want, tap **Download selected**, and keep the app open with the screen on. Wait until every ticked area shows **Fully stored ✓**. If any shows **MISSING**, tap **Download / resume** again. All five areas together are about 140 MB.
7. **Test before you go:** tap **Self-check**, then turn on **Airplane Mode** (wifi off too), force-quit the app, reopen it, and check that Satellite, Terrain, Blend and Lifts & runs all draw at your resort.

To update after a rebuild, open the app on wifi: the new version loads on the next launch. Stored maps are kept.

## Using it

The app works like Japan Ski Maps (same buttons, same sizes). What differs:

- It opens over Victoria and New South Wales and flies in to **Mount Hotham** (change it in **Layers, Start-up**).
- **Guide notes** (Layers) shows the 39 backcountry spots from `build/spots.md` as zones. A solid outline was placed from
  a named OpenStreetMap feature. A **dashed outline marked "(estimate)"** means the source gives no exact place. Tap a
  zone for the note, access, exit and source link. In-bounds off-piste lines from the spot list have notes only, no zone.
  The full list, with sources, is in the app at `guide.html`.
- **Run colours** follow Australian signage: green easy, blue intermediate, black advanced.
- **SOS**: 000 first (police, fire, ambulance), then the resort's numbers, each with label, hours, source and the date
  checked (21 Dec 2026; Perisher Ski Patrol 26 Dec 2026), dialled as `tel:+61…`. The Perisher patrol number comes from the
  patrol's own site, [perisherskipatrol.org.au](https://perisherskipatrol.org.au/get-in-touch/), not the resort's.

  | Resort | Number | Label and hours |
  |---|---|---|
  | All | 000 | Police, fire, ambulance |
  | Mount Hotham | (03) 5759 4038 | Ski Patrol, winter 7.30 am to 5.30 pm |
  | Mount Hotham | (03) 5759 3550 | Resort Management |
  | Falls Creek | (03) 5758 3502 | Ski Patrol, 8 am to 5.30 pm on lift days; otherwise 000 |
  | Perisher | (02) 6459 4666 | Ski Patrol Dispatch, winter 8 am to 5 pm; otherwise 000 |
  | Perisher | (02) 5138 1828 | Sotero Medical Centre |
- **Compass declination** comes from the World Magnetic Model 2025 for mid-2027: about 12.6° E at Hotham and Falls
  Creek, 12.9° E at Perisher (`app/data/declination.json`).
- The daily safety screen and Help link to the Mountain Safety Collective conditions report. That link is the only
  avalanche content in the app.
- Units are metric, text is Australian English, times are the phone's local time (AEST/AEDT).

## Storage names (isolation from Japan Ski Maps)

Both apps are on `https://davidvincentadelaide-boop.github.io`, so the browser gives them one shared Cache Storage,
IndexedDB, localStorage and storage quota. Epic only ever uses names with its own prefix, and every delete is limited to
that prefix. There is no broad `caches.keys()` delete, no `localStorage.clear()` and no `indexedDB.databases()` delete.

| Storage | Epic Ski Maps | Japan Ski Maps (never touched) |
|---|---|---|
| Service worker | `/epic-ski-maps/sw.js`, scope `/epic-ski-maps/` | `/ski-tour-map/sw.js` |
| Cache Storage | `epic-app-<build>` (app shell; old `epic-app-*` deleted on update), `epic-files-v1` (lifts and runs, trail map pages, overview tiles) | `shell-*`, `files-v2`, `tiles-v1` |
| IndexedDB | `epic-tiles` (stores `tiles`, `done`), `epic-data` (stores `lines`, `areas`, `trackpts`, `trailmaps`) | `skimap`, `skimap-tiles2`, `skimap-tiles` |
| localStorage | `epic:dark`, `epic:guide`, `epic:homeResort`, `epic:introDay`, `epic:mode`, `epic:modeUser`, `epic:opacity`, `epic:osm`, `epic:saver`, `epic:skiarea`, `epic:skiareaSeen`, `epic:skiareaUser`, `epic:slope`, `epic:tracking` | unprefixed keys |
| sessionStorage | `epic:heal`, `epic:wakeWarned` | `heal` |
| Manifest | id, start_url and scope `/epic-ski-maps/`, name "Epic Ski Maps", own icons (`icons/epic-*.png`) | `/ski-tour-map/` |

One thing Epic cannot control: Japan's `index.html` has a self-repair step that, when it finds a stale build, removes
**every** service worker on the web address, Epic's included. That deletes no stored data; Epic's worker registers again
the next time Epic opens on wifi or offline from its stored shell. Epic's own self-repair removes only its own worker
(`getRegistration('./')`, checked to be under `/epic-ski-maps/`).

`test/isolation-test.js` proves this: it serves both apps from one origin, installs Japan and downloads an area,
snapshots everything stored, then installs Epic, downloads, deletes, updates the service worker and runs Self-check,
reloads both, and compares Japan's snapshot (cache entry lists, database record keys, every localStorage value).

## Download areas and sizes

From `areas.config.json`; each area is its spots' zones, named points and access roads, plus a 1 km buffer (2 km round
Guthega). Measured by `build/build_au.py` (21 Dec 2026):

| Area | km² | Tiles | MB | Aerial photo |
|---|---:|---:|---:|---|
| Hotham resort and sidecountry | 76.5 | 516 | 18 | Sentinel-2, z10 to 14 |
| Razorback and Feathertop (H10, H11, Mt Feathertop) | 31.5 | 263 | 10 | Sentinel-2, z10 to 14 |
| The Twins (H30, Mt St Bernard, Mt Murray road), optional | 30.9 | 265 | 9 | Sentinel-2, z10 to 14 |
| Falls Creek, Mt McKay and Spion Kopje (F01, F02) | 27.6 | 230 | 7 | Sentinel-2, z10 to 14 |
| Perisher Valley, Smiggin Holes, Blue Cow, Guthega and The Paralyser (P01 to P05) | 61.0 | 6,195 | 92 | NSW Imagery, z10 to 18 |
| Opening-flight overview (stored once) | | | 2.7 | NSW Imagery z5 to 9 |
| **Total** | | **7,469** | **139** | |

Plus lifts and runs (0.4 MB in all) and the trail maps (4.9 MB: Hotham 2.5, Falls Creek 0.3, Perisher 2.1), stored with
their area: **144 MB for all five areas**, well under the 1.2 GB ceiling. Shaded relief is
z10 to 15, contours z12 to 15 (vector tiles, drawn sharp to z20; 10 m lines, bold 50 m index lines, labels) and
elevation z15 (Vicmap 10 m in Victoria, NSW 5 m at Perisher).

## Data sources and their terms (quoted)

| Layer | Source | Terms, quoted, and link |
|---|---|---|
| Aerial photo, Perisher; overview photo z5 to 9 | NSW Imagery web service, NSW Spatial Services (`maps.six.nsw.gov.au`) | Attribution: "© State of New South Wales (Spatial Services, a business unit of the Department of Customer Service NSW). For current information go to spatial.nsw.gov.au". Licence: Creative Commons Attribution 4.0 ([spatial.nsw.gov.au/copyright](https://www.spatial.nsw.gov.au/copyright), [web services terms](https://www.spatial.nsw.gov.au/products_and_services/web_services/terms_and_conditions)) [?]: those pages could not be read from the build machine. The Data.NSW record "NSW Imagery" gives "Creative Commons Attribution" with no version (read 26 Dec 2026); an older NSW Imagery sheet cites CC BY-ND [?]. Perisher tiles are stored unchanged. The overview tiles (z5 to 9) are recompressed as JPEG, and parts of the z10 tiles fill the edges of the Victorian photo: CC BY allows that, CC BY-ND may not. |
| Aerial photo, Hotham and Falls Creek | Copernicus Sentinel-2 L2A, scenes S2B_55HEV_20260205 and S2B_55HDV_20260205 (one pass on 5 Feb 2026, 0.06% and 0.13% cloud, no snow), from the AWS Open Data copy (Element 84); edges outside the clips filled from NSW Imagery z10 | "Access to Sentinel data is free, full and open for the broad Regional, National, European and International user community." ([Sentinel Data Legal Notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice)). Credited as "Contains modified Copernicus Sentinel data". |
| Elevation, Victoria | Vicmap Elevation DEM 10 m, DEECA | Creative Commons Attribution 4.0; "Copyright (c) The State of Victoria, Department of Energy, Environment and Climate Action" ([DataVic](https://discover.data.vic.gov.au/dataset/vicmap-elevation-dem-10m)) |
| Elevation, NSW | NSW 5 m elevation (`NSW_5M_Elevation`), NSW Spatial Services | As NSW Imagery above (CC BY 4.0 [?]) |
| Elevation gap fill | Copernicus GLO-30 DEM | "GLO-30 Public and GLO-90 are available on a free basis for the general public under the terms and conditions of the Licence" ([licence](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)). Credit: "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA". No gap pixels were needed in the final build. |
| Overview shading z5 to 9 | Terrain Tiles on AWS (Mapzen) | Required attribution includes "Australia terrain data © Commonwealth of Australia (Geoscience Australia) 2017" ([attribution](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)) |
| Lifts, runs, ski area outlines, spot anchors | OpenStreetMap | "You are free to copy, distribute, transmit and adapt our data, as long as you credit OpenStreetMap and its contributors." ([copyright](https://www.openstreetmap.org/copyright), ODbL) |
| Compass declination | World Magnetic Model 2025 (NOAA NCEI and BGS) | US Government work, public domain [?] |
| Trail maps | Mt Hotham Alpine Resort (2025), Falls Creek Alpine Resort (on-mountain map, March 2022), Perisher Blue Pty Ltd (2026 and 2025 A0) | The resorts' own artwork, bundled for personal offline use and credited in the viewer, as Japan Ski Maps does with its resorts' maps. Not redistributable under an open licence. |
| Spot list | `build/spots.md` (The Mountain Journal, Powderhounds, reader comments) | Notes are in this app's own words, with a source link per spot |

**Not used:** Google, Apple, Esri basemaps, OpenSnowMap (excluded by the brief). Vicmap Basemaps aerial photo (sharper
than Sentinel-2 in Victoria) needs a paid annual licence, so it is not used. **Unreachable from the build machine:**
www.land.vic.gov.au (Cloudflare check), www.spatial.nsw.gov.au (redirects to a blocked host), services.ga.gov.au,
www.powderhounds.com (403), download.geofabrik.de and Overpass. Elvis (GA elevation downloads) was not needed.

## Rebuilding

```sh
python3 build/prefetch_dem.py           # elevation mosaics into build/cache/dem (Vicmap LERC, NSW, Copernicus)
python3 build/zones.py                  # 39 pins and zones -> app/data/guide.json, app/guide.html, build/spots-table.md
python3 build/build_au.py               # outlines, elevation, shading, contours, imagery, areas.json, build/report.md
python3 build/osm.py                    # lifts and runs from the Geofabrik extract (or --osm-api)
python3 build/trailmaps.py              # trail map pages from trailmaps-src/ (build/trailmaps.json lists them)
python3 build/declination.py            # WMM2025 grid
python3 build/spot_check.py             # fails if a pin is under 150 m inside its zone or a zone leaves its area
sh build/bump-version.sh                # new build number before each commit that changes app/
```

To use the current (June 2024) Falls Creek map, put its JPG or PDF in `trailmaps-src/` under the name listed first in
`build/trailmaps.json` and run `build/trailmaps.py`.

## Testing

```sh
node test/offline-test.js                         # downloads Hotham, Falls Creek and Perisher, goes offline, screenshots
JAPAN_APP=../ski-tour-map/app node test/isolation-test.js   # Japan and Epic on one origin; Japan must not change
python3 build/spot_check.py                       # spot and zone geometry
```

Results go to `test/out/` and `test/iso-out/` (not committed).

## Known limits

- Victoria's aerial photo is Sentinel-2 at 10 m, so it is soft past zoom 14 (trees and tracks, not single rocks). Terrain
  and Blend carry the detail there. Perisher has NSW aerial imagery to zoom 18.
- 16 of the 39 spots are estimates (dashed): the sources give no exact place.
- OSM run difficulty and ski area outlines are volunteer data: the outline is not the patrolled boundary.
