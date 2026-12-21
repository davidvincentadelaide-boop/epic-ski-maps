#!/usr/bin/env python3
"""Index named OpenStreetMap features (with geometry) from the OSM extracts in build/cache/osmapi/*.osm
(or a Geofabrik .pbf given with --pbf). Writes build/cache/osm_named.json: one record per feature with its
OSM type and id, tags and geometry (point, or line/polygon coordinates). Used to place spot pins by named anchor."""
import argparse, glob, json, os
import osmium

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = ('natural', 'tourism', 'amenity', 'place', 'historic', 'man_made', 'aerialway', 'highway', 'building', 'leisure',
        'memorial', 'information', 'waterway', 'mountain_pass', 'piste:type', 'landuse', 'shelter_type', 'public_transport')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--pbf'); a = ap.parse_args()
    files = [a.pbf] if a.pbf else sorted(glob.glob(os.path.join(ROOT, 'build', 'cache', 'osmapi', '*.osm')))
    feats = {}
    class H(osmium.SimpleHandler):
        def node(self, n):
            t = dict(n.tags)
            if ('name' in t or t.get('natural') in ('peak', 'saddle') or 'ele' in t) and any(k in t for k in KEEP):
                feats[('node', n.id)] = {'type': 'node', 'id': n.id, 'tags': t, 'geom': [round(n.location.lon, 6), round(n.location.lat, 6)]}
        def way(self, w):
            t = dict(w.tags)
            if not any(k in t for k in KEEP) or not ('name' in t or 'aerialway' in t or 'piste:type' in t or t.get('landuse') == 'winter_sports'):
                return
            try: cs = [[round(n.lon, 6), round(n.lat, 6)] for n in w.nodes]
            except osmium.InvalidLocationError: return
            if len(cs) < 2: return
            feats[('way', w.id)] = {'type': 'way', 'id': w.id, 'tags': t, 'geom': cs}
    for f in files: H().apply_file(f, locations=True)
    out = os.path.join(ROOT, 'build', 'cache', 'osm_named.json')
    json.dump(list(feats.values()), open(out, 'w'))
    print(len(feats), 'features ->', out)

if __name__ == '__main__': main()
