"""Main-road kerb sides and raised medians placed from the LiDAR kerb rise alone (kerb lead A2, H-A2a, 2 Dec 2026). City of Sydney and
North Sydney publish no kerb or footpath lines, so kerbstate.py (MR1) has no council end to anchor on; the OpenFetch traced kerbs there are
closed block rings. Here the rise walk MR1 already trusts to JUDGE a side (kerbstate.first_rise) PLACES it, station by station:
  stations  every STEP m on each main chain (NSW centrelines functionhierarchy MAIN_FH 2-4, roadontype 1, segments of one road name merged); at each a
            walk square to the chain on both sides; offset e = where the first rise of 0.10-0.35 m is steepest (the 0.5 m grid's step), put
            kerbpcw.P_SHIFT m road-side so it sits on the OpenFetch traces' footing. nan: no rise, no ground, or another street centreline
            crossed first (a side-street mouth). A raised strip that falls back to road level within MED_W m (a median) is stepped over;
            when a centreline lies beyond it (a divided road), its near face is this chain's side
  runs      kept: E_MIN <= e <= E_MAX and within MED_TOL of the rolling median of MED_N; runs of kept stations with gaps <= GAP m, >= RUN_MIN m,
            every JW m window with JMIN reads (kerbstate H18); line = chain offset by e smoothed (median 9, then mean 5)
  guards    per read: within LOT_FRONT_D of a lot boundary (the lot front, H-A2d) is no read; per station (the stretch is dropped, the rest re-qualifies): light rail within TRAM_D (George St), an existing kerb alongside within
            ALONG_D, crossing an existing kerb; per piece (refused whole): within BLD_D of a building, LOT_SHARE or more inside private lots, loops
  jogs      two pieces on one side, gap <= JOG_GAP m, no street (fh 1-7) between on that side (one meeting from the other side does not count, H-A2e), nothing alongside: a straight taper (road "join")
  ends      (H-A2g) a fillet turns < FIL_MAXTURN deg in all on a radius >= FIL_RMIN m, else the side ends straight; a stub is a target only when
            its far end is on a kerb; median ends are closed only by a nose (never a fillet or jog across a junction); a street meeting the own
            street from the other side is no mouth; beside a motorway (F1_D) a read needs JMIN reads in both 20 m neighbours.
            each free end is closed by a tangent cubic fillet (road "join", <= END_R m) onto an existing kerb or another new line that crosses no
            centreline, kerb or building; the first STUB_L m of every cross street (fh 2-6) are walked too and a stub (road "stub") is kept
            only when a fillet lands on it. End rule (lead, 2 Dec): a mid-block free end is closed onto a kerb within END_CLOSE m or the
            line is trimmed back to where its end would be a mouth end (a cross-street centreline within MOUTH_D that it points at, the
            last 6 m straight); nothing left: blank. Pieces meeting end to end are output as one line (parts property)
  medians   a raised strip 0.8-8 m wide inside the carriageway (both sides read at the station, strip >= 0.5 m inside each; H-A2c) on MED_RUN consecutive stations: both faces and rounded noses, one ring (road
            "median"), refused under MED_AREA m2 (kerbreview loop) or alongside an existing kerb
    python3 kerbmain.py out.geojson --roads roads.json|dir --ground grid_dir --kerbs kerbs.geojson[.gz] --box x0,y0,x1,y1 [--box ...]
        [--tram railways.json (NSW Railway layer 7)] [--buildings rings.json (EPSG:7856)] [--lots lots.json|dir] [--why why.json] [--ends open-ends.json] [--pieces pieces.geojson (before merging)] [--fh 2,4]
    python3 kerbmain.py --selftest
  fh 1    motorways (functionhierarchy 1) carry barriers, not kerbs (lead, 2 Dec 2026): never a main chain or a stub; their centrelines
          still stop a walk. --fh lo,hi widens the main classes (known-answer test H-A2b runs 2,6).
Inputs EPSG:7856 (kerbs may be lon/lat 7844). Output lon/lat EPSG:7844 LineStrings: id, len, road (main|median|stub|join), source "model".
"""
import collections, glob, gzip, json, os, sys, warnings
import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import linemerge, unary_union
from shapely.strtree import STRtree
import kerbstate as ks
import kerbpcw

DT, STEP, WALK = 0.25, 2.0, 25.0
E_MIN, E_MAX, MED_N, MED_TOL, GAP, RUN_MIN = 2.0, 25.0, 9, 1.0, 6.0, 20.0
JW, JMIN = ks.JW, ks.JMIN
JOG_GAP, END_R, STUB_L, MOUTH_D, EDGE_D, END_CLOSE = 30.0, 12.0, 25.0, 15.0, 3.0, 1.5
ALONG_D, ALONG_ANG, TRAM_D, BLD_D, LOT_SHARE = float(os.environ.get("KERBMAIN_ALONG_D", 3.5)), 30.0, 15.0, 0.5, 0.2
# H-L6a (kerbs lead 6, 3 Dec 2026): ALONG_D 3.0 -> 3.5 = kerbreview BESIDE_D, the gate's own reach for a second kerb running beside one
#   (N3 inner Sydney G3: a new end 3.37 m beside a traced collector ring and a new end sliding into a main ring 3.0 m out passed the 3 m guard
#   and failed beside / merge). env KERBMAIN_ALONG_D: lab A/B only.
LOT_FRONT_D = 1.0   # H-A2d (2 Dec 2026): a read this near a lot boundary is the lot front, not the kerb (cause C of the known-answer test)
MED_W, MED_RUN, LEVEL, MED_AREA = (0.8, 8.0), 5, 0.10, 30.0
FOLD_MIN = 2.5   # kerbreview FOLD_D: two faces of one outline nearer than this read as a fold or dup (hard flags), so a drawn median outline
                 # (ring or nose) needs this width, and two new lines this close are one too many whichever way they face (A2 G3, 2 Dec 2026)
STUB_MIN, STUB_READS, FIL_TURN = 6.0, 4, 150.0
S_TOTAL, S_NET = 40.0, 0.5
# H-A2m (2 Dec 2026, replaces the first skew-cut draft): a fillet that turns one way then back (net turn < S_NET of its total turn, total
# >= S_TOTAL deg) is an S between two pieces at different offsets, not a corner: refused (pack v9 04/24: 71-74 deg total, a hook into the
# lane). A heading-vs-centreline skew cut was tried first and refused: on Bankstown it cut real 20 deg kerb tapers at parking bays (172 m
# of council-matched kerb lost) and lines turning from one street onto the next.
FIL_MAXTURN, FIL_RMIN, ON_KERB = 100.0, 3.0, 0.5   # H-A2g: a fillet turns < 100 deg in all (S-bends count twice) on a radius >= 3 m; a stub is
                                                  # used only when its far end lies on a kerb or a new side within 0.5 m
F1_D = 15.0   # H-A2g: a read within this of a motorway centreline needs JMIN reads in both 20 m neighbours (the batter beside fh 1)
BEYOND_W, BEYOND_MIN, BEYOND_SHARE, BEYOND = 10.0, 4, 0.5, (2.0, 4.0)
# H-A2i: a kerb face does not fall away beyond it; a road crown does. Per 10 m window of a side, stations with ground are checked (median ground
# 2-4 m beyond the read >= ground at the read); a window with >= 4 checked and < 50 % passing is cut (the end rules then end or trim the cut);
# fewer than 4 checked: unchanged. Known-answer: keeps 99.7 % of <= 1 m sides, cuts the crown medians (pack v7 14/16/22/25) to 0.5-17 %.
MEDUP_W, MEDUP_MIN, MEDUP_SHARE, MEDUP_STEP = 10.0, 3, 0.5, 0.08
# H-A2n (2 Dec 2026): a median face has the raised strip right behind it. On a side facing a median, per 10 m window the stations with ground
# 0.5-1.5 m both sides of the line are checked (ground behind minus ground road side >= 0.08 m); a window with >= 3 checked and < 50 % up is
# cut (pack v9 03: the face ran on past the island tip across the slip lane, 27 % up there; good median 335935 92 %).
EXT_MAX, EXT_TOL, EXT_BAD = float(os.environ.get("KERBMAIN_EXT_MAX", 40.0)), 1.5, 0.2   # env: lab A/B only
# H-A2o (2 Dec 2026): a main side that stops mid-block (no ground, no rise, a jump) is carried on along its own street centreline at its end
# offset up to EXT_MAX m, but only when that reaches a mouth end; refused when it crosses a centreline, kerb or new line, meets a building or
# lot, or when more than EXT_BAD of the ground reads on the way put the kerb more than EXT_TOL m off the carried offset. Ends that cannot
# reach a mouth go to the trim/blank rule as before. EXT_MAX 0 = off.
MT_MARG, MT_ANG, MT_D, MT_AT, MT_MAX = 2.0, 45.0, 20.0, (6, 9, 12, 15, 18, 21, 24), 25.0
MT_CLEAR = float(os.environ.get("KERBMAIN_MT_CLEAR", 4.0))
# H-A2p (2 Dec 2026): an end inside a cross street's carriageway is trimmed back to that street's own kerb line. For each free end: cross
# centrelines (fh <= 7) within MT_D m at >= MT_ANG deg to the end heading; hw = median LiDAR half-width of the cross street on the end's side,
# read 6-24 m along it each way (the direction with more reads); an end nearer the cross centreline than hw - MT_MARG is cut back until it is
# hw away (at most MT_MAX m). Pack v12 09/29 and C-B ends that ran to the middle of side-street mouths; the line's own reads carry on across
# a mouth because the cross street rises to its crown, so a walk read or a rise behind the line cannot see it (both measured, both failed).
# H-A2s (2 Dec 2026, replaces 'cut while d < hw - MT_MARG, back to hw'): the kerb RETURN starts before the cross kerb line, so an end cut to
# hw still ran 3-5 m into the corner (pack v14 23/37/38). Any end with d < hw + MT_CLEAR is cut back to hw + MT_CLEAR, and H-A2q cuts the same
# clearance. Known-answer (v15 ends): MT_CLEAR 4 fixes 26 of 41 ends whose tip leaves the council kerb, costs 722 m over 393 good ends
# (1.8 m each; an end a little short of the corner reads fine); 3 m: 16/41, 491 m; 5 m: 28/41, 978 m. env KERBMAIN_MT_CLEAR: lab only.
MC_FH, MC_ANG, MC_OVER, MC_HW = int(os.environ.get("KERBMAIN_MC_FH", 7)), 45.0, 5.0, 3.0
# H-A2q (2 Dec 2026): a line that a street centreline (fh <= MC_FH) crosses at >= MC_ANG deg, the centreline running on >= MC_OVER m past
# the crossing both ways, runs across that street's mouth: the stretch nearer that centreline than its measured half-width on each side
# (default MC_HW when unread) is cut out, so each piece ends at the cross street's kerb line (pack v13 28: a line straight across a
# side-street mouth mid-line; Jacky: kerbs return into lane mouths, never across). env KERBMAIN_MC_FH: lab A/B only (9 adds driveways/lanes).
CURL_IN, CURL_L, CURL_STEP = 20.0, 8.0, 8.0
# H-A2t (2 Dec 2026): a kerb return turns AWAY from the road; an end whose last CURL_L m turns toward its own road by more than CURL_IN deg
# against the CURL_L m before is a hook into the carriageway (pack v15 26: 34 deg into the intersection), cut back CURL_STEP m (the tip) at a time
# until it is not. Known-answer v16: > 20 deg flags 14 of 924 ends, 0 of 439 ends on the council kerb, 4 of 15 whose tip leaves it.
RING_STEP, RING_SHARE = 0.07, 0.5
# H-A2u (2 Dec 2026): a median ring needs a real kerb face round it: at >= RING_SHARE of its 1 m boundary stations the ground 0.5 m inside
# stands >= RING_STEP m above the ground 0.5 m outside, and that step is > twice the outside fall (0.5 to 1.5 m out). A road crown or camber
# rises as smoothly as it falls. Pack v16 03/21 and v13 23 (loops on plain road); all 17 known-answer/A2 rings scored: the 13 with imagery
# visible were all on plain road at <= 0.27; the highest (0.56) is the only one kept.
MAIN_FH, CROSS_FH = (2, 4), (2, 6)   # fh 1 (motorways): barriers, not kerbs (H-A2b, 2 Dec 2026)
STEP_LO = float(os.environ.get("KERBMAIN_GSTEP_LO", 0.07))
# H-A2r (2 Dec 2026): a main-road kerb rise from 7 cm (kerbstate GSTEP 10 cm stays for MR1). 22 % of North Sydney + CBD side-stations had no
# 10 cm rise in reach (median range 0.09 m: worn, low or blurred kerbs). Known-answer (council hidden): 33.4 -> 54.0 km, added 83 % <= 1 m,
# 14 % 1-3, 2.7 % > 3 (6 cm: 61.7 km, the extra 85/11/4 %, not taken). env KERBMAIN_GSTEP_LO: lab A/B only.
V_STRIP = int(os.environ.get("KERBMAIN_V_STRIP", 1)); V_LOT = int(os.environ.get("KERBMAIN_V_LOT", 1))   # env: lab A/B only
V_LOT_D = float(os.environ.get("KERBMAIN_V_LOT_D", 2.0))
# H-A2v (2 Dec 2026), from the per-line review of v18 (rev-1202b) and LiDAR cross-sections of every flagged spot:
# V_STRIP: a median face has a raised STRIP behind it: the ground behind must also fall back (a down face of >= MEDUP_STEP, 1 m windows) before the
#   next street centreline behind (+1 m). A road that keeps rising (one-way crossfall, camber between two directional centrelines) passed H-A2n
#   (ground behind higher) but has no second face: rev-1202b c10/c16/c11 and the long 335935 line were lane lines on sloping road.
# V_LOT: a read inside a private lot by more than V_LOT_D m is not the kerb (H-A2d drops reads within 1 m of the boundary; 1-2 m inside is kept:
#   known-answer lost 0.9 km of <= 1 m kerb when every read inside a lot went, cadastre sits that far off), on main roads (fh 2-4) only: at 2 m
#   known-answer fh 2-4 was neutral (-3 / +7 m of <= 1 m) while fh 5-6 lost 0.55 km of <= 1 m council kerb (streets inside large lots: estates,
#   campuses). Line 332692 bulged 3 m into the yards on reads 2.5 m inside the lots (rev-1202b c07/c09).
V_LOT_SMALL = float(os.environ.get("KERBMAIN_V_LOT_SMALL", 0))   # R2b, m2; 0 = off (default until the lead decides; lab A/B)
# R2b (N3 inner Sydney, 3 Dec 2026, spot p38: a local-road line carried straight past the street's bend into a lot courtyard): V_LOT on fh 5-6
#   chains too, but only for lots under V_LOT_SMALL m2 (H-A2v: every lot on fh 5-6 lost 0.24 km of <= 1 m kerb on streets inside large
#   estate / campus lots). Measured at 1,000 / 2,000 / 5,000 m2: lanes-l1/r2/README.md.
V_NORISE = int(os.environ.get("KERBMAIN_V_NORISE", 0)); NR_L, NR_D = 10.0, 1.5   # R2a; 0 = off (default until the lead decides; lab A/B)
# R2a (N3 inner Sydney, 3 Dec 2026, spot p52: a line diagonally across the paved Lee St forecourt at Central, no kerb face along it): on a
#   local road (own street centreline fh 5-6), a stretch of a placed line with no kerb rise (the read rise: kerbstate.first_rise with
#   STEP_LO, its face within NR_D m of the line) for >= NR_L m is cut out BEFORE the end rule, so the cut ends are finished by the end rule
#   (closed, carried to a mouth, trimmed back to a mouth or blanked; no free hook); an end carried on (H-A2o) may not bridge such a stretch.
#   Stations with mostly no ground count as no rise only inside a stretch at least half read. Measured: lanes-l1/r2/README.md.
warnings.filterwarnings("ignore", category=RuntimeWarning)


