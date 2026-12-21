#!/usr/bin/env python3
"""Elevation mosaics for Epic Ski Maps, on the web-mercator z15 pixel grid (256 px per z15 tile, about 3.8 m on the
ground here). Sources, finest first, each filling only what the one before left empty:

  vicmap : Vicmap Elevation 10 m DEM (Victoria; Hotham and Falls Creek). ArcGIS elevation tile service published by
           the Victorian Department of Transport and Planning ("Vicmap as a Service"), LERC tiles, z15 maximum.
  nsw    : NSW Spatial Services 5 m elevation (NSW_5M_Elevation ImageServer; Perisher). Full-state 5 m DEM
           derived from stereo imagery.
  cop30  : Copernicus GLO-30 DEM (30 m, national gap filler), COG tiles on AWS Open Data.

Everything fetched is cached under build/cache/dem/ (one request at a time, with a pause), so reruns are free.
"""
import io, math, os, time, urllib.request, urllib.error
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'build', 'cache', 'dem')
UA = {'User-Agent': 'epic-ski-maps-build/1.0 (personal offline map; one request at a time)'}
PAUSE = 0.12
Z = 15
VICMAP = 'https://tiles-ap1.arcgis.com/P744lA0wf4LlBZ84/arcgis/rest/services/Vicmap_10m_DEM/ImageServer/tile/{z}/{y}/{x}'
NSW = 'https://maps.six.nsw.gov.au/arcgis/rest/services/public/NSW_5M_Elevation/ImageServer/exportImage'
COP = 'https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif'
R = 6378137.0
ORIG = 20037508.342789244


def lonlat_to_tilef(lon, lat, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def tilef_to_lonlat(x, y, z):
    n = 2 ** z
    return x / n * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))


def fetch(url, path, params=None):
    if os.path.exists(path):
        d = open(path, 'rb').read()
        return d or None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = b''
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                data = r.read(); break
        except urllib.error.HTTPError as e:
            if e.code == 404: data = b''; break
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    else:
        raise RuntimeError('failed: ' + url)
    open(path, 'wb').write(data)
    time.sleep(PAUSE)
    return data or None


# ------------------------------------------------------------------ Vicmap 10 m (LERC tiles)
def vicmap_tile(x, y):
    import lerc
    d = fetch(VICMAP.format(z=Z, x=x, y=y), os.path.join(CACHE, 'vicmap', str(Z), str(x), f'{y}.lerc'))
    if not d: return None
    res = lerc.decode(d)
    a, m = res[1].astype(np.float32), res[2]
    if m is not None: a[~m.astype(bool)] = np.nan
    if a.shape == (257, 257):   # grid values at pixel corners: average 2x2 corners to pixel centres
        a = (a[:-1, :-1] + a[1:, :-1] + a[:-1, 1:] + a[1:, 1:]) / 4
    a[(a < -100) | (a > 3000)] = np.nan
    return a if np.isfinite(a).any() else None


# ------------------------------------------------------------------ NSW 5 m (ImageServer exportImage, z15 grid chunks)
def nsw_chunk(cx, cy, n=8):
    """One chunk of n x n z15 tiles starting at tile (cx, cy), resampled bilinearly to the z15 pixel grid."""
    import tifffile
    res = 2 * ORIG / (256 * 2 ** Z)
    x0 = -ORIG + cx * 256 * res; x1 = x0 + n * 256 * res
    y1 = ORIG - cy * 256 * res; y0 = y1 - n * 256 * res
    url = (f'{NSW}?bbox={x0},{y0},{x1},{y1}&bboxSR=3857&imageSR=3857&size={n * 256},{n * 256}&format=tiff'
           f'&pixelType=F32&noData=-9999&interpolation=RSP_BilinearInterpolation&f=image')
    d = fetch(url, os.path.join(CACHE, 'nsw', f'{Z}_{cx}_{cy}_{n}.tif'))
    if not d: return None
    a = tifffile.imread(io.BytesIO(d)).astype(np.float32)
    if a.ndim == 3: a = a[..., 0]
    a[(a < -100) | (a > 3000) | (a == 0)] = np.nan   # outside NSW the service returns 0
    return a


# ------------------------------------------------------------------ Copernicus GLO-30 (gap filler)
_cop = {}
def cop_tile(lat_s, lon_w):
    key = (lat_s, lon_w)
    if key in _cop: return _cop[key]
    ns = 'S' if lat_s < 0 else 'N'; ew = 'E' if lon_w >= 0 else 'W'
    # GLO-30 tiles are named by their south-west corner: S37 covers -37 to -36.
    name = f'Copernicus_DSM_COG_10_{ns}{abs(lat_s):02d}_00_{ew}{abs(lon_w):03d}_00_DEM'
    d = fetch(COP.format(n=name), os.path.join(CACHE, 'cop30', name + '.tif'))
    if not d: _cop[key] = None; return None
    import tifffile
    a = tifffile.imread(io.BytesIO(d)).astype(np.float32)
    _cop[key] = a
    return a


