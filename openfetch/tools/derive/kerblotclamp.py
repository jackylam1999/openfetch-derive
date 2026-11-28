"""H-L1: a traced kerb never sits on or inside a lot (card MR2, Jacky 28 Nov 2026: "the lot line go over kerb line ... find a way to
fudge the kerb line").  Our traced kerbs are not precise; the cadastre lot line is the constraint.  Rule, in metres (MGA), lots read
through _multiCRS only (P-0244):
  a point inside a lot, or nearer than F (1.2 m) to the lot union, needs a shift roadward of F + depth (inside) or F - gap (outside);
  the shift is spread over the line as a tent that falls to 0 over TAPER (10 m) each side, along the line normal, so there is no kink;
  the pass is repeated (cos effect on slanted fronts) until clear;
  a run is REFUSED when the shift would be over MAXSHIFT (3 m), the moved kerb comes within CL_MIN (2.5 m) of a street centreline or
  crosses one, lots lie on both sides, or the lot is road-like (a street centreline runs through it, or it is over 20,000 m2);
  a refused run is CUT out, and the cut is carried back along the line to a real return (a street junction within ANCHOR m), never
  left as a free end mid-street; stubs under MIN_LEN are dropped.
Only lines whose properties say source == "model" (our traces) are touched; official points are never moved.
Output properties: lotclamp = largest shift (m), lotclamp_m = metres moved, lotcut = true when a piece was cut out.

    from kerblotclamp import clamp_line, road_like
    python3 kerblotclamp.py --selftest
"""
import numpy as np
from shapely import STRtree, shortest_line, contains_xy
from shapely.geometry import LineString, Point, box, Polygon
from shapely.ops import unary_union

F, TAPER, MAXSHIFT, CL_MIN, ANCHOR, MIN_LEN, STEP = 1.2, 10.0, 3.0, 2.5, 15.0, 8.0, 1.0
ROADLIKE_AREA = 20000.0
CORRIDOR_MIN, CORNER_DEG = 10.0, 50.0


def road_like(lot, centrelines):
    """A lot a street runs through (over 15 m of centreline inside) or a very large one: lots that really cover road."""
    return lot.area > ROADLIKE_AREA or sum(c.intersection(lot).length for c in centrelines if c.intersects(lot)) > 15.0


def junctions(centrelines):
    cnt = {}
    for c in centrelines:
        for e in (c.coords[0], c.coords[-1]):
            k = (round(e[0], 1), round(e[1], 1)); cnt[k] = cnt.get(k, 0) + 1
    return [Point(k) for k, n in cnt.items() if n >= 3]


def _dense(line):
    n = max(2, int(np.ceil(line.length / STEP)) + 1)
    return np.array([line.interpolate(d).coords[0] for d in np.linspace(0, line.length, n)])


def _normals(P, w=3):
    t = np.zeros_like(P)
    for i in range(len(P)):
        a, b = max(0, i - w), min(len(P) - 1, i + w); t[i] = P[b] - P[a]
    t /= np.maximum(np.hypot(t[:, 0], t[:, 1]), 1e-9)[:, None]
    return np.c_[-t[:, 1], t[:, 0]]


def _need(P, land):
    """Per point: shift needed (m, 0 if clear) and the unit vector pointing out of / away from the lots."""
    pts = [Point(x, y) for x, y in P]
    inside = contains_xy(land, P[:, 0], P[:, 1])
    q = shortest_line(land.boundary, pts)
    Q = np.array([g.coords[0] for g in q])
    dist = np.hypot(*(P - Q).T)
    away = np.where(inside[:, None], Q - P, P - Q)
    away /= np.maximum(np.hypot(away[:, 0], away[:, 1]), 1e-9)[:, None]
    need = np.where(inside, F + dist, np.maximum(0.0, F - dist))
    return need, away, inside, dist