def roll(v, n, f=np.nanmedian):
    p = np.concatenate([np.full(n // 2, np.nan), v, np.full(n // 2, np.nan)])
    return f(np.lib.stride_tricks.sliding_window_view(p, n), axis=1)


def face(H, i, up=True):
    """position (m) of the steepest 0.5 m rise (or fall) near index i"""
    k = np.arange(max(i - 2, 0), min(i + 8, len(H) - 2)); g = (H[k + 2] - H[k]) * (1 if up else -1)
    if not np.isfinite(g).any():
        return i * DT + 0.25
    m = k[g >= 0.8 * np.nanmax(g)]
    return float(m.mean() * DT + 0.25)


def fall_back(H, i):
    """samples from a rise at i to where the ground falls back to the level before it (a raised strip MED_W wide), or None"""
    lo, top = np.nanmedian(H[i - 4:i]), np.nanmedian(H[i + 2:i + 6])
    for k in range(i + int(MED_W[0] / DT), min(i + int(MED_W[1] / DT) + 1, len(H) - 6)):
        a = H[k + 2:k + 6]
        if np.isfinite(a).sum() >= 2 and np.nanmedian(a) <= top - LEVEL and abs(np.nanmedian(a) - lo) <= LEVEL:
            mid = H[i + 2:k]
            return k if np.isfinite(mid).sum() >= 2 and np.nanmedian(mid) >= lo + 0.08 else None
    return None


def walk(H, dx):
    """(e, strip faces) on one side's profile H; dx = distance to the first other street centreline crossed"""
    i0 = None; near = None
    while True:
        i = ks.first_rise(H, i0, lo=STEP_LO)
        if i is None or i * DT > dx:
            return (near if near is not None and dx < len(H) * DT else np.nan), None
        k = fall_back(H, i)
        if k is None:
            return face(H, i) - kerbpcw.P_SHIFT, None
        if near is None:
            near = face(H, i) - kerbpcw.P_SHIFT
        i0 = k + 4


def strips(H, off):
    """raised strips (a, b) across one full profile H (sample 0 at offset off m)"""
    out = []; i = 4
    while i < len(H) - 10:
        lo, hi = H[i - 4:i], H[i + 2:i + 6]
        if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and STEP_LO <= np.nanmedian(hi) - np.nanmedian(lo) <= ks.GSTEP[1]:
            k = fall_back(H, i)
            if k is not None:
                out.append((off + face(H, i), off + face(H, k, False))); i = k + 4; continue
        i += 1
    return out


def windows_ok(s):
    s = np.asarray(s); L = s[-1] - s[0]; edges = list(np.arange(0, L - JW / 2, JW)) + [L + 1e-6]
    return all(((s - s[0] >= a) & (s - s[0] < b)).sum() >= JMIN for a, b in zip(edges[:-1], edges[1:]))


def runs(s, keep, gap=GAP, lmin=RUN_MIN, nmin=0, win=True):
    out, cur = [], []
    for i in np.flatnonzero(keep):
        if cur and s[i] - s[cur[-1]] > gap:
            out.append(cur); cur = []
        cur.append(i)
    out.append(cur)
    return [r for r in out if r and s[r[-1]] - s[r[0]] >= lmin and len(r) >= nmin and (not win or windows_ok(s[r]))]


def bezier(P0, t0, P1, t1):
    k = 0.4 * np.hypot(*(P1 - P0)); c = [P0, P0 + t0 * k, P1 - t1 * k, P1]; u = np.linspace(0, 1, 13)[:, None]
    return (1 - u) ** 3 * c[0] + 3 * (1 - u) ** 2 * u * c[1] + 3 * (1 - u) * u ** 2 * c[2] + u ** 3 * c[3]


def smooth(B, t0, t1):
    """H-A2g: total turning (incl. the turn off the side and onto the target) < FIL_MAXTURN and smallest radius >= FIL_RMIN"""
    P = np.vstack([B[0] - t0, B, B[-1] + t1]); a, b, c = P[:-2], P[1:-1], P[2:]
    ar = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]) / 2
    R = np.hypot(*(b - a).T) * np.hypot(*(c - b).T) * np.hypot(*(c - a).T) / (4 * np.maximum(ar, 1e-12))
    return ks.turning(P)[2] < FIL_MAXTURN and R.min() >= FIL_RMIN


def unit(v):
    return v / max(np.hypot(*v), 1e-9)


class Main:
    def __init__(self, roads, ground, kerbs, boxes, tram=(), buildings=(), lots=(), fh=MAIN_FH):
        self.G = ground; self.why = collections.Counter(); self.open_ends = []; self.boxes = boxes; self.area = unary_union([box(*b) for b in boxes])
        st = [(p, g) for p, g in roads if int(p.get("roadontype", 1)) == 1]
        self.WL = [(p.get("OBJECTID"), q) for p, g in st if int(p.get("functionhierarchy", 9)) <= 7 for q in ks.parts(g)]
        self.WG = [q for _, q in self.WL]; self.WT = STRtree(self.WG)
        self.XG = [q for p, g in st if int(p.get("functionhierarchy", 9)) <= MC_FH for q in ks.parts(g)]; self.XT = STRtree(self.XG) if self.XG else None
        fh = (max(fh[0], 2), fh[1]); self.fh = fh
        MM = [(p.get("OBJECTID"), q) for p, g in st if fh[0] <= int(p.get("functionhierarchy", 9)) <= fh[1] for q in ks.parts(g)]
        self.MI = [o for o, _ in MM]; self.MG = [q for _, q in MM]; self.MT = STRtree(self.MG)
        self.KL = [q for g in kerbs for q in ks.parts(g) if q.length > 0.5]; self.new = []
        self.tram = list(tram); self.TT = STRtree(self.tram) if self.tram else None
        self.BL = list(buildings); self.BT = STRtree(self.BL) if self.BL else None
        self.LL = list(lots); self.LT = STRtree(self.LL) if self.LL else None; self.LA = np.array([g.area for g in self.LL])
        F1 = [q for p, g in roads if int(p.get("functionhierarchy", 9)) == 1 for q in ks.parts(g)]; self.F1T = STRtree(F1) if F1 else None
        self.LB = [q for g in self.LL for q in ks.parts(g.boundary)]; self.LBT = STRtree(self.LB) if self.LB else None
        self.fh_of = {p.get("OBJECTID"): int(p.get("functionhierarchy", 9)) for p, g in st}
        self.chains = self._chains(st, lambda f: fh[0] <= f <= fh[1]); self.cross = self._chains(st, lambda f: CROSS_FH[0] <= f <= CROSS_FH[1], clip=False)

    def _chains(self, st, keep, clip=True):
        grp = collections.defaultdict(list)
        for p, g in st:
            if keep(int(p.get("functionhierarchy", 9))):
                grp[p.get("roadnameoid") or ("o", p.get("OBJECTID"))] += [(p.get("OBJECTID"), q) for q in ks.parts(g)]
        out = []
        for k, segs in grp.items():
            m = linemerge([q for _, q in segs])
            for ln in ks.parts(m):
                ids = {o for o, q in segs if ln.buffer(0.05).contains(q)}
                for c in (ks.parts(ln.intersection(self.area)) if clip else [ln]):
                    if c.geom_type == "LineString" and c.length >= RUN_MIN:
                        out.append((c, ids))
        return out

    def profiles(self, G, ids, s0=1.0):
        s = np.arange(s0, G.length - 0.99, STEP); C = np.array([G.interpolate(x).coords[0][:2] for x in s])
        a = np.array([G.interpolate(max(x - 1, 0)).coords[0][:2] for x in s]); b = np.array([G.interpolate(min(x + 1, G.length)).coords[0][:2] for x in s])
        t = (b - a) / np.hypot(*(b - a).T).clip(1e-9)[:, None]; N = np.stack([-t[:, 1], t[:, 0]], 1)
        tt = np.arange(-(WALK + 6), WALK + 6 + 1e-9, DT); X = C[:, 0:1] + N[:, 0:1] * tt; Y = C[:, 1:2] + N[:, 1:2] * tt
        H = self.G.height(X, Y); mid = int(round((WALK + 6) / DT)); dx = {}
        for sg in (1, -1):
            rays = shapely.linestrings(np.stack([C + sg * N * 0.5, C + sg * N * (WALK + 4)], 1))
            ri, li = self.WT.query(rays, predicate="intersects"); d = np.full(len(s), np.inf)
            for r, l in zip(ri, li):
                if self.WL[l][0] in ids and self.WL[l][1].distance(Point(C[r])) < 0.5:
                    continue
                d[r] = min(d[r], shapely.distance(shapely.points(C[r]), shapely.intersection(rays[r], self.WG[l])))
            dx[sg] = d
        return s, C, N, H, mid, dx

    def offsets(self, H, mid, dx, sg):
        e = np.full(len(H), np.nan)
        for j in range(len(H)):
            h = H[j, mid:] if sg > 0 else H[j, mid::-1]
            if np.isfinite(h[:int(WALK / DT)]).mean() >= 0.3:
                e[j] = walk(h, dx[j])[0]
        return e

    def place(self, s, C, N, e, sg, keep):
        """line points for the stations in one run (median 9, then mean 5 of e)"""
        r = np.flatnonzero(keep); v = roll(roll(e[r], 9), 5, np.nanmean)
        return [tuple(C[i] + sg * N[i] * x) for i, x in zip(r, v)]

    def alongside(self, P, lines, tree, d=ALONG_D):
        """per point: an existing line within d m running within ALONG_ANG deg of the local direction"""
        P = np.asarray(P); bad = np.zeros(len(P), bool)
        if tree is None or len(P) < 2:
            return bad
        tg = np.gradient(P, axis=0); tg = tg / np.hypot(*tg.T).clip(1e-9)[:, None]
        for i, j in zip(*tree.query(shapely.points(P), predicate="dwithin", distance=d)):
            L = lines[j]; q = L.project(Point(P[i])); a = np.array(L.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(L.interpolate(min(q + 1, L.length)).coords[0][:2])
            if abs(unit(b - a) @ tg[i]) >= np.cos(np.radians(ALONG_ANG)):
                bad[i] = True
        return bad

    def guard_pts(self, P, existing, ET):
        """stretch guards, per station point: reason or None"""
        P = np.asarray(P); why = [None] * len(P)
        if self.TT is not None:
            for i in set(self.TT.query(shapely.points(P), predicate="dwithin", distance=TRAM_D)[0].tolist()):
                why[i] = "light rail alongside"
        for i in np.flatnonzero(self.alongside(P, existing, ET)):
            why[i] = why[i] or "existing kerb alongside"
        if ET is not None and len(P) > 1:
            segs = shapely.linestrings(np.stack([P[:-1], P[1:]], 1))
            for i, j in zip(*ET.query(segs, predicate="crosses")):
                why[i] = why[i + 1] = "crosses an existing kerb"
        return why

    def guard_piece(self, L):
        if self.BT is not None and len(self.BT.query(L, predicate="dwithin", distance=BLD_D)):
            return "within 0.5 m of a building"
        if self.LT is not None and sum(self.LL[j].intersection(L).length for j in self.LT.query(L)) >= LOT_SHARE * L.length:
            return "a fifth or more inside private lots"
        if not L.is_simple:
            return "loops"
        return None

    def beyond_cut(self, s, H, mid, e, sg, keep, tag):
        """H-A2i: cut the 10 m windows whose checked reads mostly fall away beyond (a crown, not a kerb face)"""
        if H is None or BEYOND_W <= 0:
            return keep
        ok = np.full(len(s), np.nan)
        for j in np.flatnonzero(keep):
            prof = H[j, mid:] if sg > 0 else H[j, mid::-1]; k = e[j] / DT
            h0 = prof[max(int(round(k - 0.25 / DT)), 0):int(round(k + 0.25 / DT)) + 1]; hf = prof[int(round(k + BEYOND[0] / DT)):int(round(k + BEYOND[1] / DT)) + 1]
            if np.isfinite(h0).any() and np.isfinite(hf).any():
                ok[j] = float(np.nanmedian(hf) >= np.nanmedian(h0))
        for w0 in np.arange(s[0], s[-1] + 1e-9, BEYOND_W):
            m = keep & (s >= w0) & (s < w0 + BEYOND_W); j = ok[m][np.isfinite(ok[m])]
            if len(j) >= BEYOND_MIN and j.mean() < BEYOND_SHARE:
                keep = keep & ~m; self.why[f"{tag} window cut: falls away beyond (crown, not a kerb face)"] += 1
        return keep

    def side_pieces(self, s, C, N, e, sg, existing, ET, lmin=RUN_MIN, nmin=0, win=True, tag="main", H=None, mid=None, lot_in=False):
        """station runs that pass the stretch and piece guards: [(stations, points)]"""
        keep = np.isfinite(e) & (e >= E_MIN) & (e <= E_MAX)
        if self.LBT is not None and keep.any():          # H-A2d: a read on a lot front (fence, garden wall, higher lot) is not the kerb
            r = np.flatnonzero(keep); R = C[r] + sg * N[r] * e[r][:, None]
            near = np.unique(self.LBT.query(shapely.points(R), predicate="dwithin", distance=LOT_FRONT_D)[0])
            keep[r[near]] = False; self.why[f"{tag} read dropped: within {LOT_FRONT_D:g} m of a lot boundary"] += len(near)
        if V_LOT and lot_in and self.LT is not None and keep.any():   # H-A2v V_LOT: a read inside a private lot is not the kerb
            r = np.flatnonzero(keep); R = C[r] + sg * N[r] * e[r][:, None]
            qi, qj = self.LT.query(shapely.points(R), predicate="within")
            inn = np.unique(qi if np.isinf(lot_in) else qi[self.LA[qj] < lot_in])   # R2b: lot_in = largest lot area that counts
            if V_LOT_D > 0 and len(inn):
                near_b = np.unique(self.LBT.query(shapely.points(R[inn]), predicate="dwithin", distance=V_LOT_D)[0]); inn = np.delete(inn, near_b)
            keep[r[inn]] = False; self.why[f"{tag} read dropped: inside a private lot" + ("" if np.isinf(lot_in) else " under %g m2 (fh 5-6, R2b)" % lot_in)] += len(inn)
        keep &= np.abs(np.nan_to_num(e - roll(np.where(keep, e, np.nan), MED_N), nan=99)) <= MED_TOL
        if self.F1T is not None and keep.any():          # H-A2k: a read nearer a motorway centreline than its own is the batter, not this kerb
            r = np.flatnonzero(keep); R = C[r] + sg * N[r] * e[r][:, None]; F1 = self.F1T.geometries
            d1 = np.array([F1[self.F1T.nearest(shapely.points(p))].distance(shapely.points(p)) for p in R]); bad = r[d1 < e[r]]
            keep[bad] = False; self.why[f"{tag} read dropped: nearer a motorway centreline than its own"] += len(bad)
        if self.F1T is not None and keep.any():          # H-A2g: beside a motorway a read needs JMIN reads in both 20 m neighbours (batter edges)
            r = np.flatnonzero(keep); R = C[r] + sg * N[r] * e[r][:, None]; sk = s[keep]; drop = []
            for i in np.unique(self.F1T.query(shapely.points(R), predicate="dwithin", distance=F1_D)[0]):
                j = r[i]
                if ((sk >= s[j] - JW) & (sk < s[j] - 0.5)).sum() < JMIN or ((sk > s[j] + 0.5) & (sk <= s[j] + JW)).sum() < JMIN:
                    drop.append(j)
            keep[drop] = False; self.why[f"{tag} read dropped: beside a motorway without reads in both 20 m neighbours"] += len(drop)
        keep = self.beyond_cut(s, H, mid, e, sg, keep, tag)
        out = []
        for r in runs(s, keep, lmin=lmin, nmin=nmin, win=win):
            k = np.zeros(len(s), bool); k[r] = True; P = self.place(s, C, N, e, sg, k); why = self.guard_pts(P, existing, ET)
            for i, w in zip(r, why):
                if w:
                    k[i] = False; self.why[f"{tag} station dropped: {w}"] += 1
            for r2 in runs(s, k, lmin=lmin, nmin=nmin, win=win):
                k2 = np.zeros(len(s), bool); k2[r2] = True; P2 = self.place(s, C, N, e, sg, k2); w = self.guard_piece(LineString(P2))
                if w:
                    self.why[f"{tag} piece refused: {w}"] += 1; continue
                out.append((s[r2], P2))
        return out

    def medians(self, s, C, N, H, mid, dx, eL, eR):
        off = -(WALK + 6); per = []
        for j in range(len(s)):
            if not (np.isfinite(eR[j]) and np.isfinite(eL[j])):
                per.append([]); continue       # H-A2c: both sides read or no median (an unread side let the verge strip pass as one)
            lim_r = min(dx[1][j], eR[j]); lim_l = min(dx[-1][j], eL[j])
            per.append([(a, b) for a, b in strips(H[j], off) if MED_W[0] <= b - a <= MED_W[1] and a > -lim_l + 0.5 and b < lim_r - 0.5])
        out, open_ = [], []
        for j in range(len(s)):
            nxt = []
            for a, b in per[j]:
                m = next((c for c in open_ if c[-1][0] == j - 1 and abs((c[-1][1] + c[-1][2]) / 2 - (a + b) / 2) <= MED_TOL and abs((c[-1][2] - c[-1][1]) - (b - a)) <= 1.5), None)
                if m is not None:
                    open_.remove(m); m.append((j, a, b)); nxt.append(m)
                else:
                    nxt.append([(j, a, b)])
            out += [c for c in open_ if len(c) >= MED_RUN]; open_ = nxt
        out += [c for c in open_ if len(c) >= MED_RUN]; rings = []
        for c in out:
            J = np.array([x[0] for x in c]); A = roll(np.array([x[1] for x in c]), 5); B = roll(np.array([x[2] for x in c]), 5)
            Pa = C[J] + N[J] * A[:, None]; Pb = C[J] + N[J] * B[:, None]; t0 = unit(Pa[-1] - Pa[0]); th = np.linspace(0, np.pi, 9)[1:-1]
            def nose(p, q, d):
                m = (p + q) / 2; r = np.hypot(*(p - q)) / 2; v = unit(p - m)
                return [tuple(m + r * (np.cos(x) * v + np.sin(x) * d)) for x in th]
            ring = [tuple(x) for x in Pa] + nose(Pa[-1], Pb[-1], t0) + [tuple(x) for x in Pb[::-1]] + nose(Pb[0], Pa[0], -t0)
            rings.append((ring + [ring[0]], float(np.median(B - A))))
        return rings

    def build(self):
        ET = STRtree(self.KL) if self.KL else None; mains = []; why = self.why
        for G, ids in self.chains:
            s, C, N, H, mid, dx = self.profiles(G, ids); E = {sg: self.offsets(H, mid, dx[sg], sg) for sg in (1, -1)}
            why["main stations"] += len(s); why["main km walked"] += G.length / 1000
            for sg in (1, -1):
                why["main side stations with a read"] += int(np.isfinite(E[sg]).sum())
                fh_c = min(self.fh_of.get(o, 9) for o in ids) if ids else 9
                lot_in = np.inf if fh_c <= MAIN_FH[1] else V_LOT_SMALL if fh_c <= 6 else 0.0   # V_LOT on main roads; fh 5-6 small lots (R2b)
                for st_, P in self.side_pieces(s, C, N, E[sg], sg, self.KL, ET, H=H, mid=mid, lot_in=lot_in):
                    mains.append(dict(G=G, ids=ids, sg=sg, s=st_, P=P, C=C, N=N, S=s, dx=dx[sg]))
            for ring in self.medians(s, C, N, H, mid, dx, E[-1], E[1]):
                mains.append(dict(ring=ring[0], w=ring[1]))
        acc, lines, facing = [], [], []           # longest first; a later piece may not double an accepted one facing the same way (two faces
        #                                           of a median under ALONG_D wide face each other and are both kept)
        for m in sorted(mains, key=lambda m: -LineString(m.get("P") or m.get("ring")).length):
            P = m.get("P") or m["ring"]; L = LineString(P); T = STRtree(lines) if lines else None
            if "ring" in m:
                if self.ring_sharp(P) < RING_SHARE:
                    why["median refused: no kerb face round the ring (road crown, H-A2u)"] += 1; continue
                if Polygon(P).area < MED_AREA or m["w"] < FOLD_MIN or ring_folds(P):
                    why["median refused: under 30 m2 or under 2.5 m wide (kerbreview loop, fold)"] += 1; continue
                if self.alongside(P, self.KL + lines, STRtree(self.KL + lines) if self.KL or lines else None).any():
                    why["median refused: existing kerb alongside"] += 1; continue
                if self.TT is not None and len(self.TT.query(L, predicate="dwithin", distance=TRAM_D)):
                    why["median refused: light rail alongside (platforms)"] += 1; continue
                if ET is not None and len(ET.query(L, predicate="intersects")) or (T and len(T.query(L, predicate="intersects"))) or self.guard_piece(Polygon(P).exterior):
                    why["median refused: crosses a kerb, building or lot"] += 1; continue
                acc.append(dict(P=P, road="median")); lines.append(L); facing.append(None); continue
            f = unit(-m["sg"] * m["N"][np.searchsorted(m["S"], m["s"])].mean(0)); same = [L2 for L2, f2 in zip(lines, facing) if f2 is None or f2 @ f > 0]
            bad = self.alongside(P, same, STRtree(same) if same else None) | self.alongside(P, lines, T, FOLD_MIN)
            if bad.any():
                why["main station dropped: new line alongside"] += int(bad.sum())
                keep = np.ones(len(P), bool); keep[bad] = False
                for r in runs(m["s"], keep):
                    acc.append(dict(m, s=m["s"][r], P=[P[i] for i in r], road="main")); lines.append(LineString([P[i] for i in r])); facing.append(f)
                continue
            acc.append(dict(m, road="main")); lines.append(L); facing.append(f)
        for m in acc:
            if m["road"] == "main":
                m["road"] = self.median_facing(m)
        acc = [x for m in acc for x in (self.medup_cut(m) if m["road"] == "median" and "S" in m else [m])]
        return self.join(acc)

    def medup_cut(self, m):
        """H-A2n: cut the 10 m windows of a median-facing side with no raised strip behind the line (a face run past an island tip)"""
        if MEDUP_W <= 0:
            return [m]
        P = np.asarray(m["P"]); n = len(P); up = np.full(n, np.nan); d = np.arange(0.5, 1.51, 0.25)
        for i in range(n):
            u = m["sg"] * m["N"][int(np.argmin(np.abs(m["S"] - m["s"][i])))]
            hb = self.G.height(P[i, 0] + u[0] * d, P[i, 1] + u[1] * d); hr = self.G.height(P[i, 0] - u[0] * d, P[i, 1] - u[1] * d)
            if np.isfinite(hb).any() and np.isfinite(hr).any():
                up[i] = float(np.nanmedian(hb) - np.nanmedian(hr) >= MEDUP_STEP)
                if up[i] and V_STRIP:
                    up[i] = self.strip_falls(P[i], u, m["ids"])
        keep = np.ones(n, bool); s = np.asarray(m["s"])
        for w0 in np.arange(s[0], s[-1] + 1e-9, MEDUP_W):
            w = (s >= w0) & (s < w0 + MEDUP_W); j = up[w][np.isfinite(up[w])]
            if len(j) >= MEDUP_MIN and j.mean() < MEDUP_SHARE:
                keep &= ~w; self.why["median window cut: no raised strip behind the face"] += 1
        if keep.all():
            return [m]
        return [dict(m, s=s[r], P=[m["P"][i] for i in r]) for r in runs(s, keep)]

    def strip_falls(self, p, u, ids):
        """H-A2v V_STRIP: 1.0 when the ground behind a median face falls back (a down face) before the next street centreline behind, 0.0 when
        it does not, nan when the ground there is mostly unread"""
        ray = LineString([p + u * 0.5, p + u * 30]); D = 30.0
        for j in self.WT.query(ray, predicate="intersects"):
            if self.WL[j][0] not in ids:
                D = min(D, Point(*p).distance(self.WG[j].intersection(ray)))
        tt = np.arange(-1.0, D + 1.0 + 1e-9, DT); h = self.G.height(p[0] + u[0] * tt, p[1] + u[1] * tt)
        if np.isfinite(h).mean() < 0.5:
            return np.nan
        for i in range(int(2.0 / DT), len(h) - 6):
            lo, hi = h[i - 4:i], h[i + 2:i + 6]
            if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and np.nanmedian(lo) - np.nanmedian(hi) >= MEDUP_STEP:
                return 1.0
        return 0.0

    def extend(self, out, i, k):
        return _extend(self, out, i, k)

    def median_facing(self, m):
        """'median' when another main centreline lies beyond the line within 30 m (the median face of a divided road)"""
        hit = 0; P = np.asarray(m["P"]); idx = np.linspace(0, len(P) - 1, 5).astype(int)
        for i in idx:
            j = int(np.argmin(np.abs(m["S"] - m["s"][i]))); u = m["sg"] * m["N"][j]
            ray = LineString([P[i] + u * 0.3, P[i] + u * 30]); hit += any(self.MI[k] not in m["ids"] and self.MG[k].intersects(ray) for k in self.MT.query(ray))
        return "median" if hit >= 3 else "main"

    def stubs(self, existing):
        out = []; ET = STRtree(existing) if existing else None
        for G, ids in self.cross:
            for M, mids in self.chains:
                if not G.intersects(M) or ids & mids:
                    continue
                for x in ks.parts(G.intersection(M)):
                    if x.geom_type != "Point":
                        continue
                    p = G.project(x)
                    for a, b in ((p, min(p + STUB_L, G.length)), (p, max(p - STUB_L, 0))):
                        if abs(b - a) < 10:
                            continue
                        S = shapely.ops.substring(G, a, b)
                        s, C, N, H, mid, dx = self.profiles(S, ids, s0=2.0)
                        for sg in (1, -1):
                            e = self.offsets(H, mid, dx[sg], sg)
                            for st_, P in self.side_pieces(s, C, N, e, sg, existing, ET, lmin=STUB_MIN, nmin=STUB_READS, win=False, tag="stub", H=H, mid=mid):
                                out.append(dict(P=P, road="stub", s=st_)); break
        return out

    def fillet(self, P0, t0, L, others):
        """best tangent fillet from P0 (heading t0) onto line L within END_R m; (points, onto L's end index or None) or None"""
        best = None; cands = [(np.array(L.coords[0][:2]), unit(np.array(L.coords[1][:2]) - np.array(L.coords[0][:2])), 0),
                              (np.array(L.coords[-1][:2]), unit(np.array(L.coords[-2][:2]) - np.array(L.coords[-1][:2])), -1)]
        for q in np.arange(0.5, L.length, 1.0):
            a = np.array(L.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(L.interpolate(min(q + 1, L.length)).coords[0][:2]); c = np.array(L.interpolate(q).coords[0][:2])
            for t1 in (unit(b - a), unit(a - b)):
                cands.append((c, t1, None))
        for P1, t1, end in cands:
            ch = P1 - P0; d = np.hypot(*ch)
            if d > END_R or d < 0.3 or ch @ t0 <= 0 or ch @ t1 <= 0 or np.degrees(np.arccos(np.clip(t0 @ t1, -1, 1))) > FIL_TURN:
                continue
            B = bezier(P0, t0, P1, t1)
            if not smooth(B, t0, t1):
                continue
            net, _, tot = ks.turning(B)
            if tot >= S_TOTAL and net < S_NET * tot:
                self.why["fillet refused: S-bend between offsets (H-A2m)"] += 1; continue
            F = LineString(B); core = shapely.ops.substring(F, 0.3, F.length - 0.3)
            if not F.is_simple or len(self.WT.query(F, predicate="intersects")) or any(o.intersects(core) for o in others):
                continue
            if self.BT is not None and len(self.BT.query(F, predicate="intersects")):
                continue
            sc = F.length + (0 if end is not None else 2.0)
            if best is None or sc < best[0]:
                best = (sc, [tuple(x) for x in B], end)
        return best

    def noses(self, mains, joins, closed):
        """median openings on a divided road: two median-face ends of different chains, both heading into the opening, MED_W apart, closed by a rounded nose"""
        med = [m for m in mains if m["road"] == "median"]; E = []
        for m in med:
            for k in (0, -1):
                P = np.asarray(m["P"]); E.append((m, k, P[k], unit(P[k] - (P[min(2, len(P) - 1)] if k == 0 else P[max(-3, -len(P))]))))
        pairs = sorted(((np.hypot(*(a[2] - b[2])), i, j) for i, a in enumerate(E) for j, b in enumerate(E) if i < j and a[0]["G"] is not b[0]["G"]
                        and np.hypot(*(a[2] - b[2])) <= MED_W[1] + 1 and a[3] @ b[3] > 0.8 and abs((b[2] - a[2]) @ a[3]) < 3.0), key=lambda x: x[0])
        for d, i, j in pairs:
            (m, k, P0, t0), (o, kk, P1, t1) = E[i], E[j]
            if (id(m), k) in closed or (id(o), kk) in closed or d < FOLD_MIN or min(self.area.boundary.distance(Point(P0)), self.area.boundary.distance(Point(P1))) <= EDGE_D:
                continue
            c = [P0, P0 + t0 * 0.6 * d, P1 + t1 * 0.6 * d, P1]; u = np.linspace(0, 1, 13)[:, None]
            B = (1 - u) ** 3 * c[0] + 3 * (1 - u) ** 2 * u * c[1] + 3 * (1 - u) * u ** 2 * c[2] + u ** 3 * c[3]; F = LineString(B)
            if not F.is_simple or len(self.WT.query(F, predicate="intersects")) or (self.KL and len(STRtree(self.KL).query(F, predicate="intersects"))):
                self.why["median nose refused: crosses a street or kerb"] += 1; continue
            joins.append(dict(P=[tuple(x) for x in B], road="nose")); closed |= {(id(m), k), (id(o), kk)}; self.why["median opening closed by a nose"] += 1

    def on_side(self, W, seg, m, reach=15.0):
        """does street W reach the side m is on near seg (H-A2e)? a side street meeting the chain from the other side, or ending on the
        centreline, is not a mouth for this side: the kerb runs straight past it. Paths (fh 8+) are never streets here (WL is fh 1-7)."""
        part = W.intersection(seg.buffer(reach))
        for q in ks.parts(part):
            for x in getattr(q, "coords", []):
                j = int(np.argmin(np.hypot(*(m["C"] - np.array(x[:2])).T)))
                if m["sg"] * (np.array(x[:2]) - m["C"][j]) @ m["N"][j] > 0.5:
                    return True
        return False

    def join(self, acc):
        why = self.why; mains = [m for m in acc if m["road"] in ("main", "median") and "G" in m]; joins = []
        closed = set()
        for G_ in {id(m["G"]): m["G"] for m in mains}.values():          # jogs: same chain, same side, gap <= JOG_GAP, no street between
            for sg in (1, -1):
                ps = sorted([m for m in mains if m["G"] is G_ and m["sg"] == sg and m["road"] != "median"], key=lambda m: m["s"][0])   # H-A2g: no median jog
                for a, b in zip(ps, ps[1:]):
                    if b["s"][0] - a["s"][-1] > JOG_GAP:
                        continue
                    seg = shapely.ops.substring(G_, a["s"][-1] + 1, b["s"][0] - 1); T = LineString([a["P"][-1], b["P"][0]])
                    if any(self.WG[k].intersects(seg.buffer(1.0)) and self.WL[k][0] not in a["ids"] and self.on_side(self.WG[k], seg, a) for k in self.WT.query(seg.buffer(1.0))):
                        why["jog refused: a street between"] += 1; continue
                    gap = (a["S"] > a["s"][-1]) & (a["S"] < b["s"][0])
                    if gap.any() and np.median(a["dx"][gap]) <= E_MAX:
                        why["jog refused: the walk meets another street in the gap (median opening)"] += 1; continue
                    if self.alongside(np.linspace(T.coords[0], T.coords[1], 8), self.KL, STRtree(self.KL) if self.KL else None).any() or self.guard_piece(T):
                        why["jog refused: kerb alongside, building or lot"] += 1; continue
                    joins.append(dict(P=list(T.coords), road="join")); closed |= {(id(a), -1), (id(b), 0)}; why["jog joined"] += 1
        new_lines = lambda: [LineString(m["P"]) for m in mains] + [LineString(j["P"]) for j in joins]
        stubs = self.stubs(self.KL + new_lines()); used_stub = set()
        onk = self.KL + [LineString(m["P"]) for m in mains if m["road"] == "main"]; OT = STRtree(onk) if onk else None
        stub_ok = [OT is not None and len(OT.query(Point(o["P"][-1]), predicate="dwithin", distance=ON_KERB)) > 0 for o in stubs]   # far end on a kerb
        why["stub refused: far end not on a kerb"] = stub_ok.count(False)
        self.noses(mains, joins, closed)
        ends = [(m, k) for m in mains for k in (0, -1) if (id(m), k) not in closed]
        for m, k in ends:
            if (id(m), k) in closed:
                continue
            if m["road"] == "median":
                why["median end left straight (closed only by a nose)"] += 1; continue          # H-A2g: never across a junction or a slip lane
            P = np.asarray(m["P"]); P0 = P[k]; t0 = unit(P0 - (P[min(2, len(P) - 1)] if k == 0 else P[max(-3, -len(P))]))
            allL = [(L, ("kerb", i)) for i, L in enumerate(self.KL)] + [(LineString(o["P"]), ("new", id(o))) for o in mains if o is not m and o["road"] != "median"] + [(LineString(o["P"]), ("stub", i)) for i, o in enumerate(stubs) if stub_ok[i]]
            near = [(L, tag) for L, tag in allL if L.distance(Point(P0)) <= END_R]
            others = [L for L, tag in allL if L.distance(Point(P0)) <= END_R + 15] + [LineString(m["P"])] + [LineString(j["P"]) for j in joins]
            best = None
            for L, tag in near:
                if tag[0] == "new" and tag[1] == id(m):
                    continue
                f = self.fillet(P0, t0, L, others + [L])
                if f and (best is None or f[0] < best[0][0]):
                    best = (f, tag)
            if best is None:
                continue
            (sc, B, end), tag = best; joins.append(dict(P=B, road="join")); closed.add((id(m), k)); why[f"end closed onto {tag[0]}"] += 1
            if tag[0] == "stub":
                used_stub.add(tag[1])
            if tag[0] == "new" and end is not None:
                o = next(o for o in mains if id(o) == tag[1]); closed.add((id(o), end))
        why["stubs walked"] = len(stubs); why["stubs kept (close a corner)"] = len(used_stub)
        self.pieces = [dict(P=m["P"], road=m["road"]) for m in acc] + joins + [stubs[i] for i in sorted(used_stub)]
        out = merged(self.pieces)
        out = self.norise_cut(out)
        out, before = self.end_rule(out)
        self.ends_before = [(m["P"][k][0], m["P"][k][1], kind) for m, k, kind in before]
        return out

    def end_kind(self, L, k):
        """a free end of a merged line: box edge, mouth (a cross-street centreline within MOUTH_D that the end points at; a centreline
        the line runs along is its own street) or mid-block"""
        P = np.asarray(L.coords); P0 = P[k]; t0 = unit(P0 - (P[min(3, len(P) - 1)] if k == 0 else P[max(-4, -len(P))]))
        if self.area.boundary.distance(Point(P0)) <= EDGE_D:
            return "box edge"
        cand, own = [], None
        for j in self.WT.query(Point(P0).buffer(MOUTH_D)):
            W = self.WG[j]; d = W.distance(Point(P0))
            if d > MOUTH_D:
                continue
            q = W.project(Point(P0)); a = np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2])
            if abs(unit(b - a) @ t0) >= np.cos(np.radians(ALONG_ANG)):
                if own is None or d < own[0]:
                    own = (d, np.array(W.interpolate(q).coords[0][:2]), unit(b - a))   # the line's own street (runs alongside it)
                continue
            cand.append((W, d, np.array(W.interpolate(q).coords[0][:2])))
        for W, d, c in cand:
            if own is not None and d >= 0.5:              # H-A2e/g: a street meeting the own street from the other side is no mouth for this end
                sd = lambda x: (own[2][0] * (x[1] - own[1][1]) - own[2][1] * (x[0] - own[1][0]))
                me = np.sign(sd(P0)); pts = [x for g in ks.parts(W.intersection(Point(P0).buffer(MOUTH_D + 5))) for x in getattr(g, "coords", [])]
                if not any(np.sign(sd(x)) == me and abs(sd(x)) > 0.5 for x in pts):
                    continue
            if d < 0.5 or unit(c - P0) @ t0 >= 0.5:
                return "mouth"
        return "mid-block"

    def free_ends(self, out):
        lines = [LineString(m["P"]) for m in out]; T = STRtree(self.KL + lines); allL = self.KL + lines; res = []
        for i, m in enumerate(out):
            if m["P"][0] == m["P"][-1]:
                continue
            for k in (0, -1):
                P0 = Point(m["P"][k])
                if any(allL[j].distance(P0) < 0.05 for j in T.query(P0.buffer(0.05)) if j != len(self.KL) + i):
                    continue
                res.append((i, k, self.end_kind(lines[i], k)))
        return res

    def end_rule(self, out):
        """lead's end rule (2 Dec 2026): a mid-block free end is closed onto a kerb within END_CLOSE m, or the line is trimmed back to the
        nearest point whose end would be a mouth end; nothing left: the line is blank. One change at a time, then the ends are read again
        (a blanked line can free the ends of lines that met it). Counts before and after go to why; the ends left to open_ends"""
        why = self.why; before = [(out[i], k, kind) for i, k, kind in self.free_ends(out)]
        for _, _, kind in before:
            why["open end before end rule: " + kind] += 1
        why["end rule: km trimmed"] = why["end rule: km blanked"] = 0.0
        while True:
            mid = [(i, k) for i, k, kind in self.free_ends(out) if kind == "mid-block"]
            if not mid:
                break
            i, k = mid[0]; L = LineString(out[i]["P"]); P0 = Point(out[i]["P"][k]); KT = STRtree(self.KL) if self.KL else None
            if out[i].get("road") != "median" and not out[i].get("ext") and (x := self.extend(out, i, k)) is not None:
                P = list(out[i]["P"]); out[i] = dict(out[i], P=(P + x) if k == -1 else (x[::-1] + P), ext=1); continue
            near = sorted([x for x in self.KL + [LineString(m["P"]) for n, m in enumerate(out) if n != i] if x.distance(P0) <= END_CLOSE], key=lambda x: x.distance(P0))
            for x in near:
                q = x.interpolate(x.project(P0)); seg = LineString([P0, q])
                if seg.length >= 0.05 and not len(self.WT.query(seg, predicate="intersects")) and not (KT and len(KT.query(seg, predicate="crosses"))):
                    P = list(out[i]["P"]); out[i] = dict(out[i], P=(P + [(q.x, q.y)]) if k == -1 else ([(q.x, q.y)] + P))
                    why["end rule: mid-block end closed onto a kerb within 1.5 m"] += 1; break
            else:
                cut = None
                for d in np.arange(1.0, L.length - STUB_MIN, 1.0):
                    sub = shapely.ops.substring(L, 0, L.length - d) if k == -1 else shapely.ops.substring(L, d, L.length)
                    tip = shapely.ops.substring(sub, sub.length - 6, sub.length) if k == -1 else shapely.ops.substring(sub, 0, 6)
                    if self.end_kind(sub, k) == "mouth" and ks.turning(tip.coords)[2] < 20:   # never a curl (a fillet half cut) at the new end
                        cut = sub; break
                if cut is None:
                    out.pop(i); why["end rule: line blanked (no mouth to trim back to)"] += 1; why["end rule: km blanked"] += L.length / 1000
                else:
                    out[i] = dict(out[i], P=[tuple(c[:2]) for c in cut.coords]); why["end rule: trimmed back to a mouth"] += 1; why["end rule: km trimmed"] += (L.length - cut.length) / 1000
        out = self.curl_cut(self.mouth_trim(self.mouth_cut(out)))
        short = [m for m in out if m["P"][0] != m["P"][-1] and LineString(m["P"]).length < RUN_MIN]
        why["end rule: leftover under 20 m dropped"] += len(short); out = [m for m in out if not any(m is x for x in short)]
        for i, k, kind in self.free_ends(out):
            P0 = out[i]["P"][k]; why["open end: " + kind] += 1; self.open_ends.append((P0[0], P0[1], kind))
        why["end rule: km blanked"] = round(why["end rule: km blanked"], 3); why["end rule: km trimmed"] = round(why["end rule: km trimmed"], 3)
        return out, before


    def _runs_on(self, W, q):
        """H-A2q-l1: a centreline segment that ends within MC_OVER of the crossing still runs on when that end meets another street centreline
        (a side street's segment starts at the node on the own street's centreline, only e m from the kerb: inner Sydney e 3-5 m < MC_OVER)"""
        for d, E in ((q, W.coords[0]), (W.length - q, W.coords[-1])):
            if d < MC_OVER and not any(o is not W and o.distance(Point(E[:2])) < 0.5 for o in (self.XG[k] for k in self.XT.query(Point(E[:2]).buffer(0.5)))):
                return False
        return True

def _cross_hw(self, W, q, P0):
    """median LiDAR half-width of cross street W on P0's side, read MT_AT m along it each way (the way with more reads), or None"""
    best = []
    for dirn in (1, -1):
        hs = []
        for k in MT_AT:
            qq = q + dirn * k
            if not 0 < qq < W.length:
                continue
            c = np.array(W.interpolate(qq).coords[0][:2]); a = np.array(W.interpolate(max(qq - 1, 0)).coords[0][:2]); b = np.array(W.interpolate(min(qq + 1, W.length)).coords[0][:2])
            t = unit(b - a); n = np.array([-t[1], t[0]]); sg = 1 if (P0 - c) @ n >= 0 else -1
            tt = np.arange(0, WALK + 1e-9, DT); h = self.G.height(c[0] + sg * n[0] * tt, c[1] + sg * n[1] * tt)
            if np.isfinite(h[:int(WALK / DT)]).mean() < 0.3:
                continue
            v = walk(h, np.inf)[0]
            if np.isfinite(v) and 1.5 <= v <= 15:
                hs.append(float(v))
        if len(hs) > len(best):
            best = hs
    return float(np.median(best)) if best else None


def _mouth_trim(self, out):
    """H-A2p: free ends inside a cross street's carriageway cut back to its kerb line (see MT_MARG)"""
    why = self.why
    for i, k, kind in self.free_ends(out):
        if kind == "box edge" or out[i].get("road") == "median":
            continue
        P = np.asarray(out[i]["P"]); P0 = P[k]; t0 = unit(P0 - (P[min(3, len(P) - 1)] if k == 0 else P[max(-4, -len(P))])); L = LineString(out[i]["P"]); worst = None
        for j in self.WT.query(Point(P0).buffer(MT_D)):
            W = self.WG[j]; d = W.distance(Point(P0)); q = W.project(Point(P0))
            if d > MT_D:
                continue
            a = np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2])
            if abs(unit(b - a) @ t0) >= np.cos(np.radians(MT_ANG)):
                continue
            hw = self._cross_hw(W, q, P0)
            if hw is not None and d < hw + MT_CLEAR and (worst is None or d - hw < worst[0]):
                worst = (d - hw, W, hw)
        if worst is None:
            continue
        _, W, hw = worst; cut = None
        for dd in np.arange(0.5, min(MT_MAX, L.length - STUB_MIN) + 1e-9, 0.5):
            sub = shapely.ops.substring(L, 0, L.length - dd) if k == -1 else shapely.ops.substring(L, dd, L.length)
            if W.distance(Point(sub.coords[k])) >= hw + MT_CLEAR:
                cut = sub; break
        if cut is None:
            why["mouth trim: end inside a cross street, left (no cut within 25 m)"] += 1; continue
        out[i] = dict(out[i], P=[tuple(c[:2]) for c in cut.coords]); why["mouth trim: end cut back to the cross street's kerb"] += 1
        why["mouth trim: m"] = round(why["mouth trim: m"] + L.length - cut.length, 1)
    return out


