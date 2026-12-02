"""State-road sides beside council kerbs (kerb scenario 12, 21 Nov 2026). Councils such as Parramatta draw kerb lines on their own
streets and stop at the state road: Victoria Rd, the Great Western Hwy, Church St and James Ruse Dr are 2-15 % kerbed while the side
streets are. KN6 (P-0207) outlined council pavement shapes wherever no council kerb was near and failed review 13 of 28 (car-park
aisles, planter loops, chords across paved corners, lines across mouths and roundabouts): the outline was never tied to where a
real kerb starts and stops. Here it is:
  anchors  council kerb free ends within ANCHOR_R m of a main road (functionhierarchy 2-4), each beside a council surface outline
           (footpath shapes: the road is outside them; pavement shapes: the road is inside them) within V_MAX m
  side     drawn only between two consecutive anchors on the same outline (driveway gaps under 2*CLOSE m closed), following the
           outline (smoothed over SMOOTH m, so footpath steps are not kerb steps), set off into the road by the verge measured
           at the two anchors (linear between them; when they differ by more than VERGE_DIFF the change must sit round a corner)
  refused  not beside a main road, a turn over TURN_MAX deg in the middle (round the block), a street centreline crossed, a
           council kerb alongside or crossed, a loop, a sharp kink, both ends on one council kerb, shorter than MIN_LEN m
Both ends are council kerb ends, so no line ends free. Known answer (--known): council kerb sides are cut in the middle, rebuilt
from the two cut ends with the same rules, and compared with the hidden piece (Parramatta: see the case file).
    python3 kerbstate.py kerbs.geojson surface.geojson roads.geojson out.geojson [--pavement] [--all-streets] [--why why.json]
        [--tram railways.geojson (NSW Railway layer; classsubtype 2 light rail: a side with light rail alongside is left blank, the
        street was rebuilt after the council surveyed it, e.g. Church St Parramatta for the 2024 light rail)]
        [--endzone E (H13: no outline points in the last E m before a council kerb end; a tangent fillet onto the straight fit behind it)]
        [--extend (H14) [--buildings rings.json: an extension within 0.5 m of a footprint is refused]]
        [--judged (H18, needs --ground: a side is drawn only if every 20 m window has 3 LiDAR kerb-rise reads within 3 m and nothing would be cut; else the whole side is blank)]
        [--ground dir (kerbpcw 0.5 m LiDAR ground grids <x km>_<y km>.npz: a side whose kerb step lies mostly over 3 m from it is refused)]
    python3 kerbstate.py --known kerbs.geojson surface.geojson roads.geojson report.json [--pavement]
    python3 kerbstate.py --selftest
Inputs in EPSG:7856 metres (GDA2020 MGA 56); a council served in GDA94 is moved to GDA2020 before this (kerbstate_fetch.py).
Output lon/lat GDA2020 (EPSG:7844) lines with id (from the place), len, v0, v1, road.
"""
import collections, json, sys
import numpy as np
import shapely
import shapely.ops
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.strtree import STRtree

ANCHOR_R, END_TOUCH, V_MAX, CLOSE = 30.0, 0.5, 4.0, 4.0
MAX_LEN, END_ZONE, TURN_MAX, STEP_TURN, KINK = 400.0, 12.0, 45.0, 35.0, 100.0
TURN_ABS, FACE_SHARE, TRAM_D, WANDER, WANDER_RUN = 60.0, 0.8, 15.0, 2.0, 10.0
MAIN_D, MAIN_SHARE, DUP_D, DUP_RUN, CROSS_ZONE = 25.0, 0.7, 1.0, 3.0, 3.0
VERGE_DIFF, SMOOTH, RAMP, CORNER_TURN = 2.0, 6.0, 14.0, 45.0
# within SMOOTH m of a pinned council end the smoothing window shrinks to nothing, so a side shorter than 4*SMOOTH has no smoothed
# middle and copies the outline's corner notches (pack1 s12-15: an 11 m piece hooking from a slip-lane island kerb to the main kerb)
MIN_LEN = 4 * SMOOTH
# LiDAR kerb rise (--ground, kerbpcw 0.5 m ground grids; kerb card S12 H9, after the canopy card's H5): walking out from the street
# centreline, the first rise of GSTEP m over about 1.5 m is the kerb (a rise that falls back within 1.5-2.5 m is an island or median and is
# skipped). Where fewer than GSHARE of the judged samples in a GWIN m window lie within GOFF m of the line, that stretch is cut (not the
# side). Intensity is NOT used: red bus lanes and concrete slabs read as "not road" (pack1 03 17 40). Labels: pack-2 moved-4.5 m controls
# 5/5 cut, OK lines 0/32; pack-1 OK 1/33. GSTEP from 10 cm: 6-9 cm rises inside the carriageway (resurfacing
# joints, vehicle edges) stopped the walk on pack-1 OK 03 and 11. Uncovered or unjudged stretches are kept as drawn.
GSTEP, GOFF, GSHARE, GWIN, GMERGE = (0.10, 0.35), 3.0, 0.5, 40.0, 10.0
JW, JMIN = 20.0, 3   # H18 --judged: every JW m window needs JMIN LiDAR reads within GOFF m of the line (the eye misses about 1 in 8, the window rule is the gate)
HIDE_MIN, HIDE_FROM, HIDE_TO = 60.0, 0.3, 0.7
# H13 geometric end zone (MR1, 28 Nov 2026; --endzone E, 0 = off): the corner hook (about 2 % of joins) is the outline wrapping the lot splay near
# the corner, so inside the last E m before each council kerb end the outline-offset points are ignored. The main-road line is the straight
# fit of the stretch E..E+EZ_FIT m back (EZ_FIT shortened to 12 m where the stretch is not straight within EZ_STRAIGHT), and it meets the
# council end along the council kerb's own end tangent (cubic fillet, tangent at both ends). Refused (the side is dropped, never left with a
# free end): the fit line misses the council end by over EZ_MISS m, or the fillet turns more than the council return's own turn + EZ_TURN deg.
# A council point is never moved.
EZ_FIT, EZ_STRAIGHT, EZ_MISS, EZ_TURN, EZ_RET = 30.0, 0.4, 1.5, 15.0, 15.0
# H14 extend the council kerb along its own straight (MR1, --extend): where the council end lies more than EX_MISS m off the straight fit of the
# main-road stretch 12..42 m behind it (the council kerb stops short of the main road, H13 lab), the kerb's end tangent is run on until it meets
# the fit line (at most EX_RUN m, no street centreline crossed, not through the footpath surface), then a fillet of radius EX_R m (smaller if the
# run is short) turns onto the fit line, which rejoins the old line 12 m from the end. The new piece is its own feature (piece "extension");
# where the miss is EX_MISS m or less, or the extension is refused, the old line is kept unchanged (nothing is newly blanked). Council points never move.
EX_MISS, EX_RUN, EX_R, EX_FROM, EX_PHI, EX_BLD, EX_NEAR = 1.5, 12.0, 6.0, 12.0, 160.0, 0.5, 2.5   # EX_NEAR = kerbreview INSIDE_D (2.5 m); an extension may not tip a council kerb over INSIDE_SHARE   # EX_BLD: --buildings (Overture footprints, EPSG:7856 rings json)