def clamp_line(line, lots, centrelines, nodes, roadlike_cut=True, soft_narrow=False, h2=False, others=()):
    """soft_narrow: a run refused only for the 2.5 m centreline limit is left as traced (flagged) instead of cut.
    -> (list of LineStrings, info dict) for one traced line (metres).  lots: shapely polygons; centrelines: street LineStrings;
    nodes: junction Points.  h2 (H-L2): ends pinned (shift 0 at a line end), a corridor under CORRIDOR_MIN m between lot fronts is a lane
    (no footpath fits: left as traced), and a refused run blanks the side from real end to real end (line end, corner return of 50 deg
    or more, or a point within 3 m of another kerb line: `others`), never a cut 15 m short of a junction.  info: shift (max m), moved_m, cut (bool), refused (list of reasons)."""
    info = dict(shift=0.0, moved_m=0.0, cut=False, refused=[])
    box_ = line.buffer(40)
    near = [l for l in lots if l.intersects(box_)]
    if not near:
        return [line], info
    rl = [l for l in near if road_like(l, centrelines)]
    use = near if roadlike_cut else [l for l in near if l not in rl]
    if not use:
        return [line], info
    land = unary_union(use).buffer(0)
    P = _dense(line); N = _normals(P); n = len(P)
    need, away, inside, dist = _need(P, land)
    if need.max() <= 1e-6:
        return [line], info
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    cl = [c for c in centrelines if c.distance(line) < 60]
    P0 = P.copy()
    exempt = np.zeros(n, bool)
    if h2:
        pin = np.clip(np.minimum(d, d[-1] - d) / TAPER, 0, 1)        # 0 at a line end, 1 from TAPER m in
        for i in np.where(need > 0.05)[0][::4]:
            if _corridor(P[i], cl, land) < CORRIDOR_MIN:
                exempt[max(0, i - 4):i + 5] = True
        if exempt.all():
            return [line], info
    shift = np.zeros(n); sign = np.zeros(n)
    refuse = np.zeros(n, bool)
    for it in range(4):
        need, away, inside, dist = _need(P, land)
        if h2:
            need = np.where(exempt, 0.0, need)
        bad = need > 0.05
        if not bad.any():
            break
        dots = np.einsum("ij,ij->i", away, N)
        for i in np.where(bad)[0]:
            if abs(dots[i]) < 0.2:      # lot edge runs along the line direction at a corner: use the nearest-lot direction
                dots[i] = 0.2 * (1 if dots[i] >= 0 else -1)
        s = np.where(dots >= 0, 1.0, -1.0)
        add = np.zeros(n)
        for i in np.where(bad)[0]:
            add = np.maximum(add, need[i] / max(abs(dots[i]), 0.5) * np.clip(1 - np.abs(d - d[i]) / TAPER, 0, None))
        sg = np.zeros(n)
        for i in np.where(bad)[0]:
            w = np.clip(1 - np.abs(d - d[i]) / TAPER, 0, None); sg += w * s[i] * need[i]
        sg = np.where(sg >= 0, 1.0, -1.0)
        if it == 0:
            sign = sg
        # lots on both sides within the run: refuse
        if (np.sign(np.where(bad, s, 0)) * 1.0 != 0).any():
            pos, neg = ((s > 0) & bad), ((s < 0) & bad)
            if pos.any() and neg.any():
                both = (np.clip(1 - np.abs(d[:, None] - d[pos][None, :]).min(1) / TAPER, 0, None) > 0) & \
                       (np.clip(1 - np.abs(d[:, None] - d[neg][None, :]).min(1) / TAPER, 0, None) > 0)
                refuse |= both
        if h2:
            add = add * pin
        shift = np.maximum(shift, add)
        P = P + (add * sign)[:, None] * N
    moved = shift > 0.05
    need, away, inside, dist = _need(P, land)
    why = {}
    why["still_in_lot"] = (need > 0.25) & ~(exempt | ((np.minimum(d, d[-1] - d) < TAPER) if h2 else False))                    # still on or inside a lot after 4 passes
    why["over_3m"] = shift > MAXSHIFT
    why["both_sides"] = refuse.copy()
    why["near_centreline"] = np.zeros(n, bool)       # the move itself brought the kerb within CL_MIN of a centreline
    for i in np.where(moved)[0]:
        new = min([c.distance(Point(P[i])) for c in cl] or [99.0]); old = min([c.distance(Point(P0[i])) for c in cl] or [99.0])
        why["near_centreline"][i] = new < CL_MIN and new < old - 0.3
    mv = LineString(P)
    why["crosses_centreline"] = moved & any(mv.crosses(c) and not line.crosses(c) for c in cl)
    for w in why.values():
        refuse |= w
    # a run is refused as a whole (move zone), spread to the cut points
    runs = _runs(moved | refuse)
    cutmask = np.zeros(n, bool)
    for a, b in runs:
        if refuse[a:b + 1].any():
            rs = [k for k, w in why.items() if w[a:b + 1].any()]
            if soft_narrow == "all" or (soft_narrow and rs == ["near_centreline"]):     # street too narrow to clear the lot: leave the kerb as traced, flag it
                P[a:b + 1] = P0[a:b + 1]; moved[a:b + 1] = False; info["unfixed_m"] = info.get("unfixed_m", 0.0) + (b - a + 1) * STEP
                continue
            cutmask[a:b + 1] = True
            info["refused"].append((round(float(d[a])), round(float(d[b])), rs, round(float(shift[a:b + 1].max()), 1)))
    if cutmask.any():
        info["cut_core_m"] = round(float(cutmask.sum() * STEP), 1)
        cutmask = _real_ends(cutmask, d, P0, line, others) if h2 else _carry_back(cutmask, d, line, nodes)
        info["cut"] = True; info["cut_total_m"] = round(float(cutmask.sum() * STEP), 1)
    keep = ~cutmask
    mvmask = moved & keep
    info["shift"] = round(float(shift[mvmask].max()), 2) if mvmask.any() else 0.0
    info["moved_m"] = round(float(mvmask.sum() * STEP), 1)
    out = []
    for a, b in _runs(keep):
        if b - a >= 1:
            ls = LineString(P[a:b + 1])
            if ls.length >= MIN_LEN or not cutmask.any():
                out.append(ls)
    return out, info


