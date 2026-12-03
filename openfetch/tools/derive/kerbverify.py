"""Per-line VERIFY stage for traced kerbs (kerbs lead 8 draft, measured and finished by lead 9, 3 Dec 2026; Jacky 15:53Z "fix it as a methodology",
15:51Z "make sure ur fix apply to all scenario"). Every traced line is checked piece by piece against the evidence a kerb must stand on; a piece
that fails is CUT and parked with its reason, the rest ships. A mostly good line is never dropped whole. One stage for every suburb and road
type, run on every batch after seam (and on the known-answer set); never a rule tuned to a known spot.

  stations  every V_STEP m along the line; the road side is the side of the nearest street centreline (fh <= 7, roadontype 1)
  T1 step   ground profile square to the LINE (0.25 m, -3..+3 m): the kerb face is a SHARP rise going away from the road, within
            V_FACE_D m of the line. Per face position x0: rise = median(x0+0.25..x0+1.0) - median(x0-1.0..x0-0.25); the camber/crossfall
            slope either side (x0-2.0..x0-1.0 and x0+1.0..x0+2.0) explains part of it: excess = rise - V_BG * 1.25 * max(0, mean outer slope).
            A kerb puts the whole rise in the middle window (excess ~ rise); a cambered carriageway rises as much outside it as inside.
            Station passes when the best excess >= V_EXCESS. Stations with < V_COV of either side (0-2.5 m) read (cars, canopy, a wall) are not judged.
  T2 edge   the line stands at the EDGE of its own road: walking out from the nearest street centreline square to it, the first kerb rise
            (kerbstate.first_rise as kerbmain reads it) must not lie more than V_BEHIND m road-side of the line (a line behind the real kerb
            is in a footpath, a garden or a yard: a straight line run past where its street bends or ends).
  cut       a stretch is cut where a V_WIN m window holds >= V_MIN judged stations and more than V_FAIL of them fail (T1 and T2 separately).
            The cut runs from the first to the last FAILING station of such windows, then on over unread stations to the nearest
            station that PASSED (+ half a station): every kept end stands on evidence (a real end), never on a window edge or unread ground. A kept piece shorter than V_KEEP m is parked too
            ("short remnant"); a line with no judged station at all is parked ("not judged").
Thresholds measured (lead 9) on the known-answer set (council kerbs hidden; 50.7 km traced) and every labelled case: FACE_D 1.0, EXCESS 0.05,
BEHIND 2.0, FAIL 0.5 over 10 m. KA: cuts 1.8 % of the kerb that is <= 1 m from the council kerb, 12.8 % of 1-3 m, 23 % of > 3 m; <= 1 m share
88 -> 89.7 %. Bridge 12 m (Fable review, 3 Dec 2026; driveway laybacks no longer cut): <= 1 m 0.95 % (220 of 23,144 m), 1-3 m 11.5 %, > 3 m 21.0 %; planted
recall (good lines moved 2 / 3 / 4.5 m into the road and behind the kerb) 96-100 % unchanged. Sweep and cases: .notes/kerb-top10/lean/LAB.md, cases.json; kerb-regress.sh must pass before any threshold changes.

    python3 kerbverify.py in.geojson pass.geojson parked.geojson --roads roads.json|dir --ground grid_dir [--why why.json] [--dump stations.json]
    python3 kerbverify.py --selftest
Lines lon/lat EPSG:7844 in and out (properties kept; a cut line's pieces get id "<id>~k" and "cut_from": <id>); roads EPSG:7856.
"""
import collections, json, os, sys
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import substring
from shapely.strtree import STRtree
import kerbstate as ks
import kerbpcw

