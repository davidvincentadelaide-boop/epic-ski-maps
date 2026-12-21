#!/usr/bin/env python3
"""Build script for Epic Ski Maps (Mount Hotham, Falls Creek, Perisher).

Reads areas.config.json and build/zones.geojson.json (from build/zones.py) and writes, under app/data/:
  dem/15/{x}/{y}.png          elevation for the altitude readout and slope shading (GSI-style PNG: 0.01 m steps)
  hillshade/{z}/{x}/{y}.png    shaded relief z10-15, made here from the elevation model
  contours/{z}/{x}/{y}.pbf     vector contours z12-15: 10 m lines, bold 50 m index lines, elevation labels
  s2photo/{z}/{x}/{y}.jpg      Victorian aerial photo z10-14, made here from one cloud-free Copernicus Sentinel-2 scene
  overview/photo|hillshade     z5-9 tiles for the opening flight over Victoria and NSW
  areas.json                   download areas: outline, per-layer tile lists, sizes
  resorts.geojson              area outlines for drawing on the map
NSW aerial photo (Perisher, z10-18) is not copied here: phones download it from NSW Spatial Services into the app's
own tile store, as Japan Ski Maps does with GSI.

Elevation: build/dem.py (Vicmap Elevation 10 m for Victoria, NSW 5 m for Perisher, Copernicus GLO-30 for gaps).
Everything fetched is cached under build/cache/, one request at a time with a pause.
Usage: python3 build/prefetch_dem.py; python3 build/zones.py; python3 build/build_au.py [--no-photo] [--no-sizes]
"""
import argparse, io, json, math, os, random, sys, time, urllib.request
import numpy as np
from PIL import Image
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import transform, unary_union
from scipy.ndimage import distance_transform_edt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'build'))
import build as B          # tile maths and the contour writer from Japan Ski Maps' build script
import dem as D

OUT = os.path.join(ROOT, 'app', 'data')
CACHE = os.path.join(ROOT, 'build', 'cache')
UA = {'User-Agent': 'epic-ski-maps-build/1.0 (personal offline map; one request at a time)'}
B.OUT = OUT
NSW_IMG = 'https://maps.six.nsw.gov.au/arcgis/rest/services/public/NSW_Imagery/MapServer/tile/{z}/{y}/{x}'
# One satellite pass, 5 Feb 2026 (summer, no snow), two MGRS tiles: 55HEV (east of 147.0 E: Hotham, Falls Creek;
# 0.06% cloud) and 55HDV (the strip west of 147.0 E: Mt Murray road; 0.13% cloud). Neither has nodata pixels.
S2_SCENES = ['S2B_55HEV_20260205_0_L2A', 'S2B_55HDV_20260205_0_L2A']
S2_TCI = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/55/H/{sq}/2026/2/{scene}/TCI.tif'
TERRARIUM = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
OVERVIEW_BBOX = (145.6, -38.3, 149.6, -35.4)   # Victorian Alps and the Snowy Mountains
PHOTO_MAXZ = {'nswphoto': 18, 's2photo': 14}
HILLSHADE_Z = (10, 15)
DEM_LABEL = {'vicmap': 'Vicmap Elevation 10 m', 'nsw': 'NSW 5 m elevation'}
SKI_AREA_NAMES = {'Mount Hotham': 'hotham', 'Falls Creek': 'falls-creek', 'Perisher': 'perisher'}
REGIONS = {'hotham-group': ['hotham', 'razorback', 'twins'], 'falls': ['falls-creek'], 'perisher': ['perisher']}


def fetch(url, path):
    if os.path.exists(path):
        return open(path, 'rb').read() or None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                data = r.read(); break
        except urllib.error.HTTPError as e:
            if e.code == 404: data = b''; break
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    else:
        raise RuntimeError('failed: ' + url)
    open(path, 'wb').write(data); time.sleep(0.12)
    return data or None


def metric(lat0):
    k = math.cos(math.radians(lat0))
    return (lambda x, y, z=None: (np.asarray(x) * 111320 * k, np.asarray(y) * 110540)), \
           (lambda x, y, z=None: (np.asarray(x) / (111320 * k), np.asarray(y) / 110540))


