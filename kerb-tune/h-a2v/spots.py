"""spots.py <old.geojson> <new.geojson> x,y,name ... : per spot, nearest line in old and new (id, distance), and for each the LiDAR rises on its side
(1 m-window rises >= 7 cm from its own centreline) vs the line's offset, plus the lot boundary offset"""
import json, sys, numpy as np
sys.path.insert(0, '/tmp/w/fix/v19code'); import kerbmain as km, kerbpcw, kerbstate as ks
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform
G = kerbpcw.Ground('/tmp/w/ws/g')
def load(fn): return [(f['properties']['id'], LineString([T(*c) for c in f['geometry']['coordinates']])) for f in json.load(open(fn))['features']]
O, N = load(sys.argv[1]), load(sys.argv[2])
for a in sys.argv[3:]:
    x, y, nm = a.split(','); P = Point(float(x), float(y)); bb = (P.x - 150, P.y - 150, P.x + 150, P.y + 150)
    R = [q for p, g in km.read_any('/tmp/w/l1/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7 for q in ks.parts(g)]; RT = STRtree(R)
    LB = [q for p, g in km.read_any('/tmp/w/l1/in/in/lots', bb) for q in ks.parts(g.boundary)]; LBT = STRtree(LB)
    out = [nm]
    for tag, S in (('old', O), ('new', N)):
        c = [(L.distance(P), i, L) for i, L in S if L.distance(P) < 8]
        if not c: out.append(f'{tag}: none within 8 m'); continue
        d, i, L = min(c, key=lambda t: t[0]); s = L.project(P); p = np.array(L.interpolate(s).coords[0]); tl = km.unit(np.array(L.interpolate(min(s + 1, L.length)).coords[0]) - np.array(L.interpolate(max(s - 1, 0)).coords[0]))
        best = None
        for j in RT.query(Point(*p).buffer(30)):
            W = R[j]; q = W.project(Point(*p)); tw = km.unit(np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2]) - np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]))
            if abs(tw @ tl) > np.cos(np.radians(35)) and (best is None or W.distance(Point(*p)) < best[0]): best = (W.distance(Point(*p)), np.array(W.interpolate(q).coords[0][:2]))
        if best is None: out.append(f'{tag}: {i} d {d:.1f} (no own centreline)'); continue
        e, cc = best; n = km.unit(p - cc); tt = np.arange(0, 20.01, 0.25); H = G.height(cc[0] + n[0] * tt, cc[1] + n[1] * tt); rs = []
        for k in range(8, len(H) - 6):
            lo, hi = H[k - 4:k], H[k + 2:k + 6]
            if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and np.nanmedian(hi) - np.nanmedian(lo) >= 0.07:
                if rs and k * 0.25 - rs[-1][2] <= 0.25: rs[-1] = [rs[-1][0], max(rs[-1][1], np.nanmedian(hi) - np.nanmedian(lo)), k * 0.25]
                else: rs.append([k * 0.25, np.nanmedian(hi) - np.nanmedian(lo), k * 0.25])
        ray = LineString([cc, cc + n * 20]); lb = sorted(round(float((np.array(g.coords[0][:2]) - cc) @ n), 1) for k in LBT.query(ray) for g in ks.parts(LB[k].intersection(ray)) if g.geom_type == 'Point' and not g.is_empty)
        out.append(f"{tag}: {i} d {d:.1f} e {e:.1f} rises {' '.join('%.1f:%.2f' % (a_, b_) for a_, b_, _ in rs[:5])} lot {lb[:2]}")
    print(' | '.join(out))
