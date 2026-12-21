#!/usr/bin/env python3
"""Independent check of the spot pins and zones (adapted from Japan Ski Maps' build/boundary_check.py).

Reads only what the app ships (app/data/guide.json and app/data/areas.json) and checks:
  1. every one of the 39 spots has a pin and a zone, and the pin is at least MIN_INSIDE_M inside its zone;
  2. every zone lies wholly inside at least one download area.
Writes build/spot-check.md (the 39-row table) and exits non-zero if any check fails.
Usage: python3 build/spot_check.py
"""
import json, math, os, sys
from shapely.geometry import Point, shape
from shapely.ops import transform

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIN_INSIDE_M = 150
EXPECTED = [f'H{i:02d}' for i in range(1, 33)] + ['F01', 'F02'] + [f'P{i:02d}' for i in range(1, 6)]


def metres(g, lat0):
    k = math.cos(math.radians(lat0))
    return transform(lambda x, y, z=None: (x * 111320 * k, y * 110540), g)


def main():
    guide = json.load(open(os.path.join(ROOT, 'app', 'data', 'guide.json')))['features']
    areas = json.load(open(os.path.join(ROOT, 'app', 'data', 'areas.json')))['areas']
    pins = {f['properties']['id']: f for f in guide if f['properties'].get('kind') == 'spot' and f['geometry']['type'] == 'Point'}
    zones = {f['properties']['id']: f for f in guide if f['properties'].get('kind') == 'zone'}
    rows = ['| ID | Resort | Pin (lat, lon) | Placement | Zone | Pin to zone edge (m) | Zone inside download area | Source |',
            '|---|---|---|---|---|---:|---|---|']
    fails, nest = [], 0
    for sid in EXPECTED:
        p, z = pins.get(sid), zones.get(sid)
        if not p or not z:
            fails.append(f'{sid}: missing pin or zone'); rows.append(f'| {sid} | | | | MISSING | | | |'); continue
        pr = p['properties']; pt = shape(p['geometry']); zg = shape(z['geometry']); lat0 = pt.y
        zm, pm = metres(zg, lat0), metres(pt, lat0)
        inside = zm.contains(pm); d = zm.exterior.distance(pm) if inside else -zm.exterior.distance(pm)
        if d < MIN_INSIDE_M: fails.append(f'{sid}: pin {d:.0f} m from its zone edge (needs {MIN_INSIDE_M})')
        holders = [a['name'] for a in areas if shape(a['outline']).buffer(1e-9).contains(zg)]
        if not holders: fails.append(f'{sid}: zone not wholly inside any download area')
        est = bool(pr.get('estimate')); nest += est
        rows.append(f"| {sid} | {pr['resort']} | {pt.y:.5f}, {pt.x:.5f} | {'estimate; ' if est else ''}{pr.get('anchor', '')} | "
                    f"{pr['name']}{' (estimate)' if est else ''} | {d:.0f} | {'; '.join(holders) or 'NONE'} | [{pr['source']}]({pr.get('source_url', '')}) |")
    extra = sorted(set(pins) - set(EXPECTED))
    if extra: fails.append('unexpected spot ids: ' + ', '.join(extra))
    rows.append(f'\n{len(EXPECTED)} spots checked, {nest} estimates (dashed outlines). Minimum required margin {MIN_INSIDE_M} m. '
                + ('ALL PASS.' if not fails else 'FAILURES: ' + '; '.join(fails)))
    open(os.path.join(ROOT, 'build', 'spot-check.md'), 'w').write('\n'.join(rows) + '\n')
    print('\n'.join(rows))
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
