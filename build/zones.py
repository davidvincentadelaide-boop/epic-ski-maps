#!/usr/bin/env python3
"""Place the 39 backcountry spot pins from build/spots.md and draw a zone round each one.

Every pin starts from a named OpenStreetMap feature (its OSM id is recorded). Most zones follow the terrain: from a
start point given in words by the spot list (e.g. "150 m east of the hut"), the script traces the line of steepest
descent on the elevation model (the fall line, which follows gullies), and the zone is that line widened by W metres
each side. The pin sits on the traced line, so it is about W metres inside the zone. Ridge and trail spots use the OSM
line itself. Spots whose source gives only a name or a rough direction are marked estimate (dashed outline).

Writes app/data/guide.json (zones, pins and in-bounds notes) and build/spots-table.md (the check table).
Usage: python3 build/zones.py
"""
import json, math, os, sys
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import transform, unary_union

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'build'))
import dem as D

OSM = json.load(open(os.path.join(ROOT, 'build', 'cache', 'osm_named.json')))
EXTRA = {  # unnamed OSM features used as anchors (id: (lon, lat, what)), read from the same OSM API download
    'node/10223164266': (147.13302, -36.97492, 'memorial cross (historic=memorial, memorial=cross)'),
    'way/972217346': (147.12795, -36.97514, 'tower on the Mt Hotham summit (man_made=tower)'),
    'node/12787277230': (147.13757, -36.97456, 'car park, old_name Loch Car Park'),
    'node/8780289209': (147.15424, -36.99315, 'bus stop ref 8'),
    'node/8780289211': (147.16794, -36.99455, 'bus stop ref 10'),
    'way/860268886': (147.16275, -36.99449, 'resort depot (landuse=industrial, industrial=depot)'),
    'node/8017907307': (147.12136, -36.97603, 'car park beside Diamantina Hut'),
    'node/5235848596': (147.11297, -36.99054, 'Blowhard Hut'),
    'node/251151285': (147.15793, -36.94086, 'Red Robin Mine'),
    'node/2614544534': (147.12108, -36.96613, 'unnamed peak 1761 m'),
}
BYID = {f"{f['type']}/{f['id']}": f for f in OSM}


def geom(oid):
    if oid in EXTRA:
        return EXTRA[oid][:2]
    g = BYID[oid]['geom']
    return g


def name_of(oid):
    if oid in EXTRA:
        return EXTRA[oid][2]
    return BYID[oid]['tags'].get('name', oid)


def pt(oid, end=None):
    """A point for an OSM feature: the node, a way's midpoint, or one end ('first'/'last'/'low'/'high')."""
    g = geom(oid)
    if isinstance(g[0], (int, float)):
        return tuple(g)
    if end == 'first': return tuple(g[0])
    if end == 'last': return tuple(g[-1])
    if end in ('low', 'high'):
        e0, e1 = elev(*g[0]), elev(*g[-1])
        lo, hi = (g[0], g[-1]) if e0 < e1 else (g[-1], g[0])
        return tuple(lo if end == 'low' else hi)
    return tuple(LineString(g).interpolate(0.5, normalized=True).coords[0]) if len(g) > 1 else tuple(g[0])


# ---------------------------------------------------------------- elevation (z15 mosaics from build/prefetch_dem.py)
REG = {}
for k in ('hotham', 'falls', 'perisher'):
    if not os.path.exists(os.path.join(ROOT, 'build', 'cache', 'dem', f'{k}_mosaic.npy')): continue
    d = np.load(os.path.join(ROOT, 'build', 'cache', 'dem', f'{k}_mosaic.npy'))
    ox, oy = map(int, open(os.path.join(ROOT, 'build', 'cache', 'dem', f'{k}_origin.txt')).read().split())
    d = np.where(np.isfinite(d), d, np.nanmean(d)).astype(np.float32)
    s = gaussian_filter(d, 4)   # about 15 m: follows gullies, ignores single-pixel noise
    gy, gx = np.gradient(s)
    REG[k] = (d, s, gx, gy, ox, oy)


def reg_of(lon, lat):
    for k, (d, s, gx, gy, ox, oy) in REG.items():
        fx, fy = D.lonlat_to_tilef(lon, lat, 15)
        px, py = (fx - ox) * 256, (fy - oy) * 256
        if 5 < px < d.shape[1] - 5 and 5 < py < d.shape[0] - 5:
            return k, px, py
    raise ValueError(f'no DEM at {lon},{lat}')


def elev(lon, lat):
    k, px, py = reg_of(lon, lat)
    return float(map_coordinates(REG[k][0], [[py], [px]], order=1)[0])


def px_to_ll(k, px, py):
    ox, oy = REG[k][4], REG[k][5]
    return D.tilef_to_lonlat(ox + px / 256, oy + py / 256, 15)