def _extend(self, out, i, k):
    """H-A2o: points carrying line out[i] on from end k along its own street at its end offset to a mouth, or None"""
    if EXT_MAX <= 0:
        return None
    why = self.why; P = np.asarray(out[i]["P"]); P0 = P[k]; t0 = unit(P0 - (P[min(3, len(P) - 1)] if k == 0 else P[max(-4, -len(P))]))
    own = None
    for j in self.WT.query(Point(P0).buffer(E_MAX)):
        W = self.WG[j]; q = W.project(Point(P0)); a = np.array(W.interpolate(max(q - 2, 0)).coords[0][:2]); b = np.array(W.interpolate(min(q + 2, W.length)).coords[0][:2])
        if abs(unit(b - a) @ t0) >= np.cos(np.radians(20)) and (own is None or W.distance(Point(P0)) < own[1]):
            own = (j, W.distance(Point(P0)))
    if own is None:
        why["extend refused: no own street alongside"] += 1; return None
    j, e = own; W = self.WG[j]; q0 = W.project(Point(P0)); c0 = np.array(W.interpolate(q0).coords[0][:2])
    a = np.array(W.interpolate(max(q0 - 1, 0)).coords[0][:2]); b = np.array(W.interpolate(min(q0 + 1, W.length)).coords[0][:2]); tw = unit(b - a)
    dirn = 1.0 if tw @ t0 > 0 else -1.0; sd = np.sign(tw[0] * (P0[1] - c0[1]) - tw[1] * (P0[0] - c0[0]))
    pts, reads, bad = [], 0, 0; others = [LineString(m["P"]) for n, m in enumerate(out) if n != i]
    for d in np.arange(2.0, EXT_MAX + 1e-9, 2.0):
        q = q0 + dirn * d
        if q < 0 or q > W.length:
            why["extend refused: own street centreline ends"] += 1; return None
        c = np.array(W.interpolate(q).coords[0][:2]); a = np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]); b = np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2])
        t = unit(b - a); n = sd * np.array([-t[1], t[0]]); pts.append(tuple(c + n * e))
        tt = np.arange(0, WALK + 1e-9, DT); h = self.G.height(c[0] + n[0] * tt, c[1] + n[1] * tt)
        if np.isfinite(h[:int(WALK / DT)]).mean() >= 0.3:
            r = walk(h, np.inf)[0]
            if np.isfinite(r):
                reads += 1; bad += abs(r - e) > EXT_TOL
        seg = LineString([P0] + pts)
        if len(self.WT.query(LineString(pts[-2:] if len(pts) > 1 else [tuple(P0), pts[-1]]), predicate="intersects")):
            why["extend refused: crosses a street centreline"] += 1; return None
        if (self.KL and len(STRtree(self.KL).query(seg, predicate="crosses"))) or any(seg.crosses(o) for o in others):
            why["extend refused: crosses a kerb or line"] += 1; return None
        if self.end_kind(LineString(list(map(tuple, P if k == -1 else P[::-1])) + pts), -1) == "mouth":
            if reads and bad > EXT_BAD * reads:
                why["extend refused: reads disagree with the carried offset"] += 1; return None
            if self.guard_piece(seg):
                why["extend refused: building, lot or loop"] += 1; return None
            if V_NORISE and self.norise_bad(LineString([tuple(P0)] + pts)):
                why["extend refused: no kerb rise along 10 m (R2a)"] += 1; return None
            why["extend: mid-block end carried to a mouth"] += 1; why["extend: m"] += round(d, 1); return pts
    why["extend refused: no mouth within reach"] += 1; return None