def first_rise(H, i0=None, DT=0.25, lo=None):
    """index of the first kerb rise on a ground profile H sampled every DT m walking out from a street centreline (from 2 m, or from i0): a rise of
    GSTEP m between the 1 m before and the 0.5-1.5 m after, skipped when the ground 1.5-2.5 m on falls back 6 cm or more (an island or median);
    None when there is none. Shared by rise_offsets (judging a side) and kerbmain.py (placing a main-road side; lo = its own lower step, H-A2r)"""
    lo_ = GSTEP[0] if lo is None else lo
    for i in range(int(2.0 / DT) if i0 is None else max(i0, 4), len(H) - 10):
        lo, hi = H[i - 4:i], H[i + 2:i + 6]
        if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and lo_ <= np.nanmedian(hi) - np.nanmedian(lo) <= GSTEP[1]:
            back = H[i + 6:i + 10]
            if np.isfinite(back).sum() >= 2 and np.nanmedian(back) - np.nanmedian(hi) <= -0.06:
                continue
            return i
    return None


def parts(g):
    return list(g.geoms) if g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection" else [g]


def read(fn):
    return [f for f in json.load(open(fn))["features"] if f.get("geometry")]


def fit_line(P):
    c = P.mean(0); d = np.linalg.svd(P - c)[2][0]
    return c, d, float(np.abs((P - c) @ np.array([-d[1], d[0]])).max())


def ring_sub(ring, a, b):
    L = ring.length
    if b < a:
        b += L
    return [ring.interpolate(d % L).coords[0][:2] for d in np.arange(a, b, 0.5).tolist() + [b]]


def turning(pts):
    p = np.asarray(pts, float); v = np.diff(p, axis=0); n = np.hypot(v[:, 0], v[:, 1]); v = v[n > 1e-6] / n[n > 1e-6, None]
    if len(v) < 2:
        return 0.0, 0.0, 0.0
    a = np.arctan2(v[1:, 1], v[1:, 0]) - np.arctan2(v[:-1, 1], v[:-1, 0]); a = (a + np.pi) % (2 * np.pi) - np.pi
    return float(np.degrees(abs(a.sum()))), float(np.degrees(np.abs(a).max())), float(np.degrees(np.abs(a).sum()))


