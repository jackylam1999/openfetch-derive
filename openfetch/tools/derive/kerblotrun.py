"""Leave out traced kerb runs that lie ON a lot line (card vic-lotrun, kerb lead 28 Nov 2026; case P-lotrun).
Victorian gap kerbs vic-2026-11-21 had 13 lines (34 at 1 m) whose street-block rings run on a Vicmap lot line for 15 m or more
(Preston, mostly): the Vic model's lot-frontage prior where no aerial or LiDAR road read existed. Aerial close-ups put the real kerb
3-5 m in front of that line. No open Vic road-edge input exists, so the rule is to leave the run out (a blank beats a wrong kerb).
  1. Only lines with source == "model" are looked at; any other source is never touched.
  2. Every 1 m (metres of EPSG 7855) a sample is "on a lot line" when within ON_D (0.3 m) of the boundary of a non-road Vicmap lot
     (kerbvic/gincells.py cells: Vicmap ArcGIS asked in lon/lat, projected by us, never a declared CRS, P-0244). Off gaps under
     2 m between on samples are bridged. A run of RUN_MIN (15 m) or more is a CORE run.
  3. Each core run is cut back, both ways and round the ring (the ring's start vertex is not an end), to the nearest REAL END: a corner
     return (a turn of CORNER_DEG, 50 deg or more, over 8 m each side; the cut ends at the sharpest point of that turn) or a sample
     within 3 m of another kerb line. This is H-L2 (kerblotclamp._real_ends) made cyclic. A cut never ends mid-street (MR2: 5 of 6 odd).
     A turn that starts inside the first 8 m of the run counts: the corner is the end.
  4. A ring with a core run and no real end at all is removed whole. Pieces left under MIN_LEN (8 m) are dropped.
  5. No point is moved: kept pieces are the original vertices, ended by a point interpolated ON the original line.
Output properties keep the originals and add lotrun_cut_m (metres removed from that line).
    python3 kerblotrun.py --selftest      (also run by kerbguard.py --selftest)
kerbguard.py --lotrun out.geojson.gz writes the cut version and counts it under "lotrun" in guards.json."""
import gzip, json
import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Point, box
from shapely.ops import substring

ON_D, RUN_MIN, BRIDGE, STEP = 0.3, 15.0, 2.0, 1.0
CORNER_DEG, CORNER_W, NEAR_KERB, MIN_LEN = 50.0, 8, 3.0, 8.0


def samples(g):
    """Cyclic samples of a closed line about STEP m apart: (arclengths, points, spacing). Sample n would equal sample 0."""
    n = max(4, int(round(g.length / STEP)))
    s = np.arange(n) * (g.length / n)
    return s, np.array([g.interpolate(d).coords[0] for d in s]), g.length / n


def near_mask(P, tree, d):
    """True per point within d of anything in tree (None: nothing)."""
    m = np.zeros(len(P), bool)
    if tree is not None:
        m[np.unique(tree.query(shapely.points(P), predicate="dwithin", distance=d)[0])] = True
    return m


def cyc_runs(m):
    """Runs of True in a cyclic mask as (start, length); a run across the seam starts before it. All True: [(0, n)]."""
    n = len(m)
    if m.all():
        return [(0, n)]
    if not m.any():
        return []
    k = int(np.argmin(m))   # first False: start the walk there so no run is split
    out, i = [], 0
    while i < n:
        if m[(k + i) % n]:
            j = i
            while j + 1 < n and m[(k + j + 1) % n]:
                j += 1
            out.append(((k + i) % n, j - i + 1)); i = j + 1
        else:
            i += 1
    return out


def core_runs(m, step):
    """Cyclic runs of the mask, off gaps under BRIDGE m bridged, that are RUN_MIN m or more: [(start sample, count)]."""
    b, n = m.copy(), len(m)
    if m.any():
        for a, ln in cyc_runs(~m):
            if (ln + 1) * step < BRIDGE:
                b[[(a + t) % n for t in range(ln)]] = True
    return [(a, ln) for a, ln in cyc_runs(b) if ln >= RUN_MIN / STEP]   # 15 samples of about 1 m: a run of 15 m (a sample stands for its metre)


def turn(P, i):
    """Turn angle (deg) at sample i over CORNER_W samples each side, cyclic; 0 when either arm is under 3 m."""
    n = len(P)
    v1, v2 = P[i] - P[(i - CORNER_W) % n], P[(i + CORNER_W) % n] - P[i]
    a, b = np.hypot(*v1), np.hypot(*v2)
    return 0.0 if a < 3 or b < 3 else float(np.degrees(np.arccos(np.clip(v1 @ v2 / a / b, -1, 1))))