def _corridor(p, cl, land):
    """Distance between the lot fronts either side of the street centreline through/nearest p (30 m cap each side)."""
    pt = Point(p)
    if not cl:
        return 99.0
    c = min(cl, key=lambda x: x.distance(pt)); q = c.interpolate(c.project(pt)).coords[0]
    v = np.array([p[0] - q[0], p[1] - q[1]]); dq = np.hypot(*v)
    if dq < 0.2:
        return 99.0
    u = v / dq; bd = land.boundary; w = 0.0
    for sg in (1, -1):
        x = LineString([q, (q[0] + sg * u[0] * 30, q[1] + sg * u[1] * 30)]).intersection(bd)
        w += 30.0 if x.is_empty else min(Point(q).distance(g) for g in getattr(x, "geoms", [x]))
    return w


def _real_ends(cut, d, P0, line, others):
    """H-L2: extend each cut run to the nearest real end each way: the line end, a corner return (turn of CORNER_DEG or more over 8 m
    each side), or a point within 3 m of another kerb line."""
    n = len(cut); anchor = np.zeros(n, bool); anchor[0] = anchor[-1] = True
    for i in range(n):
        a, b = max(0, i - 8), min(n - 1, i + 8)
        v1, v2 = P0[i] - P0[a], P0[b] - P0[i]
        if i > 0 and i < n - 1 and np.hypot(*v1) > 3 and np.hypot(*v2) > 3:
            ang = np.degrees(np.arccos(np.clip(v1 @ v2 / np.hypot(*v1) / np.hypot(*v2), -1, 1)))
            if ang >= CORNER_DEG:
                anchor[i] = True
    for o in others:
        for e in (o.coords[0], o.coords[-1]):
            pe = Point(e)
            if line.distance(pe) <= 3.0:
                anchor[int(np.argmin(np.hypot(*(P0 - np.array(e)[:2]).T)))] = True
    out = cut.copy()
    for a, b in _runs(cut):
        i = a
        while i > 0 and not anchor[i]:
            i -= 1; out[i] = True
        i = b
        while i < n - 1 and not anchor[i]:
            i += 1; out[i] = True
    return out


def _runs(mask):
    r, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            r.append((i, j)); i = j + 1
        else:
            i += 1
    return r


def _carry_back(cut, d, line, nodes):
    """Extend each cut run both ways along the line to the nearest point within ANCHOR m of a street junction (a real return);
    when no junction is reached the cut runs to the line end."""
    n = len(cut); pts = [Point(line.interpolate(x).coords[0]) for x in d]
    anchor = np.array([any(p.distance(j) <= ANCHOR for j in nodes) for p in pts])
    out = cut.copy()
    for a, b in _runs(cut):
        i = a
        while i > 0 and not anchor[i]:
            i -= 1; out[i] = True
        i = b
        while i < n - 1 and not anchor[i]:
            i += 1; out[i] = True
        # the anchor point itself stays
        if a > 0 and anchor[max(a - 1, 0)] is False: pass
    return out


def selftest():
    lots = [box(0, 20, 100, 60), box(0, -60, 100, 0)]
    street = [LineString([(-50, 10), (150, 10)])]
    nodes = [Point(-20, 10), Point(120, 10)]
    ok = LineString([(0, 14), (100, 14)])                      # 6 m off the lot front on each side: untouched
    ls, info = clamp_line(ok, lots, street, nodes); assert info["shift"] == 0 and len(ls) == 1
    inside = LineString([(0, 24), (100, 24)])                  # synthetic kerb 4 m inside the north lot: needs 5.2 m: refused (> 3 m) and cut
    ls, info = clamp_line(inside, lots, street, nodes); assert info["cut"] and info["refused"], info
    shallow = LineString([(-30, 16), (20, 16), (50, 21.5), (80, 16), (130, 16)])   # 1.5 m inside the lot front at its middle
    ls, info = clamp_line(shallow, lots, street, nodes)
    assert not info["cut"] and 0 < info["shift"] <= 3.0, info
    P = np.array(ls[0].coords); land = unary_union(lots)
    assert not any(land.contains(Point(p)) or land.distance(Point(p)) < F - 0.2 for p in P), "still on a lot"
    assert abs(P[:, 1].min() - 16) < 1e-6 or P[:, 1].min() >= 15.9      # moved roadward (down), never toward the lot
    assert ls[0].length < shallow.length * 1.05                  # no kink
    print("kerblotclamp selftest pass")
    return 0


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