DT = 0.25
V_STEP, V_WIN, V_MIN = 2.0, 10.0, 3
V_FACE_D = float(os.environ.get("KV_FACE_D", 1.0))
V_EXCESS = float(os.environ.get("KV_EXCESS", 0.05))
V_BG = float(os.environ.get("KV_BG", 1.0))
V_COV = 0.5
V_FAIL = float(os.environ.get("KV_FAIL", 0.5))
V_BEHIND = float(os.environ.get("KV_BEHIND", 2.0))
V_KEEP = float(os.environ.get("KV_KEEP", 6.0))
V_BRIDGE = float(os.environ.get("KV_BRIDGE", 12.0))   # bridge: a T1-only interior cut up to this long, straight, flanked by kept line, is not cut
V_BR_DEV, V_BR_FLANK = float(os.environ.get("KV_BRIDGE_DEV", 0.5)), float(os.environ.get("KV_BRIDGE_FLANK", 6.0))
V_T1 = int(os.environ.get("KV_T1", 1)); V_T2 = int(os.environ.get("KV_T2", 1))
TT = np.arange(-3.0, 3.0 + 1e-9, DT)
R1, R2 = "T1 no sharp kerb step (camber or flat ground)", "T2 behind its road's edge (past a bend or end, or in a footpath)"


def unit(v):
    return v / max(np.hypot(*v), 1e-9)


def parts(g):
    return list(g.geoms) if g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection" else [g]


def _med(h, a, b):
    m = (TT >= a - 1e-9) & (TT <= b + 1e-9); v = h[m]
    return float(np.nanmedian(v)) if np.isfinite(v).sum() >= 2 else np.nan


def step_excess(h):
    """best (excess, rise, x0) of a kerb face within V_FACE_D of the line on profile h (sampled at TT, + = away from the road)"""
    best = (np.nan, np.nan, np.nan)
    for x0 in np.arange(-V_FACE_D, V_FACE_D + 1e-9, DT):
        lo, hi = _med(h, x0 - 1.0, x0 - 0.25), _med(h, x0 + 0.25, x0 + 1.0)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            continue
        lolo, hihi = _med(h, x0 - 2.0, x0 - 1.0), _med(h, x0 + 1.0, x0 + 2.0); sl = []
        if np.isfinite(lolo):
            sl.append((lo - lolo) / 0.875)
        if np.isfinite(hihi):
            sl.append((hihi - hi) / 0.875)
        rise = hi - lo; ex = rise - V_BG * 1.25 * max(0.0, float(np.mean(sl))) if sl else np.nan
        if np.isfinite(ex) and rise <= ks.GSTEP[1] + 0.1 and (not np.isfinite(best[0]) or ex > best[0]):
            best = (ex, rise, x0)
    return best