class World:
    def __init__(self, kerbs, surface, roads, pavement=False, all_streets=False, tram=(), ground=None, endzone=0.0, extend=False, buildings=(), judged=False):
        self.why_ext = collections.Counter(); self.ground = ground; self.ez = endzone; self.ext = extend; self.judged = judged; self.BL = list(buildings); self.BT = STRtree(self.BL) if self.BL else None; self.last_ext = (None, None); self.last_orig = None
        self.tram = list(tram); self.TT = STRtree(self.tram) if self.tram else None
        self.KL = [p for g in kerbs for p in parts(g) if p.length > 0.5]; self.KT = STRtree(self.KL)
        U = shapely.unary_union([g.buffer(0) for g in surface])
        self.Uc = U.buffer(CLOSE, join_style="mitre").buffer(-CLOSE, join_style="mitre"); shapely.prepare(self.Uc)
        self.rings = [r for p in parts(self.Uc) if p.geom_type == "Polygon" for r in [p.exterior] + list(p.interiors) if r.length > MIN_LEN]
        self.RGT = STRtree(self.rings) if self.rings else None
        self.road_out = -1.0 if pavement else 1.0
        st = [(p, g) for p, g in roads if int(p.get("roadontype", 1)) == 1]
        self.RL = [g for p, g in st]; self.RT = STRtree(self.RL)
        # the kerb-rise walk starts from a street (functionhierarchy 1-7), never a track, path or cycleway (8-11 sit on footpaths)
        self.WL = [p2 for p, g in st if int(p.get("functionhierarchy", 9)) <= 7 for p2 in parts(g)]; self.WT = STRtree(self.WL) if self.WL else None
        lo = 1 if all_streets else 2
        hi = 6 if all_streets else 4
        self.main = [g for p, g in st if lo <= int(p.get("functionhierarchy", 9)) <= hi]; self.MT = STRtree(self.main) if self.main else None

    def end_dir(self, li, e):
        l = self.KL[li]; c0 = np.asarray(l.coords[0][:2])
        inner = l.interpolate(min(1.5, l.length)) if np.hypot(*(c0 - e)) < 1e-6 else l.interpolate(max(l.length - 1.5, 0))
        d = e - np.asarray(inner.coords[0][:2]); return d / max(np.hypot(*d), 1e-9)

    def anchors(self, why):
        A = collections.defaultdict(list)
        if self.MT is None or self.RGT is None:
            return A
        for li, l in enumerate(self.KL):
            for e in (np.asarray(l.coords[0][:2]), np.asarray(l.coords[-1][:2])):
                P = Point(e)
                if any(j != li and self.KL[j].distance(P) < END_TOUCH for j in self.KT.query(P.buffer(END_TOUCH))):
                    continue
                if not any(self.main[i].distance(P) < ANCHOR_R for i in self.MT.query(P.buffer(ANCHOR_R))):
                    continue
                best = None
                for ri in self.RGT.query(P.buffer(V_MAX)):
                    d = self.rings[ri].distance(P)
                    if d <= V_MAX and (best is None or d < best[1]):
                        best = (ri, d)
                if best is None:
                    why["end with no surface outline within 4 m"] += 1; continue
                if self.Uc.contains(P) == (self.road_out > 0):
                    why["end on the wrong side of the outline"] += 1; continue
                A[best[0]].append((self.rings[best[0]].project(P), best[1], e, li))
        return A

    def judge(self, ring, a, b):
        s1, v1, e1, l1 = a; s2, v2, e2, l2 = b
        L = (s2 - s1) % ring.length
        if L < MIN_LEN:
            return "short"
        if L > MAX_LEN:
            return "long"
        if l1 == l2:
            return "both ends on one council kerb"
        G0 = LineString(ring_sub(ring, s1, s2)); n = max(3, int(G0.length) + 1); S = np.linspace(0, G0.length, n)
        P = np.array([G0.interpolate(x).coords[0][:2] for x in S]); Q = P.copy()
        for i in range(1, n - 1):
            h = min(SMOOTH, S[i], S[-1] - S[i]); m = (S >= S[i] - h) & (S <= S[i] + h); Q[i] = P[m].mean(0)
        tan = np.gradient(Q, axis=0); tan /= np.maximum(np.hypot(tan[:, 0], tan[:, 1]), 1e-9)[:, None]
        nrm = np.stack([-tan[:, 1], tan[:, 0]], 1); k = n // 2
        if self.Uc.contains(Point(Q[k] + nrm[k] * 0.3)) == (self.road_out > 0):
            nrm = -nrm
        # the road is on the side the line is set off to (never the back edge of a footpath strip, along the lots)
        idx = range(0, n, 5); face = 0
        for i in idx:
            Pi = Point(Q[i]); near = [self.main[j] for j in self.MT.query(Pi.buffer(MAIN_D))]
            if near:
                g = min(near, key=lambda x: x.distance(Pi)); c = np.asarray(shapely.ops.nearest_points(g, Pi)[0].coords[0][:2])
                face += (c - Q[i]) @ nrm[i] > 0
        if face < FACE_SHARE * len(idx):
            return "set off away from the road"
        if abs(v1 - v2) <= VERGE_DIFF:
            vv = v1 + (v2 - v1) * S / S[-1]
        else:
            lo = v1 < v2; seg = Q[S >= S[-1] - RAMP] if lo else Q[S <= RAMP]
            if len(seg) < 3 or turning(seg)[0] < CORNER_TURN:
                return "verge differs at the two corners"
            vm, vo = (v1, v2) if lo else (v2, v1)
            vv = np.where(S < S[-1] - RAMP, vm, vm + (vo - vm) * (S - (S[-1] - RAMP)) / RAMP) if lo else np.where(S > RAMP, vm, vo + (vm - vo) * S / RAMP)
        off = Q + nrm * vv[:, None]
        G = LineString([tuple(e1)] + [tuple(p) for p in off[1:-1]] + [tuple(e2)]).simplify(0.05); line = [tuple(p) for p in G.coords]
        if self.ez > 0:
            line = self.endzones(line, e1, e2, l1, l2)
            if isinstance(line, str):
                return line
            G = LineString(line)
        self.last_ext = (None, None); self.last_orig = line
        if self.ext:
            new, ex = self.extends(line, e1, e2, l1, l2)
            if ex != (None, None):
                r = self.check(LineString(new), new, l1, l2)
                if not isinstance(r, str):
                    self.last_ext = ex; return r
        return self.check(G, line, l1, l2)

    def extends(self, line, e1, e2, l1, l2):
        """H14: (line with the extension pieces in, (start piece, end piece), each (new piece, old line length it replaces) or None); an end that is refused keeps its old line"""
        ex = [None, None]
        for k, (e, li) in enumerate(((e1, l1), (e2, l2))):
            g = LineString(line if k == 0 else line[::-1]); r = self.extend_one(g, np.asarray(e, float), li)
            if r is not None:
                line = r[0] if k == 0 else r[0][::-1]; ex[k] = (r[1], r[2])     # (new piece from the council end to where the old line rejoins, its length of old line replaced)
        return line, tuple(ex)

    def tips_inside(self, P, li=None):
        """kerbreview 'inside' (1 m chunks, INSIDE_D 2.5 m, INSIDE_SHARE 0.8): would the new line P tip a council kerb over it?
        The same measure as kerbreview.insides, so what this refuses is what the geometry check would flag"""
        def share(k, others):
            n = max(int(np.ceil(k.length)), 1); ch = [shapely.ops.substring(k, i * k.length / n, (i + 1) * k.length / n) for i in range(n)]
            return sum(c.length for c in ch if any(o.distance(c) < EX_NEAR for o in others)) / k.length
        for j in self.KT.query(P.buffer(EX_NEAR)):
            k = self.KL[j]
            if k.length < 1 or k.distance(P) >= EX_NEAR:
                continue
            others = [self.KL[i] for i in self.KT.query(k.buffer(EX_NEAR)) if i != j and self.KL[i].distance(k) < EX_NEAR]
            if share(k, others + [P]) >= 0.8 > (share(k, others) if others else 0.0):
                return True
        return False

    def extend_one(self, g, e, li):
        L = g.length
        if L < EX_FROM + 20:
            return None
        pts = lambda a, b: np.array([g.interpolate(x).coords[0][:2] for x in np.arange(a, b + 1e-6, 1.0)])
        S = pts(EX_FROM, min(EX_FROM + EZ_FIT, L - 6)); c, d, res = fit_line(S)
        if res > EZ_STRAIGHT:
            S = pts(EX_FROM, EX_FROM + 12.0); c, d, res = fit_line(S)
        if d @ (e - c) < 0:
            d = -d
        if abs((e - c)[0] * d[1] - (e - c)[1] * d[0]) <= EX_MISS:
            return None
        t = self.end_dir(li, e); cr = t[0] * d[1] - t[1] * d[0]
        if abs(cr) < 0.17:
            self.why_ext["extension refused: end tangent parallel to the main road"] += 1; return None
        s = ((c - e)[0] * d[1] - (c - e)[1] * d[0]) / cr
        if not 0 < s <= EX_RUN:
            self.why_ext["extension refused: the tangent meets the main road line %s" % ("behind the end" if s <= 0 else "over 12 m on")] += 1; return None
        X = e + t * s; w = -d; phi = np.arccos(np.clip(t @ w, -1, 1))
        if np.degrees(phi) > EX_PHI:
            self.why_ext["extension refused: fillet turn over 160 deg"] += 1; return None
        T = min(EX_R * np.tan(phi / 2), s); R = T / np.tan(phi / 2); A = X - t * T; F = X + w * T; Q = None; QL = LineString([tuple(c - d * 400), tuple(c + d * 400)])
        for sq in np.arange(EX_FROM, min(EX_FROM + 18.0, L - 6), 1.0):          # the old line rejoins the fit line where it first lies on it (within 0.7 m)
            q = np.asarray(g.interpolate(sq).coords[0][:2])
            if QL.distance(Point(q)) <= 0.7 and (q - X) @ w >= T:
                Q = q; EXs = sq; break
        if Q is None:
            self.why_ext["extension refused: no room for the fillet before the old line"] += 1; return None
        sg = 1 if t[0] * w[1] - t[1] * w[0] > 0 else -1; C = A + sg * np.array([-t[1], t[0]]) * R
        a0, a1 = np.arctan2(*(A - C)[::-1]), np.arctan2(*(F - C)[::-1]); da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi
        arc = [C + R * np.array([np.cos(a0 + da * u), np.sin(a0 + da * u)]) for u in np.linspace(0, 1, 9)]
        piece = [e] + ([] if np.hypot(*(A - e)) < 0.05 else [A]) + arc[1:] + [Q]
        P = LineString([tuple(p) for p in piece])
        if any(self.RL[i].intersects(shapely.ops.substring(P, min(0.5, P.length / 2), P.length)) for i in self.RT.query(P)):
            self.why_ext["extension refused: crosses a street"] += 1; return None
        if self.Uc.buffer(-1.0).intersects(P) == (self.road_out > 0):
            self.why_ext["extension refused: runs through the footpath surface"] += 1; return None
        if self.BT is not None and any(self.BL[i].distance(P) < EX_BLD for i in self.BT.query(P.buffer(EX_BLD))):
            self.why_ext["extension refused: within 0.5 m of a building footprint"] += 1; return None
        if self.tips_inside(P, li):
            self.why_ext["extension refused: it would put a council kerb inside other kerbs (kerbreview inside)"] += 1; return None
        rest = shapely.ops.substring(g, EXs, L)
        self.why_ext["extension drawn"] += 1
        return [tuple(p) for p in piece] + [tuple(p[:2]) for p in rest.coords][1:], [tuple(p) for p in piece], EXs

    def endzones(self, line, e1, e2, l1, l2):
        """H13: replace the last ez m at each end by a tangent fillet from the council end onto the straight fit of the stretch behind it"""
        for k, (e, li) in enumerate(((e1, l1), (e2, l2))):
            g = LineString(line if k == 0 else line[::-1]); r = self.endzone_one(g, np.asarray(e, float), li)
            if isinstance(r, str):
                return r
            line = r if k == 0 else r[::-1]
        return line

    def endzone_one(self, g, e, li):
        L = g.length; E = min(self.ez, (L - 8.0) / 2)
        if E < 4.0:
            return "end zone: side too short for two end zones"
        def pts(a, b):
            return np.array([g.interpolate(x).coords[0][:2] for x in np.arange(a, b + 1e-6, 1.0)])
        S = pts(E, min(E + EZ_FIT, L - E)); c, d, res = fit_line(S)
        if res > EZ_STRAIGHT:
            S = pts(E, min(E + 12.0, L - E)); c, d, res = fit_line(S)
        if len(S) < 6:
            return "end zone: no stretch to fit"
        if d @ (e - c) < 0:
            d = -d                                  # d points from the stretch towards the council end
        if abs((e - c)[0] * d[1] - (e - c)[1] * d[0]) > EZ_MISS:
            return "end zone: fit line misses the council end by over 1.5 m"
        t = self.end_dir(li, e); w = -d               # leave e along the kerb's own tangent, arrive on the fit heading away from e
        kl = self.KL[li]; c0 = np.asarray(kl.coords[0][:2]); ret = shapely.ops.substring(kl, 0, min(EZ_RET, kl.length)) if np.hypot(*(c0 - e)) < 1e-6 \
            else shapely.ops.substring(kl, max(kl.length - EZ_RET, 0), kl.length)
        phi = np.degrees(np.arccos(np.clip(t @ w, -1, 1)))
        if phi > turning(ret.coords)[0] + EZ_TURN:
            return "end zone: fillet turns more than the council return"
        P = np.asarray(g.interpolate(E).coords[0][:2]); k = np.hypot(*(P - e)) / 3
        B = np.array([(1 - u) ** 3 * e + 3 * (1 - u) ** 2 * u * (e + t * k) + 3 * (1 - u) * u ** 2 * (P - w * k) + u ** 3 * P
                      for u in np.linspace(0, 1, max(4, int(np.hypot(*(P - e))) + 1))])
        rest = shapely.ops.substring(g, E, L)
        return [tuple(e)] + [tuple(p) for p in B[1:-1]] + [tuple(p[:2]) for p in rest.coords]

    def check(self, G, line, l1, l2):
        if G.length > MAX_LEN:
            return "long"
        samp = [G.interpolate(x, normalized=True) for x in np.linspace(0.05, 0.95, 19)]
        near = sum(any(self.main[i].distance(p) < MAIN_D for i in self.MT.query(p.buffer(MAIN_D))) for p in samp)
        if near / len(samp) < MAIN_SHARE:
            return "not beside a main road"
        if self.TT is not None and sum(any(self.tram[i].distance(p) < TRAM_D for i in self.TT.query(p.buffer(TRAM_D))) for p in samp) > 0.2 * len(samp):
            return "light rail alongside (street rebuilt after the council data)"
        cum = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(np.array(line), axis=0).T))])
        inner = [p for p, c in zip(line, cum) if END_ZONE < c < G.length - END_ZONE]
        if len(inner) > 2:
            tot, mx, ab = turning(LineString(inner).simplify(0.25).coords)
            if tot > TURN_MAX or mx > STEP_TURN or ab > TURN_ABS:
                return "turns round a corner in the middle"
        # the kerb runs with the road: its distance from the main-road centreline stays on the straight line between the two ends'
        # distances; a footpath that wanders off through a wide verge (Parramatta pack s12-04, 3-8 m behind a bus-lane kerb) does not
        ss = np.arange(END_ZONE, G.length - END_ZONE, 2.0)
        if len(ss) >= 3:
            def dmain(p):
                return min(self.main[i].distance(p) for i in self.MT.query(p.buffer(MAIN_D * 2))) if len(self.MT.query(p.buffer(MAIN_D * 2))) else np.nan
            d = np.array([dmain(G.interpolate(x)) for x in ss])
            if not np.isnan(d).any():
                lin = d[0] + (d[-1] - d[0]) * (ss - ss[0]) / max(ss[-1] - ss[0], 1e-9); off = np.abs(d - lin) > WANDER; run = best = 0
                for o in off:
                    run = run + 2.0 if o else 0; best = max(best, run)
                if best >= WANDER_RUN:
                    return "wanders off the road line"
        if turning(line)[1] > KINK:
            return "sharp kink"
        core = shapely.ops.substring(G, CROSS_ZONE, G.length - CROSS_ZONE) if G.length > 2 * CROSS_ZONE + 1 else G
        if any(self.RL[i].intersects(core) for i in self.RT.query(core)):
            return "crosses a street"
        for j in self.KT.query(G.buffer(DUP_D)):
            if self.KL[j].buffer(DUP_D).intersection(G).length > DUP_RUN + (1.5 if j in (l1, l2) else 0):
                return "runs along a council kerb"
            if j not in (l1, l2) and self.KL[j].intersects(core):
                return "crosses a council kerb"
        if not G.is_simple:
            return "loops"
        if self.ext or self.judged:
            if self.tips_inside(G):
                return "would put a council kerb inside other kerbs (kerbreview inside)"
        return line

    def rise_offsets(self, G, step=2.0):
        """(along, how far the line lies behind the first kerb rise walking out from the nearest street centreline) every step m; nan
        where the walk is not square to the line (another street), the ground is not covered, or no rise is found"""
        DT = 0.25; out = []
        for s in np.arange(1.0, G.length - 0.99, step):
            Q = np.asarray(G.interpolate(s).coords[0][:2]); near = self.WT.query(Point(Q).buffer(25)) if self.WT is not None else []
            if not len(near):
                out.append((s, np.nan)); continue
            k = min(near, key=lambda i: self.WL[i].distance(Point(Q))); C = np.asarray(self.WL[k].interpolate(self.WL[k].project(Point(Q))).coords[0][:2])
            v = Q - C; dq = np.hypot(*v); a = np.asarray(G.interpolate(max(s - 1, 0)).coords[0][:2]); b = np.asarray(G.interpolate(min(s + 1, G.length)).coords[0][:2])
            tv = (b - a) / max(np.hypot(*(b - a)), 1e-9)
            if dq < 1.5 or abs((v / dq) @ tv) > 0.5:
                out.append((s, np.nan)); continue
            u = v / dq; tt = np.arange(0, dq + 6, DT); H = self.ground.height(C[0] + u[0] * tt, C[1] + u[1] * tt)
            if np.isfinite(H).mean() < 0.3:
                out.append((s, np.nan)); continue
            i = first_rise(H); e = np.nan if i is None else tt[i] + 0.25
            out.append((s, dq - e))
        return np.array(out).reshape(-1, 2)

    def fully_judged(self, line):
        """H18: every JW m window along the side holds JMIN LiDAR kerb-rise reads within GOFF m of the line, and nothing in it would be cut (so no
        mid-side cut leaves a free end); a side that fails is left blank whole, junction to junction"""
        G = LineString(line); o = self.rise_offsets(G); s, v = o[:, 0], o[:, 1]; ok = np.isfinite(v) & (np.abs(np.nan_to_num(v)) <= GOFF)
        edges = list(np.arange(0, G.length - JW / 2, JW)) + [G.length + 1e-6]
        if not all(ok[(s >= a) & (s < b)].sum() >= JMIN for a, b in zip(edges[:-1], edges[1:])):
            return "not fully judged by LiDAR (a 20 m window with under 3 kerb-rise reads within 3 m)"
        return None if self.cut(line)[1] == 0 else "LiDAR cut would leave a free end"

    def cut(self, line):
        """the line's pieces after cutting every stretch the LiDAR kerb rise puts more than GOFF m off (pieces under MIN_LEN dropped)"""
        G = LineString(line); o = self.rise_offsets(G)
        if not len(o):
            return [line], 0.0
        s, v = o[:, 0], o[:, 1]; bad = np.zeros(len(s), bool)
        for a in np.arange(0, max(G.length - GWIN, 0) + 0.1, 2.0):
            m = (s >= a) & (s < a + GWIN); x = v[m][np.isfinite(v[m])]
            if len(x) >= max(5, m.sum() / 2) and (np.abs(x) <= GOFF).mean() < GSHARE:
                bad |= m & np.isfinite(v) & (np.abs(np.nan_to_num(v)) > GOFF)
        if not bad.any():
            return [line], 0.0
        idx = np.where(bad)[0]; runs = [[s[idx[0]], s[idx[0]]]]
        for i in idx[1:]:
            if s[i] - runs[-1][1] <= GMERGE:
                runs[-1][1] = s[i]
            else:
                runs.append([s[i], s[i]])
        keep, at = [], 0.0
        for a, b in runs:
            keep.append((at, max(a - 1.0, at))); at = min(b + 1.0, G.length)
        keep.append((at, G.length)); cut_len = G.length - sum(y - x for x, y in keep)
        return [[tuple(c[:2]) for c in shapely.ops.substring(G, x, y).coords] for x, y in keep if y - x >= MIN_LEN], cut_len

    def sides(self):
        why = collections.Counter(); out = []
        for ri, A in self.anchors(why).items():
            A.sort(key=lambda x: x[0])
            if len(A) < 2:
                why["single end on its outline"] += 1; continue
            for k in range(len(A)):
                r = self.judge(self.rings[ri], A[k], A[(k + 1) % len(A)])
                if isinstance(r, str):
                    why[r] += 1
                else:
                    if self.judged and self.ground is not None:
                        bad = self.fully_judged(r)
                        if bad:
                            why[bad] += 1; why["m blank"] += round(LineString(r).length); continue
                    why["drawn"] += 1; v0, v1 = A[k][1], A[(k + 1) % len(A)][1]; x0, x1 = self.last_ext; r0 = self.last_orig if (x0 or x1) else r
                    pieces = [r0]                      # the LiDAR cut runs on the old line, as before; an extension is put back where its end survives (H14)
                    if self.ground is not None:
                        pieces, cl = self.cut(r0)
                        if cl > 0:
                            why["sides cut where the LiDAR kerb rise is over 3 m off"] += 1; why["m cut"] += round(cl)
                    for p in pieces:
                        P = LineString(p); a, b = 0.0, P.length
                        if x0 and np.hypot(*(np.asarray(p[0]) - np.asarray(r0[0]))) < 0.01 and P.length > x0[1] + 1:
                            a = x0[1]; out.append((x0[0], v0, v1, "extension"))
                        if x1 and np.hypot(*(np.asarray(p[-1]) - np.asarray(r0[-1]))) < 0.01 and P.length - a > x1[1] + 1:
                            b = P.length - x1[1]; out.append((x1[0][::-1], v0, v1, "extension"))
                        out.append(([tuple(q[:2]) for q in shapely.ops.substring(P, a, b).coords] if (a > 0 or b < P.length) else p, v0, v1))
                    for q, n in self.why_ext.items():
                        why[q] = n
        return out, why


