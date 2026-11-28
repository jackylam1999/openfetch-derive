"""Bridge and flyover deck tops measured from classified LiDAR (card SD2, trial 28 Nov 2026).

python3 decks.py NAME EPSG xmin ymin xmax ymax OUTDIR lines.geojson tiles.laz... [--cls 17] [--cell 1.0]

Deck points = the class given (ICSM class 17 "bridge deck"; older NSW surveys use 10). Per 1 m cell the points are split
into layers where heights jump more than 2 m (stacked decks), each layer's height = median of its points. Layers join into
one deck where neighbouring cells differ by under 0.6 m. Each deck: an open top surface (cell-centre mesh, only where
points exist: nothing filled, no underside) and its outline. Matched to the official bridge lines (most length inside).
Writes OUTDIR/decks.geojson (outlines + heights), OUTDIR/mesh-<n>.npz, OUTDIR/report.md. Heights and grid are the tiles'.
"""
import json, sys, os
import numpy as np
import laspy
import shapely
from scipy import ndimage
from shapely.geometry import shape, box, mapping
from shapely.ops import unary_union

GAP, DZ, MIN_AREA = 2.0, 0.6, 40.0
WIN, BUMP, EDGE = 7, 0.4, 2   # clutter: a cell over BUMP m above the median of its WIN x WIN cells, at least EDGE cells in from the deck edge


def clean(cells, zz):
    """Vehicles and gantries on the deck: interior cells standing over BUMP above the local median take that median.
    Edge cells (barriers, parapets) are kept as measured. Single empty cells with 6+ of 8 neighbours on the deck are filled
    with their neighbours' mean (sampling gaps, not missing deck). Returns cells, z, n_cleaned, n_filled."""
    a = np.array(cells); x0, y0 = a.min(0); W, H = a.max(0) - a.min(0) + 1
    g = np.full((W + 2 * WIN, H + 2 * WIN), np.nan); g[a[:, 0] - x0 + WIN, a[:, 1] - y0 + WIN] = zz
    occ = ~np.isnan(g)
    nb = ndimage.convolve(occ.astype(int), np.ones((3, 3), int), mode='constant') - occ
    fill = (~occ) & (nb >= 6)
    s = ndimage.convolve(np.nan_to_num(g), np.ones((3, 3)), mode='constant')
    g[fill] = s[fill] / nb[fill]
    occ = ~np.isnan(g)
    med = ndimage.generic_filter(g, np.nanmedian, size=WIN, mode='constant', cval=np.nan)
    inner = ndimage.binary_erosion(occ, np.ones((2 * EDGE + 1, 2 * EDGE + 1)))
    bump = inner & (g - med > BUMP)
    g[bump] = med[bump]
    ii, jj = np.nonzero(~np.isnan(g))
    return list(zip((ii - WIN + x0).tolist(), (jj - WIN + y0).tolist())), g[ii, jj], int(bump.sum()), int(fill.sum())


def args():
    a = sys.argv[1:]
    opt = {'--cls': '17', '--cell': '1.0', '--clip': '', '--need-line': '0', '--ground': ''}
    for k in list(opt):
        if k in a:
            i = a.index(k); opt[k] = a[i + 1]; del a[i:i + 2]
    name, epsg = a[0], int(a[1]); bb = tuple(map(float, a[2:6])); out, lines = a[6], a[7]; tiles = a[8:]
    cls = None if opt['--cls'] == 'any' else [int(c) for c in opt['--cls'].split(',')]
    return name, epsg, bb, out, lines, tiles, cls, float(opt['--cell']), opt['--clip'], float(opt['--need-line']), opt['--ground']


def read_points(tiles, bb, cls, clip=None):
    xs, ys, zs, counts, crs = [], [], [], {}, set()
    for t in tiles:
        with laspy.open(t) as f:
            h = f.header
            try: crs.add(str(h.parse_crs().to_epsg()))
            except Exception: crs.add('unknown')
            for ch in f.chunk_iterator(5_000_000):
                x, y = np.asarray(ch.x), np.asarray(ch.y)
                inb = (x >= bb[0]) & (x <= bb[2]) & (y >= bb[1]) & (y <= bb[3])
                c = np.asarray(ch.classification)[inb]
                u, n = np.unique(c, return_counts=True)
                for k, v in zip(u, n): counts[int(k)] = counts.get(int(k), 0) + int(v)
                m = np.ones(len(c), bool) if cls is None else np.isin(c, cls)
                if clip is not None: m &= shapely.contains_xy(clip, x[inb], y[inb])
                xs.append(x[inb][m]); ys.append(y[inb][m]); zs.append(np.asarray(ch.z)[inb][m])
    cat = lambda v: np.concatenate(v) if v else np.zeros(0)
    return cat(xs), cat(ys), cat(zs), counts, crs


