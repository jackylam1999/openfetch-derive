"""Back-test: estimate a kerb from the lot line by the footpath width measured on a real kerb of the same street
(Jacky 28 Nov 2026, thread "Back-test estimated kerbs from lot lines"). Read only: council kerbs are the truth, nothing is made or
published. Lots and roads must be the multiCRS (GDA2020) inputs (.notes/kerb-top10/datum/inputs-*.tgz, P-0244); council kerbs come
already converted through kerbtruth.py (registry datum, P-0254); a datum check below still measures them against the lots.

    python3 lotest.py stations <lots_dir> <roads_dir> <official-*.json ...> <out_stations.json>
    python3 lotest.py score <stations.json> <out_report.json>
    python3 lotest.py --selftest

Stations: every 5 m along each road centreline (hierarchy 2-7, roadontype 1), not within 20 m of a junction or 30 m of a dead end.
From each station a ray goes out each side (40 m): d_lot = first lot boundary, d_kerb = outermost council kerb before the lot line
(medians skipped), a station is dropped when another centreline is crossed first. Width w = d_lot - d_kerb.
Score: hide a whole block side (one segment, one side), estimate it from a reference width of a real kerb on the same street, and
compare with the hidden council kerb. References: OPP = opposite side, same block; NB = same side of the next block of the same
street (same road name id AND joined centrelines, P-0253); ST = every other block side of the same joined street.
Estimates: E1 follows the lot line (d_lot - w_ref per station); E2 straight (block median d_lot - w_ref, a constant offset).
Keep rule (Fable): reference 8+ stations (40 m) with p90-p10 spread <= 0.5 m, and the block's own lot line spread <= 0.5 m (E1 only
needs the reference rule). Errors in metres, length = 5 m per station.
"""
import glob, json, math, os, sys
from collections import defaultdict

STEP, JUNC, DEAD, RAY = 5.0, 20.0, 30.0, 40.0


def load_lots(d):
    from shapely.geometry import shape
    seen, out = set(), []
    for fn in sorted(glob.glob(os.path.join(d, '*.json'))):
        for f in json.load(open(fn))['features']:
            k = (f.get('properties') or {}).get('OBJECTID') or f.get('id')
            if k is None:
                k = json.dumps(f.get('geometry'))[:200]
            if k in seen or not f.get('geometry'):
                continue
            seen.add(k); g = shape(f['geometry'])
            if not g.is_empty:
                out.append(g.boundary)
    return out


def load_roads(d):
    from shapely.geometry import shape
    seen, out = set(), []
    for fn in sorted(glob.glob(os.path.join(d, '*.json'))):
        for f in json.load(open(fn))['features']:
            p = f.get('properties') or {}
            k = p.get('OBJECTID')
            if k is None:
                k = json.dumps(f.get('geometry'))[:200]
            if k in seen or not f.get('geometry'):
                continue
            seen.add(k)
            g = shape(f['geometry'])
            for ln in (g.geoms if g.geom_type == 'MultiLineString' else [g]):
                out.append(dict(id=k, part=len([r for r in out if r['id'] == k]) if g.geom_type == 'MultiLineString' else 0,
                                fh=p.get('functionhierarchy'), rt=p.get('roadontype'), name=p.get('roadnameoid'), g=ln))
    return out


def load_truth(files):
    from pyproj import Transformer
    from shapely.geometry import LineString
    t = Transformer.from_crs(4326, 7856, always_xy=True).transform   # files hold GDA2020 lon/lat written by kerbtruth (null transform)
    out = []
    for fn in files:
        for f in json.load(open(fn))['features']:
            g = f['geometry']
            for cs in ([g['coordinates']] if g['type'] == 'LineString' else g['coordinates']):
                if len(cs) >= 2:
                    out.append(LineString([t(x, y) for x, y in cs]))
    return out


def node_key(p):
    return (round(p[0] * 2) / 2, round(p[1] * 2) / 2)    # 0.5 m snap


