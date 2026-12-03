"""END stage for traced kerbs, after kerbverify (kerbs lead 9, 3 Dec 2026; lead decision on the nsw-2026-12-03 ship gate). Every NEW
line must end on a real end, so a chunk never adds what the version gate (tools/mirror/kerbs-check.py) refuses. General rules, never spots:
  1 lane     a new line that crosses a mapped lane (functionhierarchy 7, operational) is split there: LANE_CUT m each side of the
             crossing is parked, so each side ends at the lane mouth (P-0240: a cut side ends at the lane mouth, it does not run over it).
  2 join     a new line end 1-5 m from another kerb (kerbreview "near": an open join, NEAR_D, END_TOUCH; ends within LANE_END of a lane
             are returns, left alone):
             - facing the END of another new line: the two are joined when the joined line turns <= JOIN_TURN deg there and kerbverify
               (T1/T2) cuts nothing within V_WIN of the join; else the SHORTER is trimmed back until its end is over NEAR_D away;
             - else (an existing kerb, or the side of a new line): the end is snapped onto that kerb (one vertex at the nearest point)
               unless the snap would hook (turn > SNAP_TURN deg) or slide in alongside it (kerbreview "merge"): then it is trimmed back.
  3 end      a new line end that kerbaudit cannot explain (no kerb within 2 m, no street 25 m ahead, no lot 3 m ahead, not at the edge
             of the traced area) is trimmed back to the last point where it would be explained, else the line is parked
             ("unexplained end"). Ends are only ever cut back: nothing is drawn where the LiDAR verify did not pass it.
Kept pieces under KEEP m are parked. Old (version) lines are never changed.

    python3 kerbends.py pass.geojson parked.geojson base.json --roads dir --lots dir --ground dir
    python3 kerbends.py --selftest
Rewrites pass and parked (lon/lat EPSG:7844); prints one line with what it changed and what is left (all 0 = clean).
"""
import json, math, os, sys, tempfile
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import substring
from shapely.strtree import STRtree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kerbaudit as ka
import kerbverify as kv

NEAR_D, END_TOUCH, LANE_END = 5.0, 1.0, 3.5          # = kerbreview.py
MERGE_LEN = 8.0                                       # = kerbreview.py
LANE_CUT, KEEP, JOIN_TURN, SNAP_TURN = 3.0, 6.0, 35.0, 60.0
R_LANE = "lane mouth (a cut side ends at the lane, P-0240)"
R_JOIN = "open join (could not be joined or snapped: trimmed back)"
R_END = "unexplained end (no kerb, street, lot or traced edge at the end: trimmed back)"


def heading(L, end, back=3.0):
    """unit vector pointing out of L at end (0 = start, 1 = finish)"""
    s = min(back, L.length)
    a = np.array(L.interpolate(s if end == 0 else L.length - s).coords[0][:2]); e = np.array(L.coords[0 if end == 0 else -1][:2])
    v = e - a; n = math.hypot(*v)
    return v / n if n > 1e-9 else np.array([1.0, 0.0])


def turn(u, v):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v)))))


def trim(L, end, d):
    """L with d m cut off at end; None if under KEEP remains"""
    if L.length - d < KEEP:
        return None
    return substring(L, d, L.length) if end == 0 else substring(L, 0, L.length - d)