def to_feats(sides, road_name=None):
    from pyproj import Transformer
    t = Transformer.from_crs(7856, 7844, always_xy=True); F = []
    for line, v0, v1, *kind in sides:
        ll = [t.transform(x, y) for x, y in line]; m = LineString(line).interpolate(0.5, normalized=True)
        F.append({"type": "Feature", "properties": {"id": "s12-%d-%d" % (round(m.x), round(m.y)), "len": round(LineString(line).length, 1),
                  "v0": round(float(v0), 2), "v1": round(float(v1), 2), **({"piece": "extension"} if kind else {})},
                  "geometry": {"type": "LineString", "coordinates": [[round(x, 8), round(y, 8)] for x, y in ll]}})
    F.sort(key=lambda f: f["properties"]["id"])
    return F


def hide(kerbs):
    """cut the middle (HIDE_FROM-HIDE_TO) out of every council kerb part longer than HIDE_MIN m; returns kept parts and hidden pieces"""
    kept, hidden = [], []
    for g in kerbs:
        for p in parts(g):
            if p.length < HIDE_MIN:
                kept.append(p); continue
            a, b = p.length * HIDE_FROM, p.length * HIDE_TO
            kept += [shapely.ops.substring(p, 0, a), shapely.ops.substring(p, b, p.length)]; hidden.append(shapely.ops.substring(p, a, b))
    return kept, hidden