def _mouth_cut(self, out):
    """H-A2q: cut a line where a cross street's centreline runs through it (see MC_FH)"""
    if self.XT is None:
        return out
    why = self.why; res = []
    for m in out:
        L = LineString(m["P"])
        if m.get("road") == "median" or m["P"][0] == m["P"][-1]:
            res.append(m); continue
        bad = []
        for j in self.XT.query(L, predicate="crosses"):
            W = self.XG[j]
            for x in ks.parts(W.intersection(L)):
                if x.geom_type != "Point":
                    continue
                q, s = W.project(x), L.project(x)
                if min(q, W.length - q) < MC_OVER and not self._runs_on(W, q):
                    continue
                tw = unit(np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2]) - np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]))
                tl = unit(np.array(L.interpolate(min(s + 1, L.length)).coords[0][:2]) - np.array(L.interpolate(max(s - 1, 0)).coords[0][:2]))
                if abs(tw @ tl) >= np.cos(np.radians(MC_ANG)):
                    continue
                hws = {}
                for sg in (1, -1):
                    Ps = np.array(L.interpolate(min(max(s + sg * 3, 0), L.length)).coords[0][:2]); h = self._cross_hw(W, q, Ps); hws[sg] = h if h is not None else MC_HW
                a = s; b = s
                while a > 0 and W.distance(L.interpolate(a)) < hws[-1] + MT_CLEAR:
                    a -= 0.5
                while b < L.length and W.distance(L.interpolate(b)) < hws[1] + MT_CLEAR:
                    b += 0.5
                bad.append((max(a, 0), min(b, L.length)))
        if not bad:
            res.append(m); continue
        why["mouth cut: line crossed a street mouth, cut"] += len(bad); why["mouth cut: m"] = round(why["mouth cut: m"] + sum(b - a for a, b in bad), 1)
        keep, s0 = [], 0.0
        for a, b in sorted(bad):
            if a > s0:
                keep.append((s0, a))
            s0 = max(s0, b)
        if s0 < L.length:
            keep.append((s0, L.length))
        for a, b in keep:
            if b - a >= 1.0:
                sub = shapely.ops.substring(L, a, b); res.append(dict(m, P=[tuple(c[:2]) for c in sub.coords]))
    return res


