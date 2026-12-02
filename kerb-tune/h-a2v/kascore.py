"""known-answer score (after end rule): every 1 m of each main/median line vs the hidden council kerb on the same side (score3 method).
kascore.py <outdir> -> <outdir>/score.json, prints the table by road"""
import json, glob, sys, collections, numpy as np
from shapely.geometry import shape, LineString
from shapely.strtree import STRtree
from pyproj import Transformer
O = sys.argv[1]; T = Transformer.from_crs(7844, 7856, always_xy=True).transform
sys.path.insert(0, ''+(__import__("os").environ.get("D") or "/tmp/w/fix/derive/openfetch/tools/derive")+''); import kerbmain as km
def tan(L, q):
    a = np.array(L.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(L.interpolate(min(q + 1, L.length)).coords[0][:2]); v = b - a; return v / max(np.hypot(*v), 1e-9)
def side(L, P):
    q = L.project(P); c = L.interpolate(q); t = tan(L, q); return np.sign(t[0] * (P.y - c.y) - t[1] * (P.x - c.x)), c
res = {}
for S, bb in (('bankstown', (318000, 6243000, 320000, 6247000)), ('riverwood', (322000, 6240000, 324000, 6244000)), ('parramatta', (314000, 6254000, 316000, 6257000))):
    K = [g for f in json.load(open(f'/tmp/w/fix/ka/truth/{S}-kerb.json'))['features'] for g in (getattr(shape(f['geometry']), 'geoms', None) or [shape(f['geometry'])]) if g.length > 0.5]; KT = STRtree(K)
    R = [(int(p.get('functionhierarchy') or 9), g) for p, g in km.read_any('/tmp/w/fix/in/in/roads', (bb[0] - 300, bb[1] - 300, bb[2] + 300, bb[3] + 300)) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7]
    RT = STRtree([g for _, g in R]); rows = []
    for fn in sorted(glob.glob(f'{O}/{S}/*_*.geojson')):
        if fn.endswith('pieces.geojson'): continue
        for f in json.load(open(fn))['features']:
            if f['properties']['road'] not in ('main', 'median'): continue
            L = LineString([T(*c) for c in f['geometry']['coordinates']])
            for d in np.arange(0.5, L.length, 1.0):
                P = L.interpolate(d); t = tan(L, d); fh, C = R[RT.nearest(P)]; sg, c = side(C, P); best = None
                for k in KT.query(P.buffer(15)):
                    g = K[k]; dk = g.distance(P)
                    if dk > 15: continue
                    Q = g.interpolate(g.project(P))
                    if abs(t @ tan(g, g.project(P))) < np.cos(np.radians(35)): continue
                    if side(C, Q)[0] != sg and dk > 0.3: continue
                    if best is None or dk < best: best = dk
                rows.append(dict(id=f['properties']['id'], road=f['properties']['road'], fh=fh, x=round(P.x, 2), y=round(P.y, 2), d=None if best is None else round(best, 2)))
    res[S] = rows
json.dump(res, open(f'{O}/score.json', 'w'))
b = lambda x: 'none' if x['d'] is None else '<=1' if x['d'] <= 1 else '1-3' if x['d'] <= 3 else '>3'
for key in ('all', 'main', 'median'):
    c = collections.Counter(b(x) for S in res for x in res[S] if key == 'all' or x['road'] == key); m = sum(c.values()) - c['none']
    if m: print(key, 'km %.1f matched %.1f' % (sum(c.values()) / 1e3, m / 1e3), '<=1 %.0f%% 1-3 %.0f%% >3 %.0f%%' % (100 * c['<=1'] / m, 100 * c['1-3'] / m, 100 * c['>3'] / m), 'none %.1f km' % (c['none'] / 1e3))