# ---------------------------------------------------------------- 1. outlines
def outlines(cfg):
    osm = json.load(open(os.path.join(CACHE, 'osm_named.json')))
    byid = {f"{f['type']}/{f['id']}": f for f in osm}
    zones = json.load(open(os.path.join(ROOT, 'build', 'zones.geojson.json')))['zones']
    out = {}
    for a in cfg['areas']:
        parts, notes = [], []
        lat0 = sum(p[0] for p in a['points']) / len(a['points'])
        fw, bw = metric(lat0)
        buf = lambda g, m=cfg['buffer_m']: transform(fw, g).buffer(m, 16)
        for sid in a['spots']:
            parts.append(buf(shape(zones[sid])))
        for r in a['resorts']:
            s_, w, n_, e = r['lift_bbox']; bb = box(w, s_, e, n_)
            lifts = [LineString(f['geom']) for f in osm if 'aerialway' in f['tags'] and not isinstance(f['geom'][0], (int, float))
                     and f['tags']['aerialway'] not in ('station', 'pylon') and LineString(f['geom']).intersects(bb)]
            notes.append(f"{r['name']}: {len(lifts)} OSM lifts")
            parts.append(buf(unary_union(lifts).convex_hull))
        for lat, lon, what in a['points']:
            parts.append(buf(Point(lon, lat)))
        for lat, lon, m, what in a.get('wide', []):
            parts.append(buf(Point(lon, lat), m))
        for rd in a['roads']:
            if 'osm_ids' in rd: ls = [LineString(byid[i]['geom']) for i in rd['osm_ids']]
            else: ls = [LineString(f['geom']) for f in osm if f['tags'].get('name') == rd['osm_name'] and 'highway' in f['tags'] and not isinstance(f['geom'][0], (int, float))]
            g = unary_union(ls)
            if 'clip' in rd: s_, w, n_, e = rd['clip']; g = g.intersection(box(w, s_, e, n_))
            notes.append(f"{rd['name']}: {g.length * 100:.1f} km (approx.)")
            if not g.is_empty: parts.append(buf(g))
        poly = unary_union(parts).buffer(0).simplify(25)
        if poly.geom_type == 'MultiPolygon':   # the app expects one ring per area: close small gaps, else take the hull
            poly = poly.buffer(800, 16).buffer(-800, 16)
            if poly.geom_type == 'MultiPolygon': poly = poly.convex_hull
        poly = Polygon(poly.exterior)   # no holes
        out[a['id']] = (transform(bw, poly), notes, poly.area / 1e6)
        print(f"  {a['id']}: {poly.area / 1e6:.1f} km²; " + '; '.join(notes), flush=True)
    return out


# ---------------------------------------------------------------- 2. elevation: DEM tiles, hillshade, contours
def encode_dem(a):
    v = np.where(np.isfinite(a), np.round(a * 100), 8388608).astype(np.int64)
    v = np.where(v < 0, v + (1 << 24), v)
    rgb = np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255], -1).astype(np.uint8)
    return rgb


def pyramid(dem, levels):
    out = [dem]
    for _ in range(levels):
        a = out[-1]
        h, w = a.shape; a = np.pad(a, ((0, h % 2), (0, w % 2)), constant_values=np.nan)
        b = a.reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2)
        with np.errstate(all='ignore'):
            out.append(np.nanmean(b, axis=(1, 3)).astype(np.float32))
    return out


def hillshade(a, pxm, az=315.0, alt=45.0):
    nan = np.isnan(a)
    if nan.all(): return None, nan
    if nan.any():
        idx = distance_transform_edt(nan, return_distances=False, return_indices=True); f = a[tuple(idx)]
    else: f = a
    gy, gx = np.gradient(f, pxm)
    slope = np.arctan(np.hypot(gx, gy)); aspect = np.arctan2(-gx, gy)
    azr, altr = math.radians(360 - az + 90), math.radians(alt)
    hs = np.sin(altr) * np.cos(slope) + np.cos(altr) * np.sin(slope) * np.cos(azr - aspect)
    return np.clip(hs * 255, 0, 255).astype(np.uint8), nan