def known(kerbs, surface, roads, pavement=False):
    kept, hidden = hide(kerbs)
    w = World(kept, surface, roads, pavement, all_streets=True); got, why = w.sides()
    HT = STRtree(hidden); err = []; n_hid = 0
    for line, v0, v1 in got:
        G = LineString(line); h = [hidden[i] for i in HT.query(G.buffer(3)) if hidden[i].distance(G) < 3]
        if not h:
            err.append(None); continue
        H = min(h, key=lambda x: x.hausdorff_distance(G)); n_hid += 1
        d = [H.distance(G.interpolate(s)) for s in np.arange(0, G.length, 1.0)]
        err.append(d)
    flat = np.array([x for d in err if d for x in d])
    rep = {"hidden pieces": len(hidden), "rebuilt": len(got), "matched to a hidden piece": n_hid,
           "rebuilt with no hidden piece within 3 m": sum(d is None for d in err), "why": dict(why)}
    if len(flat):
        rep.update({"within 1 m": round(float(np.mean(flat <= 1)), 4), "within 3 m": round(float(np.mean(flat <= 3)), 4),
                    "sides with a point over 3 m": sum(1 for d in err if d and max(d) > 3)})
    return rep


def selftest():
    # one main road along y=0, carriageway 10 m, footpath strip from y=11 to 13 on the north side, two side streets x=0 and x=100
    roads = [({"functionhierarchy": 3, "roadontype": 1}, LineString([(-60, 0), (160, 0)])),
             ({"functionhierarchy": 6, "roadontype": 1}, LineString([(0, 0), (0, 80)])), ({"functionhierarchy": 6, "roadontype": 1}, LineString([(100, 0), (100, 80)]))]
    foot = [Polygon([(8, 11), (92, 11), (92, 80), (90, 80), (90, 13), (10, 13), (10, 80), (8, 80)])]
    # council kerbs come down the side streets and stop at the corner, tangent to the main road (verge 1 m)
    k1 = LineString([(5, 60), (5, 15), (6.5, 11.5), (10, 10), (12, 10)]); k2 = LineString([(95, 60), (95, 15), (93.5, 11.5), (90, 10), (88, 10)])
    w = World([k1, k2], foot, roads); got, why = w.sides()
    assert len(got) == 1, why
    G = LineString(got[0][0]); mid = G.interpolate(0.5, normalized=True)
    assert abs(mid.y - 10) < 0.2 and sorted([G.coords[0][0], G.coords[-1][0]]) == [12.0, 88.0], list(G.coords)[:3]
    # a lane centreline into the block between the two corners: the side would cross its mouth, so it is refused
    lane = ({"functionhierarchy": 7, "roadontype": 1}, LineString([(50, 0), (50, 40)]))
    got2, why2 = World([k1, k2], foot, roads + [lane]).sides()
    assert not got2 and why2["crosses a street"] >= 1, why2
    # a council kerb already along the middle of the side: only the two gaps either side of it are drawn, never over it
    mk = LineString([(42, 10), (58, 10)]); got3, why3 = World([k1, k2, mk], foot, roads).sides()
    assert len(got3) == 2 and all(mk.buffer(0.5).intersection(LineString(g[0])).length < 0.6 for g in got3), why3
    # local street only (no main road): nothing unless --all-streets
    loc = [({"functionhierarchy": 6, "roadontype": 1}, roads[0][1])] + roads[1:]
    assert not World([k1, k2], foot, loc).sides()[0] and World([k1, k2], foot, loc, all_streets=True).sides()[0]
    # footpath that turns away round the block in the middle (no frontage): refused
    foot4 = [Polygon([(8, 11), (40, 11), (40, 20), (60, 20), (60, 11), (92, 11), (92, 80), (8, 80)])]
    assert not World([k1, k2], foot4, roads).sides()[0]
    # hide-and-rebuild finds the hidden middle of a long council kerb along the footpath
    long_k = LineString([(-50, 10), (5, 10), (95, 10), (150, 10)])
    foot5 = [Polygon([(-60, 11), (160, 11), (160, 13), (-60, 13)])]
    rep = known([long_k], foot5, roads[:1])
    assert rep["rebuilt"] == 1 and rep["within 1 m"] == 1.0, rep
    # a footpath that bows 4 m away from the road mid-block: the line would wander into the verge, refused
    foot6 = [Polygon([(8, 11), (30, 11), (50, 15), (70, 11), (92, 11), (92, 80), (8, 80)])]
    assert not World([k1, k2], foot6, roads).sides()[0], "wander"
    tram = LineString([(0, 6), (100, 6)])
    assert not World([k1, k2], foot, roads, tram=[tram]).sides()[0], "light rail alongside"
    # a corner gap shorter than MIN_LEN: refused, never a hook
    k3 = LineString([(5, 60), (5, 15), (6.5, 11.5), (10, 10), (30, 10)]); k4 = LineString([(42, 10), (60, 10), (88, 10)])
    assert not [g for g in World([k3, k4], foot, roads).sides()[0] if LineString(g[0]).length < MIN_LEN], "short side"
    # LiDAR ground: kerb step at the line keeps the side, a kerb step 6 m into the road refuses it, no ground cover changes nothing
    import kerbpcw
    def grid(ky):
        g = kerbpcw.Ground("/nonexistent"); n = int(1000 / kerbpcw.RES); yy = (np.arange(n) + 0.5) * kerbpcw.RES
        z = np.where(yy >= ky, 0.15, 0.0).astype(np.float32)[:, None].repeat(n, 1)
        g.mem.update({(-1, 0): z, (0, 0): z, (-1, -1): np.zeros((n, n), np.float32), (0, -1): np.zeros((n, n), np.float32)}); return g
    g10 = World([k1, k2], foot, roads, ground=grid(10)).sides()[0]
    assert len(g10) == 1 and LineString(g10[0][0]).length > 70, "LiDAR kerb rise at the line: kept whole"
    assert not World([k1, k2], foot, roads, ground=grid(4)).sides()[0], "LiDAR kerb rise 6 m into the road: cut away"
    assert len(World([k1, k2], foot, roads, ground=kerbpcw.Ground("/nonexistent")).sides()[0]) == 1, "no LiDAR cover: kept"
    half = grid(10); n = int(1000 / kerbpcw.RES); yy = (np.arange(n) + 0.5) * kerbpcw.RES
    zw = np.where(yy >= 4, 0.15, 0.0).astype(np.float32)[:, None].repeat(n, 1); zw[:, int(50 / kerbpcw.RES):] = half.mem[(0, 0)][:, int(50 / kerbpcw.RES):]
    half.mem[(0, 0)] = zw; gh = World([k1, k2], foot, roads, ground=half).sides()[0]
    assert len(gh) == 1 and min(x for x, y in gh[0][0]) > 40, ("west half 6 m off: cut, east half kept", gh)
    # H13: a lot splay near the corner makes the outline bow 3.5 m away from the road for 8 m: the old side hooks there, the end zone fit keeps it on the
    # straight (y = 10), never moves the council end, and a kerb ending square with no return is refused
    foot7 = [Polygon([(8, 11), (14, 11), (16, 14.5), (20, 14.5), (22, 11), (92, 11), (92, 80), (8, 80)])]
    def hook(G):
        return max(abs(y - 10) for x, y in G.coords if x < 40)
    old = World([k1, k2], foot7, roads).sides()[0]
    assert len(old) == 1 and hook(LineString(old[0][0])) > 2.5, "synthetic hook is drawn without the end zone"
    new = World([k1, k2], foot7, roads, endzone=16).sides()[0]
    assert len(new) == 1 and hook(LineString(new[0][0])) < 1.0, "end zone 16 m removes a hook that sits inside it"
    assert new[0][0][0] == old[0][0][0] and new[0][0][-1] == old[0][0][-1], "council ends are never moved"
    assert all(hook(LineString(g[0])) < 1.0 for g in World([k1, k2], foot7, roads, endzone=12).sides()[0]), "end zone 12: hook gone or side refused, never drawn"
    ok = World([k1, k2], foot, roads, endzone=12).sides()[0]; base = World([k1, k2], foot, roads).sides()[0]
    assert len(ok) == 1 and max(LineString(ok[0][0]).distance(Point(p)) for p in base[0][0]) < 0.5, "a straight side stays put"
    k5 = LineString([(10, 60), (10, 10)])   # a kerb that stops square on the main road, no return: the fillet would turn 90 deg, refused
    sq, whyq = World([k5, k2], foot, roads, endzone=12).sides()
    assert not sq and whyq["end zone: fillet turns more than the council return"] == 1, whyq
    # H14: a council kerb that stops 5.5 m short of the main-road line is run on along its own tangent to the line (own feature), a kerb already on it is untouched
    foot8 = [Polygon([(8, 11), (92, 11), (92, 80), (90, 80), (90, 13), (10, 13), (10, 80), (8, 80)])]; k6 = LineString([(5, 60), (5, 14.5)])
    base8 = World([k6, k2], foot8, roads).sides()[0]; w8 = World([k6, k2], foot8, roads, extend=True); got8 = w8.sides()[0]
    xs = [g for g in got8 if len(g) == 4]
    assert len(base8) == 1 and len(got8) == 2 and len(xs) == 1 and w8.why_ext["extension drawn"] == 1, (got8, w8.why_ext)
    assert abs(xs[0][0][-1][0] - 5) < 1e-6 and abs(xs[0][0][-1][1] - 14.5) < 1e-6 and 5 < LineString(xs[0][0]).length < 14, "extension ends on the council point, stays short"
    assert all(abs(p[0] - 5) < 0.01 or p[1] < 9.0 or p[0] > 5 for p in xs[0][0]) and min(p[1] for p in xs[0][0]) > 8.0, "extension runs down the kerb's tangent, then turns onto the line"
    bld = [Polygon([(4, 9), (6, 9), (6, 11), (4, 11)])]          # a footprint on the extension's way: refused, the old line stays
    wb = World([k6, k2], foot8, roads, extend=True, buildings=bld); gb = wb.sides()[0]
    assert len(gb) == 1 and wb.why_ext["extension refused: within 0.5 m of a building footprint"] == 1, (gb, wb.why_ext)
    nb, nb2 = LineString([(30, 8.0), (30, 16.0)]), LineString([(27.5, 8.0), (27.5, 11.0)])   # a kerb half inside another: a piece alongside tips it over INSIDE_SHARE
    wn = World([nb, nb2], foot8, roads, extend=True)
    assert wn.tips_inside(LineString([(32, 8), (32, 16)]), -1) and not wn.tips_inside(LineString([(40, 8), (40, 16)]), -1), "tips_inside"
    w9 = World([k1, k2], foot, roads, extend=True); got9 = w9.sides()[0]
    assert len(got9) == 1 and not w9.why_ext["extension drawn"], "a kerb that already meets the line is left as drawn"
    # H18: fully judged sides only: a kerb rise at the line all along keeps the side, no ground at all or ground missing along the east half blanks it whole
    assert len(World([k1, k2], foot, roads, ground=grid(10), judged=True).sides()[0]) == 1, "judged all along: kept"
    wj = World([k1, k2], foot, roads, ground=kerbpcw.Ground("/nonexistent"), judged=True); gj, whyj = wj.sides()
    assert not gj and whyj["not fully judged by LiDAR (a 20 m window with under 3 kerb-rise reads within 3 m)"] == 1, whyj
    east = grid(10); ze = east.mem[(0, 0)].copy(); ze[:, int(50 / kerbpcw.RES):] = np.nan; east.mem[(0, 0)] = ze
    assert not World([k1, k2], foot, roads, ground=east, judged=True).sides()[0], "ground missing on the east half: blank, not cut"
    thin = grid(10); zt = thin.mem[(0, 0)].copy(); cols = np.arange(zt.shape[1]) * kerbpcw.RES
    zt[:, (cols % 20) >= 1.5] = np.nan; thin.mem[(0, 0)] = zt          # ground only in 1.5 m stripes every 20 m: one read per window, under JMIN
    assert not World([k1, k2], foot, roads, ground=thin, judged=True).sides()[0], "windows with 1-2 reads: blank (JMIN 3)"
    print("kerbstate selftest pass")
    return 0


