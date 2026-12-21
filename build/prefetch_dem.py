#!/usr/bin/env python3
"""Warm the DEM cache for generous boxes round each region (one request at a time)."""
import math, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, dem
BOXES = {'hotham': (146.93, -37.10, 147.30, -36.84), 'falls': (147.16, -36.94, 147.38, -36.78), 'perisher': (148.24, -36.50, 148.52, -36.30)}
for k, (w, s, e, n) in BOXES.items():
    x0, y0 = dem.lonlat_to_tilef(w, n, 15); x1, y1 = dem.lonlat_to_tilef(e, s, 15)
    tiles = [(x, y) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)]
    srcs = ('nsw', 'cop30') if k == 'perisher' else ('vicmap', 'cop30')
    d, src, o = dem.mosaic(tiles, sources=srcs, pad=0, log=lambda m: print(k, m, flush=True))
    print(k, 'tiles', len(tiles), 'share', {c: round(float((src == c).mean()), 4) for c in (1, 2, 3)}, 'nan', round(float(np.isnan(d).mean()), 4), flush=True)
    np.save(f'build/cache/dem/{k}_mosaic.npy', d); np.save(f'build/cache/dem/{k}_src.npy', src); open(f'build/cache/dem/{k}_origin.txt', 'w').write(f'{o[0]} {o[1]}')