def elevation_products(regions_poly, cfg_by_id, written):
    all_feats = []
    for reg, aids in REGIONS.items():
        poly = unary_union([regions_poly[a] for a in aids])
        srcs = ('nsw', 'cop30') if reg == 'perisher' else ('vicmap', 'cop30')
        tiles = B.tiles_for_polygon(poly, 15)
        print(f'Region {reg}: {len(tiles)} z15 tiles, sources {srcs}', flush=True)
        dem, src, (tx0, ty0) = D.mosaic(tiles, sources=srcs, pad=1, log=lambda m: print('  ', m, flush=True))
        share = {c: float((src[src > 0] == c).mean()) for c in (1, 2, 3)} if (src > 0).any() else {}
        for a in aids: cfg_by_id[a]['_dem_share'] = {'vicmap': round(share.get(1, 0), 3), 'nsw': round(share.get(2, 0), 3), 'cop30': round(share.get(3, 0), 3)}
        print(f'   source share {share}', flush=True)
        # DEM tiles (z15) for every area tile
        n = 0
        for x, y in tiles:
            blk = dem[(y - ty0) * 256:(y - ty0 + 1) * 256, (x - tx0) * 256:(x - tx0 + 1) * 256]
            p = os.path.join(OUT, 'dem', '15', str(x)); os.makedirs(p, exist_ok=True)
            Image.fromarray(encode_dem(blk), 'RGB').save(os.path.join(p, f'{y}.png'), optimize=True); n += 1
        print(f'   dem z15: {n} tiles', flush=True)
        # hillshade z10-15 from a pyramid of the mosaic
        pyr = pyramid(dem, 15 - HILLSHADE_Z[0])
        lat_c = poly.centroid.y
        for z in range(HILLSHADE_Z[1], HILLSHADE_Z[0] - 1, -1):
            lvl = 15 - z; a = pyr[lvl]; k = 2 ** lvl
            pxm = 2 * math.pi * 6378137 * math.cos(math.radians(lat_c)) / (256 * 2 ** z)
            hs, nan = hillshade(a, pxm)
            ox, oy = tx0 * 256 // k, ty0 * 256 // k
            cnt = 0
            for x, y in B.tiles_for_polygon(poly, z):
                key = ('hs', z, x, y)
                px0, py0 = x * 256 - ox, y * 256 - oy
                tile = np.zeros((256, 256, 2), np.uint8)
                ys0, xs0 = max(0, py0), max(0, px0); ys1, xs1 = min(a.shape[0], py0 + 256), min(a.shape[1], px0 + 256)
                if ys1 <= ys0 or xs1 <= xs0: continue
                tile[ys0 - py0:ys1 - py0, xs0 - px0:xs1 - px0, 0] = hs[ys0:ys1, xs0:xs1]
                tile[ys0 - py0:ys1 - py0, xs0 - px0:xs1 - px0, 1] = np.where(nan[ys0:ys1, xs0:xs1], 0, 255)
                pth = os.path.join(OUT, 'hillshade', str(z), str(x), f'{y}.png')
                if key in written:   # tile shared with another region: keep both regions' pixels
                    old = np.array(Image.open(pth).convert('LA')); m = tile[..., 1] == 0; tile[m] = old[m]
                os.makedirs(os.path.dirname(pth), exist_ok=True)
                Image.fromarray(tile, 'LA').save(pth, optimize=True); written.add(key); cnt += 1
            print(f'   hillshade z{z}: {cnt} tiles', flush=True)
        # contours
        feats = B.contours_from_dem(dem, (tx0, ty0))
        feats = [(lev, ls) for lev, ls in feats if ls.intersects(poly)]
        print(f'   {len(feats)} contour lines', flush=True)
        all_feats += feats
        del dem, src, pyr
    return all_feats


# ---------------------------------------------------------------- 3. Sentinel-2 photo (Victoria)
def nsw_z10_fill(z, x, y):
    """The part of NSW Imagery's z10 tile under tile z/x/y, resampled to 256 x 256 (bands first, float)."""
    k = 2 ** (z - 10); px, py = x // k, y // k
    d = fetch(NSW_IMG.format(z=10, x=px, y=py), os.path.join(CACHE, 'nswimg', '10', str(px), f'{py}'))
    im = Image.open(io.BytesIO(d)).convert('RGB') if d else Image.new('RGB', (256, 256))
    s = 256 / k; ox, oy = (x % k) * s, (y % k) * s
    im = im.resize((256, 256), Image.BICUBIC, box=(ox, oy, ox + s, oy + s))
    return np.asarray(im, np.float32).transpose(2, 0, 1)