def first_hits(ray, tree, geoms):
    """Distances along ray (from its start) of every crossing with the indexed geometries."""
    from shapely.geometry import Point
    o = Point(ray.coords[0]); ds = []
    for i in tree.query(ray):
        x = ray.intersection(geoms[i])
        if x.is_empty:
            continue
        for q in getattr(x, 'geoms', [x]):
            if q.geom_type == 'Point':
                ds.append(o.distance(q))
            else:
                ds += [o.distance(type(o)(c)) for c in q.coords]
    return sorted(ds)


def stations(lots_dir, roads_dir, truth_files):
    from shapely.geometry import LineString
    from shapely.strtree import STRtree
    lots, roads, truth = load_lots(lots_dir), load_roads(roads_dir), load_truth(truth_files)
    T = STRtree(truth); L = STRtree(lots)
    from shapely.ops import unary_union
    tarea = unary_union([t.buffer(60) for t in truth])
    allc = [r['g'] for r in roads]; C = STRtree(allc)
    deg = defaultdict(int)
    for r in roads:
        cs = list(r['g'].coords); deg[node_key(cs[0])] += 1; deg[node_key(cs[-1])] += 1
    out = []
    for ri, r in enumerate(roads):
        if r['rt'] != 1 or r['fh'] not in (2, 3, 4, 5, 6, 7) or not r['g'].intersects(tarea):
            continue
        g = r['g']; cs = list(g.coords); n = g.length
        cut = [JUNC if deg[node_key(cs[0])] >= 2 else DEAD, JUNC if deg[node_key(cs[-1])] >= 2 else DEAD]
        s = cut[0]
        while s <= n - cut[1]:
            p = g.interpolate(s); a = g.interpolate(max(0, s - 2)); b = g.interpolate(min(n, s + 2))
            dx, dy = b.x - a.x, b.y - a.y; m = math.hypot(dx, dy)
            if m < 1e-6:
                s += STEP; continue
            nx, ny = -dy / m, dx / m     # left normal
            for side in (1, -1):
                ray = LineString([(p.x, p.y), (p.x + side * nx * RAY, p.y + side * ny * RAY)])
                lh = first_hits(ray, L, lots)
                if not lh:
                    continue
                dl = lh[0]
                ch = [d for d in first_hits(ray, C, allc) if d > 0.5]
                if ch and ch[0] < dl:
                    continue
                kh = [d for d in first_hits(ray, T, truth) if d <= dl + 0.3]
                out.append(dict(seg=ri, id=r['id'], name=r['name'], fh=r['fh'], side=side, s=round(s, 1), x=round(p.x, 2), y=round(p.y, 2),
                                bx=round(dx / m, 4), by=round(dy / m, 4), dl=round(dl, 3), dk=round(kh[-1], 3) if kh else None,
                                nk=len(kh)))
            s += STEP
    segs = {ri: dict(id=r['id'], name=r['name'], a=node_key(r['g'].coords[0]), b=node_key(r['g'].coords[-1]),
                     da=list(dirn(r['g'], 0)), db=list(dirn(r['g'], 1))) for ri, r in enumerate(roads)}
    return dict(stations=out, segs={str(k): dict(v, a=list(v['a']), b=list(v['b'])) for k, v in segs.items()})


def dirn(g, end):
    """Unit direction of travel (start to end) at the start (end=0) or the end (end=1)."""
    n = g.length
    a, b = (g.interpolate(0), g.interpolate(min(n, 3))) if end == 0 else (g.interpolate(max(0, n - 3)), g.interpolate(n))
    dx, dy = b.x - a.x, b.y - a.y; m = math.hypot(dx, dy) or 1
    return dx / m, dy / m


def pct(v, q):
    v = sorted(v); return v[min(len(v) - 1, int(q * (len(v) - 1) + 0.5))] if v else None