def _inward(self, L, k):
    """degrees the last CURL_L m of end k of L turn toward the road (the nearest street centreline), against the CURL_L m before"""
    q = lambda s: np.array(L.interpolate(s if k == 0 else L.length - s).coords[0][:2])
    a, b, c = q(2 * CURL_L), q(CURL_L), q(0); v1 = unit(b - a); v2 = unit(c - b)
    turn = np.degrees(np.arctan2(v1[0] * v2[1] - v1[1] * v2[0], v1 @ v2))
    W = self.WG[self.WT.nearest(Point(*b))]; cc = np.array(W.interpolate(W.project(Point(*b))).coords[0][:2]); r = cc - b
    return turn * np.sign(v1[0] * r[1] - v1[1] * r[0])


def _curl_cut(self, out):
    """H-A2t: ends hooking toward their own road cut back (see CURL_IN)"""
    if not self.WG:
        return out
    for i, k, kind in self.free_ends(out):
        if kind == "box edge" or out[i].get("road") == "median":
            continue
        L = LineString(out[i]["P"]); L0 = L.length
        while L.length > RUN_MIN + 2 * CURL_L and self._inward(L, k) > CURL_IN:
            L = shapely.ops.substring(L, 0, L.length - CURL_STEP) if k == -1 else shapely.ops.substring(L, CURL_STEP, L.length)
        if L.length < L0:
            out[i] = dict(out[i], P=[tuple(c[:2]) for c in L.coords]); self.why["curl cut: end hooking toward its road cut back"] += 1
            self.why["curl cut: m"] = round(self.why["curl cut: m"] + L0 - L.length, 1)
    return out


