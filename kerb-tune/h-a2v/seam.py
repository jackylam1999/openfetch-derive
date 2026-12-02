"""seam.py <cells_dir> <roads_dir> <out.geojson>: post-process a per-1-km-cell kerbmain run into one layer.
1 dedupe: lines longest first; a stretch of a later line that runs within DD m of an accepted line, within 30 deg of it and facing the same road
  (unit vectors toward the nearest street centreline agree) is cut out; leftovers under LMIN m dropped. Median faces face away from each other: kept.
2 seams and gaps: a free end within SEAM_E m of a 1 km cell edge, or facing another free end (a broken straight kerb, e.g. left by step 1),
  within SEAM_J m of another line's free end is joined to it with a straight piece that
  crosses no street centreline (two runs met at the seam)."""
import json, glob, os, sys, numpy as np, collections
sys.path.insert(0, '/tmp/w/fix/v19code'); import kerbmain as km, kerbstate as ks
import shapely
from shapely.geometry import LineString, Point, box
from shapely.ops import substring, linemerge
from shapely.strtree import STRtree
from pyproj import Transformer
T = Transformer.from_crs(7844, 7856, always_xy=True).transform; TB = Transformer.from_crs(7856, 7844, always_xy=True).transform
DD, ANG, LMIN, SEAM_E, SEAM_J = 3.6, 30.0, 8.0, 3.0, 4.5
F = []
for fn in sorted(glob.glob(sys.argv[1] + '/*_*.geojson')):
    if fn.endswith('pieces.geojson'): continue
    c = os.path.basename(fn)[:-8]
    for f in json.load(open(fn))['features']:
        F.append(dict(p=dict(f['properties'], cell=c), L=LineString([T(*q) for q in f['geometry']['coordinates']])))
U = shapely.unary_union([f['L'] for f in F]).bounds; bb = (U[0] - 100, U[1] - 100, U[2] + 100, U[3] + 100)
R = [q for p, g in km.read_any(sys.argv[2], bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 7 for q in ks.parts(g)]; RT = STRtree(R)
def tang(L, d):
    a = np.array(L.interpolate(max(d - 1, 0)).coords[0]); b = np.array(L.interpolate(min(d + 1, L.length)).coords[0]); return km.unit(b - a)
def face(p):
    W = R[RT.nearest(Point(*p))]; return km.unit(np.array(W.interpolate(W.project(Point(*p))).coords[0][:2]) - p)
why = collections.Counter(); acc = []
for f in sorted(F, key=lambda f: -f['L'].length):
    L = f['L']
    if L.coords[0] == L.coords[-1] or not acc:
        acc.append(f); continue
    AT = STRtree([a['L'] for a in acc]); ds = np.arange(0.25, L.length, 0.5); bad = np.zeros(len(ds), bool)
    for i, d in enumerate(ds):
        P = L.interpolate(d); p = np.array(P.coords[0])
        for j in AT.query(P, predicate='dwithin', distance=DD):
            A = acc[j]['L']; q = A.project(P)
            if abs(tang(L, d) @ tang(A, q)) < np.cos(np.radians(ANG)): continue
            if face(p) @ face(np.array(A.interpolate(q).coords[0])) <= 0: continue
            bad[i] = True; break
    if not bad.any():
        acc.append(f); continue
    why['lines with a doubled stretch'] += 1; why['m cut as doubled'] += 0.5 * bad.sum()
    runs, cur = [], []
    for i in range(len(ds)):
        if not bad[i]: cur.append(i)
        elif cur: runs.append(cur); cur = []
    if cur: runs.append(cur)
    for r in runs:
        a, b = (0 if r[0] == 0 else ds[r[0]]), (L.length if r[-1] == len(ds) - 1 else ds[r[-1]])
        if b - a >= LMIN: acc.append(dict(p=f['p'], L=substring(L, a, b)))
        else: why['leftover under 8 m dropped'] += 1
# seams
edge = lambda p: min(abs(p[0] / 1000 - round(p[0] / 1000)), abs(p[1] / 1000 - round(p[1] / 1000))) * 1000 <= SEAM_E
changed = True
while changed:
    changed = False; lines = [a['L'] for a in acc]; LT = STRtree(lines)
    ends = []
    for i, a in enumerate(acc):
        L = a['L']
        if L.coords[0] == L.coords[-1]: continue
        for k in (0, -1):
            P = Point(L.coords[k])
            if not any(lines[j].distance(P) < 0.05 for j in LT.query(P.buffer(0.05)) if j != i): ends.append((i, k))
    for (i, k) in ends:
        p = np.array(acc[i]['L'].coords[k]); C = acc[i]['L'].coords; ti = km.unit(p - np.array(C[1 if k == 0 else -2]))
        best = None
        for (j, kk) in ends:
            if j == i: continue
            q = np.array(acc[j]['L'].coords[kk]); d = np.hypot(*(q - p)); D = acc[j]['L'].coords; tj = km.unit(q - np.array(D[1 if kk == 0 else -2]))
            facing = d > 0.05 and ti @ km.unit(q - p) >= np.cos(np.radians(30)) and tj @ km.unit(p - q) >= np.cos(np.radians(30))
            if d <= SEAM_J and (edge(p) or facing) and (best is None or d < best[0]): best = (d, j, kk)
        if best is None: continue
        d, j, kk = best; S = LineString([p, acc[j]['L'].coords[kk]])
        if d > 0.05 and len(RT.query(S, predicate='intersects')): why['seam join refused: crosses a street'] += 1; continue
        A = list(acc[i]['L'].coords); B = list(acc[j]['L'].coords)
        A = A if k == -1 else A[::-1]; B = B if kk == 0 else B[::-1]
        M = LineString(A + B[1:] if d <= 0.05 else A + B)
        if not M.is_simple: why['seam join refused: loops'] += 1; continue
        acc[i] = dict(p=acc[i]['p'], L=M); acc.pop(j); why['seam ends joined'] += 1; changed = True; break
out = []
for a in acc:
    L = a['L']; c = L.interpolate(0.5, normalized=True); p = dict(a['p']); p['len'] = round(L.length, 1)
    out.append({'type': 'Feature', 'properties': p, 'geometry': {'type': 'LineString', 'coordinates': [[round(v, 8) for v in TB(*q[:2])] for q in L.coords]}})
json.dump({'type': 'FeatureCollection', 'features': out}, open(sys.argv[3], 'w'))
print('in', len(F), 'out', len(out), 'km %.2f -> %.2f' % (sum(f['L'].length for f in F) / 1e3, sum(a['L'].length for a in acc) / 1e3), dict(why))