def street_parts(segs):
    """Joined streets: same road name id AND centrelines sharing a node (P-0253)."""
    par = {k: k for k in segs}
    def f(k):
        while par[k] != k:
            par[k] = par[par[k]]; k = par[k]
        return k
    bynode = defaultdict(list)
    for k, s in segs.items():
        if s['name']:
            bynode[(tuple(s['a']), s['name'])].append(k); bynode[(tuple(s['b']), s['name'])].append(k)
    for ks in bynode.values():
        for k in ks[1:]:
            par[f(k)] = f(ks[0])
    return {k: f(k) for k in segs}


def neighbour_sides(segs):
    """(seg, side) -> [(seg2, side2)] same side of the next block of the same joined street (straight on within 40 deg)."""
    out = defaultdict(list); bynode = defaultdict(list)
    for k, s in segs.items():
        if s['name']:
            bynode[(tuple(s['a']), s['name'])].append((k, 'a')); bynode[(tuple(s['b']), s['name'])].append((k, 'b'))
    for ends in bynode.values():
        for k1, e1 in ends:
            for k2, e2 in ends:
                if k1 == k2:
                    continue
                s1, s2 = segs[k1], segs[k2]
                # travel direction through the node: arriving along k1, leaving along k2
                d1 = s1['db'] if e1 == 'b' else [-c for c in s1['da']]
                d2 = s2['da'] if e2 == 'a' else [-c for c in s2['db']]
                if d1[0] * d2[0] + d1[1] * d2[1] < math.cos(math.radians(40)):
                    continue
                # left of travel on k1 is side +1 when k1 is walked forwards (arrive at b), else -1; same for k2 (leave from a)
                f1 = 1 if e1 == 'b' else -1; f2 = 1 if e2 == 'a' else -1
                for side in (1, -1):
                    out[(k1, side)].append((k2, side * f1 * f2))
    return out


def score(data):
    st, segs = data['stations'], data['segs']
    bs = defaultdict(list)
    for q in st:
        bs[(str(q['seg']), q['side'])].append(q)
    good = {k: [q for q in v if q['dk'] is not None and q['dk'] >= 2.0] for k, v in bs.items()}
    part = street_parts(segs); nbr = neighbour_sides(segs)
    bystreet = defaultdict(list)
    for k in good:
        bystreet[part[k[0]]].append(k)
    rep = {'datum': datum_check(st)}
    # tune on Parramatta + Canterbury-Bankstown (x < 330 km), hold out Woollahra + Northern Beaches
    for nm, only in (('tune', lambda q: q['x'] < 330000), ('holdout', lambda q: q['x'] >= 330000)):
        for ref in ('NB', 'NB+OPP'):
            for mint in (4, 8):
                rep['%s-%s-E2-keep-min%dm' % (nm, ref, mint * STEP)] = run(good, bs, part, nbr, bystreet, ref, 'E2', True, mint, only)
    for ref in ('OPP', 'NB', 'ST'):
        for est in ('E1', 'E2'):
            for keep in (False, True):
                rep['%s-%s-%s' % (ref, est, 'keep' if keep else 'all')] = run(good, bs, part, nbr, bystreet, ref, est, keep)
    return rep


def refs_for(k, ref, good, nbr, bystreet, part):
    if ref == 'OPP':
        return [(k[0], -k[1])]
    if ref == 'NB':
        return sorted(set(nbr.get(k, [])))
    return [j for j in bystreet[part[k[0]]] if j != k]