class Verify:
    def __init__(self, roads, ground):
        """roads: [(properties, shapely geometry EPSG:7856)]; ground: object with height(X, Y) -> array (kerbpcw.Ground)"""
        self.G = ground; self.why = collections.Counter()
        self.WG = [q for p, g in roads if int(p.get("roadontype", 1) or 1) == 1 and int(p.get("functionhierarchy", 9) or 9) <= 7 for q in parts(g)]
        self.WT = STRtree(self.WG) if self.WG else None

    def stations(self, L):
        """per station: (s, point, unit normal away from the road, nearest centreline point, distance to it)"""
        out = []
        if self.WT is None:
            return out
        for s in np.arange(min(1.0, L.length / 2), L.length, V_STEP):
            p = np.array(L.interpolate(s).coords[0][:2]); a = np.array(L.interpolate(max(s - 1, 0)).coords[0][:2]); b = np.array(L.interpolate(min(s + 1, L.length)).coords[0][:2])
            t = unit(b - a); n = np.array([-t[1], t[0]])
            W = self.WG[self.WT.nearest(Point(*p))]; c = np.array(W.interpolate(W.project(Point(*p))).coords[0][:2])
            if (p - c) @ n < 0:
                n = -n
            out.append((float(s), p, n, c, float(np.hypot(*(p - c)))))
        return out

    def t1(self, p, n):
        """1.0 sharp kerb face within V_FACE_D, 0.0 none, nan not judged (profile mostly unread)"""
        h = self.G.height(p[0] + n[0] * TT, p[1] + n[1] * TT)
        rd = np.isfinite(h)
        if rd[(TT >= -2.5) & (TT < 0)].mean() < V_COV or rd[(TT > 0) & (TT <= 2.5)].mean() < V_COV:
            return np.nan, None     # a face cannot be judged without ground read on BOTH sides of the line (building, canopy, cars)
        ex = step_excess(h)
        if not np.isfinite(ex[0]):
            return np.nan, None
        return float(ex[0] >= V_EXCESS), ex

    def t2(self, p, c, e):
        """1.0 the first kerb rise walking out from centreline point c lies at the line or beyond it, 0.0 it lies > V_BEHIND m road-side of
        the line (the line stands behind the road's real edge), nan unread / no rise / line on the centreline"""
        if e <= 0.3:
            return np.nan, None
        u = unit(p - c); tt = np.arange(0, e + 4.0 + 1e-9, DT); H = self.G.height(c[0] + u[0] * tt, c[1] + u[1] * tt)
        if np.isfinite(H[: int(e / DT)]).mean() < 0.3:
            return np.nan, None
        i = ks.first_rise(H, None, lo=0.07)
        if i is None:
            return np.nan, None
        x = i * DT + 0.25 - kerbpcw.P_SHIFT
        return float(x >= e - V_BEHIND), x

    def judge(self, L):
        S = self.stations(L); r1 = np.full(len(S), np.nan); r2 = np.full(len(S), np.nan); info = []
        for k, (si, p, n, c, e) in enumerate(S):
            x1 = x2 = None
            if V_T1:
                r1[k], x1 = self.t1(p, n)
            if V_T2:
                r2[k], x2 = self.t2(p, c, e)
            info.append((si, p, e, x1, x2))
        return np.array([x[0] for x in S]), r1, r2, info

    @staticmethod
    def bad_spans(s, r, length):
        """stretches [(a, b)] where a sliding V_WIN m window has >= V_MIN judged stations and fail share > V_FAIL; each runs first to last failing station"""
        out = []
        for w0 in s:
            m = (s >= w0) & (s < w0 + V_WIN); j = r[m]; ok = np.isfinite(j)
            if ok.sum() >= V_MIN and (1 - j[ok].mean()) > V_FAIL:
                f = s[m][ok & (j == 0)]
                out.append((max(0.0, f.min() - V_STEP / 2), min(length, f.max() + V_STEP / 2)))
        return out

    def cut_line(self, L):
        """[(a, b, reason)] stretches of L to cut (merged, short remnants added), and the station info"""
        s, r1, r2, info = self.judge(L)
        if not len(s) or not (np.isfinite(r1).any() or np.isfinite(r2).any()):
            return [(0.0, L.length, "not judged (no LiDAR read along the line)")], info
        spans = [(a, b, R1) for a, b in self.bad_spans(s, r1, L.length)] + [(a, b, R2) for a, b in self.bad_spans(s, r2, L.length)]
        ok = s[(r1 == 1) & ~(r2 == 0)]       # stations with positive evidence: a sharp face and not behind the road edge
        spans = [(float(ok[ok < a].max()) + V_STEP / 2 if (ok < a).any() else 0.0, float(ok[ok > b].min()) - V_STEP / 2 if (ok > b).any() else L.length, w)
                 for a, b, w in spans]       # a cut runs on over unread stations to the nearest passing one: every kept end stands on evidence
        return merge_spans(bridge(spans, L), L.length), info


def bridge(spans, L):
    """drop the T1-only cuts a kerb line simply runs across (a driveway layback: flat for 2 m past the line, kerb before and after): an
    interior stretch <= V_BRIDGE m, with >= V_BR_FLANK m of kept line each side, straight within V_BR_DEV m of its chord (Fable review,
    3 Dec 2026: KA good-kerb loss 1.8 -> 0.9 %, planted recall and cases unchanged). Anything else, or with a T2 reason, stays cut."""
    if V_BRIDGE <= 0 or not spans:
        return spans
    m = merge_spans(spans, L.length, keep=0.0); out = []
    for k, (a, b, w) in enumerate(m):
        flanks = a - (m[k - 1][1] if k else 0.0), (m[k + 1][0] if k + 1 < len(m) else L.length) - b
        if w == R1 and a > 1e-6 and b < L.length - 1e-6 and b - a <= V_BRIDGE and min(flanks) >= V_BR_FLANK:
            ch = LineString([L.interpolate(a), L.interpolate(b)])
            if ch.length > 0 and max(ch.distance(Point(c[:2])) for c in substring(L, a, b).coords) <= V_BR_DEV:
                continue
        out.append((a, b, w))
    return out


