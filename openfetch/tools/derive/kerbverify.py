"""Per-line VERIFY stage for traced kerbs (kerbs lead 8, 3 Dec 2026; Jacky: "make sure ur fix apply to all scenario", "fix it as a methodology").
Every traced line is checked piece by piece against the evidence a kerb must stand on, and a piece that fails is CUT (the good part is kept,
each cut end is finished as the end rule finishes ends: closed onto a kerb within 1.5 m, or trimmed back to a mouth; nothing left: blank).
One stage for every suburb and road type, run on every batch after seam (and on the known-answer set), not a rule per fault.

  stations  every V_STEP m along the line; the road side is the side of the nearest street centreline (fh <= 7, roadontype 1)
  T1 step   ground profile square to the LINE (0.25 m, -3..+3 m): the kerb face is a SHARP rise going away from the road, within
            V_FACE_D m of the line. Per face position x0: rise = median(x0+0.25..x0+1.0) - median(x0-1.0..x0-0.25); the camber/crossfall
            slope either side (x0-2.0..x0-1.0 to x0-1.0..x0-0.25, and x0+0.25..x0+1.0 to x0+1.0..x0+2.0) explains part of it;
            excess = rise - V_BG * 1.25 * max(0, mean outer slope). A kerb puts the whole rise in the middle window (excess ~ rise); a cambered
            carriageway rises as much outside it as inside (excess ~ 0.4 x its 1.25 m rise). Station passes when the best excess >= V_EXCESS.
            Stations with < V_COV of the profile read (cars, canopy, water) are not judged.
  T2 edge   the line stands at the EDGE of the road surface it belongs to: walking out from the nearest street centreline square to it,
            the first kerb rise (kerbstate.first_rise as kerbmain reads it) must not lie more than V_BEHIND m road-side of the line (a line
            behind the real kerb is in a footpath, a garden or a yard: a straight line run past where its street bends or ends).
  cut       per V_WIN m window, a window with >= V_MIN judged stations and a fail share > V_FAIL is cut out (T1 and T2 separately).
Thresholds measured on the known-answer set (council kerbs hidden; Bankstown, Riverwood, Parramatta): see the lab log
.notes/kerb-top10/n3/LAB.md "Kerbs lead 8".

    python3 kerbverify.py in.geojson out.geojson --roads roads.json|dir --ground grid_dir [--kerbs kerbs.geojson ...] [--box x0,y0,x1,y1 ...]
        [--lots dir] [--buildings rings.json] [--why why.json] [--cuts cuts.geojson]
    python3 kerbverify.py --selftest
Inputs/outputs as kerbmain.py (lines lon/lat EPSG:7844; roads, lots, buildings EPSG:7856).
"""
import collections, json, os, sys
import numpy as np
import shapely
from shapely.geometry import LineString, Point, box, Polygon
from shapely.strtree import STRtree
import kerbstate as ks
import kerbpcw

DT = 0.25
V_STEP, V_WIN, V_MIN = 2.0, 10.0, 3
V_FACE_D = float(os.environ.get("KV_FACE_D", 1.5))
V_EXCESS = float(os.environ.get("KV_EXCESS", 0.05))
V_BG = float(os.environ.get("KV_BG", 1.0))
V_COV = 0.5
V_FAIL = float(os.environ.get("KV_FAIL", 0.5))
V_BEHIND = float(os.environ.get("KV_BEHIND", 2.0))
V_T1 = int(os.environ.get("KV_T1", 1)); V_T2 = int(os.environ.get("KV_T2", 1))
TT = np.arange(-3.0, 3.0 + 1e-9, DT)