def ring_folds(P, d=FOLD_MIN, along=8.0):
    """H-L6b (kerbs lead 6, 3 Dec 2026): a median ring whose outline comes back within d m of itself more than `along` m further round
    (kerbreview fold: FOLD_D 2.5, FOLD_ALONG 8) has a nose or waist narrower than a kerb pair: refused whole (rings are kept whole or blank).
    m["w"] is the strip width at the stations; the rounded noses can still pinch (N3 G3 fold, 37 m ring 334290,6245839)."""
    B = Polygon(P).exterior; n = int(B.length // 1.0)
    if n < 2 * along:
        return False
    D = np.arange(n) + 0.5; X = np.array([B.interpolate(x).coords[0][:2] for x in D])
    dd = np.hypot(X[:, None, 0] - X[None, :, 0], X[:, None, 1] - X[None, :, 1]); a = np.abs(D[:, None] - D[None, :]); a = np.minimum(a, B.length - a)
    return bool(((dd < d) & (a > along)).any())


def _ring_sharp(self, P):
    """share of a ring's 1 m boundary stations with a kerb face (H-A2u); stations without ground both sides are not counted"""
    poly = Polygon(P); B = poly.exterior; n_ok = n = 0
    for d in np.arange(0, B.length, 1.0):
        a = np.array(B.interpolate(d).coords[0][:2]); b = np.array(B.interpolate(d + 0.5).coords[0][:2]); t = unit(b - a); nv = np.array([-t[1], t[0]])
        if not poly.contains(Point(*(a + nv))):
            nv = -nv
        o = np.array([0.5, -0.5, -1.5]); h = self.G.height(a[0] + nv[0] * o, a[1] + nv[1] * o)
        if np.isfinite(h).all():
            n += 1; n_ok += (h[0] - h[1] >= RING_STEP) and (h[0] - h[1] > 2 * abs(h[1] - h[2]))
    return n_ok / n if n else 0.0


def _rise_at(self, p, t, c):
    """R2a: 1.0 when a kerb rise as kerbmain reads one (kerbstate.first_rise with STEP_LO, its face less P_SHIFT) lies within NR_D m of
    point p on a line heading t, walking away from c (the own street centreline); 0.0 when none; nan when the ground there is mostly unread"""
    n = np.array([-t[1], t[0]]); n = n if (p - c) @ n >= 0 else -n
    tt = np.arange(-(NR_D + 2.5), NR_D + 3.0 + 1e-9, DT); h = self.G.height(p[0] + n[0] * tt, p[1] + n[1] * tt)
    if np.isfinite(h[np.abs(tt) <= NR_D + 0.5]).mean() < 0.5:
        return np.nan
    for i in range(4, len(h) - 10):
        lo, hi = h[i - 4:i], h[i + 2:i + 6]
        if np.isfinite(lo).sum() >= 2 and np.isfinite(hi).sum() >= 2 and STEP_LO <= np.nanmedian(hi) - np.nanmedian(lo) <= ks.GSTEP[1]:
            back = h[i + 6:i + 10]
            if np.isfinite(back).sum() >= 2 and np.nanmedian(back) - np.nanmedian(hi) <= -0.06:
                continue
            if abs(tt[0] + face(h, i) - kerbpcw.P_SHIFT) <= NR_D:
                return 1.0
    return 0.0


def _norise_bad(self, L):
    """R2a: [(a, b)] stretches along L (1 m stations) on a local road (own street fh 5-6) with no kerb rise for >= NR_L m"""
    ss = np.arange(0.5, L.length, 1.0); st = np.full(len(ss), 2.0)          # 2 = not tested (no own street, or not fh 5-6)
    for k, s in enumerate(ss):
        p = np.array(L.interpolate(s).coords[0][:2]); t = unit(np.array(L.interpolate(min(s + 1, L.length)).coords[0][:2]) - np.array(L.interpolate(max(s - 1, 0)).coords[0][:2]))
        own = None
        for j in self.WT.query(Point(*p).buffer(E_MAX + 2)):
            W = self.WG[j]; d = W.distance(Point(*p)); q = W.project(Point(*p))
            if d > E_MAX + 2:
                continue
            tw = unit(np.array(W.interpolate(min(q + 1, W.length)).coords[0][:2]) - np.array(W.interpolate(max(q - 1, 0)).coords[0][:2]))
            if abs(tw @ t) >= np.cos(np.radians(ALONG_ANG)) and (own is None or d < own[0]):
                own = (d, j, np.array(W.interpolate(q).coords[0][:2]))
        if own is not None and 5 <= self.fh_of.get(self.WL[own[1]][0], 9) <= 6:
            st[k] = self._rise_at(p, t, own[2])
    cand = (st == 0) | np.isnan(st); bad = []; i = 0
    while i < len(ss):
        if not cand[i]:
            i += 1; continue
        j = i
        while j + 1 < len(ss) and cand[j + 1]:
            j += 1
        if ss[j] - ss[i] + 1.0 >= NR_L and (st[i:j + 1] == 0).mean() >= 0.5:
            bad.append((max(ss[i] - 0.5, 0.0), min(ss[j] + 0.5, L.length)))
        i = j + 1
    return bad


def _norise_cut(self, out):
    """R2a: cut out of each merged line the local-road stretches with no kerb rise (see V_NORISE); the end rule then finishes the ends"""
    if not V_NORISE:
        return out
    res = []
    for m in out:
        if m.get("road") == "median" or m["P"][0] == m["P"][-1]:
            res.append(m); continue
        L = LineString(m["P"]); bad = self.norise_bad(L)
        if not bad:
            res.append(m); continue
        self.why["no-rise cut: stretches (R2a)"] += len(bad); self.why["no-rise cut: m"] = round(self.why["no-rise cut: m"] + sum(b - a for a, b in bad), 1)
        s0 = 0.0
        for a, b in bad + [(L.length, L.length)]:
            if a - s0 >= 1.0:
                res.append(dict(m, P=[tuple(c[:2]) for c in shapely.ops.substring(L, s0, a).coords]))
            s0 = b
    return res


Main._rise_at = _rise_at
Main.norise_bad = _norise_bad
Main.norise_cut = _norise_cut
Main.ring_sharp = _ring_sharp
Main._inward = _inward
Main.curl_cut = _curl_cut
Main._cross_hw = _cross_hw
Main.mouth_cut = _mouth_cut
Main.mouth_trim = _mouth_trim


def merged(pieces):
    """pieces that meet end to end (side, taper, fillet, stub) as one line, so no short join stands alone (kerbreview inside)"""
    rings = [p for p in pieces if p["P"][0] == p["P"][-1]]; rest = [p for p in pieces if p["P"][0] != p["P"][-1]]
    out = [dict(P=p["P"], road="median", parts={"median": 1}) for p in rings]
    for L in ks.parts(linemerge([LineString(p["P"]) for p in rest])):
        parts = collections.Counter(); best = (0, "main")
        for p in rest:
            q = LineString(p["P"])
            if L.buffer(0.01).contains(q):
                parts[p["road"]] += 1
                if p["road"] in ("main", "median") and q.length > best[0]:
                    best = (q.length, p["road"])
        out.append(dict(P=[tuple(c) for c in L.coords], road=best[1], parts=dict(parts)))
    return out


def feats(lines):
    from pyproj import Transformer
    t = Transformer.from_crs(7856, 7844, always_xy=True); F = []
    for m in lines:
        L = LineString(m["P"]); c = L.interpolate(0.5, normalized=True); ll = [t.transform(x, y) for x, y in m["P"]]
        F.append({"type": "Feature", "properties": {"id": "a2-%s-%d-%d" % (m["road"], round(c.x), round(c.y)), "len": round(L.length, 1), "road": m["road"], "source": "model", **({"parts": "+".join("%s %d" % kv for kv in sorted(m["parts"].items()))} if m.get("parts") else {})},
                  "geometry": {"type": "LineString", "coordinates": [[round(x, 8), round(y, 8)] for x, y in ll]}})
    F.sort(key=lambda f: f["properties"]["id"])
    return F


def read_any(path, bbox=None):
    """features from a json file or a directory of cell files (deduped by OBJECTID), optionally only those meeting bbox"""
    fns = sorted(glob.glob(os.path.join(path, "*.json"))) if os.path.isdir(path) else [path]; out, seen = [], set()
    B = box(*bbox) if bbox else None
    for fn in fns:
        if os.path.isdir(path) and bbox:
            x, y = [int(v) for v in os.path.basename(fn)[:-5].split("_")[:2]]
            if not B.intersects(box(x - 1000, y - 1000, x + 2000, y + 2000)):
                continue
        d = json.load(gzip.open(fn) if fn.endswith(".gz") else open(fn))
        for f in (d["features"] if isinstance(d, dict) else d):
            k = (f.get("properties") or {}).get("OBJECTID")
            if not f.get("geometry") or (k is not None and k in seen):
                continue
            seen.add(k); g = shape(f["geometry"])
            if B is None or g.intersects(B):
                out.append((f.get("properties") or {}, g))
    return out


def selftest():
    # main road y=0 (x -60..160), kerbs at y=+-7 (footpath 0.15 m up); side street x=100 to the north, kerbs x=96, 104; a raised median
    # y -3..-1 for x 20..60; the 0.5 m grid as kerbpcw serves it
    n = int(1000 / kerbpcw.RES); c = (np.arange(n) + 0.5) * kerbpcw.RES

    def ground(rail=False):
        g = kerbpcw.Ground("/nonexistent")
        for i in (-1, 0):
            for j in (-1, 0):
                X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); z = np.where(np.abs(Y) >= 7, 0.15, 0.0)
                z[(np.abs(X - 100) < 4) & (Y > 0)] = 0.0; z[(Y > -3.2) & (Y < -0.2) & (X > 20) & (X < 60)] = 0.15
                g.mem[(i, j)] = z.astype(np.float32)
        return g
    roads = [({"OBJECTID": 1, "functionhierarchy": 3, "roadontype": 1, "roadnameoid": 1}, LineString([(-60, 0), (160, 0)])),
             ({"OBJECTID": 2, "functionhierarchy": 6, "roadontype": 1, "roadnameoid": 2}, LineString([(100, 0), (100, 90)]))]
    bx = [(-60, -100, 160, 100)]

    def run(**kw):
        w = Main(roads, ground(), kw.pop("kerbs", []), bx, **kw); run.merged = w.build(); return w.pieces, w.why
    out, why = run()
    # merged: north side west + corner fillet + stub, the same east, the south side, the median ring: 4 lines, no join standing alone
    assert len(run.merged) == 4 and sorted(m["road"] for m in run.merged) == ["main", "main", "main", "median"], [m.get("parts") for m in run.merged]
    main = [LineString(m["P"]) for m in out if m["road"] == "main"]; med = [m for m in out if m["road"] == "median"]
    north = [L for L in main if L.centroid.y > 0]; south = [L for L in main if L.centroid.y < 0]
    assert len(south) == 1 and south[0].length > 200 and max(abs(abs(y) - 6.75) for x, y in south[0].coords) < 0.4, (why, [L.length for L in south])
    assert len(north) == 2 and all(max(abs(y - 6.75) for x, y in L.coords) < 0.4 for L in north), ("mouth splits the north side", why)
    assert max(x for L in north for x, y in L.coords if x < 100) < 96.5 and min(x for L in north for x, y in L.coords if x > 100) > 103.5, "no line across the mouth"
    assert len(med) == 1 and Polygon(med[0]["P"]).area > 30 and abs(Polygon(med[0]["P"]).centroid.y + 1.7) < 0.4, ("median ring", why)
    # H-A2g: the stub tops are on no kerb, so no fillet + stub (the old corner curl): the north side ends straight at the mouth
    assert not why["end closed onto stub"] and why["stub refused: far end not on a kerb"] == 2 and why["open end: mouth"] == 2 and not why["open end: mid-block"], why
    # H-A2g fillets: a 90 deg corner onto a side-street kerb (radius ~4 m) is kept; a sharp S-bend onto a parallel kerb 6 m across (the v6 hooks turned 108-192 deg), or a corner tighter than
    # 3 m, is not; the side street's own kerbs from y 11 get both corners closed
    wf = Main(roads, ground(), [], bx); t0 = np.array([1.0, 0.0])
    assert wf.fillet(np.array([-40.0, 50.0]), t0, LineString([(-36, 54), (-36, 80)]), []) is not None, "corner fillet"
    assert wf.fillet(np.array([-40.0, 50.0]), t0, LineString([(-36, 56), (-35, 56)]), []) is None, "S-bend onto a parallel kerb"
    assert wf.fillet(np.array([-40.0, 50.0]), t0, LineString([(-30, 53), (-10, 53)]), []) is None, "H-A2m: S onto the same side 3 m out over 10 m (47 deg total; v9 04/24 turned 71-74)"
    assert wf.fillet(np.array([-40.0, 50.0]), t0, LineString([(-39, 51), (-39, 80)]), []) is None, "corner under 3 m radius"
    # H-A2p: a north-side line run on to the side street's centreline (pack v12 09/29) is cut back to the side street's kerb x 96; one stopping
    # at x 95 is left alone; the median-side south line is untouched
    got = wf.mouth_trim([dict(P=[(40.0, 6.75), (70.0, 6.75), (100.0, 6.75)], road="main")])
    assert 91.5 < max(x for x, y in got[0]["P"]) <= 92.01, ("H-A2p/s mouth trim to the return start", got[0]["P"][-1])
    got = wf.mouth_trim([dict(P=[(40.0, 6.75), (91.0, 6.75)], road="main")]); assert got[0]["P"][-1] == (91.0, 6.75), "H-A2p: an end short of the return stays"
    # H-A2r: an 8 cm kerb 5 m out is read (kerbstate's 10 cm would not see it); a 5 cm ripple is not a kerb
    tt = np.arange(0, WALK + 1e-9, DT); h8 = np.where(tt >= 5.0, 0.08, 0.0); h5 = np.where(tt >= 5.0, 0.05, 0.0)
    assert abs(walk(h8, np.inf)[0] - 5.0) < 0.6 and not np.isfinite(walk(h5, np.inf)[0]), ("H-A2r low kerb", walk(h8, np.inf)[0], walk(h5, np.inf)[0])
    assert ks.first_rise(h8) is None, "kerbstate (MR1) keeps its 10 cm step"
    # H-A2u: the raised median strip (y -3.2..-0.2) has a kerb face round it; a ring drawn on flat road beside it has none
    assert wf.ring_sharp([(22, -3.0), (58, -3.0), (58, -0.4), (22, -0.4), (22, -3.0)]) > 0.8, "H-A2u real median ring"
    assert wf.ring_sharp([(70, -5.0), (90, -5.0), (90, -2.0), (70, -2.0), (70, -5.0)]) == 0.0, "H-A2u ring on plain road"
    # H-A2v V_STRIP: behind the north face of the raised median (y -0.2, looking south) the ground falls back: a strip; on road rising 4 % per m
    # southwards (one-way crossfall, no strip) it does not
    assert wf.strip_falls(np.array([40.0, 0.0]), np.array([0.0, -1.0]), {1}) == 1.0, "V_STRIP real median"
    gs = kerbpcw.Ground("/nonexistent")
    for i in (-1, 0):
        for j in (-1, 0):
            X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); gs.mem[(i, j)] = np.clip(-Y * 0.04, 0, 1.0).astype(np.float32)
    assert Main(roads, gs, [], bx).strip_falls(np.array([40.0, 0.0]), np.array([0.0, -1.0]), {1}) == 0.0, "V_STRIP sloping road"
    # H-A2t: a north-side end curling toward the road (y 6.75 -> 1) is cut back to the straight; one turning away (a return up x 96) stays
    curl = [(x, 6.75) for x in range(0, 61, 2)] + [(62.0, 6.0), (64.0, 4.5), (65.5, 2.5), (66.0, 1.0)]
    got = wf.curl_cut([dict(P=curl, road="main")]); assert max(x for x, y in got[0]["P"]) < 63 and min(y for x, y in got[0]["P"]) > 5.5, ("H-A2t curl", got[0]["P"][-3:])
    ret = [(x, 6.75) for x in range(0, 61, 2)] + [(62.0, 7.5), (64.0, 9.0), (65.5, 11.0), (66.0, 13.0)]
    assert len(wf.curl_cut([dict(P=ret, road="main")])[0]["P"]) == len(ret), "H-A2t: a return away from the road stays"
    # H-A2q: a north-side line straight across the side-street mouth (pack v13 28) is cut into two pieces ending at the side street's kerbs x 96 / 104
    got = wf.mouth_cut([dict(P=[(40.0, 6.75), (160.0, 6.75)], road="main")])
    assert len(got) == 2 and 91.5 < max(x for x, y in got[0]["P"]) <= 92.01 and 107.99 <= min(x for x, y in got[1]["P"]) < 108.5, ("H-A2q mouth cut", [g["P"] for g in got])
    got = wf.mouth_cut([dict(P=[(40.0, -6.75), (160.0, -6.75)], road="main")]); assert len(got) == 1, "H-A2q: the south side (no street through it) stays whole"
    # H-A2q-l1 (L1 v18: 28 lines ran straight across side-street mouths in inner Sydney): a narrow street's kerb 4 m off is crossed by the side
    # street's segment 4 m from its node on the own centreline (< MC_OVER): still cut; a centreline that just ends near the line (no node) is not
    got = wf.mouth_cut([dict(P=[(40.0, 4.0), (160.0, 4.0)], road="main")]); assert len(got) == 2, ("H-A2q-l1 cut at a near node", [g["P"] for g in got])
    wst = Main(roads[:1] + [({"OBJECTID": 4, "functionhierarchy": 6, "roadontype": 1, "roadnameoid": 4}, LineString([(100, 1.5), (100, 90)]))], ground(), [], bx)
    assert len(wst.mouth_cut([dict(P=[(40.0, 4.0), (160.0, 4.0)], road="main")])) == 1, "H-A2q-l1: a centreline ending 2.5 m past the line is no mouth"
    def ground_round():                                   # the corner kerb returns curve from x 92 / 108 (no main reads there) onto x 96 / 104 at y 11
        g = ground()
        for k in g.mem:
            X, Y = np.meshgrid(k[0] * 1000 + c, k[1] * 1000 + c); g.mem[k] = np.where((np.abs(X - 100) < 8) & (Y > 0) & (Y < 11), 0.0, g.mem[k]).astype(np.float32)
        return g
    wk = Main(roads, ground_round(), [LineString([(96, 11), (96, 90)]), LineString([(104, 11), (104, 90)])], bx); wk.build(); wk = wk.why
    assert wk["end closed onto kerb"] == 2 and not wk["open end: mouth"], wk
    # H-A2g end kind: a street meeting the road from the SOUTH is no mouth for a north-side end; one from the north is
    wsk = Main(roads[:1] + [({"OBJECTID": 3, "functionhierarchy": 6, "roadontype": 1, "roadnameoid": 3}, LineString([(100, 0), (100, -90)]))], ground(), [], bx)
    assert wsk.end_kind(LineString([(60, 6.75), (95, 6.75)]), -1) == "mid-block" and Main(roads, ground(), [], bx).end_kind(LineString([(60, 6.75), (95, 6.75)]), -1) == "mouth"
    for m in run.merged:
        if m["road"] == "main" and m["P"][0][1] > 0:
            assert max(y for x, y in m["P"]) < 7.2, ("trimmed to the straight main side, no curl", m["P"][-4:])
    assert why["open end: box edge"] == 4, why
    # an existing kerb along the south side x 0..50: not doubled, the new line stops either side and is filleted onto its ends
    ek = LineString([(0, -6.75), (50, -6.75)]); out2, why2 = run(kerbs=[ek])
    s2 = [LineString(m["P"]) for m in out2 if m["road"] == "main" and LineString(m["P"]).centroid.y < 0]
    assert len(s2) == 2 and all(L.buffer(0.5).intersection(ek).length < 4 for L in s2) and why2["end closed onto kerb"] == 2, why2
    # light rail along the road: nothing; a building on the north kerb east of the side street: that piece refused; a private lot over it: refused
    assert not [m for m in run(tram=[LineString([(-60, 3), (160, 3)])])[0] if m["road"] == "main"], "light rail"
    bw = run(buildings=[Polygon([(120, 6.9), (140, 6.9), (140, 20), (120, 20)])])[1]
    assert bw["main piece refused: within 0.5 m of a building"] == 1, bw
    lw = run(lots=[Polygon([(104, 5), (160, 5), (160, 30), (104, 30)])])[1]
    assert lw["main piece refused: a fifth or more inside private lots"] == 1 and not lw["main read dropped: inside a private lot"], lw
    # H-A2v V_LOT: a lot from y 4 puts the north-east reads (y 6.75) 2.75 m inside it: dropped read by read (the line no longer bulges into yards)
    lo_, lw = run(lots=[Polygon([(104, 4), (160, 4), (160, 30), (104, 30)])])
    assert lw["main read dropped: inside a private lot"] > 0 and not [m for m in lo_ if m["road"] == "main" and min(x for x, y in m["P"]) > 104 and m["P"][0][1] > 0], lw
    # divided road: centrelines y=+-5, raised median |y|<1.5 with an opening at x 40..50, kerbs at |y|=9: each chain's median-facing side is drawn
    # (road "median") and the two faces either side of the opening are closed by rounded noses
    g = kerbpcw.Ground("/nonexistent")
    for i in (-1, 0):
        for j in (-1, 0):
            X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); z = np.where(np.abs(Y) >= 9, 0.15, 0.0); z[(np.abs(Y) < 1.5) & ((X < 40) | (X > 50))] = 0.15
            g.mem[(i, j)] = z.astype(np.float32)
    dv = [({"OBJECTID": 5, "functionhierarchy": 3, "roadontype": 1, "roadnameoid": 9}, LineString([(-60, 5), (160, 5)])),
          ({"OBJECTID": 6, "functionhierarchy": 3, "roadontype": 1, "roadnameoid": 9}, LineString([(160, -5), (-60, -5)]))]
    wd = Main(dv, g, [], bx); md = wd.build()
    assert sum(1 for p in wd.pieces if p["road"] == "median") == 4 and wd.why["median opening closed by a nose"] == 2, (wd.why, [p["road"] for p in wd.pieces])
    assert sum(1 for m in md if m["road"] == "median") == 2 and not any(m["P"][0] == m["P"][-1] for m in md), "two median outlines, no extra ring"
    # H-A2d: a lot front 0.75 m behind the north-east reads (y 7.5): those reads are dropped and the piece is gone; one 2.25 m behind (y 9) keeps it
    for y0, gone in ((7.5, True), (9.0, False)):
        wl = Main(roads, ground(), [], bx, lots=[Polygon([(106, y0), (160, y0), (160, 40), (106, 40)])]); wl.build()
        ne = [p for p in wl.pieces if p["road"] == "main" and min(x for x, y in p["P"]) > 104 and min(y for x, y in p["P"]) > 0]
        assert (not ne) == gone and (wl.why["main read dropped: within 1 m of a lot boundary"] > 0) == gone, (y0, wl.why)
    # H-A2k: a motorway centreline 5.25 m beyond the north kerb reads (nearer than the street's own 6.75 m): the north side is dropped;
    # at 13.25 m beyond it is kept (the H-A2g neighbour rule passes on a continuous kerb)
    for yf, gone in ((12.0, True), (20.0, False)):
        wb = Main(roads[:1] + [({"OBJECTID": 12, "functionhierarchy": 1, "roadontype": 1, "roadnameoid": 12}, LineString([(-60, yf), (160, yf)]))], ground(), [], bx); wb.build()
        nn = [p for p in wb.pieces if p["road"] == "main" and min(y for x, y in p["P"]) > 0]
        assert (not nn) == gone and (wb.why["main read dropped: nearer a motorway centreline than its own"] > 0) == gone, (yf, wb.why)
    # H-A2g motorway batter: north kerb only x 0..30, a motorway centreline 13 m beyond it: that 30 m side has no reads in its 20 m neighbours, dropped
    def ground_short():
        g = ground()
        for k in g.mem:
            X, Y = np.meshgrid(k[0] * 1000 + c, k[1] * 1000 + c); g.mem[k] = np.where((Y > 0) & ((X < 0) | (X > 30)), 0.0, g.mem[k]).astype(np.float32)
        return g
    fw = ({"OBJECTID": 11, "functionhierarchy": 1, "roadontype": 1, "roadnameoid": 11}, LineString([(-60, 20), (160, 20)]))
    nside = lambda w: [p for p in w.pieces if p["road"] == "main" and min(y for x, y in p["P"]) > 0]
    w1 = Main(roads[:1], ground_short(), [], bx); w1.build(); w2 = Main(roads[:1] + [fw], ground_short(), [], bx); w2.build()
    assert len(nside(w1)) == 1 and not nside(w2) and w2.why["main read dropped: beside a motorway without reads in both 20 m neighbours"] > 0, (w1.why, w2.why)
    # H-A2i: crown vs kerb. A road drawn as two directional centrelines (y 0 and y -12) with no median: the crown crest 0.2 m high at y -6 (rises
    # from y -4.5 / -7.5, as at pack v7 16 and 25); kerbs at y 7 and y -19. Without the window check the crest is read as each chain's median-facing side; with it both are cut
    # and the two kerb sides stay whole.
    def ground_crown():
        g = kerbpcw.Ground("/nonexistent")
        for i in (-1, 0):
            for j in (-1, 0):
                X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); z = np.clip(0.2 - np.abs(Y + 6) * 0.2 / 1.5, 0, None); z = np.where((Y >= 7) | (Y <= -19), 0.15, z)
                g.mem[(i, j)] = z.astype(np.float32)
        return g
    two = [({"OBJECTID": 21, "functionhierarchy": 3, "roadontype": 1, "roadnameoid": 21}, LineString([(-60, 0), (160, 0)])),
           ({"OBJECTID": 22, "functionhierarchy": 3, "roadontype": 1, "roadnameoid": 21}, LineString([(160, -12), (-60, -12)]))]
    global BEYOND_W
    inner = lambda w: [p for p in w.pieces if p["road"] in ("main", "median") and -11 < np.mean([y for x, y in p["P"]]) < -1]
    outer = lambda w: sum(LineString(p["P"]).length for p in w.pieces if p["road"] == "main" and not -11 < np.mean([y for x, y in p["P"]]) < -1)
    BEYOND_W = 0.0; w0 = Main(two, ground_crown(), [], bx); w0.build(); BEYOND_W = 10.0
    w1 = Main(two, ground_crown(), [], bx); w1.build()
    assert inner(w0) and not inner(w1) and w1.why["main window cut: falls away beyond (crown, not a kerb face)"] > 0, (w0.why, w1.why)
    assert outer(w1) > 400 and abs(outer(w1) - outer(w0)) < 1, ("kerb sides kept whole", outer(w0), outer(w1))
    # H-A2e: the south kerb jogs out 2 m at x 60 with no reads x 52..68 (a bus bay mouth); a side street meeting from the NORTH at x 60 and a
    # path (fh 9) across the south side at x 60 do not stop the jog; a street meeting from the south does
    def ground_jog():
        g = ground()
        for k in g.mem:
            X, Y = np.meshgrid(k[0] * 1000 + c, k[1] * 1000 + c); z = g.mem[k]
            z = np.where((Y < 0) & (X > 60) & (np.abs(Y) < 9), 0.0, z); z = np.where((Y < 0) & (X > 60) & (np.abs(Y) >= 9), 0.15, z)
            z = np.where((Y < 0) & (X > 52) & (X < 68) & (Y > -12), np.nan, z); g.mem[k] = z.astype(np.float32)
        return g
    def south(extra):
        wj = Main(roads[:1] + extra, ground_jog(), [], [(-60, -100, 160, 100)]); wj.build()
        return wj.why["jog joined"], wj.why["jog refused: a street between"]
    north = [({"OBJECTID": 7, "functionhierarchy": 6, "roadontype": 1, "roadnameoid": 7}, LineString([(60, 0), (60, 60)]))]
    path = [({"OBJECTID": 8, "functionhierarchy": 9, "roadontype": 1}, LineString([(60, 40), (60, -40)]))]
    southst = [({"OBJECTID": 9, "functionhierarchy": 6, "roadontype": 1, "roadnameoid": 8}, LineString([(60, 0), (60, -60)]))]
    base = south([]); assert base[0] >= 1 and base[1] == 0, base
    assert south(north) == base and south(path) == base and south(southst) == (base[0] - 1, 1), (base, south(north), south(path), south(southst))
    # H-A2c: south kerb gone (no read on the median's side): the median is not drawn (it was the verge strip behind an unread kerb)
    def ground_nos():
        g = ground()
        for k in g.mem:
            g.mem[k] = np.where(np.meshgrid(c, c)[1] + k[1] * 1000 < -6.9, 0.0, g.mem[k]).astype(np.float32)
        return g
    wn = Main(roads, ground_nos(), [], bx); wn.build()
    assert not [p for p in wn.pieces if p["road"] == "median"], ("median with one side unread", wn.why)
    # a motorway (fh 1) with the same kerbs: no line, not even with --fh 1,6 (barriers, not kerbs); fh 5 drawn only when asked (--fh 2,6)
    mw = [(dict(p, functionhierarchy=1), g) for p, g in roads[:1]]
    assert not Main(mw, ground(), [], bx).build() and not Main(mw, ground(), [], bx, fh=(1, 6)).build(), "motorway drawn"
    lo = [(dict(p, functionhierarchy=5), g) for p, g in roads[:1]]
    assert not Main(lo, ground(), [], bx).build() and len(Main(lo, ground(), [], bx, fh=(2, 6)).build()) >= 2, "fh 5 with --fh 2,6"
    # H-A2g: medians never join across a junction: divided road, median faces end at x 60 / 50, a kerb y=0 from x 64 (a slip-lane island): no fillet
    g2 = kerbpcw.Ground("/nonexistent")
    for i in (-1, 0):
        for j in (-1, 0):
            X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); z = np.where(np.abs(Y) >= 9, 0.15, 0.0)
            z[(np.abs(Y) < 1.5) & (((X < 60) & (Y > 0)) | ((X < 50) & (Y <= 0)))] = 0.15; g2.mem[(i, j)] = z.astype(np.float32)   # staggered: no nose
    wm = Main(dv, g2, [LineString([(64, 0), (120, 0)])], bx); mm = wm.build()   # the old code filleted one face onto the kerb, the other onto it
    assert not wm.why["end closed onto kerb"] and not wm.why["end closed onto new"] and wm.why["median end left straight (closed only by a nose)"] >= 2, wm.why
    assert all(LineString(m["P"]).length >= 20 for m in mm if m["road"] == "median"), "short median"
    # R2a / R2b (N3, 3 Dec 2026) on a local road (fh 6, --fh 2,6), kerbs at |y| 7
    global V_NORISE, V_LOT_SMALL
    def g_flat(fn):
        g = kerbpcw.Ground("/nonexistent")
        for i in (-1, 0):
            for j in (-1, 0):
                X, Y = np.meshgrid(i * 1000 + c, j * 1000 + c); g.mem[(i, j)] = fn(X, Y).astype(np.float32)
        return g
    loc = lambda f: [({"OBJECTID": 31, "functionhierarchy": f, "roadontype": 1, "roadnameoid": 31}, LineString([(-60, 0), (160, 0)]))]
    # R2a: no kerb face on the north side x 40..66 (a paved forecourt): the jog drawn across it is cut (the end rule then finishes the ends);
    # off, or on a main road (fh 3), it stays
    nr = lambda X, Y: np.where((np.abs(Y) >= 7) & ~((Y > 0) & (X > 40) & (X < 66)), 0.15, 0.0)
    across = lambda got: any(LineString(m["P"]).distance(Point(53, 6.75)) < 1.0 for m in got)
    V_NORISE = 0; assert across(Main(loc(6), g_flat(nr), [], bx, fh=(2, 6)).build()), "R2a off: the jog across stays"
    V_NORISE = 1; wr = Main(loc(6), g_flat(nr), [], bx, fh=(2, 6)); got = wr.build()
    assert not across(got) and wr.why["no-rise cut: stretches (R2a)"] >= 1, ("R2a cut", wr.why)
    assert across(Main(loc(3), g_flat(nr), [], bx, fh=(2, 6)).build()), "R2a is local roads (fh 5-6) only"
    assert across(Main(loc(6), g_flat(lambda X, Y: np.where(np.abs(Y) >= 7, 0.15, 0.0)), [], bx, fh=(2, 6)).build()), "R2a keeps a kerb with its face"
    V_NORISE = 0
    # R2b: north kerb set back to y 12 for x 50..74 inside a 1,408 m2 lot from y 9 (reads 2.75 m inside it): dropped when lots under 2,000 m2
    # count on fh 5-6, kept under 1,000 (and when off)
    lb = lambda X, Y: np.where((Y >= 7) & ~((X > 50) & (X < 74) & (Y < 12)) | (Y <= -7), 0.15, 0.0)
    lot = [Polygon([(40, 9), (84, 9), (84, 41), (40, 41)])]
    into = lambda w: max(y for p in w.pieces for x, y in p["P"])
    res = {}
    for a in (0.0, 1000.0, 2000.0):
        V_LOT_SMALL = a; w = Main(loc(6), g_flat(lb), [], bx, lots=lot, fh=(2, 6)); w.build(); res[a] = (into(w), w.why)
    V_LOT_SMALL = 0.0
    assert res[0.0][0] > 10 and res[1000.0][0] > 10, ("R2b off / lot over 1,000 m2: the line bulges into the lot", res[0.0][0], res[1000.0][0])
    assert res[2000.0][0] < 8 and res[2000.0][1]["main read dropped: inside a private lot under 2000 m2 (fh 5-6, R2b)"] > 0, ("R2b", res[2000.0])
    # kerbstate's own rise test is unchanged (shared helper)
    assert ks.selftest() == 0
    # H-L6b: a 20 x 2 m strip pinches under FOLD_MIN (refused); 20 x 3 m and a 40 x 6 m island with 1 m noses do not
    assert ring_folds([(0, 0), (20, 0), (20, 2), (0, 2), (0, 0)]) and not ring_folds([(0, 0), (20, 0), (20, 3), (0, 3), (0, 0)])
    assert not ring_folds([(0, 0), (40, 0), (41, 3), (40, 6), (0, 6), (-1, 3), (0, 0)])
    # H-L6a: the existing-kerb guard reaches as far as kerbreview's beside check (a second kerb 3.37 m beside one passed at 3.0 m)
    assert ALONG_D >= 3.5 or os.environ.get("KERBMAIN_ALONG_D")
    print("kerbmain selftest pass", dict(why))
    return 0