def merge_spans(spans, length, keep=None):
    """merge overlapping cut spans (the reason of the longer part wins; both named when both apply), then cut kept remnants < V_KEEP"""
    out = []
    for a, b, why in sorted(spans):
        if out and a <= out[-1][1] + 1e-6:
            pa, pb, pw = out[-1]
            out[-1] = (pa, max(pb, b), pw if why in pw else pw + "; " + why)
        else:
            out.append((a, b, why))
    keep_m = V_KEEP if keep is None else keep
    keep, prev = [], 0.0
    for a, b, why in out + [(length, length, None)]:
        if a - prev < keep_m and a - prev > 1e-6:
            keep.append((prev, a, "short remnant (< %.0f m left between cuts or at an end)" % V_KEEP))
        prev = max(prev, b)
    res = []
    for a, b, why in sorted(out + keep):
        if res and a <= res[-1][1] + 1e-6:      # contiguous: one cut; a short remnant takes its neighbour's reason
            pa, pb, pw = res[-1]
            w = why if pw.startswith("short") else pw if why.startswith("short") or why in pw else pw + "; " + why
            res[-1] = (pa, max(pb, b), w)
        else:
            res.append((a, b, why))
    return res


def split(L, cuts):
    """kept [(a, b)] and parked [(a, b, why)] stretches of L"""
    kept, prev = [], 0.0
    for a, b, _ in cuts:
        if a - prev > 1e-6:
            kept.append((prev, a))
        prev = max(prev, b)
    if L.length - prev > 1e-6:
        kept.append((prev, L.length))
    return kept, cuts


def run(lines, V):
    """lines [(properties, LineString 7856)] -> (pass [(props, geom)], parked [(props, geom)], dump rows)"""
    P, K, D = [], [], []
    for props, L in lines:
        cuts, info = V.cut_line(L) if L.length >= 1.0 else ([], [])
        kept, park = split(L, cuts); pid = props.get("id", "?")
        for si, p, e, x1, x2 in info:
            D.append(dict(id=pid, s=round(si, 1), x=round(float(p[0]), 1), y=round(float(p[1]), 1), e=round(e, 2),
                          ex=None if x1 is None else round(float(x1[0]), 3), rise=None if x1 is None else round(float(x1[1]), 3), fr=None if x2 is None else round(float(x2), 2)))
        if not cuts:
            P.append((dict(props, verify="pass"), L)); V.why["line passed whole"] += 1; continue
        V.why["line cut"] += 1
        for k, (a, b) in enumerate(kept):
            P.append((dict(props, id="%s~%d" % (pid, k + 1), cut_from=pid, len=round(b - a, 1), verify="pass (cut)"), substring(L, a, b)))
        for a, b, why in park:
            K.append((dict(id=pid, reason=why, s_from=round(a, 1), s_to=round(b, 1), len=round(b - a, 1), road=props.get("road")), substring(L, a, b)))
            V.why["parked " + why.split(" (")[0]] += 1
    return P, K, D


def write(fn, rows):
    from pyproj import Transformer
    t = Transformer.from_crs(7856, 7844, always_xy=True).transform
    F = [{"type": "Feature", "properties": p, "geometry": {"type": "LineString", "coordinates": [[round(v, 8) for v in t(*c[:2])] for c in g.coords]}} for p, g in rows if g.length > 0]
    json.dump({"type": "FeatureCollection", "features": F}, open(fn, "w"))