def run(good, bs, part, nbr, bystreet, ref, est, keep, mint=4, only=None):
    errs, blocks, funnel = [], [], defaultdict(int)
    for k, tgt in good.items():
        if only and not (tgt and only(tgt[0])):
            continue
        if len(tgt) < mint:
            funnel['target under %d m' % (mint * STEP)] += 1; continue
        if ref == 'NB+OPP':     # both a next-block kerb and the opposite kerb, agreeing within 0.5 m
            w1 = [q['dl'] - q['dk'] for j in sorted(set(nbr.get(k, []))) for q in good.get(j, [])]
            w2 = [q['dl'] - q['dk'] for q in good.get((k[0], -k[1]), [])]
            if len(w1) < 8 or len(w2) < 8 or abs(pct(w1, 0.5) - pct(w2, 0.5)) > 0.5:
                funnel['next block and opposite side disagree or missing'] += 1; continue
            w = w1
        else:
            w = [q['dl'] - q['dk'] for j in refs_for(k, ref, good, nbr, bystreet, part) for q in good.get(j, [])]
        if len(w) < (8 if keep else 1):
            funnel['no reference kerb'] += 1; continue
        wr = pct(w, 0.5); spread = pct(w, 0.9) - pct(w, 0.1)
        own = [q['dl'] for q in bs[k]]; ospread = pct(own, 0.9) - pct(own, 0.1)
        if keep and spread > 0.5:
            funnel['reference spread over 0.5 m'] += 1; continue
        if keep and est == 'E2' and ospread > 0.5:
            funnel['own lot line spread over 0.5 m'] += 1; continue
        funnel['estimated'] += 1
        base = pct(own, 0.5)
        e = [((q['dl'] if est == 'E1' else base) - wr) - q['dk'] for q in tgt]
        errs += e
        blocks.append(dict(k=list(k), n=len(e), wr=round(wr, 2), spread=round(spread, 2), worst=round(max(e, key=abs), 2),
                           x=tgt[len(tgt) // 2]['x'], y=tgt[len(tgt) // 2]['y'], fh=tgt[0]['fh']))
    a = [abs(x) for x in errs]; n = len(a) or 1
    return dict(funnel=dict(funnel), km=round(len(a) * STEP / 1000, 2),
                within_05=round(sum(x <= 0.5 for x in a) / n * 100, 1), within_1=round(sum(x <= 1 for x in a) / n * 100, 1),
                within_3=round(sum(x <= 3 for x in a) / n * 100, 1), over_3_m=round(sum(x > 3 for x in a) * STEP),
                median=round(pct(a, 0.5) or 0, 2), p90=round(pct(a, 0.9) or 0, 2),
                blocks=len(blocks), blocks_any_over_3=sum(abs(b['worst']) > 3 for b in blocks),
                blocks_any_over_1=sum(abs(b['worst']) > 1 for b in blocks), worst=sorted(blocks, key=lambda b: -abs(b['worst']))[:15])


def datum_check(st):
    """A datum slip between council kerbs and lots shows as one compass side's width larger than the opposite side's: kerbs moved
    north by d give north_minus_south = -2d (east likewise). Reported per council box, never pooled (a slip in one would hide)."""
    out = {}
    for c in sorted({council(q['x'], q['y']) for q in st}):
        out[c] = datum_one([q for q in st if council(q['x'], q['y']) == c])
    return out


def council(x, y):
    X, Y = x // 1000, y // 1000
    if Y <= 6244 and X <= 324:
        return 'Canterbury-Bankstown'
    if Y >= 6257 and X >= 336:
        return 'Northern Beaches'
    if Y <= 6250 and X >= 335:
        return 'Woollahra'
    return 'Parramatta'


def datum_one(st):
    out = {}
    for name, ax in (('north_minus_south (E-W streets)', 1), ('east_minus_west (N-S streets)', 0)):
        pairs = defaultdict(dict)
        for q in st:
            if q['dk'] is None or q['dk'] < 2:
                continue
            bx, by = q['bx'], q['by']
            if (ax == 1 and abs(by) > math.sin(math.radians(20))) or (ax == 0 and abs(bx) > math.sin(math.radians(20))):
                continue
            nrm = (-by * q['side'], bx * q['side'])     # outward normal
            pairs[(q['seg'], q['s'])][nrm[ax] > 0] = q['dl'] - q['dk']
        d = [v[True] - v[False] for v in pairs.values() if len(v) == 2]
        out[name] = dict(n=len(d), median=round(pct(d, 0.5) or 0, 2), mean=round(sum(d) / (len(d) or 1), 2))
    return out


def selftest():
    from shapely.geometry import LineString, Polygon
    import tempfile
    # a straight E-W street y=0, lots from y=+10 / y=-10, kerbs at +-6.5 (footpath 3.5 m); a second block continues east
    tmp = tempfile.mkdtemp()
    os.makedirs(tmp + '/lots'); os.makedirs(tmp + '/roads')
    lots = [Polygon([(x, 10), (x + 20, 10), (x + 20, 40), (x, 40)]) for x in range(0, 400, 20)] + \
           [Polygon([(x, -10), (x + 20, -10), (x + 20, -40), (x, -40)]) for x in range(0, 400, 20)]
    json.dump({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'OBJECTID': i}, 'geometry': p.__geo_interface__}
                                                         for i, p in enumerate(lots)]}, open(tmp + '/lots/a.json', 'w'))
    rd = [LineString([(0, 0), (200, 0)]), LineString([(200, 0), (400, 0)]), LineString([(200, 0), (200, -9)])]
    json.dump({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': dict(OBJECTID=i + 1, functionhierarchy=6, roadontype=1,
              roadnameoid=7 if i < 2 else 8), 'geometry': g.__geo_interface__} for i, g in enumerate(rd)]}, open(tmp + '/roads/a.json', 'w'))
    from pyproj import Transformer
    back = Transformer.from_crs(7856, 4326, always_xy=True).transform
    X0, Y0 = 320000, 6250000
    def ll(cs):
        return [list(back(X0 + x, Y0 + y)) for x, y in cs]
    # shift the synthetic world to a real MGA spot so the lon/lat round trip is exercised
    for fn in (tmp + '/lots/a.json', tmp + '/roads/a.json'):
        d = json.load(open(fn))
        for f in d['features']:
            g = f['geometry']
            if g['type'] == 'Polygon':
                g['coordinates'] = [[[X0 + x, Y0 + y] for x, y in r] for r in g['coordinates']]
            else:
                g['coordinates'] = [[X0 + x, Y0 + y] for x, y in g['coordinates']]
        json.dump(d, open(fn, 'w'))
    kerbs = [ll([(0, 6.5), (400, 6.5)]), ll([(0, -6.5), (400, -6.5)]), ll([(0, 1.0), (400, 1.0)])]   # last one = a median, must be skipped
    json.dump({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': c}} for c in kerbs]},
              open(tmp + '/off.json', 'w'))
    d = stations(tmp + '/lots', tmp + '/roads', [tmp + '/off.json'])
    q = [s for s in d['stations'] if s['dk'] is not None]
    assert q and all(abs(s['dk'] - 6.5) < 0.02 and abs(s['dl'] - 10) < 0.02 for s in q), q[:3]
    r = score(d)
    for k in ('OPP-E1-all', 'NB-E1-keep', 'ST-E2-keep'):
        assert r[k]['km'] > 0 and r[k]['within_05'] == 100.0, (k, r[k])
    assert all(abs(v['north_minus_south (E-W streets)']['median']) < 0.05 for v in r['datum'].values()), r['datum']
    nb = neighbour_sides(d['segs'])
    assert ('1', 1) in nb and ('0', 1) in nb[('1', 1)] or ('1', 1) in nb[('0', 1)], dict(nb)
    print('lotest selftest ok')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['--selftest']:
        selftest()
    elif a[:1] == ['stations']:
        json.dump(stations(a[1], a[2], a[3:-1]), open(a[-1], 'w'))
    elif a[:1] == ['score']:
        r = score(json.load(open(a[1])))
        json.dump(r, open(a[2], 'w'), indent=1)
        print(json.dumps(r['datum']))
        for k, v in r.items():
            if k != 'datum':
                print(k, {x: v[x] for x in ('km', 'within_05', 'within_1', 'within_3', 'over_3_m', 'median', 'p90', 'blocks', 'blocks_any_over_3')})
    else:
        print(__doc__)