class Ends:
    def __init__(self, new, base, roads=None, lots=None, verify=None, lanes=None):
        """new [(props, LineString 7856)], base [LineString 7856] (never changed); roads [(geom, fh)] and lots [Polygon] for rule 3"""
        self.new = [[p, g] for p, g in new]; self.base = base; self.roads = roads or []; self.lots = lots or []
        self.V = verify; self.lanes = lanes or []; self.parked = []; self.n = dict(lane=0, join=0, snap=0, trim=0, park=0)

    def park(self, props, g, why):
        if g is not None and g.length > 0.05:
            self.parked.append((dict(id=props.get("id"), reason=why, len=round(g.length, 1), road=props.get("road")), g))

    def set(self, k, g, cut, why):
        """replace new line k by g (None = parked whole); cut = the parked part"""
        p = self.new[k][0]
        if g is None:
            self.park(p, self.new[k][1], why); self.new[k][1] = None; self.n["park"] += 1
        else:
            self.park(p, cut, why); self.new[k][1] = g

    def lane_rule(self):
        if not self.lanes:
            return
        T = STRtree(self.lanes); out = []
        for p, L in self.new:
            s = sorted(L.project(q) for i in T.query(L) if L.crosses(self.lanes[i]) for q in _pts(L.intersection(self.lanes[i])))
            if not s:
                out.append([p, L]); continue
            prev, k = 0.0, 0
            for x in s + [None]:
                a, b = (L.length, L.length) if x is None else (max(0.0, x - LANE_CUT), min(L.length, x + LANE_CUT))
                if a - prev >= KEEP:
                    k += 1; out.append([dict(p, id="%s~l%d" % (p.get("id"), k)), substring(L, prev, a)])
                elif a - prev > 0.05:
                    self.park(p, substring(L, prev, a), "short remnant (< 6 m left after a lane split)")
                if x is not None:
                    self.park(p, substring(L, a, b), R_LANE); self.n["lane"] += 1
                prev = max(prev, b)
        self.new = out

    def lines(self):
        """all current lines: [(kind, index, LineString)] kind 'n' new / 'b' base"""
        return [("n", k, g) for k, (_, g) in enumerate(self.new) if g is not None] + [("b", k, g) for k, g in enumerate(self.base)]

    def open_join(self, k, end, A):
        """(distance, kind, j, other line) of the nearest other kerb 1-5 m from end `end` of new line k, else None"""
        e = Point(A.coords[0 if end == 0 else -1])
        if self.lanes and any(l.distance(e) <= LANE_END for l in self.lanes):
            return None
        near = [(g.distance(e), kd, j, g) for kd, j, g in self.lines() if not (kd == "n" and j == k) and g.distance(e) <= NEAR_D]
        if not near or min(near, key=lambda x: x[0])[0] < END_TOUCH:
            return None
        return min(near, key=lambda x: x[0])

    def join_rule(self):
        for k in range(len(self.new)):
            for end in (0, 1):
                A = self.new[k][1]
                if A is None or A.coords[0] == A.coords[-1]:
                    break
                hit = self.open_join(k, end, A)
                if hit is None:
                    continue
                d, kd, j, B = hit; e = np.array(A.coords[0 if end == 0 else -1][:2])
                bend = _facing_end(B, e) if kd == "n" else None
                if bend is not None and self.try_join(k, end, j, bend):
                    continue
                if bend is None and self.try_snap(k, end, B):
                    continue
                if bend is not None and self.new[j][1].length < A.length:
                    k2, end2, O = j, bend, A        # trim the shorter one
                else:
                    k2, end2, O = k, end, B
                self.trim_off(k2, end2, O, R_JOIN)

    def try_join(self, k, end, j, bend):
        A, B = self.new[k][1], self.new[j][1]
        a = list(A.coords) if end == 1 else list(A.coords)[::-1]
        b = list(B.coords) if bend == 0 else list(B.coords)[::-1]
        u = heading(A, end); w = -heading(B, bend)
        J = LineString(a + b)
        if turn(u, w) > JOIN_TURN or not J.is_simple:
            return False
        if self.V is not None:
            s0 = LineString(a).length; cuts, _ = self.V.cut_line(J)
            if any(x < s0 + LineString([a[-1], b[0]]).length + kv.V_WIN and y > s0 - kv.V_WIN for x, y, _ in cuts):
                return False
        p = self.new[k][0] if A.length >= B.length else self.new[j][0]
        self.new[k] = [dict(p, id="%s+%s" % (self.new[k][0].get("id"), self.new[j][0].get("id"))), J]; self.new[j][1] = None
        self.n["join"] += 1
        return True

    def try_snap(self, k, end, B):
        A = self.new[k][1]; e = Point(A.coords[0 if end == 0 else -1]); q = B.interpolate(B.project(e))
        u = heading(A, end); v = np.array(q.coords[0][:2]) - np.array(e.coords[0][:2]); n = math.hypot(*v)
        if n < 1e-6 or turn(u, v / n) > SNAP_TURN:
            return False
        back = A.interpolate(min(MERGE_LEN, A.length - 0.1) if end == 0 else max(0.1, A.length - MERGE_LEN))
        t = turn(u, _dir_at(B, B.project(q)))
        if B.distance(back) < 3.0 and min(t, 180 - t) < 30:
            return False                                 # would slide in alongside B (kerbreview merge)
        c = list(A.coords)
        G = LineString([q.coords[0]] + c) if end == 0 else LineString(c + [q.coords[0]])
        if not G.is_simple:
            return False
        self.new[k][1] = G; self.n["snap"] += 1
        return True

    def trim_off(self, k, end, O, why):
        """cut end `end` of new line k back until it is over NEAR_D from O"""
        A = self.new[k][1]
        for d in np.arange(1.0, A.length, 1.0):
            p = A.interpolate(d if end == 0 else A.length - d)
            if O.distance(p) > NEAR_D + 0.2:
                g = trim(A, end, d); cut = substring(A, 0, d) if end == 0 else substring(A, A.length - d, A.length)
                self.set(k, g, cut, why); self.n["trim"] += 1; return
        self.set(k, None, None, why)

    def end_rule(self):
        cur = self.lines(); K = ka.Kerbs([np.array(g.coords)[:, :2] for _, _, g in cur])
        rt = STRtree([g for g, _ in self.roads]) if self.roads else None; lt = STRtree(self.lots) if self.lots else None
        edge = ka.traced_area(K).boundary
        for i, (kd, k, A) in enumerate(cur):
            if kd != "n" or A.coords[0] == A.coords[-1]:
                continue
            for end in (0, 1):
                A = self.new[k][1]
                if A is None:
                    break
                if self.explained(K, i, A, end, 0.0, rt, lt, edge):
                    continue
                d = next((d for d in np.arange(1.0, A.length - KEEP + 1e-9, 1.0) if self.explained(K, i, A, end, d, rt, lt, edge)), None)
                if d is None:
                    self.set(k, None, None, R_END); break
                cut = substring(A, 0, d) if end == 0 else substring(A, A.length - d, A.length)
                self.set(k, trim(A, end, d), cut, R_END); self.n["trim"] += 1

    def explained(self, K, i, A, end, d, rt, lt, edge):
        """kerbaudit.loose_ends' tests for the end of A cut back by d m (K holds every current line; i is A's index in it)"""
        G = trim(A, end, d) if d > 0 else A
        if G is None:
            return False
        e = np.array(G.coords[0 if end == 0 else -1][:2]); v = heading(G, end); pe = Point(e)
        if any(int(j) != i and K.g[int(j)].distance(pe) <= ka.END_NEAR for j in K.tree.query(pe.buffer(ka.END_NEAR))):
            return True
        if rt is not None and any(self.roads[int(j)][1] not in ka.SKIP_FH for j in rt.query(LineString([e, e + v * ka.MOUTH_AHEAD]), predicate="intersects")):
            return True
        if lt is not None and len(lt.query(LineString([e, e + v * 3.0]), predicate="intersects")):
            return True
        return edge.distance(pe) < ka.EDGE

    def left(self):
        """what is still wrong on new lines: (open joins at new ends, unexplained new ends, new lines crossing a lane)"""
        nj = sum(1 for k, (_, g) in enumerate(self.new) if g is not None and g.coords[0] != g.coords[-1] for e in (0, 1) if self.open_join(k, e, g))
        cur = self.lines(); K = ka.Kerbs([np.array(g.coords)[:, :2] for _, _, g in cur])
        rt = STRtree([g for g, _ in self.roads]) if self.roads else None; lt = STRtree(self.lots) if self.lots else None
        edge = ka.traced_area(K).boundary
        ue = sum(1 for i, (kd, k, g) in enumerate(cur) if kd == "n" and g.coords[0] != g.coords[-1] for e in (0, 1) if not self.explained(K, i, g, e, 0.0, rt, lt, edge))
        T = STRtree(self.lanes) if self.lanes else None
        ln = sum(1 for _, g in self.new if g is not None and T is not None and any(g.crosses(self.lanes[i]) for i in T.query(g)))
        return nj, ue, ln

    def run(self):
        self.lane_rule(); self.join_rule(); self.end_rule()
        self.new = [[p, g] for p, g in self.new if g is not None]
        return self.left()