def s2_tiles(poly, zooms):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds
    os.environ.setdefault('GDAL_DISABLE_READDIR_ON_OPEN', 'EMPTY_DIR')
    os.environ.setdefault('CPL_VSIL_CURL_ALLOWED_EXTENSIONS', '.tif')
    from rasterio.windows import Window
    from rasterio.warp import reproject
    from rasterio.transform import from_bounds as tf_bounds
    from pyproj import Transformer
    clips = []
    for scene in S2_SCENES:
        # Copy just the part of each scene we need (one windowed read of the cloud-optimised file). The window is cut to
        # the file's own extent first: a window reaching past the edge is clamped on read while its transform is not,
        # which shifted the whole photo (seen in build 1: 5.7 km east-west).
        local = os.path.join(CACHE, 's2', f'{scene}_TCI_clip2.tif'); clips.append(local)
        if os.path.exists(local): continue
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with rasterio.open('/vsicurl/' + S2_TCI.format(sq=scene.split('_')[1][3:], scene=scene)) as srcf:
            w, s, e, n = poly.bounds; w -= .03; s -= .03; e += .03; n += .03
            tr = Transformer.from_crs('EPSG:4326', srcf.crs, always_xy=True)
            xs, ys = tr.transform([w, e, w, e], [s, s, n, n])
            win = from_bounds(min(xs), min(ys), max(xs), max(ys), srcf.transform).round_offsets().round_lengths()
            win = win.intersection(Window(0, 0, srcf.width, srcf.height))
            data = srcf.read(window=win)
            prof = srcf.profile.copy(); prof.update(width=data.shape[2], height=data.shape[1], transform=srcf.window_transform(win), driver='GTiff', compress='deflate', tiled=True)
            prof.pop('blockxsize', None); prof.pop('blockysize', None)
            with rasterio.open(local, 'w', **{**prof, 'blockxsize': 256, 'blockysize': 256}) as dst: dst.write(data)
        print(f'   Sentinel-2 clip saved: {scene}, {os.path.getsize(local) / 1e6:.0f} MB', flush=True)
    written = []; srcs = []
    for local in clips:
        with rasterio.open(local) as f: srcs.append((f.read(), f.transform, f.crs))
    for z in zooms:
        for x, y in B.tiles_for_polygon(poly, z):
            w, s, e, n = B.tile_bounds(z, x, y)
            (mx0, my0), (mx1, my1) = B.mercator(w, s), B.mercator(e, n)
            a = np.zeros((3, 256, 256), np.uint8)
            for data, tf, crs in srcs:   # first scene first; later scenes only fill what is still empty
                part = np.zeros_like(a)
                reproject(data, part, src_transform=tf, src_crs=crs, dst_transform=tf_bounds(mx0, my0, mx1, my1, 256, 256),
                          dst_crs='EPSG:3857', resampling=Resampling.lanczos, src_nodata=0, dst_nodata=0)
                empty = (a == 0).all(axis=0); a[:, empty] = part[:, empty]
            a = a.astype(np.float32)
            # TCI is dark (this scene: median about 33 of 255, 99.5th percentile about 100). Stretch 12-100 to the full
            # range, the same for all three bands so colours stay true, then lift the mid-tones (gamma 0.7). Forest
            # texture then still shows at z16-17, where one 10 m pixel covers several screen pixels.
            nod = (a == 0).all(axis=0)
            a = 255 * np.clip((a - 12) / 88, 0, 1) ** 0.7
            if nod.any():   # outside the two scene clips (edges of the z10-12 tiles): NSW Imagery z10, which covers Victoria
                a[:, nod] = nsw_z10_fill(z, x, y)[:, nod]
            img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8).transpose(1, 2, 0), 'RGB')
            pth = os.path.join(OUT, 's2photo', str(z), str(x), f'{y}.jpg'); os.makedirs(os.path.dirname(pth), exist_ok=True)
            img.save(pth, quality=82, optimize=True); written.append((z, x, y))
    return written


