"""A1 kerb coverage table: per top-20 suburb box, street km split by who has a kerb (official / OpenFetch / none) and why.

  python3 -I a1cover.py <nsw|vic> <derived-layers/kerbs dir> [workdir]

Street base: NSW Spatial Services centrelines (functionhierarchy 1-6) or Vicmap TR_ROAD (class_code 0-6, not ford/trail/ferry),
sampled every 5 m inside the 2 km ship box (ship-<state>/top20.md). Covered = a kerb within 15 m (same rule as kerbcover.py).
Order per sample: official kerb, else current OpenFetch version, else none. Official = Parramatta kerb lines (NSW; read in 4326,
datum slack ~1.5 m is far under 15 m) and City of Melbourne 'Road Kerb' polygons (Vic). No other top-20 council publishes kerbs.
Cause of a none sample, first match: cul-de-sac (local street ending in a dead end), main road (NSW hierarchy 1-4, Vic class 0-3),
dropped (an earlier published version had a kerb within 15 m, the current one has not), never traced (no kerb of the current version
within the same 1 km square), else skipped inside the traced area (canopy, narrow, guards: needs ring verdicts to split).
Prints CSV; rank,suburb,street_km,official_km,openfetch_km,none_km,cul_de_sac,main_road,dropped,never_traced,skipped.
"""
import csv, glob, gzip, json, os, re, sys, time, urllib.parse, urllib.request, collections
import numpy as np, shapely
from shapely.geometry import shape, box, LineString
from shapely.strtree import STRtree
from pyproj import Transformer

ST = sys.argv[1]
D = sys.argv[2]
W = sys.argv[3] if len(sys.argv) > 3 else f'a1-work-{ST}'
os.makedirs(W, exist_ok=True)
T = Transformer.from_crs(4326, 7856 if ST == 'nsw' else 7855, always_xy=True)
mga = lambda g: shapely.transform(g, lambda a: np.column_stack(T.transform(a[:, 0], a[:, 1])))


def get(url, fn):
    if not os.path.exists(fn):
        req = urllib.request.Request(url, headers={'User-Agent': 'openfetch-a1cover'})
        for t in range(4):
            try:
                open(fn, 'wb').write(urllib.request.urlopen(req, timeout=180).read()); break
            except Exception:
                if t == 3: raise
                time.sleep(3)
        time.sleep(0.2)
    return json.load(open(fn))


def boxes():
    out = []
    for l in open(f'{D}/ship-{ST}/top20.md'):
        m = re.match(r'(\d+),([^,]+),([^,]+),([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)', l)
        if m: out.append((int(m[1]), m[2], *map(float, m.groups()[5:])))
    return out


def paged(base, where, geom, fields, tag):
    F, o = [], 0
    while True:
        r = get(f'{base}/query?where={urllib.parse.quote(where)}&geometry={geom}&geometryType=esriGeometryEnvelope&inSR=4326'
                f'&outFields={fields}&outSR=4326&resultRecordCount=1000&resultOffset={o}&f=geojson', f'{W}/{tag}.{o}.json')
        F += r['features']; o += 1000
        if not r.get('exceededTransferLimit') and len(r['features']) < 1000: break
    return F


def lines_of(fs):
    out = []
    for f in fs:
        g = shape(f['geometry'])
        out += [mga(p) for p in getattr(g, 'geoms', [g]) if not p.is_empty]
    return out


def geoj(fn, bb):
    op = gzip.open if fn.endswith('.gz') else open
    out = []
    for f in json.load(op(fn, 'rt'))['features']:
        g = shape(f['geometry'])
        if g.intersects(bb): out += [mga(p) for p in getattr(g, 'geoms', [g]) if p.length > 0]
    return out


B = boxes()
allbb = box(min(b[2] for b in B), min(b[3] for b in B), max(b[4] for b in B), max(b[5] for b in B))
cur = sorted(glob.glob(f'{D}/{ST}-2026-11-28/kerbs-{ST}.geojson.gz'))[0]
K = STRtree(geoj(cur, allbb))
earlier = []
for fn in sorted(glob.glob(f'{D}/{ST}-2026-1*/kerbs-{ST}.geojson.gz')):
    if fn != cur: earlier += geoj(fn, allbb)