def _pts(x):
    return [q for q in getattr(x, "geoms", [x]) if q.geom_type == "Point"]


def _dir_at(L, s):
    a = np.array(L.interpolate(max(0, s - 1)).coords[0][:2]); b = np.array(L.interpolate(min(L.length, s + 1)).coords[0][:2])
    v = b - a; n = math.hypot(*v)
    return v / n if n > 1e-9 else np.array([1.0, 0.0])


def _facing_end(B, e):
    """which end of B is the nearest point of B to e (within 1 m), else None (e faces the side of B)"""
    s = B.project(Point(e))
    return 0 if s < 1.0 else 1 if s > B.length - 1.0 else None


def _subset(src, cells, tmp):
    os.makedirs(tmp, exist_ok=True)
    for x, y in cells:
        f = os.path.join(src, "%d_%d.json" % (x * 1000, y * 1000))
        if os.path.exists(f) and not os.path.exists(os.path.join(tmp, os.path.basename(f))):
            os.symlink(f, os.path.join(tmp, os.path.basename(f)))
    return tmp


def main(a):
    if a == ["--selftest"]:
        return selftest()
    import kerbmain as km, kerbpcw, kerbregular as kr
    from pyproj import Transformer
    opt = lambda k: a[a.index(k) + 1]
    T = Transformer.from_crs(7844, 7856, always_xy=True).transform; B = Transformer.from_crs(7856, 7844, always_xy=True).transform
    geo = lambda f: LineString([T(*c[:2]) for c in f["geometry"]["coordinates"]])
    P = json.load(open(a[0])); K = json.load(open(a[1]))
    new = [(f["properties"], geo(f)) for f in P["features"]]; base = [geo(f) for f in json.load(open(a[2]))["features"] if f["geometry"]["type"] == "LineString"]
    if not new:
        print("kerbends: no lines"); return
    U = [g.bounds for _, g in new]; bb = (min(b[0] for b in U) - 300, min(b[1] for b in U) - 300, max(b[2] for b in U) + 300, max(b[3] for b in U) + 300)
    cells = {(x, y) for x in range(int(bb[0] // 1000) - 1, int(bb[2] // 1000) + 2) for y in range(int(bb[1] // 1000) - 1, int(bb[3] // 1000) + 2)}
    tmp = tempfile.mkdtemp(prefix="kerbends-")
    roads = ka.load_roads(_subset(opt("--roads"), cells, tmp + "/r")); lots = [g for g in kr.load_faces(_subset(opt("--lots"), cells, tmp + "/l")) if g.geom_type == "Polygon"]
    lanes = _lanes(tmp + "/r")
    V = kv.Verify(km.read_any(opt("--roads"), bb), kerbpcw.Ground(opt("--ground")))
    E = Ends(new, base, roads, lots, V, lanes); left = E.run()
    out = lambda g: {"type": "LineString", "coordinates": [[round(v, 8) for v in B(*c[:2])] for c in g.coords]}
    P["features"] = [{"type": "Feature", "properties": dict(p, len=round(g.length, 1)), "geometry": out(g)} for p, g in E.new]
    K["features"] += [{"type": "Feature", "properties": p, "geometry": out(g)} for p, g in E.parked]
    json.dump(P, open(a[0], "w")); json.dump(K, open(a[1], "w"))
    print("kerbends changed %d: lane splits %d, joins %d, snaps %d, trims %d, parked whole %d (%.2f km parked) | left: open joins %d, unexplained ends %d, lane crossings %d"
          % (sum(E.n.values()), E.n["lane"], E.n["join"], E.n["snap"], E.n["trim"], E.n["park"], sum(g.length for _, g in E.parked) / 1e3, *left))


def _lanes(d):
    import glob
    from shapely.geometry import shape
    out, seen = [], set()
    for fn in sorted(glob.glob(os.path.join(d, "*.json"))):
        for f in json.load(open(fn)).get("features", []):
            p = f.get("properties") or {}; oid = p.get("OBJECTID", p.get("objectid"))
            if oid in seen or p.get("functionhierarchy") != 7 or p.get("operationalstatus") != 1 or not f.get("geometry"):
                continue
            seen.add(oid); g = shape(f["geometry"]); out += [q for q in getattr(g, "geoms", [g]) if q.geom_type == "LineString"]
    return out


def selftest():
    P = lambda i: {"id": i, "road": "main"}
    # 1 lane: a 100 m side crossing a lane at x = 50 is split into two sides ending 3 m from the lane
    E = Ends([(P("a"), LineString([(0, 0), (100, 0)]))], [], lanes=[LineString([(50, -20), (50, 20)])]); E.lane_rule()
    assert len(E.new) == 2 and abs(E.new[0][1].length - 47) < 0.01 and E.n["lane"] == 1, E.new
    # 2 join: two new pieces end to end 3 m apart in line are joined (no verify here); a 90 deg pair is not, the shorter is trimmed
    E = Ends([(P("a"), LineString([(0, 0), (40, 0)])), (P("b"), LineString([(43, 0), (80, 0)]))], []); E.join_rule()
    E.new = [x for x in E.new if x[1] is not None]; assert len(E.new) == 1 and abs(E.new[0][1].length - 80) < 0.01 and E.n["join"] == 1, E.new
    E = Ends([(P("a"), LineString([(0, 0), (40, 0)])), (P("b"), LineString([(43, 3), (43, 20)]))], []); E.join_rule()
    b = E.new[1][1]; assert E.n["join"] == 0 and b is not None and b.length < 17 and Point(40, 0).distance(b) > NEAR_D, (E.n, b)
    # 2 snap: a new end 2.5 m short of an existing kerb running across it is snapped onto it; one that would hook onto a kerb running
    # alongside it (turn 90 deg) is not snapped: cut back, here parked whole as it never gets 5 m clear
    E = Ends([(P("a"), LineString([(0, 0), (40, 0)]))], [LineString([(42.5, -30), (42.5, 30)])]); E.join_rule()
    assert E.n["snap"] == 1 and abs(E.new[0][1].coords[-1][0] - 42.5) < 1e-6, E.new
    E = Ends([(P("a"), LineString([(0, 0), (40, 0)]))], [LineString([(10, 2.5), (90, 2.5)])]); E.join_rule()
    assert E.n["snap"] == 0 and E.new[0][1] is None and E.parked[0][0]["reason"] == R_JOIN, (E.n, E.parked)
    # 3 end: kerbs all round (so no end is at the edge of the traced area), a street at y = 45 (and a stub at y = -5, x -10..10, in the 2nd)
    field = [LineString([(-300, y), (300, y)]) for y in range(-280, 281, 40)]
    roads = [(LineString([(-400, 45), (400, 45)]), 5), (LineString([(-10, -5), (10, -5)]), 6)]
    E = Ends([(P("a"), LineString([(0, 12), (0, 28)]))], field, roads=roads[:1]); E.end_rule()      # (0,28) faces y = 45: explained;
    assert E.new[0][1] is None and E.parked[0][0]["reason"] == R_END, E.parked                    # (0,12) faces nothing: parked
    E = Ends([(P("a"), LineString([(20, 12), (0, 12), (0, 28)]))], field, roads=roads); E.end_rule()
    g = E.new[0][1]; assert g is not None and 16 <= g.length <= 17.01 and E.n["trim"] == 1, (g, E.n)   # trimmed back past the bend
    print("kerbends selftest ok")


if __name__ == "__main__":
    main(sys.argv[1:])