# ---------------------------------------------------------------- 4. overview (z5-9)
def overview():
    w, s, e, n = OVERVIEW_BBOX; poly = box(w, s, e, n); res = []
    ph, hs = {}, {}
    for z in range(5, 10):
        tl = B.tiles_for_polygon(poly, z); ph[z] = tl; hs[z] = tl
        for x, y in tl:
            d = fetch(NSW_IMG.format(z=z, x=x, y=y), os.path.join(CACHE, 'nswimg', str(z), str(x), f'{y}'))
            pth = os.path.join(OUT, 'overview', 'photo', str(z), str(x), f'{y}.jpg'); os.makedirs(os.path.dirname(pth), exist_ok=True)
            if d: Image.open(io.BytesIO(d)).convert('RGB').save(pth, quality=80, optimize=True)
            t = fetch(TERRARIUM.format(z=z, x=x, y=y), os.path.join(CACHE, 'terrarium', str(z), str(x), f'{y}.png'))
            a = np.array(Image.open(io.BytesIO(t)).convert('RGB')).astype(np.float32)
            el = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
            lat = B.tilef_to_lonlat(x + .5, y + .5, z)[1]
            pxm = 2 * math.pi * 6378137 * math.cos(math.radians(lat)) / (256 * 2 ** z)
            h, _ = hillshade(np.maximum(el, 0), pxm)
            pth = os.path.join(OUT, 'overview', 'hillshade', str(z), str(x), f'{y}.png'); os.makedirs(os.path.dirname(pth), exist_ok=True)
            Image.fromarray(h, 'L').save(pth, optimize=True)
    return [{'url': 'data/overview/photo/{z}/{x}/{y}.jpg', 'runs': [r for z, t in ph.items() for r in B.runs(t, z)]},
            {'url': 'data/overview/hillshade/{z}/{x}/{y}.png', 'runs': [r for z, t in hs.items() for r in B.runs(t, z)]}]


def sample_remote(url, tiles_by_z, k=10, seed=3):
    rnd = random.Random(seed); est = {}
    for z, tl in tiles_by_z.items():
        if not tl: est[z] = 0; continue
        sz = []
        for x, y in rnd.sample(tl, min(k, len(tl))):
            d = fetch(url.format(z=z, x=x, y=y), os.path.join(CACHE, 'nswimg', str(z), str(x), f'{y}'))
            sz.append(len(d) if d else 0)
        est[z] = sum(sz) / len(sz)
    return est