def main(a):
    if a == ["--selftest"]:
        return selftest()
    pav = "--pavement" in a; alls = "--all-streets" in a
    pos = [x for i, x in enumerate(a) if not x.startswith("--") and not (i and a[i - 1] in ("--why", "--tram", "--ground", "--endzone", "--buildings"))]
    rd = lambda fn: [shape(f["geometry"]) for f in read(fn)]
    roads = [(f["properties"], shape(f["geometry"])) for f in read(pos[2])]
    if a[0] == "--known":
        rep = known(rd(pos[0]), rd(pos[1]), roads, pav); json.dump(rep, open(pos[3], "w"), indent=1); print(json.dumps(rep)); return 0
    tram = [shape(f["geometry"]) for f in read(a[a.index("--tram") + 1]) if int(f["properties"].get("classsubtype", 0)) == 2] if "--tram" in a else []
    gr = None
    if "--ground" in a:
        import kerbpcw
        gr = kerbpcw.Ground(a[a.index("--ground") + 1])
    ez = float(a[a.index("--endzone") + 1]) if "--endzone" in a else 0.0
    w = World(rd(pos[0]), rd(pos[1]), roads, pav, alls, tram, gr, ez, "--extend" in a,
              [Polygon(r) for r in json.load(open(a[a.index("--buildings") + 1]))] if "--buildings" in a else (), "--judged" in a); got, why = w.sides()
    F = to_feats(got); json.dump({"type": "FeatureCollection", "features": F}, open(pos[3], "w"))
    if "--why" in a:
        json.dump(dict(why), open(a[a.index("--why") + 1], "w"), indent=1)
    print(dict(why), "sides", len(F), "km %.2f" % (sum(f["properties"]["len"] for f in F) / 1000)); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if sys.argv[1:] else print(__doc__))