def main(a):
    if a == ["--selftest"]:
        return selftest()
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    boxes = [tuple(float(v) for v in a[i + 1].split(",")) for i, x in enumerate(a) if x == "--box"]
    U = unary_union([box(*b) for b in boxes]).bounds; bb = (U[0] - 200, U[1] - 200, U[2] + 200, U[3] + 200)
    roads = read_any(opt("--roads"), bb); out = a[0]
    from pyproj import Transformer
    tk = Transformer.from_crs(7844, 7856, always_xy=True)
    kerbs = []
    for p, g in read_any(opt("--kerbs")):
        if abs(g.bounds[0]) < 1000:
            g = shapely.ops.transform(tk.transform, g)
        if g.intersects(box(*bb)):
            kerbs.append(g)
    tram = [g for p, g in read_any(opt("--tram"), bb) if int(p.get("classsubtype") or 0) == 2] if opt("--tram") else []
    B = box(*bb); bld = [q for q in (Polygon(r) for r in json.load(open(opt("--buildings")))) if q.intersects(B)] if opt("--buildings") else []
    lots = [g for p, g in read_any(opt("--lots"), bb)] if opt("--lots") else []
    fh = tuple(int(v) for v in opt("--fh").split(",")) if opt("--fh") else MAIN_FH
    w = Main(roads, kerbpcw.Ground(opt("--ground")), kerbs, boxes, tram, bld, lots, fh); got = w.build()
    if opt("--pieces"):
        json.dump({"type": "FeatureCollection", "features": feats(w.pieces)}, open(opt("--pieces"), "w"))
    json.dump({"type": "FeatureCollection", "features": feats(got)}, open(out, "w"))
    w.why["main km walked"] = round(w.why["main km walked"], 2)
    if opt("--ends"):
        json.dump({"before_end_rule": [[round(x, 2), round(y, 2), k] for x, y, k in w.ends_before],
                   "after_end_rule": [[round(x, 2), round(y, 2), k] for x, y, k in w.open_ends]}, open(opt("--ends"), "w"))
    if opt("--why"):
        json.dump(dict(w.why), open(opt("--why"), "w"), indent=1)
    print("lines", len(got), "km %.2f" % (sum(LineString(m["P"]).length for m in got) / 1000)); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if sys.argv[1:] else print(__doc__))