def own_size(layer, z, x, y, ext):
    p = os.path.join(OUT, layer, str(z), str(x), f'{y}.{ext}')
    return os.path.getsize(p) if os.path.exists(p) else None


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-photo', action='store_true'); ap.add_argument('--no-elev', action='store_true'); ap.add_argument('--no-overview', action='store_true')
    args = ap.parse_args()
    cfg = json.load(open(os.path.join(ROOT, 'areas.config.json')))
    by = {a['id']: a for a in cfg['areas']}
    print('Outlines', flush=True)
    ol = outlines(cfg)
    polys = {k: v[0] for k, v in ol.items()}
    os.makedirs(OUT, exist_ok=True)
    if not args.no_elev:
        feats = elevation_products(polys, by, set())
        print('Contour tiles', flush=True)
        B.write_contour_tiles(feats, unary_union(list(polys.values())), {})
    if not args.no_photo:
        vic = unary_union([polys[a['id']] for a in cfg['areas'] if a['photo'] == 's2photo'])
        print('Sentinel-2 photo tiles', flush=True)
        s2_tiles(vic, range(10, PHOTO_MAXZ['s2photo'] + 1))
    ov = overview() if not args.no_overview else json.load(open(os.path.join(OUT, 'areas.json'))).get('overview', [])

    out_areas = []
    for a in cfg['areas']:
        poly = polys[a['id']]
        m = {'id': a['id'], 'name': a['name'], 'region': a['region'],
             'resorts': [{**{k: r[k] for k in ('id', 'name')}, 'center': [r['center'][0], r['center'][1]], 'region': a['region']} for r in a['resorts']],
             'bbox': [round(v, 5) for v in poly.bounds], 'outline': mapping(poly), 'core': mapping(poly),
             'area_km2': round(ol[a['id']][2], 1), 'outline_notes': ol[a['id']][1],
             'dem_label': DEM_LABEL[a['dem']], 'layers': {}, 'counts': {}, 'bytes_est': {}, 'files': []}
        if '_dem_share' in a: m['dem_source_share'] = a['_dem_share']
        own = {'dem': ('data/dem/{z}/{x}/{y}.png', 15, 15, 'png'), 'hillshade': ('data/hillshade/{z}/{x}/{y}.png', HILLSHADE_Z[0], HILLSHADE_Z[1], 'png'),
               'contours': ('data/contours/{z}/{x}/{y}.pbf', B.CONTOUR_MINZ, B.CONTOUR_MAXZ, 'pbf')}
        if a['photo'] == 's2photo': own['s2photo'] = ('data/s2photo/{z}/{x}/{y}.jpg', 10, PHOTO_MAXZ['s2photo'], 'jpg')
        for name, (url, z0, z1, ext) in own.items():
            tl = {z: [(x, y) for x, y in B.tiles_for_polygon(poly, z) if own_size(url.split('/')[1], z, x, y, ext) is not None] for z in range(z0, z1 + 1)}
            m['layers'][name] = {'url': url, 'runs': [r for z, t in tl.items() for r in B.runs(t, z)]}
            m['counts'][name] = sum(len(t) for t in tl.values())
            m['bytes_est'][name] = sum(own_size(url.split('/')[1], z, x, y, ext) for z, t in tl.items() for x, y in t)
        if a['photo'] == 'nswphoto':
            tl = {z: B.tiles_for_polygon(poly, z) for z in range(10, PHOTO_MAXZ['nswphoto'] + 1)}
            est = sample_remote(NSW_IMG, tl)
            m['layers']['nswphoto'] = {'url': NSW_IMG, 'runs': [r for z, t in tl.items() for r in B.runs(t, z)]}
            m['counts']['nswphoto'] = sum(len(t) for t in tl.values())
            m['bytes_est']['nswphoto'] = int(sum(est[z] * len(t) for z, t in tl.items()))
        m['count_total'] = sum(m['counts'].values()); m['bytes_total_est'] = sum(m['bytes_est'].values())
        out_areas.append(m)
    prev = {}
    mpath = os.path.join(OUT, 'areas.json')
    if os.path.exists(mpath):
        prev = {x['id']: x for x in json.load(open(mpath))['areas']}
    for m in out_areas:   # keep the OSM and trail-map files added by build/osm.py and build/trailmaps.py
        p = prev.get(m['id'])
        if p:
            m['files'] = p.get('files', [])
            for k in ('osm', 'trailmaps'):
                if k in p.get('counts', {}): m['counts'][k] = p['counts'][k]; m['bytes_est'][k] = p['bytes_est'].get(k, 0)
            for r in m['resorts']:
                pr = next((x for x in p.get('resorts', []) if x['id'] == r['id']), None)
                if pr and pr.get('osm'): r['osm'] = pr['osm']
            m['count_total'] = sum(m['counts'].values()); m['bytes_total_est'] = sum(m['bytes_est'].values())
    ovb = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(os.path.join(OUT, 'overview')) for f in fs)
    man = {'generated': time.strftime('%Y-%m-%d'), 'contour_interval_m': 10, 'index_interval_m': 50, 'overview': ov, 'overview_bytes': ovb,
           'ski_area_names': SKI_AREA_NAMES, 'areas': out_areas}
    json.dump(man, open(mpath, 'w'), separators=(',', ':'))
    gj = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'id': m['id'], 'name': m['name']}, 'geometry': m['outline']} for m in out_areas]}
    json.dump(gj, open(os.path.join(OUT, 'resorts.geojson'), 'w'), separators=(',', ':'))
    report(man)


def report(man):
    L = ['| Area | km² | Tiles | MB | Aerial photo | Shaded relief z10-15 | Contours z12-15 | Elevation z15 | OSM + trail maps |', '|---|---:|---:|---:|---|---|---|---|---|']
    T = Bt = 0
    for a in man['areas']:
        ph = 'nswphoto' if 'nswphoto' in a['layers'] else 's2photo'
        f = lambda k: f"{a['counts'].get(k, 0):,} / {a['bytes_est'].get(k, 0) / 1e6:.1f} MB"
        L.append(f"| {a['name']} | {a['area_km2']} | {a['count_total']:,} | {a['bytes_total_est'] / 1e6:.0f} | {f(ph)} ({'NSW Imagery z10-18' if ph == 'nswphoto' else 'Sentinel-2 z10-14'}) | {f('hillshade')} | {f('contours')} | {f('dem')} | "
                 f"{(a['bytes_est'].get('osm', 0) + a['bytes_est'].get('trailmaps', 0)) / 1e6:.1f} MB |")
        T += a['count_total']; Bt += a['bytes_total_est']
    L.append(f"| Opening-flight overview (stored once, with any area) | | | {man.get('overview_bytes', 0) / 1e6:.1f} | | | | | |")
    L.append(f"| **Total** | | **{T:,}** | **{(Bt + man.get('overview_bytes', 0)) / 1e6:.0f}** | | | | | |")
    open(os.path.join(ROOT, 'build', 'report.md'), 'w').write('\n'.join(L) + '\n')
    print('\n'.join(L))


if __name__ == '__main__':
    main()