def layers(x, y, z, bb, cell):
    """One node per (cell, height layer): returns ix, iy, zmed, npts."""
    ix = ((x - bb[0]) // cell).astype(np.int64); iy = ((y - bb[1]) // cell).astype(np.int64)
    order = np.lexsort((z, iy, ix)); ix, iy, z = ix[order], iy[order], z[order]
    key = ix * 10_000_000 + iy
    brk = np.r_[True, (key[1:] != key[:-1]) | (np.diff(z) > GAP)]
    gid = np.cumsum(brk) - 1
    n = np.bincount(gid)
    start = np.flatnonzero(brk)
    zmed = np.array([np.median(z[s:s + k]) for s, k in zip(start, n)])
    return ix[start], iy[start], zmed, n


def components(ix, iy, zmed):
    """Union-find over nodes: 8-neighbour cells with height difference under DZ."""
    parent = np.arange(len(ix))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    idx = {}
    for i, (a, b) in enumerate(zip(ix.tolist(), iy.tolist())): idx.setdefault((a, b), []).append(i)
    for (a, b), nodes in idx.items():
        for da, db in ((1, 0), (0, 1), (1, 1), (1, -1)):
            for j in idx.get((a + da, b + db), ()):
                for i in nodes:
                    if abs(zmed[i] - zmed[j]) < DZ:
                        ri, rj = find(i), find(j)
                        if ri != rj: parent[ri] = rj
    return np.array([find(i) for i in range(len(ix))])


def outline(cells, bb, cell):
    polys = [box(bb[0] + a * cell, bb[1] + b * cell, bb[0] + (a + 1) * cell, bb[1] + (b + 1) * cell) for a, b in cells]
    return unary_union(polys).simplify(cell * 0.5)


def mesh(cells, z, bb, cell):
    """Vertices at cell centres; a quad wherever 2x2 neighbouring cells all hold this deck (no fill beyond)."""
    pos = {c: i for i, c in enumerate(cells)}
    v = np.array([[bb[0] + (a + .5) * cell, bb[1] + (b + .5) * cell, zz] for (a, b), zz in zip(cells, z)])
    q = []
    for (a, b), i in pos.items():
        j, k, l = pos.get((a + 1, b)), pos.get((a + 1, b + 1)), pos.get((a, b + 1))
        if j is not None and k is not None and l is not None: q.append((i, j, k, l))
    return v, np.array(q, dtype=np.int64).reshape(-1, 4)


def ground_sampler(path, epsg):
    import rasterio
    from pyproj import Transformer
    r = rasterio.open(path); a = r.read(1).astype(float); t = Transformer.from_crs(epsg, r.crs.to_epsg(), always_xy=True)
    if r.nodata is not None: a[a == r.nodata] = np.nan
    def z(x, y):
        lx, ly = t.transform(x, y); row, col = rasterio.transform.rowcol(r.transform, lx, ly)
        row, col = np.clip(row, 0, a.shape[0] - 1), np.clip(col, 0, a.shape[1] - 1)
        return a[row, col]
    return z


def main():
    name, epsg, bb, out, lines_path, tiles, cls, cell, clip_path, need, ground = args()
    gz = ground_sampler(ground, epsg) if ground else None
    dropped = []
    os.makedirs(out, exist_ok=True)
    clip = None
    if clip_path:   # deck area given by official bridge outlines (sources with no deck class): points outside are not read
        clip = unary_union([shape(f['geometry']) for f in json.load(open(clip_path))['features']]); shapely.prepare(clip)
    x, y, z, counts, crs = read_points(tiles, bb, cls, clip)
    rep = [f'# Decks {name}', '', f'Box {list(bb)} EPSG {epsg}; tiles {len(tiles)}; tile CRS {sorted(crs)}; deck class {cls if cls is not None else 'all points'}{' inside ' + os.path.basename(clip_path) if clip_path else ''}; cell {cell} m.',
           f'Classes in box: {dict(sorted(counts.items()))}', f'Deck points: {len(x)}', '']
    lines = [f for f in json.load(open(lines_path))['features'] if f['geometry']]
    inbox = box(*bb)
    for f in lines: f['_g'] = shape(f['geometry']).intersection(inbox)
    lines = [f for f in lines if f['_g'].length > 0]
    feats = []
    if len(x):
        ix, iy, zmed, npts = layers(x, y, z, bb, cell)
        comp = components(ix, iy, zmed)
        k = 0
        for r in np.unique(comp):
            m = comp == r
            if m.sum() * cell * cell < MIN_AREA: continue
            cells, zz, nclean, nfill = clean(list(zip(ix[m].tolist(), iy[m].tolist())), zmed[m])
            poly = outline(cells, bb, cell)
            v, q = mesh(cells, zz, bb, cell)
            np.savez_compressed(os.path.join(out, f'mesh-{k}.npz'), v=v, q=q)
            hit = sorted(((f['_g'].intersection(poly.buffer(2)).length, f) for f in lines), key=lambda t: -t[0])
            if need and (not hit or hit[0][0] < need): continue
            if gz is not None:   # with --ground (sources with no ground class): a piece lying on the ground or water is not a deck
                c = np.array(cells, float) * cell + np.array(bb[:2]) + cell / 2
                hag = float(np.nanmedian(zz - gz(c[:, 0], c[:, 1])))
                if hag < 1.5: dropped.append((round(poly.area), round(float(np.median(zz)), 2), round(hag, 2))); continue   # with --need-line: a piece no bridge line runs along (pylon, gantry) is left out
            best = hit[0][1]['properties'] if hit and hit[0][0] > 5 else None
            nm = (best.get('structure_name') or ' '.join(filter(None, [best.get('roadnamebase') or best.get('ezi_road_name_label'), best.get('roadnametype')])) or 'Bridge, unnamed') if best is not None else 'Bridge, no official bridge line'
            best = best or {}
            holes = sum(len(p.interiors) for p in getattr(poly, 'geoms', [poly]))
            feats.append({'type': 'Feature', 'geometry': mapping(poly), 'properties': {
                'deck': k, 'name': nm, 'relevance': best.get('relevance'), 'area_m2': round(poly.area),
                'z_min': round(float(zz.min()), 2), 'z_median': round(float(np.median(zz)), 2), 'z_max': round(float(zz.max()), 2),
                'cells': len(cells), 'points': int(npts[m].sum()), 'holes': holes, 'cleaned': nclean, 'filled': nfill, 'mesh': f'mesh-{k}.npz'}})
            k += 1
    allp = unary_union([shape(f['geometry']) for f in feats]).buffer(2) if feats else None
    miss = [f for f in lines if allp is None or f['_g'].difference(allp).length > 10]
    json.dump({'type': 'FeatureCollection', 'crs': {'type': 'name', 'properties': {'name': f'EPSG:{epsg}'}}, 'features': feats},
              open(os.path.join(out, 'decks.geojson'), 'w'))
    rep += ['| deck | name | area m2 | z min | z median | z max | holes | clutter cells levelled | gap cells filled |', '|---|---|---|---|---|---|---|---|---|']
    rep += [f"| {p['deck']} | {p['name']} | {p['area_m2']} | {p['z_min']} | {p['z_median']} | {p['z_max']} | {p['holes']} | {p['cleaned']} | {p['filled']} |" for p in (f['properties'] for f in feats)]
    if dropped: rep += ['', f'Left out as ground or water (median under 1.5 m above the ground model): {len(dropped)} pieces (area m2, RL, height above ground): {dropped}']
    rep += ['', f'Official bridge lines: {len(lines)}; with more than 10 m outside any measured deck: {len(miss)} (left open, not filled).']
    for f in miss:
        p = f['properties']; rep.append(f"- {p.get('structure_name') or p.get('ezi_road_name_label') or p.get('roadnamebase') or 'unnamed'}: {round(f['_g'].difference(allp).length if allp else f['_g'].length)} m uncovered")
    open(os.path.join(out, 'report.md'), 'w').write('\n'.join(rep) + '\n')
    print('\n'.join(rep[:8 + len(feats)]))


if __name__ == '__main__':
    main()