# ---------------------------------------------------------------- local metric frame
def to_m(lat0):
    k = math.cos(math.radians(lat0))
    return (lambda x, y, z=None: ((x * 111320 * k), (y * 110540))), (lambda x, y, z=None: (x / (111320 * k), y / 110540))


def offset(lon, lat, bearing, dist):
    b = math.radians(bearing)
    return lon + dist * math.sin(b) / (111320 * math.cos(math.radians(lat))), lat + dist * math.cos(b) / 110540


def fall_line(lon, lat, length):
    """Steepest-descent path from (lon, lat), up to `length` metres along the ground."""
    k, px, py = reg_of(lon, lat)
    d, s, gx, gy, ox, oy = REG[k]
    pxm = 156543.03392 * math.cos(math.radians(lat)) / 2 ** 15 / 256 * 256 / 256  # metres per pixel
    pxm = 2 * math.pi * 6378137 * math.cos(math.radians(lat)) / (256 * 2 ** 15)
    pts = [(lon, lat)]; walked = 0.0; last = None
    for _ in range(int(length / pxm * 3)):
        ux = map_coordinates(gx, [[py], [px]], order=1)[0]; uy = map_coordinates(gy, [[py], [px]], order=1)[0]
        n = math.hypot(ux, uy)
        if n < 1e-4: break
        dx, dy = -ux / n, -uy / n
        if last is not None:   # damp zig-zag across gully floors
            dx, dy = 0.6 * dx + 0.4 * last[0], 0.6 * dy + 0.4 * last[1]; m = math.hypot(dx, dy); dx, dy = dx / m, dy / m
        last = (dx, dy); px += dx; py += dy; walked += pxm
        pts.append(px_to_ll(k, px, py))
        if walked >= length: break
    return pts


def face_of(path, n=40):
    """Mean downhill direction of the smoothed terrain along a path (circular mean, weighted by slope)."""
    line = LineString(path) if len(path) > 1 else None
    pts = [line.interpolate(i / n, normalized=True).coords[0] for i in range(n + 1)] if line else path
    sx = sy = 0.0
    for lon, lat in pts:
        k, px, py = reg_of(lon, lat); gx, gy = REG[k][2], REG[k][3]
        ux = map_coordinates(gx, [[py], [px]], order=1)[0]; uy = map_coordinates(gy, [[py], [px]], order=1)[0]
        sx += -ux; sy += uy      # image rows grow southward, so north = -row
    if math.hypot(sx, sy) < 1e-6: return 'flat'
    return compass((math.degrees(math.atan2(sx, sy)) + 360) % 360)


def bearing_of(a, b):
    lat0 = (a[1] + b[1]) / 2
    dx = (b[0] - a[0]) * 111320 * math.cos(math.radians(lat0)); dy = (b[1] - a[1]) * 110540
    return (math.degrees(math.atan2(dx, dy)) + 360) % 360


