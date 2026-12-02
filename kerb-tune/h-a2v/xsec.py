"""xsec.py <a2a.geojson> : LiDAR cross-sections at the flagged rev-1202b spots (and +-6 m along): line offset, rises, lot boundary, buildings, centrelines"""
import json, sys, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw, kerbstate as ks
import shapely
from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform
A = json.load(open(sys.argv[1]))['features']
LN = {f['properties']['id']: LineString([T(*c) for c in f['geometry']['coordinates']]) for f in A}
SP = [('c07', 'a2-main-332692-6255486', 332742.3, 6255463.0), ('c09', 'a2-main-332692-6255486', 332691.8, 6255486.4), ('c17', 'a2-main-332692-6255486', 332637.1, 6255499.5),
      ('c42', 'a2-main-333781-6255457', 333781.5, 6255457.0), ('c18', 'a2-main-333781-6255457', 333876.9, 6255441.1), ('c15', 'a2-main-333781-6255457', 333686.1, 6255473.5),
      ('c24', 'a2-main-333603-6255343', 333602.8, 6255343.3), ('c35', 'a2-main-334059-6251556', 334058.9, 6251555.7),
      ('c37', 'a2-main-335317-6255429', 335317.0, 6255428.8), ('c20', 'a2-main-335266-6255418', 335266.0, 6255418.2),
      ('c10', 'a2-median-332487-6255801', 332486.9, 6255800.5), ('c16', 'a2-median-333808-6255016', 333808.5, 6255016.0), ('c11', 'a2-median-334560-6253944', 334560.1, 6253943.6),
      ('c34', 'a2-median-334630-6255291', 334630.1, 6255291.4), ('c04', 'a2-median-335935-6255278', 335958.8, 6255293.0), ('c19', 'a2-median-335935-6255278', 335910.0, 6255263.8)]
bb = (331500, 6249500, 336500, 6256500)
roads = [(p, g) for p, g in km.read_any('/tmp/w/fix/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7]
RG = [q for p, g in roads for q in ks.parts(g)]; RP = [p for p, g in roads for q in ks.parts(g)]; RT = STRtree(RG)
lots = [g for p, g in km.read_any('/tmp/w/fix/in/in/lots', bb)]; LB = [q for g in lots for q in ks.parts(g.boundary)]; LBT = STRtree(LB)
bld = [Polygon(r) for r in json.load(open('/tmp/w/ws/a2bld.json'))]; bld = [b for b in bld if b.intersects(box(*bb))]; BT = STRtree(bld)
G = kerbpcw.Ground('/tmp/w/ws/g')
out = []
for name, lid, x, y in SP:
    L = LN.get(lid)
    if L is None:
        print(name, lid, 'line gone'); continue
    s0 = L.project(Point(x, y))
    for ds in (-6, 0, 6):
        s = min(max(s0 + ds, 0.5), L.length - 0.5); P = np.array(L.interpolate(s).coords[0])
        # own centreline: nearest one running within 30 deg of the line
        a = np.array(L.interpolate(s - 1).coords[0]); b = np.array(L.interpolate(s + 1).coords[0]); tl = km.unit(b - a); best = None
        for j in RT.query(Point(*P).buffer(30)):
            W = RG[j]; q = W.project(Point(*P)); c = np.array(W.interpolate(q).coords[0][:2]); tw = km.unit(np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2]) - np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]))
            if abs(tw @ tl) > np.cos(np.radians(30)) and (best is None or W.distance(Point(*P)) < best[0]):
                best = (W.distance(Point(*P)), c, j)
        d, c, j = best; n = km.unit(P - c); tt = np.arange(-25, 25.01, 0.25)
        X = c[0] + n[0] * tt; Y = c[1] + n[1] * tt; H = G.height(X, Y)
        ray = LineString([c - n * 25, c + n * 25])
        lb = sorted(round(float(c_ @ n - c @ n), 1) for k in LBT.query(ray) for g_ in ks.parts(LB[k].intersection(ray)) if g_.geom_type == 'Point' and not g_.is_empty for c_ in [np.array(g_.coords[0][:2])])
        bl = sorted(round(float(np.array(g_.coords[0][:2]) @ n - c @ n), 1) for k in BT.query(ray) for g_ in ks.parts(bld[k].boundary.intersection(ray)) if g_.geom_type == 'Point' and not g_.is_empty)
        cl = sorted(round(float(np.array(g_.coords[0][:2]) @ n - c @ n), 1) for k in RT.query(ray) if k != j for g_ in ks.parts(RG[k].intersection(ray)) if g_.geom_type == 'Point' and not g_.is_empty)
        # rises: 0.5 m steps >= 0.07 m (local maxima), outward side
        st = H[2:] - H[:-2]; ris = [(round(float(tt[i + 1]), 1), round(float(st[i]), 2)) for i in range(1, len(st) - 1) if np.isfinite(st[i]) and abs(st[i]) >= 0.07 and abs(st[i]) >= abs(np.nan_to_num(st[i - 1])) and abs(st[i]) >= abs(np.nan_to_num(st[i + 1])) ]
        prof = [None if not np.isfinite(h) else round(float(h), 2) for h in H[::4]]
        r = dict(spot=name, id=lid, ds=ds, e=round(d, 2), fh=RP[j].get('functionhierarchy'), lots=[v for v in lb if v > 0], bld=[v for v in bl if v > 0][:4], cl=cl, rises=ris[:8], prof_1m=prof)
        out.append(r); print(name, ds, 'e', r['e'], 'fh', r['fh'], 'lot', r['lots'][:4], 'bld', r['bld'][:2], 'cl', r['cl'], 'rises', r['rises'][:6])
json.dump(out, open('/tmp/w/fix/xsec-v18.json', 'w'))