def unit(v):
    return v / max(np.hypot(*v), 1e-9)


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
    def __init__(self, roads, ground, kerbs=(), boxes=(), lots=(), buildings=()):
        self.G = ground; self.why = collections.Counter()
        st = [(p, g) for p, g in roads if int(p.get("roadontype", 1) or 1) == 1 and int(p.get("functionhierarchy", 9) or 9) <= 7]
        self.WL = [(p.get("OBJECTID"), int(p.get("functionhierarchy", 9) or 9), q) for p, g in st for q in ks.parts(g)]
        self.WG = [q for _, _, q in self.WL]; self.WT = STRtree(self.WG) if self.WG else None

    def stations(self, L):
        """per station: (s, point, unit normal away from the road, nearest centreline point, distance to it)"""
        out = []
        for s in np.arange(min(1.0, L.length / 2), L.length, V_STEP):
            p = np.array(L.interpolate(s).coords[0][:2]); a = np.array(L.interpolate(max(s - 1, 0)).coords[0][:2]); b = np.array(L.interpolate(min(s + 1, L.length)).coords[0][:2])
            t = unit(b - a); n = np.array([-t[1], t[0]])
            if self.WT is None:
                continue
            W = self.WG[self.WT.nearest(Point(*p))]; c = np.array(W.interpolate(W.project(Point(*p))).coords[0][:2])
            if (p - c) @ n < 0:
                n = -n
            out.append((s, p, n, c, float(np.hypot(*(p - c)))))
        return out

    def t1(self, p, n):
        """1.0 sharp kerb face within V_FACE_D, 0.0 none, nan not judged (profile mostly unread)"""
        h = self.G.height(p[0] + n[0] * TT, p[1] + n[1] * TT)
        if np.isfinite(h[np.abs(TT) <= 2.5]).mean() < V_COV:
            return np.nan, None
        ex = step_excess(h)
        if not np.isfinite(ex[0]):
            return np.nan, None
        return float(ex[0] >= V_EXCESS), ex

    def t2(self, p, c, e):
        """1.0 the first kerb rise walking out from centreline point c lies at the line (or beyond it), 0.0 it lies > V_BEHIND m road-side
        of the line (the line stands behind the road's real edge), nan unread / no rise"""
        u = unit(p - c) if e > 0.3 else None
        if u is None:
            return np.nan
        tt = np.arange(0, e + 4.0 + 1e-9, DT); H = self.G.height(c[0] + u[0] * tt, c[1] + u[1] * tt)
        if np.isfinite(H[: int(e / DT)]).mean() < 0.3:
            return np.nan
        i = ks.first_rise(H, None, lo=0.07)
        if i is None:
            return np.nan
        x = i * DT + 0.25 - kerbpcw.P_SHIFT
        return float(x >= e - V_BEHIND)

    def judge(self, L):
        S = self.stations(L); s = np.array([x[0] for x in S]); r1 = np.full(len(S), np.nan); r2 = np.full(len(S), np.nan); ex = []
        for k, (si, p, n, c, e) in enumerate(S):
            if V_T1:
                r1[k], x = self.t1(p, n); ex.append(x)
            if V_T2:
                r2[k] = self.t2(p, c, e)
        return s, r1, r2, ex

    def bad_windows(self, L, s, r, tag):
        bad = []
        if not len(s):
            return bad
        for w0 in np.arange(0.0, L.length, V_WIN):
            m = (s >= w0) & (s < w0 + V_WIN); j = r[m][np.isfinite(r[m])]
            if len(j) >= V_MIN and (1 - j.mean()) > V_FAIL:
                bad.append((w0, min(w0 + V_WIN, L.length))); self.why[f"verify {tag} window cut"] += 1
        return bad

    def cut_line(self, L):
        """[(a, b)] stretches of L that fail verify (merged)"""
        s, r1, r2, _ = self.judge(L)
        bad = sorted(self.bad_windows(L, s, r1, "T1 no sharp kerb step") + self.bad_windows(L, s, r2, "T2 behind the road edge"))
        out = []
        for a, b in bad:
            if out and a <= out[-1][1] + 1e-6:
                out[-1] = (out[-1][0], max(out[-1][1], b))
            else:
                out.append((a, b))
        return out