def compass(b):
    return ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][int((b + 22.5) % 360 // 45)]


# ---------------------------------------------------------------- the spots
MJ = 'https://themountainjournal.com/sidecountry-stash-at-hotham/'
MJF = 'https://themountainjournal.com/2012/07/16/side-country-stash-falls-creek/'
PHH = 'https://www.powderhounds.com/Other/Australia/Mt-Hotham/Ski-Resort.aspx'
PHHA = 'https://www.powderhounds.com/Other/Australia/Mt-Hotham/Activities-Tours.aspx'
PHF = 'https://www.powderhounds.com/Other/Australia/Falls-Creek/Skiing.aspx'
PHP = 'https://www.powderhounds.com/Other/Australia/Perisher/Skiing.aspx'
PHPA = 'https://www.powderhounds.com/Other/Australia/Perisher/activities-tours.aspx'

# Each spot: how the start point is found (anchor OSM id, optional end of a way, bearing and distance from it), then
# the shape: ('fall', length m) traces the fall line; ('line', [points]) uses a given line; ('disc', radius m).
# W = half-width of the zone in metres. 'pin' = where on the line the pin goes (0 start, 1 end).
SPOTS = [
 dict(id='H01', resort='hotham', name='Mt Blowhard', anchor='node/2864673996', at=(90, 120), shape=('fall', 900), W=260,
      note='East-facing slopes off Mt Blowhard: two main gully systems and a southern ridge, the southern face steeper.',
      access='Park at Blowhard Hut (signed Chain Bay 1) and follow the ridge south to the summit.', exit='Walk back up the Great Alpine Road to the car.',
      source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='E'),
 dict(id='H02', resort='hotham', name='Blowhard Hut east face', anchor='node/5235848596', at=(90, 150), shape=('fall', 700), W=240,
      note='East face below Blowhard Hut: the southern part of the basin that runs north to the south side of Mt Baldy.',
      access='Park at Blowhard Hut; ski or walk the old road beside the sealed road.', exit='', source='Mountain Journal', url=MJ, aspect='E'),
 dict(id='H03', resort='hotham', name='East face at highpoint 1692 m', anchor='node/5235848596', anchor2='node/2864673998', at=('mid', 270, 120),
      shape=('fall', 600), W=300, estimate=True,
      note='Middle of the same basin, near highpoint 1692 m, marked by two tall snow poles. No 1692 m spot height in OpenStreetMap, so placed midway between Blowhard Hut and Little Mount Baldy.',
      access='As for Blowhard Hut east face.', exit='', source='Mountain Journal', url=MJ, aspect='E'),
 dict(id='H04', resort='hotham', name='Far north-east gully, Baldy Hollow', anchor='node/10213861627', at=(200, 250), shape=('fall', 600), W=300, estimate=True,
      note="Gully at the far north-eastern end of the basin below the road between Blowhard and Mt Baldy.",
      access='From a small pull-in as you drive out of Baldy Hollow.', exit='', source='Mountain Journal', url=MJ, aspect='E'),
 dict(id='H05', resort='hotham', name='Little Baldy north side', anchor='node/2864673998', at=(320, 200), shape=('fall', 700), W=240,
      note='North-facing forested slope; the main gully runs north from the saddle just west of the summit.',
      access='Park at the Mt Baldy lookout or Baldy Hollow.', exit='Kick steps roughly east to Baldy Hollow, or up and right to the Great Alpine Road.',
      source='Mountain Journal', url=MJ, aspect='N'),
 dict(id='H06', resort='hotham', name='Hotham south-west face', anchor='node/251145941', anchor2='node/10213861627', shape=('line', ['node/251145941', 'node/10213861627'], 225, 120), W=260,
      note="Mt Hotham's south-west face.",
      access='From the village via the Summit lift line and Australia Drift, from the Loch car park via the top of the Summit chair, or from the Diamantina car park.',
      exit='Climb back to the Great Alpine Road at Baldy Hollow. A reader comment says the run down to Baldy Hollow comes off Mt Baldy.',
      source='Mountain Journal (and a reader comment)', url=MJ, aspect='SW'),
 dict(id='H07', resort='hotham', name='Dargo Bowl', anchor='way/972217346', at=(180, 200), shape=('fall', 1000), W=260,
      note='A broad, deep gully system due south of the fire tower.', access='Head due south from the fire tower on the summit.',
      exit='Climb back to the summit, or with a lift pass climb the ridge on your right and traverse to the base of the Drift T-bar.',
      source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H08', resort='hotham', name='Dargo West Face', anchor='way/972217346', at=(150, 750), shape=('fall', 600), W=300, estimate=True,
      note='East of Dargo Bowl. The source gives no access or exit; placed east of Dargo Bowl.', access='', exit='', source='Mountain Journal', url=MJ, aspect='W'),
 dict(id='H09', resort='hotham', name='Australia Drift (valley below the Drift lift)', anchor='way/215035963', end='low', at=(180, 60), shape=('fall', 600), W=240,
      note='The valley below the Drift lift, further east toward the village. Powderhounds describes cliff lines below the Drift lift as backcountry.',
      access='', exit='', source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='S'),
 dict(id='H10', resort='hotham', name='The Razorback', anchor='way/23218693', shape=('way', 'way/23218693', 0.15, 0.85), W=300,
      note='The high, exposed ridge from Hotham to Mt Feathertop.', access='The southern end is a short walk or ski from the car spot by Diamantina Hut.',
      exit='', source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='ridge'),
 dict(id='H11', resort='hotham', name='Bon Accord Spur', anchor='way/110360505', end='last', along=('way/110360505', 0.93), at=(180, 180), shape=('fall', 600), W=260,
      note='A spur off the Razorback; its south face has runs close to the start of the ridge.', access='From the Razorback near its Hotham end.', exit='',
      source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H12', resort='hotham', name='Pink Hamberg (also spelled Pink Hamburg)', anchor='node/10223164266', at=(10, 450), shape=('fall', 1300), W=320, estimate=True,
      note='A ridge running north into the valley where a creek joins the Diamantina River. Orange pole 69 is not in OpenStreetMap, so placed north of the cross.',
      access='From the Mt Loch car park road, park in the layover on the left after the right-hand turn near the cross monument, then walk the road edge to orange pole 69.',
      exit='About 30 minutes; the last 50 m are steep, with skis on your back.', source='Mountain Journal', url=MJ, aspect='N'),
 dict(id='H13', resort='hotham', name="Rene's Lookout", anchor='node/2614541063', anchor2='node/2864673999', shape=('rel', [(150, -60), (700, -260), (820, -650)]), W=260, pin=0.55,
      note="Tree terrain reached by heading ESE through the trees from the saddle at Rene's Lookout, swinging south as you climb past Mount Little Blowhard. The source names the exit slope (north-east) but not the aspect of the runs; the outline follows the described climb.",
      access="Drive up from Harrietville and park on the left at the saddle after the climb from Dungey's Hollow (signed Chain Bay 2 and CRB Hills). Cross the road and head ESE.",
      exit='The north-eastern slope back to the Great Alpine Road.', source='Mountain Journal', url=MJ, aspect='exit NE'),
 dict(id='H14', resort='hotham', name='Eagle Ridge', anchor='way/76537015', end='high', shape=('ray', 270, 800), W=260, pin=0.45,
      note='A short ridge running west from the tops of the Gotcha and Keogh lifts. The slopes start about 200 m along the ridge toward the Razorback, with one more on skiers\' left about 200 m past the highpoint.',
      access='A short ski from the Loch car park, or from the top of the Heavenly Valley chair: veer left in the saddle and stay above the treeline.', exit='Climb out up Pee Gully.',
      source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='ridge'),
 dict(id='H15', resort='hotham', name='Pee Gully (exit)', anchor='way/76537015', end='high', at=(250, 450), shape=('fall', 500), W=300, estimate=True,
      note='Named as the climb-out from Eagle Ridge, with the run to its right. Not described further; placed below Eagle Ridge.', access='', exit='',
      source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H16', resort='hotham', name='Derrick Col', anchor='node/902209309', at=(315, 350), shape=('fall', 600), W=260,
      note='A gully that opens below a traverse north-west from the top of the Orchard.',
      access='From the Loch car park along the ski trail past the Gotcha and Keogh chairs and Tele Treat. With a lift pass: Orchard chair, under the ropes, traverse north-west until the gully opens below. Without a pass, skin almost to the top of the Orchard and veer skiers\' left.',
      exit='Climb to the unnamed hill above, drop into Watershed or Chirons, and ride the Orchard chair.', source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H17', resort='hotham', name='Unnamed hill above Derrick Col', anchor='node/902209309', at=(300, 250), shape=('disc', 320), W=0, estimate=True,
      note='A hill with no known name and views of Mt Loch; the climb-out point for the gullies below. Placed between the Orchard top and Derrick Col.',
      access='', exit='', source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H18', resort='hotham', name='Mt Loch east face', anchor='node/251157807', at=(90, 150), shape=('fall', 800), W=260,
      note="Runs off Mt Loch's eastern slopes and along the northern ridgeline toward Machinery Spur.",
      access='Several km from the Loch car park, or shorter from the top of the Orchard with a lift pass. Powderhounds: off-piste up to the top of Mt Loch from the top of the Orchard.',
      exit='', source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='E'),
 dict(id='H19', resort='hotham', name='Machinery Spur', anchor='way/323902486', shape=('line', ['node/251157807', 'node/251151285'], 70, 260), W=280,
      note="The ridge running north from Mt Loch's summit; the runs on its east side are the most obvious, with steeper chutes near the Red Robin mine.",
      access='Follow the 4WD track to a saddle, then a short walk or skin to the summit.', exit='About a 1-hour skin back to the Orchard chair.',
      source='Mountain Journal', url=MJ, aspect='E'),
 dict(id='H20', resort='hotham', name='Mt Loch south-eastern flanks', anchor='node/902209309', anchor2='way/1021024288', at=('mid', 90, 250), shape=('fall', 800), W=300, estimate=True,
      note='The south-eastern flanks of Mt Loch, toward the Cobungra River headwaters. Pole 63 is not in OpenStreetMap, so placed from the pole line midway between the Orchard top and Derrick Hut.',
      access='Follow the pole line from the top of the Orchard toward Derrick Hut; at about pole 63 head due east.', exit='', source='Mountain Journal', url=MJ, aspect='E'),
 dict(id='H21', resort='hotham', name='Swindler Shutes (also called Workshop Shutes)', anchor='way/1021024288', at=(45, 200), shape=('fall', 600), W=300, estimate=True,
      note='On Mt Loch near Derrick Hut, with a similar aspect to the Little Higginbotham slopes.', access='', exit='', source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H22', resort='hotham', name='Avalanche Gully', anchor='way/1117761909', shape=('way', 'way/1117761909', 0, 1), W=220,
      note='Directly below the Mt Hotham Race Club building at the base of the Summit chair.', access='Most people enter from the base of the Australia Drift tow.', exit='',
      source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H23', resort='hotham', name="Women's Downhill", anchor='way/215029600', end='high', at=(225, 150), shape=('ray', 200, 800), W=260,
      note='The open bowl between the two ridges running south-west from Mt Higginbotham, then left through the trees to the cleared line. South-facing, between Central Hotham and The General.',
      access='From the top of the Big D chair, past the towies hut, beyond the rope.', exit='', source='Mountain Journal; Powderhounds (Mt Hotham)', url=MJ, aspect='S'),
 dict(id='H24', resort='hotham', name='Mt Higginbotham south side', anchor='node/3008179415', at=(200, 180), shape=('fall', 900), W=260,
      note="Ridges running west and south-west from the summit drop into the Dargo catchment; Women's Downhill is on this side.", access='', exit='',
      source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H25', resort='hotham', name='Little Mount Higginbotham', anchor='node/3008179409', at=(160, 120), shape=('fall', 600), W=240,
      note='A short, steep hill above Davenport village.', access='A short, steep climb from the road near bus stop 8.',
      exit='The Hotham to Dinner Plain ski trail at the bottom.', source='Mountain Journal', url=MJ, aspect=''),
 dict(id='H26', resort='hotham', name='Davenport valley 1 (behind the road works depot)', anchor='way/860268886', at=(180, 150), shape=('fall', 700), W=240,
      note='The first of two broad south-facing valleys between the last Davenport lodges and the Whitey and Slatey car parks.',
      access='From the Hotham to Dinner Plain ski trail; the village bus gets you to the start.', exit='', source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H27', resort='hotham', name='Davenport valley 2 (near bus stop 10)', anchor='node/8780289211', at=(200, 200), shape=('fall', 700), W=240,
      note='The second valley, near bus stop 10, about 80 m up on the Hotham village side.', access='As for Davenport valley 1.', exit='',
      source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H28', resort='hotham', name='Mother Johnsons', anchor='node/8733073521', along=('way/23218788', 0.25), at=(180, 150), shape=('fall', 900), W=320, estimate=True,
      note='The south side of the Dinner Plain to Hotham ridge. The source names no single high point, so placed south of the Brabralung Trail near Mother Johnson Flat.',
      access='Follow the Brabralung Trail, then head south from any obvious high point.', exit='', source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H29', resort='hotham', name='JB Plain', anchor='node/251157554', along=('way/23218788', 0.72), at=(180, 300), shape=('fall', 800), W=320, estimate=True,
      note='As for Mother Johnsons, from the JB Plain end of the Brabralung Trail.', access='Follow the Brabralung Trail from the JB Plain end, then head south.', exit='',
      source='Mountain Journal', url=MJ, aspect='S'),
 dict(id='H30', resort='hotham', name='The Twins', anchor='node/2864672513', shape=('ray', 80, 1400), W=320, pin=0.35,
      note='A day tour that climbs the east ridge of The Twins (reader comment).', access='Climb the east ridge.',
      exit='Retreat down the old jeep track to Mt Murray Road, then skin back via Mt St Bernard.', source='Reader comment on Mountain Journal', url=MJ, aspect='ridge'),
 dict(id='H31', resort='hotham', name='Golden Point', anchor='way/1087639576', shape=('way', 'way/1087639576', 0, 1), W=260,
      note='Treed slackcountry after a short hike, ending just opposite the Blue Ribbon and Village lifts; a reader comment describes east-facing gullies.',
      access='A short hike.', exit='Ends opposite the Blue Ribbon and Village lifts.', source='Powderhounds (Mt Hotham); reader comment on Mountain Journal', url=PHH, aspect='E'),
 dict(id='H32', resort='hotham', name='Chute south of Spargos', anchor='way/777609332', shape=('rel', [(-420, -300), (-330, -600), (-250, -900)]), W=260, estimate=True,
      note="An east-facing gully south of Spargo's (reader comment). Placed south of the Spargo's run in OpenStreetMap.", access='', exit='',
      source='Reader comment on Mountain Journal', url=MJ, aspect='E'),
 dict(id='F01', resort='falls-creek', name='Mt McKay', anchor='node/620511745', at=(0, 0), shape=('disc', 650), W=0, estimate=True,
      note="Powderhounds names Mt McKay's backcountry as the only real expert terrain at Falls Creek, with chutes and other steeps. No aspect given, so the outline is a circle round the summit.",
      access='', exit='', source='Powderhounds (Falls Creek)', url=PHF, aspect=''),
 dict(id='F02', resort='falls-creek', name='Spion Kopje', anchor='node/619626521', at=(0, 0), shape=('disc', 550), W=0, estimate=True,
      note='Named only in a photo caption, "Spion Kopje from Falls Creek". No access or exit given.', access='', exit='',
      source='Mountain Journal, "Side country stash: Falls Creek" (2012)', url=MJF, aspect=''),
 dict(id='P01', resort='perisher', name='Blue Cow T-bar backside', anchor='way/128595236', end='high', at=(0, 150), shape=('fall', 900), W=260,
      note='Over the backside from the Blue Cow T-bar, down to the road through trees.', access='From the top of the Blue Cow T-bar.', exit='The road (Guthega Road).',
      source='Powderhounds (Perisher)', url=PHP, aspect='N'),
 dict(id='P02', resort='perisher', name='Mt Perisher backside to Guthega', anchor='node/1379897854', shape=('line', ['node/1379897854', 'node/113372985'], 0, 0), W=320, pin=0.4,
      note='Routes off the backside of Mt Perisher down to Guthega.', access='From the top of Mt Perisher.', exit='Guthega.',
      source='Powderhounds (Perisher)', url=PHP, aspect='NW'),
 dict(id='P03', resort='perisher', name="Eyre area, wide skiers' right", anchor='way/4953675', end='high',
      shape=('line', ['way/4953675:high', 'way/1530480609'], 0, 0), W=330, pin=0.5, estimate=True,
      note="Out wide skiers' right from the Eyre area, ending on the snow-covered road; terrain about as mellow as in-bounds. Placed between the top of the Eyre T-bar and Kosciuszko Road.",
      access='From the Eyre area.', exit='The snow-covered Kosciuszko Road.', source='Powderhounds (Perisher)', url=PHP, aspect=''),
 dict(id='P04', resort='perisher', name='The Paralyser', anchor='node/321921684', at=(0, 0), shape=('disc', 500), W=0, estimate=True,
      note='Near the peak of The Paralyser: a sought-after sidecountry zone that takes a little more effort. No aspect given, so the outline is a circle round the summit.',
      access='', exit='', source='Powderhounds (Perisher)', url=PHP, aspect=''),
 dict(id='P05', resort='perisher', name='Guthega trailhead (Main Range backcountry)', anchor='node/113372985', at=(250, 500), shape=('disc', 700), W=0, estimate=True,
      note='Guthega is the trailhead to Main Range backcountry terrain, entirely human-powered. No named runs given; the outline marks the trailhead side of the Main Range.',
      access='From Guthega.', exit='', source='Powderhounds (Perisher), Lifts & Terrain and Activities & Tours', url=PHPA, aspect=''),
]

INBOUNDS = [  # (resort, name as the source gives it, OSM id or None)
 ('hotham', "Mary's Slide (Extreme Zone)", 'way/777204728'), ('hotham', "Lindsay's (Extreme Zone, trees)", 'way/778492788'),
 ('hotham', 'Heavenly Valley off-piste lines', 'way/76537020'), ('hotham', 'One Tree Hill', 'way/777609333'),
 ('hotham', 'Gotcha Face', 'way/778513088'), ('hotham', 'The Chute', 'way/777215223'),
 ('falls-creek', 'The Maze', None), ('falls-creek', 'Tree skiing off the International poma', 'way/25500166'),
 ('perisher', "Devil's Playground", 'way/1395141072'), ('perisher', 'Rock Garden', 'way/710889566'),
 ('perisher', 'The face off the Olympic T-bar', 'way/172509197'), ('perisher', 'Kamikaze', 'way/370553322'),
 ('perisher', 'Double Trouble', 'way/179251326'),
]
INB_SRC = {'hotham': PHH, 'falls-creek': PHF, 'perisher': PHP}


def parse_point(spec):
    if ':' in spec:
        oid, end = spec.split(':'); return pt(oid, end)
    return pt(spec)


def build_spot(s):
    if 'along' in s:
        wid, frac = s['along']; base = tuple(LineString(geom(wid)).interpolate(frac, normalized=True).coords[0])
    elif s.get('at') and s['at'][0] == 'mid':
        a, b = pt(s['anchor']), pt(s['anchor2']); base = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    else:
        base = pt(s['anchor'], s.get('end'))
    at = s.get('at')
    start = base
    if at:
        brg, dist = (at[1], at[2]) if at[0] == 'mid' else at
        start = offset(base[0], base[1], brg, dist)
    kind = s['shape'][0]
    if kind == 'fall':
        path = fall_line(start[0], start[1], s['shape'][1])
    elif kind == 'way':
        _, wid, f0, f1 = s['shape']; L = LineString(geom(wid))
        path = [L.interpolate(f0 + (f1 - f0) * i / 60, normalized=True).coords[0] for i in range(61)]
    elif kind == 'line':
        _, ends, brg, dist = s['shape']
        a, b = parse_point(ends[0]), parse_point(ends[1])
        if dist: a, b = offset(a[0], a[1], brg, dist), offset(b[0], b[1], brg, dist)
        path = [a, b]
    elif kind == 'rel':   # a path given as (east, north) metre offsets from the anchor point
        path = [offset(*offset(base[0], base[1], 90, dx), 0, dy) for dx, dy in s['shape'][1]]
    elif kind == 'ray':
        _, brg, dist = s['shape']; path = [start, offset(start[0], start[1], brg, dist)]
    elif kind == 'disc':
        path = [start]
    lat0 = start[1]; fw, bw = to_m(lat0)
    if kind == 'disc':
        zone_m = Point(fw(*start)).buffer(s['shape'][1], 48); pin = start
    else:
        line = LineString(path); lm = transform(fw, line)
        zone_m = lm.buffer(s['W'], 24)
        pin = tuple(line.interpolate(s.get('pin', 0.5), normalized=True).coords[0])
    zone_m = zone_m.simplify(8)
    zone = transform(bw, zone_m)
    inside = zone_m.exterior.distance(Point(fw(*pin)))
    if kind == 'fall' and len(path) > 2:
        traced = 'fall line ' + compass(bearing_of(path[0], path[-1]))
        drop = elev(*path[0]) - elev(*path[-1])
    else:
        traced = 'slopes face ' + face_of(path if kind != 'disc' else [offset(start[0], start[1], b_, d_) for b_ in range(0, 360, 30) for d_ in (150, 300)])
        drop = None
    return dict(pin=pin, zone=zone, inside=inside, path=path, traced=traced, drop=drop, base=base)


def main():
    feats, rows = [], []
    nest = 0
    only = sys.argv[1] if len(sys.argv) > 1 else ''
    for s in SPOTS:
        if not s['id'].startswith(only): continue
        r = build_spot(s)
        est = bool(s.get('estimate'))
        nest += est
        anchors = [s['anchor']] + ([s['anchor2']] if s.get('anchor2') else []) + ([s['along'][0]] if s.get('along') else [])
        anchor_txt = '; '.join(f"{name_of(a)} (OSM {a})" for a in anchors)
        props = dict(id=s['id'], kind='spot', resort=s['resort'], name=s['name'], note=s['note'], access=s['access'], exit=s['exit'],
                     source=s['source'], source_url=s['url'], anchor=anchor_txt, estimate=est)
        feats.append({'type': 'Feature', 'properties': {**props, 'kind': 'zone'}, 'geometry': mapping(r['zone'])})
        feats.append({'type': 'Feature', 'properties': props, 'geometry': {'type': 'Point', 'coordinates': [round(r['pin'][0], 6), round(r['pin'][1], 6)]}})
        if s['shape'][0] == 'fall': how = f"start {s['at'][-1] if s.get('at') else 0} m at {s['at'][-2] if s.get('at') else 0}° from anchor, fall line {s['shape'][1]} m"
        elif s['shape'][0] == 'disc': how = f"circle {s['shape'][1]} m round anchor" + (f" (offset {s['at'][1]} m)" if s.get('at') and s['at'][1] else '')
        else: how = {'way': 'the OSM line itself', 'line': 'straight line between the anchors' + (f" moved {s['shape'][3]} m at {s['shape'][2]}°" if s['shape'][0] == 'line' and s['shape'][3] else ''), 'ray': f"line {s['shape'][-1] if s['shape'][0] == 'ray' else ''} m from the anchor at {s['shape'][1] if s['shape'][0] == 'ray' else ''}°", 'rel': 'route drawn as metre offsets from the anchor, following the written description'}[s['shape'][0]]
        rows.append((s, r, anchor_txt, how, est))
    for res, nm, oid in INBOUNDS:
        if not oid or only: continue
        p = pt(oid)
        feats.append({'type': 'Feature', 'properties': dict(kind='inbounds', resort=res, name=nm, note='In-bounds off-piste named by Powderhounds.',
                      source='Powderhounds', source_url=INB_SRC[res], anchor=f"{name_of(oid)} (OSM {oid})", estimate=False),
                      'geometry': {'type': 'Point', 'coordinates': [round(p[0], 6), round(p[1], 6)]}})
    out = {'type': 'FeatureCollection', 'generated': '2026-12-21', 'source': 'build/spots.md (Google Doc version of 21 Dec 2026)', 'features': feats}
    json.dump(out, open(os.path.join(ROOT, 'app', 'data', 'guide.json'), 'w'), separators=(',', ':'))
    json.dump({'zones': {s['id']: mapping(r['zone']) for s, r, *_ in rows}}, open(os.path.join(ROOT, 'build', 'zones.geojson.json'), 'w'))
    L = ['| ID | Resort | Pin (lat, lon) | Placement | Zone | Inside by (m) | Terrain (from the elevation model) | Described aspect | Source |', '|---|---|---|---|---|---:|---|---|---|']
    for s, r, anchor_txt, how, est in rows:
        L.append(f"| {s['id']} | {s['resort']} | {r['pin'][1]:.5f}, {r['pin'][0]:.5f} | {'estimate from ' if est else ''}{anchor_txt}; {how} | "
                 f"{s['id']} {s['name']}{' (estimate, dashed)' if est else ''} | {r['inside']:.0f} | "
                 f"{r['traced'] + (f', drops {r['drop']:.0f} m' if r['drop'] is not None else '')} | {s['aspect'] or 'not given'} | [{s['source']}]({s['url']}) |")
    L.append(f"\n{len(rows)} spots, {nest} estimates. Smallest margin {min(r['inside'] for _, r, *_ in rows):.0f} m.")
    open(os.path.join(ROOT, 'build', 'spots-table.md'), 'w').write('\n'.join(L) + '\n')
    print('\n'.join(L))
    if not only: write_guide_html()


def write_guide_html():
    """app/guide.html: the spot list as a readable page (from the same data as the map)."""
    import html
    e = html.escape
    style = open(os.path.join(ROOT, 'build', 'guide-style.css')).read()
    names = {'hotham': 'Mount Hotham', 'falls-creek': 'Falls Creek', 'perisher': 'Perisher'}
    msc = 'https://mountainsafetycollective.org/backcountry-conditions-reports'
    H = ['<!DOCTYPE html>\n<html lang="en-AU">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
         '<title>Guide notes · Hotham, Falls Creek &amp; Perisher</title>', f'<style>\n{style}</style>\n</head>\n<body>\n<main>',
         '<a class="back" href="./" onclick="if (window.parent !== window) { parent.document.getElementById(\'guidebox\').hidden = true; return false; }">‹ Map</a>',
         '<h1>Guide notes</h1>',
         '<p class="warn"><b>A map reference, not route advice.</b> These are places named in published guides and reader comments, paraphrased. '
         'They carry no safety rating and say nothing about conditions. Before any trip read the '
         f'<a href="{msc}" target="_blank" rel="noopener">Mountain Safety Collective backcountry conditions report</a>.</p>',
         '<p class="rule">Solid outline: placed from named OpenStreetMap features and the written aspect, access and exit. '
         'Dashed outline marked (estimate): the source gives only a name or a rough direction, so it may be several hundred metres off. '
         'Spot list version: Google Doc of 21 Dec 2026 (build/spots.md).</p>']
    for res in ('hotham', 'falls-creek', 'perisher'):
        H.append(f'<h2>{names[res]}</h2>')
        for s in SPOTS:
            if s['resort'] != res: continue
            est = ' <span class="t est">estimate</span>' if s.get('estimate') else ''
            row = lambda k, v: f'<p class="rule"><b>{k}:</b> {e(v)}</p>' if v else ''
            H.append(f'<div class="card"><h3><span class="t zone">{s["id"]}</span> {e(s["name"])}{est}</h3><p>{e(s["note"])}</p>'
                     f'{row("Access", s["access"])}{row("Exit", s["exit"])}<p class="rule">Source: <a href="{s["url"]}" target="_blank" rel="noopener">{e(s["source"])}</a></p></div>')
        inb = [n for r_, n, _ in INBOUNDS if r_ == res]
        H.append(f'<details><summary>In-bounds off-piste named by Powderhounds</summary><ul>' + ''.join(f'<li>{e(n)}</li>' for n in inb) +
                 f'</ul><p class="rule">Inside the resort boundary, so no outline; purple dots on the map where OpenStreetMap names the run or lift. '
                 f'<a href="{INB_SRC[res]}" target="_blank" rel="noopener">Powderhounds</a></p></details>')
    H.append('<h2>Sources</h2><ul>' + ''.join(f'<li><a href="{u}" target="_blank" rel="noopener">{e(n)}</a></li>' for n, u in [
        ('Mountain Journal, "Sidecountry stash at Hotham"', MJ), ('Mountain Journal, "Side country stash: Falls Creek" (2012)', MJF),
        ('Powderhounds, Mt Hotham Lifts & Terrain', PHH), ('Powderhounds, Mt Hotham Activities & Tours', PHHA), ('Powderhounds, Falls Creek Lifts & Terrain', PHF),
        ('Powderhounds, Perisher Lifts & Terrain', PHP), ('Powderhounds, Perisher Activities & Tours', PHPA)]) + '</ul>')
    H.append('<p class="rule">Pins and outlines: placed by this app\'s build script (build/zones.py) from OpenStreetMap features (© OpenStreetMap contributors, ODbL) '
             'and the Vicmap and NSW elevation models. Not official.</p>\n</main>\n</body>\n</html>\n')
    open(os.path.join(ROOT, 'app', 'guide.html'), 'w').write('\n'.join(H))


if __name__ == '__main__':
    main()
