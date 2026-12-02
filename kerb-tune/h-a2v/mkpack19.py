"""mkpack19.py <v19 a2a.geojson>: per-line review pack (rev-1202b drawing model): every v19 line at 12 m from start, middle, 12 m from end (one crop
under 45 m), plus 3 controls (a main line >= 40 m moved 4.5 m away from its road), shuffled. Images a2-main/pack-v19/, key a2-main/pack-v19-key/key.json"""
import json, gzip, io, os, sys, urllib.request, random, numpy as np
from shapely.geometry import shape, LineString, box
from shapely.strtree import STRtree
from pyproj import Transformer
from PIL import Image, ImageDraw
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive'); import kerbmain as km
T = Transformer.from_crs(7844, 7856, always_xy=True); INV = Transformer.from_crs(7856, 3857, always_xy=True); ORG = 20037508.342789244
N = '/mnt/project-files/.notes/kerb-top10/a2-main/'; PK = N + 'pack-v19/'; KD = N + 'pack-v19-key/'; os.makedirs(PK, exist_ok=True); os.makedirs(KD, exist_ok=True)
NEW = [(f['properties'], LineString([T.transform(*c) for c in f['geometry']['coordinates']])) for f in json.load(open(sys.argv[1]))['features']]
BB = box(331500, 6249500, 336500, 6256500); OTH = []
for f in json.load(gzip.open('/mnt/project-files/derived-layers/kerbs/nsw-2026-12-02/kerbs-nsw.geojson.gz'))['features']:
    g = shape(f['geometry'])
    for q in getattr(g, 'geoms', [g]):
        if q.intersects(BB) if abs(q.bounds[0]) > 1000 else box(151.1, -33.9, 151.3, -33.8).intersects(q):
            OTH.append(LineString([T.transform(*c[:2]) for c in q.coords]))
C = {}
def tile(z, tx, ty):
    k = (z, tx, ty)
    if k in C: return C[k]
    t = None
    for _ in range(3):
        try: t = np.asarray(Image.open(io.BytesIO(urllib.request.urlopen(f"https://maps.six.nsw.gov.au/arcgis/rest/services/public/NSW_Imagery/MapServer/tile/{z}/{ty}/{tx}", timeout=30).read())).convert('RGB')); break
        except Exception: pass
    if t is None: t = np.full((256, 256, 3), 128, np.uint8)
    C[k] = t; return t
def crop(cx, cy, S=60, PX=600, Z=20):
    res = 2 * ORG / 256 / 2 ** Z; xs = cx - S / 2 + (np.arange(PX) + .5) * S / PX; ys = cy + S / 2 - (np.arange(PX) + .5) * S / PX
    X, Y = np.meshgrid(xs, ys); mx, my = INV.transform(X, Y); c = ((mx + ORG) / res).astype(int); r = ((ORG - my) / res).astype(int); o = np.zeros((PX, PX, 3), np.uint8)
    for tx in range(c.min() // 256, c.max() // 256 + 1):
        for ty in range(r.min() // 256, r.max() // 256 + 1):
            t = tile(Z, tx, ty); m = (c // 256 == tx) & (r // 256 == ty); o[m] = t[r[m] % 256, c[m] % 256]
    return Image.fromarray(o)
def draw(cx, cy, judged, thin, name, S=60, PX=600):
    im = crop(cx, cy, S, PX); d = ImageDraw.Draw(im); B = box(cx - S / 2, cy - S / 2, cx + S / 2, cy + S / 2)
    P = lambda x, y: ((x - cx + S / 2) * PX / S, (cy + S / 2 - y) * PX / S)
    for g in thin:
        if g.intersects(B): d.line([P(*c) for c in g.coords], fill=(255, 230, 0), width=2)
    d.line([P(*c) for c in judged.coords], fill=(255, 0, 255), width=5); im.save(name, quality=88)
jobs = []
for i, (p, g) in enumerate(NEW):
    pts = [g.interpolate(.5, normalized=True)] if g.length < 45 else [g.interpolate(12), g.interpolate(.5, normalized=True), g.interpolate(g.length - 12)]
    for k, q in enumerate(pts): jobs.append(dict(id=p['id'], road=p['road'], kind='line ' + (['middle'] if len(pts) == 1 else ['12 m from start', 'middle', '12 m from end'])[k], x=q.x, y=q.y, ctl=None, i=i))
random.seed(20261219)
roads = [q for pp, g in km.read_any('/tmp/w/fix/in/in/roads', BB.bounds) if int(pp.get('roadontype', 1)) == 1 and int(pp.get('functionhierarchy', 9)) <= 7 for q in km.ks.parts(g)]; RT = STRtree(roads)
mains = [i for i, (p, g) in enumerate(NEW) if p['road'] == 'main' and g.length >= 40]; random.shuffle(mains); nc = 0
for i in mains:
    if nc == 3: break
    g = NEW[i][1]; m = g.interpolate(0.5, normalized=True); r = roads[RT.nearest(m)]
    c = [x for x in (g.offset_curve(4.5), g.offset_curve(-4.5)) if x.geom_type == 'LineString']
    if not c: continue
    gg = max(c, key=lambda x: r.distance(x.interpolate(0.5, normalized=True))); q = gg.interpolate(0.5, normalized=True)
    jobs.append(dict(id=NEW[i][0]['id'], road='main', kind='control', x=q.x, y=q.y, ctl='moved 4.5 m away from the road', i=i, geom=gg)); nc += 1
random.shuffle(jobs); key = []
for n, j in enumerate(jobs, 1):
    judged = j.pop('geom', None) or NEW[j['i']][1]
    thin = OTH + [g for k, (p, g) in enumerate(NEW) if k != j['i'] or j['ctl']]
    draw(j['x'], j['y'], judged, thin, PK + f'c{n:02d}.jpg')
    key.append(dict(n=n, id=j['id'], road=j['road'], kind=j['kind'], control=j['ctl'], x=round(j['x'], 1), y=round(j['y'], 1)))
json.dump(key, open(KD + 'key.json', 'w'), indent=0); print('crops', len(key), 'controls', nc)
