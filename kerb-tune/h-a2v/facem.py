"""facem.py <lines.geojson|dir-of-KA-run> [score.json] : kerb-face share (H-A2u test on an open line) per main/median line; with score.json the
council-distance shares per line. Behind = away from the nearest street centreline (fh <= 7)."""
import json, sys, glob, os, collections, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw, kerbstate as ks
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform
src = sys.argv[1]; fns = sorted(f for f in glob.glob(src + '/*/*_*.geojson') if 'pieces' not in f) if os.path.isdir(src) else [src]
LS = [];
for fn in fns:
    for f in json.load(open(fn))['features']:
        if f['properties']['road'] in ('main', 'median'): LS.append((f['properties']['id'], f['properties']['road'], LineString([T(*c) for c in f['geometry']['coordinates']])))
xs = [c for _, _, L in LS for c in L.bounds[::2]]; ys = [c for _, _, L in LS for c in L.bounds[1::2]]; bb = (min(xs) - 100, min(ys) - 100, max(xs) + 100, max(ys) + 100)
R = [q for p, g in km.read_any('/tmp/w/fix/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7 for q in ks.parts(g)]; RT = STRtree(R)
G = kerbpcw.Ground('/tmp/w/ws/g')
sc = None
if len(sys.argv) > 2:
    S = json.load(open(sys.argv[2])); sc = collections.defaultdict(list)
    for k in S:
        for r in S[k]: sc[r['id']].append(r['d'])
out = []
for lid, road, L in LS:
    n = ok = 0
    if L.coords[0] == L.coords[-1]:
        continue
    for d in np.arange(0.5, L.length, 1.0):
        a = np.array(L.interpolate(max(d - 0.5, 0)).coords[0]); b = np.array(L.interpolate(min(d + 0.5, L.length)).coords[0]); p = np.array(L.interpolate(d).coords[0])
        t = km.unit(b - a); nv = np.array([-t[1], t[0]]); W = R[RT.nearest(Point(*p))]; c = np.array(W.interpolate(W.project(Point(*p))).coords[0][:2])
        if (p - c) @ nv < 0: nv = -nv            # nv points behind (away from the road)
        o = np.array([0.5, -0.5, -1.5]) + kerbpcw.P_SHIFT; h = G.height(p[0] + nv[0] * o, p[1] + nv[1] * o)
        if np.isfinite(h).all():
            n += 1; ok += (h[0] - h[1] >= km.RING_STEP) and (h[0] - h[1] > 2 * abs(h[1] - h[2]))
    r = dict(id=lid, road=road, len=round(L.length, 1), n=n, face=round(ok / n, 2) if n else None)
    if sc is not None and lid in sc:
        v = sc[lid]; m = [x for x in v if x is not None]; r.update(le1=round(sum(x <= 1 for x in m) / len(v), 2), gt3=round(sum(x > 3 for x in m) / len(v), 2), none=round(1 - len(m) / len(v), 2))
    out.append(r)
for r in out: print(json.dumps(r))