def real_ends(P, others_tree):
    """{sample: kind} of the real ends of a ring: the sharpest sample of each corner return ("corner"), then samples within NEAR_KERB
    of another kerb line ("near_kerb")."""
    n = len(P)
    ang = np.array([turn(P, i) for i in range(n)])
    kind = {}
    for a, ln in cyc_runs(ang >= CORNER_DEG):
        kind[max(((a + t) % n for t in range(ln)), key=lambda i: ang[i])] = "corner"
    for i in np.flatnonzero(near_mask(P, others_tree, NEAR_KERB)):
        kind.setdefault(int(i), "near_kerb")
    return kind


def scan(kind, i0, d, n):
    """First real end from sample i0 going in direction d round the ring, or None."""
    for t in range(n):
        if (i0 + d * t) % n in kind:
            return (i0 + d * t) % n
    return None


def cut_mask(core, kind, n):
    """(removed samples, [(end sample, kind)]) or (None, []) when a core run finds no real end. Each core run is extended both ways to
    the nearest real end; a corner within the first W samples inside the run is its end (the run starts at the corner)."""
    rem, ends = np.zeros(n, bool), []
    for a, ln in core:
        w = min(CORNER_W, ln // 2 - 1)
        s, e = scan(kind, a + w, -1, n), scan(kind, a + ln - 1 - w, 1, n)
        if s is None or e is None or s == e:   # no real end, or only one: nothing to stop at, the ring goes
            return None, []
        for t in range(1, (e - s) % n):   # the two end samples themselves stay
            rem[(s + t) % n] = True
        ends += [(s, kind[s]), (e, kind[e])]
    return rem, [(i, k) for i, k in ends if not rem[i]]   # an end inside another run's cut is no end


def pieces(g, rem, s):
    """Kept pieces of the ring g outside the removed samples: original vertices, ends interpolated on the line, none under MIN_LEN."""
    n, L = len(rem), g.length
    cuts = [((a - 1) % n, (a + ln) % n) for a, ln in cyc_runs(rem)]   # (kept end before, kept end after) of each removed arc
    out = []
    for k, (_, after) in enumerate(cuts):
        a, b = float(s[after]), float(s[cuts[(k + 1) % len(cuts)][0]])
        if b > a:
            q = substring(g, a, b)
        elif b < a:   # across the seam
            u, v = substring(g, a, L), (substring(g, 0, b) if b > 0 else None)
            q = LineString(list(u.coords) + (list(v.coords)[1:] if v is not None else []))
        else:
            continue
        if q.length >= MIN_LEN:
            out.append(q)
    return out


def cut_line(g, tree, others_tree=None):
    """(kept pieces, info) for one closed traced line against the lot-boundary tree. info: core_m, removed_m, whole, ends, runs."""
    s, P, step = samples(g)
    core = core_runs(near_mask(P, tree, ON_D), step)
    info = dict(core_m=round(sum(ln for _, ln in core) * step, 1), removed_m=0.0, whole=False, ends=[], runs=len(core))
    info["mids"] = [(round(float(P[(a + ln // 2) % len(P)][0]), 2), round(float(P[(a + ln // 2) % len(P)][1]), 2), round(ln * step, 1)) for a, ln in core]
    if not core:
        return [g], info
    rem, ends = cut_mask(core, real_ends(P, others_tree), len(P))
    if rem is None or rem.all() or not rem.any():
        info.update(whole=True, removed_m=round(g.length, 1)); return [], info
    ps = pieces(g, rem, s)
    info["ends"] = [(round(float(P[i][0]), 2), round(float(P[i][1]), 2), k) for i, k in ends]
    info["removed_m"] = round(g.length - sum(p.length for p in ps), 1)
    return ps, info


def lot_runs(g, tree, closed=True):
    """Core run lengths (m) of a line on lot lines: [metres] (the measure a cut version must pass with none left). closed=False for a piece."""
    s, P, step = samples(g) if closed else open_samples(g)
    m = near_mask(P, tree, ON_D)
    return [ln * step for a, ln in core_runs(m if closed else np.r_[False, m, False], step)]


def open_samples(g):
    """Samples of an open line about STEP m apart (ends included)."""
    n = max(2, int(round(g.length / STEP)) + 1)
    s = np.linspace(0, g.length, n)
    return s, np.array([g.interpolate(d).coords[0] for d in s]), g.length / (n - 1)


def lotrun_file(F, G, lots, out, back):
    """Cut every traced (source == model) line of the version; write the cut version (lon/lat) to out. Returns (stats, report)."""
    tree, GT = STRtree([q.boundary for q in lots]), STRtree(G)
    feats, rep = [], []
    st = dict(lines=len(F), lines_cut=0, core_m=0.0, removed_m=0.0, rings_whole=0, length_before_m=0.0, length_after_m=0.0)
    for i, (f, g) in enumerate(zip(F, G)):
        pr = dict(f.get("properties") or {})
        st["length_before_m"] += g.length
        if pr.get("source") != "model" or g.length < 20:
            feats.append(f); st["length_after_m"] += g.length; continue
        near = [G[int(t)] for t in GT.query(g.buffer(NEAR_KERB + 1)) if int(t) != i]
        ps, info = cut_line(g, tree, STRtree(near) if near else None)
        if info["runs"]:
            st["lines_cut"] += 1; st["core_m"] += info["core_m"]; st["removed_m"] += info["removed_m"]; st["rings_whole"] += info["whole"]
            rep.append(dict(index=i, areas=pr.get("areas"), core_m=info["core_m"], removed_m=info["removed_m"], whole_ring=info["whole"],
                            ends=[dict(lon_lat=[round(v, 7) for v in back(x, y)], kind=k) for x, y, k in info["ends"]], pieces=len(ps),
                            runs=[dict(mid_lon_lat=[round(v, 7) for v in back(x, y)], length_m=m) for x, y, m in info["mids"]]))
        st["length_after_m"] += sum(p.length for p in ps)
        for q in ps:
            feats.append({"type": "Feature", "properties": dict(pr, length_m=round(q.length, 1), **({"lotrun_cut_m": info["removed_m"]} if info["runs"] else {})),
                          "geometry": {"type": "LineString", "coordinates": [[round(v, 8) for v in back(*c[:2])] for c in q.coords]}})
    json.dump({"type": "FeatureCollection", "features": feats}, gzip.open(out, "wt"))
    return {k: round(v, 1) if isinstance(v, float) else v for k, v in st.items()}, rep


def real_fixture():
    """Two real Preston rings of vic-2026-11-21 with their Vicmap lots (fixtures/kerblotrun-preston.json): the cut finds the measured lot-line
    metres, every cut ends at a corner return, and no piece keeps a 15 m run on a lot line."""
    import os
    d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "kerblotrun-preston.json")))
    from shapely.geometry import Polygon
    tree = STRtree([Polygon(c).boundary for c in d["lots"]])
    for f in d["lines"]:
        g = LineString(f["coords"])
        ps, info = cut_line(g, tree)
        assert abs(info["core_m"] - d["expect_core_m"][str(f["index"])]) < 1.0 and ps and not info["whole"], (f["index"], info)
        assert info["ends"] and all(k == "corner" for _, _, k in info["ends"]), info["ends"]
        assert all(not lot_runs(q, tree, False) for q in ps), [lot_runs(q, tree, False) for q in ps]
        assert abs(sum(q.length for q in ps) + info["removed_m"] - g.length) < 0.2


def selftest():
    ring = LineString([(0, 0), (100, 0), (100, 60), (0, 60), (0, 0)])   # a street-block kerb ring
    tr = lambda *lots: STRtree([q.boundary for q in lots])
    ps, info = cut_line(ring, tr(box(10, 0, 90, 25), box(10, 35, 90, 55)))   # lot 1 sits on the bottom side, lot 2 is 5 m clear
    assert len(ps) == 1 and abs(ps[0].length - 220) < 1.5 and not info["whole"], (info, [p.length for p in ps])
    assert {(round(x), round(y)) for x, y, _ in info["ends"]} == {(0, 0), (100, 0)}, info["ends"]   # corner to corner, none mid-side
    assert all(k == "corner" for _, _, k in info["ends"]) and set(np.round(np.array(ps[0].coords)[:, 1]).tolist()) <= {0.0, 60.0} | set(np.arange(0, 61.0).tolist())
    ps, info = cut_line(ring, tr(box(45, 0, 55, 20)))   # a 10 m touch only: untouched
    assert ps == [ring] and not info["runs"], info
    ps, info = cut_line(ring, tr(box(40, 0, 90, 25)), STRtree([LineString([(25, -2), (30, -2)])]))   # another kerb 2 m off the side: the cut stops there
    assert sorted(k for _, _, k in info["ends"]) == ["corner", "near_kerb"] and any(k == "near_kerb" and 28 <= x <= 33 for x, _, k in info["ends"]), info
    circ = Point(0, 0).buffer(40, 64).exterior   # no corner at all and a lot-line run: the whole ring goes
    ps, info = cut_line(circ, STRtree([circ.intersection(box(-50, -50, 50, 0)).buffer(0.1).boundary]))
    assert info["whole"] and ps == [], info
    real_fixture()
    print("kerblotrun selftest pass")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else print(__doc__))