def cop_sample(lon, lat):
    """Bilinear sample of GLO-30 at arrays of lon/lat (NaN where no tile)."""
    out = np.full(lon.shape, np.nan, np.float32)
    for lat_s in range(int(math.floor(lat.min())), int(math.floor(lat.max())) + 1):
        for lon_w in range(int(math.floor(lon.min())), int(math.floor(lon.max())) + 1):
            a = cop_tile(lat_s, lon_w)
            if a is None: continue
            m = (lat >= lat_s) & (lat < lat_s + 1) & (lon >= lon_w) & (lon < lon_w + 1)
            if not m.any(): continue
            h, w = a.shape   # rows from north (lat_s+1) to south; pixel-is-point grid of w x h
            fx = (lon[m] - lon_w) * (w - 1) if w > 1 else 0
            fy = (lat_s + 1 - lat[m]) * (h - 1)
            ix = np.clip(np.floor(fx).astype(int), 0, w - 2); iy = np.clip(np.floor(fy).astype(int), 0, h - 2)
            dx = fx - ix; dy = fy - iy
            v = (a[iy, ix] * (1 - dx) * (1 - dy) + a[iy, ix + 1] * dx * (1 - dy) + a[iy + 1, ix] * (1 - dx) * dy + a[iy + 1, ix + 1] * dx * dy)
            out[m] = v
    return out


# ------------------------------------------------------------------ mosaic
def mosaic(tiles, sources=('vicmap', 'nsw', 'cop30'), pad=1, log=print):
    """Elevation on the z15 pixel grid covering the given z15 tiles plus `pad` tiles around.
    Returns (dem float32 with NaN, src uint8 code per pixel (1 vicmap, 2 nsw, 3 cop30), (tx0, ty0))."""
    xs = [t[0] for t in tiles]; ys = [t[1] for t in tiles]
    tx0, tx1, ty0, ty1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    W, H = (tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256
    dem = np.full((H, W), np.nan, np.float32); src = np.zeros((H, W), np.uint8)
    need = sorted(set(tiles) | {(x + dx, y + dy) for x, y in tiles for dx in range(-pad, pad + 1) for dy in range(-pad, pad + 1)})
    if 'vicmap' in sources:
        for i, (x, y) in enumerate(need):
            a = vicmap_tile(x, y)
            if a is None: continue
            sl = (slice((y - ty0) * 256, (y - ty0 + 1) * 256), slice((x - tx0) * 256, (x - tx0 + 1) * 256))
            blk = dem[sl]; m = np.isnan(blk) & np.isfinite(a); blk[m] = a[m]; src[sl][m] = 1
            if i % 200 == 0: log(f'    vicmap {i}/{len(need)}')
    if 'nsw' in sources and np.isnan(dem).any():
        n = 8
        chunks = sorted({((x - tx0) // n * n + tx0, (y - ty0) // n * n + ty0) for x, y in need})
        for i, (cx, cy) in enumerate(chunks):
            sl = (slice((cy - ty0) * 256, (cy - ty0 + n) * 256), slice((cx - tx0) * 256, (cx - tx0 + n) * 256))
            if not np.isnan(dem[sl]).any(): continue
            a = nsw_chunk(cx, cy, n)
            if a is None: continue
            blk = dem[sl]; a = a[:blk.shape[0], :blk.shape[1]]
            m = np.isnan(blk) & np.isfinite(a); blk[m] = a[m]; src[sl][m] = 2
            if i % 10 == 0: log(f'    nsw chunk {i}/{len(chunks)}')
    if 'cop30' in sources and np.isnan(dem).any():
        needmask = np.zeros(dem.shape, bool)   # fill only the tiles asked for, not the whole bounding box
        for x, y in need: needmask[(y - ty0) * 256:(y - ty0 + 1) * 256, (x - tx0) * 256:(x - tx0 + 1) * 256] = True
        gap = np.isnan(dem) & needmask
        rows, cols = np.nonzero(gap)
        if rows.size == 0: return dem, src, (tx0, ty0)
        fx = tx0 + (cols + 0.5) / 256; fy = ty0 + (rows + 0.5) / 256
        n_ = 2 ** Z
        lon = fx / n_ * 360 - 180; lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * fy / n_))))
        v = cop_sample(lon, lat)
        dem[rows, cols] = v; src[rows, cols] = np.where(np.isfinite(v), 3, 0)
    return dem, src, (tx0, ty0)
