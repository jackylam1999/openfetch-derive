"""medfall.py <lines.geojson|KA dir> : per median line, share of 2 m stations where the ground behind the face FALLS back (a second, down face
of >= 7 cm, 1 m window rule) before the next street centreline behind (+1 m), i.e. a raised strip, not a sloping road"""
import json, sys, glob, os, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw, kerbstate as ks
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform
src = sys.argv[1]; fns = sorted(f for f in glob.glob(src + '/*/*_*.geojson') if 'pieces' not in f) if os.path.isdir(src) else [src]
LS = [(f['properties']['id'], LineString([T(*c) for c in f['geometry']['coordinates']])) for fn in fns for f in json.load(open(fn))['features'] if f['properties']['road'] == 'median']
LS = [(i, L) for i, L in LS if L.coords[0] != L.coords[-1]]
xs = [c for _, L in LS for c in L.bounds[::2]]; ys = [c for _, L in LS for c in L.bounds[1::2]]; bb = (min(xs) - 100, min(ys) - 100, max(xs) + 100, max(ys) + 100)
R = [q for p, g in km.read_any('/tmp/w/fix/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7 for q in ks.parts(g)]; RT = STRtree(R)
G = kerbpcw.Ground('/tmp/w/ws/g'); DT = 0.25
for lid, L in LS:
    n = ok = 0
    for d in np.arange(1.0, L.length, 2.0):
        p = np.array(L.interpolate(d).coords[0]); a = np.array(L.interpolate(max(d - 1, 0)).coords[0]); b = np.array(L.interpolate(min(d + 1, L.length)).coords[0])
        t = km.unit(b - a); nv = np.array([-t[1], t[0]]); j0 = RT.nearest(Point(*p)); W = R[j0]; c = np.array(W.interpolate(W.project(Point(*p))).coords[0][:2])
        if (p - c) @ nv < 0: nv = -nv
        ray = LineString([p + nv * 0.5, p + nv * 30]); D = 30.0
        for j in RT.query(ray):
            if j != j0 and R[j].intersects(ray): D = min(D, Point(*p).distance(R[j].intersection(ray)))
        tt = np.arange(-1.0, min(D + 1.0, 30) + 1e-9, DT); h = G.height(p[0] + nv[0] * tt, p[1] + nv[1] * tt)
        if np.isfinite(h).mean() < 0.5: continue
        n += 1; i0 = int(1.0 / DT) + 4
        for i in range(i0 + 4, len(h) - 6):
            lo, hi = h[i - 4:i], h[i + 2:i + 6]
            if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and np.nanmedian(lo) - np.nanmedian(hi) >= 0.07:
                ok += 1; break
    print(json.dumps(dict(id=lid, len=round(L.length, 1), n=n, fall=round(ok / n, 2) if n else None)))
