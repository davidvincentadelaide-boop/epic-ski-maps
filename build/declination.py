#!/usr/bin/env python3
"""Magnetic declination table for the compass (app/data/declination.json).

Model: World Magnetic Model 2025 (WMM2025, NOAA NCEI and the British Geological Survey; valid 2025.0-2030.0),
evaluated with the pygeomag package at the middle of the 2027 ski season (2027.6). East positive: true = magnetic + east.
Usage: pip install pygeomag; python3 build/declination.py
"""
import json, os
from pygeomag import GeoMag
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EPOCH = 2027.6
BOXES = [(-37.10, 146.95, -36.80, 147.40, 1.7), (-36.50, 148.25, -36.30, 148.50, 1.8)]   # Hotham + Falls; Perisher
g = GeoMag(coefficients_file='wmm/WMM_2025.COF')
grid = []
for s, w, n, e, h in BOXES:
    lat = s
    while lat <= n + 1e-9:
        lon = w
        while lon <= e + 1e-9:
            grid.append([round(lat, 2), round(lon, 2), round(g.calculate(glat=lat, glon=lon, alt=h, time=EPOCH).d, 2)])
            lon += 0.05
        lat += 0.05
out = {'model': f'WMM2025 (NOAA NCEI / BGS), epoch {EPOCH}', 'east_positive': True, 'grid': grid}
json.dump(out, open(os.path.join(ROOT, 'app', 'data', 'declination.json'), 'w'), separators=(',', ':'))
print(len(grid), 'points', min(p[2] for p in grid), 'to', max(p[2] for p in grid), 'degrees east')