KE = STRtree(earlier)
drawn = collections.Counter()
for k in K.geometries:
    c = k.centroid; drawn[(int(c.x // 1000), int(c.y // 1000))] += k.length
drawn = {q for q, v in drawn.items() if v > 1000}   # as kerbcover.py: a square counts as traced with > 1 km of kerb

print('rank,suburb,street_km,official_km,openfetch_km,none_km,cul_de_sac,main_road,dropped,never_traced,skipped_in_traced_area')
for rank, name, x0, y0, x1, y1 in B:
    g = f'{x0},{y0},{x1},{y1}'; bb = box(x0, y0, x1, y1); BB = mga(bb)
    if ST == 'nsw':
        fs = paged('https://portal.spatial.nsw.gov.au/server/rest/services/NSW_Transport_Theme/FeatureServer/5',
                   'functionhierarchy in (1,2,3,4,5,6)', g, 'functionhierarchy', f'{name}.r')
        cls = lambda f: 'main' if f['properties']['functionhierarchy'] <= 4 else 'local'
        offc = lines_of(paged('https://portal.data.nsw.gov.au/arcgis/rest/services/Hosted/Parramatta_Council_Data_1/FeatureServer/2',
                              '1=1', g, '*', f'{name}.off')) if name == 'PARRAMATTA' else []
    else:
        fs = paged('https://services-ap1.arcgis.com/P744lA0wf4LlBZ84/ArcGIS/rest/services/Vicmap_Transport/FeatureServer/1',
                   "class_code in (0,1,2,3,4,5,6) and feature_type_code in ('road','bridge','tunnel','connector','roundabout')",
                   g, 'class_code,feature_type_code', f'{name}.r')
        cls = lambda f: 'main' if f['properties']['class_code'] <= 3 else 'local'
        offc = []
        com = json.load(open(f'{W}/com.geojson'))['features'] + json.load(open(f'{W}/com2.geojson'))['features']
        for f in com:
            if shape(f['geometry']).intersects(bb): offc += [mga(p) for p in getattr(shape(f['geometry']), 'geoms', [shape(f['geometry'])])]
    O = STRtree(offc) if offc else None
    # dead ends: endpoint used by one street only, and not near the box edge
    ends = collections.Counter(); segs = []
    for f in fs:
        g_ = mga(shape(f['geometry']))
        for p in getattr(g_, 'geoms', [g_]):
            if p.length < 1: continue
            s, e = p.coords[0][:2], p.coords[-1][:2]
            ends[(round(s[0]), round(s[1]))] += 1; ends[(round(e[0]), round(e[1]))] += 1
            segs.append((p, cls(f), s, e))
    cx0, cy0, cx1, cy1 = BB.bounds
    def dead(pt):
        return ends[(round(pt[0]), round(pt[1]))] == 1 and cx0 + 100 < pt[0] < cx1 - 100 and cy0 + 100 < pt[1] < cy1 - 100
    tot = collections.Counter()
    for p, c, s, e in segs:
        p = p.intersection(BB)
        for q in getattr(p, 'geoms', [p]):
            if q.is_empty or q.length < 1 or q.geom_type != 'LineString': continue
            cul = c == 'local' and (dead(s) or dead(e)) and p.length < 400
            for i in range(int(q.length / 5) + 1):
                pt = q.interpolate(min(i * 5, q.length)); tot['street'] += 1
                if O is not None and len(O.query(pt, predicate='dwithin', distance=15)): tot['official'] += 1; continue
                if len(K.query(pt, predicate='dwithin', distance=15)): tot['openfetch'] += 1; continue
                tot['none'] += 1
                if cul: tot['cul'] += 1
                elif c == 'main': tot['main'] += 1
                elif len(KE.query(pt, predicate='dwithin', distance=15)): tot['dropped'] += 1
                elif (int(pt.x // 1000), int(pt.y // 1000)) not in drawn: tot['never'] += 1
                else: tot['skipped'] += 1
    k = lambda n: f'{tot[n] * 5 / 1000:.1f}'
    print(f"{rank},{name},{k('street')},{k('official')},{k('openfetch')},{k('none')},{k('cul')},{k('main')},{k('dropped')},{k('never')},{k('skipped')}", flush=True)