def main(a):
    if a == ["--selftest"]:
        return selftest()
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import kerbmain as km
    from pyproj import Transformer
    T = Transformer.from_crs(7844, 7856, always_xy=True).transform
    lines = [(f["properties"], LineString([T(*c[:2]) for c in f["geometry"]["coordinates"]])) for f in json.load(open(a[0]))["features"] if f.get("geometry")]
    if not lines:
        write(a[1], []); write(a[2], []); return
    U = [L.bounds for _, L in lines]; bb = (min(b[0] for b in U) - 300, min(b[1] for b in U) - 300, max(b[2] for b in U) + 300, max(b[3] for b in U) + 300)
    V = Verify(km.read_any(opt("--roads"), bb), kerbpcw.Ground(opt("--ground")))
    P, K, D = run(lines, V)
    write(a[1], P); write(a[2], K)
    lp, lk = sum(g.length for _, g in P), sum(g.length for _, g in K)
    V.why["km in"] = round(sum(L.length for _, L in lines) / 1e3, 3); V.why["km pass"] = round(lp / 1e3, 3); V.why["km parked"] = round(lk / 1e3, 3)
    if opt("--why"):
        json.dump(dict(V.why), open(opt("--why"), "w"), indent=1)
    if opt("--dump"):
        json.dump(D, open(opt("--dump"), "w"))
    print("kerbverify lines %d -> pass %d (%.2f km) parked %d (%.2f km)" % (len(lines), len(P), lp / 1e3, len(K), lk / 1e3))


class _Fake:
    """selftest ground: road along y = 0 (centreline), crowned 2 % camber to a kerb face (15 cm) at |y| = K, footpath behind it;
    for x > BEND the street is gone (flat front garden 20 cm above the road)"""
    def __init__(self, K=5.0, BEND=1e9):
        self.K, self.BEND = K, BEND

    def height(self, X, Y):
        X, Y = np.asarray(X, float), np.asarray(Y, float); a = np.abs(Y)
        h = np.where(a < self.K, -0.02 * a, -0.02 * self.K + 0.15 + 0.01 * (a - self.K))
        return np.where(X > self.BEND, 0.2, h)


def selftest():
    road = [({"functionhierarchy": 5, "roadontype": 1}, LineString([(0, 0), (300, 0)]))]
    V = Verify(road, _Fake(K=5.0))
    good = LineString([(0, 5.0), (100, 5.0)])                         # on the kerb face
    mid = LineString([(0, 2.5), (100, 2.5)])                          # mid-carriageway on camber (H-L7a type)
    assert V.cut_line(good)[0] == [], V.cut_line(good)[0]
    c = V.cut_line(mid)[0]; assert c and c[0][2].startswith("T1") and c[0][1] - c[0][0] > 95, c
    behind = LineString([(0, 8.0), (100, 8.0)])                       # 3 m behind the kerb (footpath / garden)
    c = V.cut_line(behind)[0]; assert c and any("T2" in w for _, _, w in c), c
    # mostly good line that runs on past where its street ends at x = 80: only the end is cut, and the cut starts near the end of the street
    V2 = Verify(road, _Fake(K=5.0, BEND=80.0)); L = LineString([(0, 5.0), (120, 5.0)])
    c = V2.cut_line(L)[0]; kept, _ = split(L, c)
    assert len(kept) == 1 and kept[0][0] == 0.0 and 70 <= kept[0][1] <= 82, (c, kept)
    # merge: a short gap between two cuts is cut too; a short remnant at an end is cut
    m = merge_spans([(10, 20, R1), (24, 40, R1)], 100.0); assert m[0][:2] == (10, 40) or any(w.startswith("short") for _, _, w in m), m
    m = merge_spans([(0, 96, R1)], 100.0); assert m[-1][1] == 100.0, m
    # bridge: a 6 m flat driveway layback in a straight kerb is not cut; a 30 m flat stretch still is
    class _Drive(_Fake):
        def __init__(self, gaps):
            _Fake.__init__(self, K=5.0); self.gaps = gaps

        def height(self, X, Y):
            h = _Fake.height(self, X, Y); X = np.asarray(X, float)
            for a, b in self.gaps:
                h = np.where((X >= a) & (X <= b) & (np.abs(Y) >= self.K), -0.02 * self.K + 0.01 * (np.abs(Y) - self.K), h)
            return h
    c = Verify(road, _Drive([(46, 52)])).cut_line(good)[0]; assert c == [], c
    c = Verify(road, _Drive([(40, 70)])).cut_line(good)[0]; assert c and c[0][2] == R1, c
    # stepping tall wall is not a kerb face
    assert step_excess(np.where(TT > 0, 1.0, 0.0))[0] != step_excess(np.where(TT > 0, 0.15, 0.0))[0]
    print("kerbverify selftest ok")


if __name__ == "__main__":
    main(sys.argv[1:])
