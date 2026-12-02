"""along.py <a2a.geojson> <line id> [step] : every step m along a line: offset from its own centreline, every 1 m-window rise >= 7 cm on that
side 1.5-16 m (position: size), lot boundary offsets, share of ground"""
import json, sys, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw, kerbstate as ks
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform
L = [LineString([T(*c) for c in f['geometry']['coordinates']]) for f in json.load(open(sys.argv[1]))['features'] if f['properties']['id'] == sys.argv[2]][0]
st = float(sys.argv[3]) if len(sys.argv) > 3 else 4.0; b = L.bounds; bb = (b[0] - 100, b[1] - 100, b[2] + 100, b[3] + 100)
R = [q for p, g in km.read_any('/tmp/w/fix/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7 for q in ks.parts(g)]; RT = STRtree(R)
LB = [q for p, g in km.read_any('/tmp/w/fix/in/in/lots', bb) for q in ks.parts(g.boundary)]; LBT = STRtree(LB)
G = kerbpcw.Ground('/tmp/w/ws/g')
for d in np.arange(0.5, L.length, st):
    p = np.array(L.interpolate(d).coords[0]); a = np.array(L.interpolate(max(d - 1, 0)).coords[0]); bq = np.array(L.interpolate(min(d + 1, L.length)).coords[0]); tl = km.unit(bq - a)
    best = None
    for j in RT.query(Point(*p).buffer(30)):
        W = R[j]; q = W.project(Point(*p)); tw = km.unit(np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2]) - np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]))
        if abs(tw @ tl) > np.cos(np.radians(35)) and (best is None or W.distance(Point(*p)) < best[0]): best = (W.distance(Point(*p)), np.array(W.interpolate(q).coords[0][:2]))
    e, c = best; n = km.unit(p - c); tt = np.arange(0, 20.01, 0.25); H = G.height(c[0] + n[0] * tt, c[1] + n[1] * tt)
    rs = []
    for i in range(8, len(H) - 6):
        lo, hi = H[i - 4:i], H[i + 2:i + 6]
        if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2:
            dh = np.nanmedian(hi) - np.nanmedian(lo)
            if dh >= 0.07: rs.append((round(i * 0.25, 2), round(float(dh), 2)))
    # merge runs of adjacent rise indices to their peak
    pk = []
    for x, h in rs:
        if pk and x - pk[-1][2] <= 0.25:
            if h > pk[-1][1]: pk[-1] = [x, h, x]
            else: pk[-1][2] = x
        else: pk.append([x, h, x])
    ray = LineString([c, c + n * 20]); lb = sorted(round(float((np.array(g.coords[0][:2]) - c) @ n), 1) for k in LBT.query(ray) for g in ks.parts(LB[k].intersection(ray)) if g.geom_type == 'Point' and not g.is_empty)
    print('%6.1f e %5.2f gnd %3.0f%% rises %s lots %s' % (d, e, 100 * np.isfinite(H[8:64]).mean(), ' '.join('%.1f:%.2f' % (x, h) for x, h, _ in pk), lb[:3]))
