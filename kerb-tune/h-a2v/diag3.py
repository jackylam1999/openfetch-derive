"""diag.py <a2a.geojson> <out.jpg> spot,lineid,x,y ... : imagery crop (centrelines blue, lot boundaries cyan, judged line magenta,
cross-section white) + LiDAR profile along the section (line red, lot boundary cyan, centreline blue) per spot, one sheet"""
import os, json, sys, io, urllib.request, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw, kerbstate as ks
from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree
from pyproj import Transformer
from PIL import Image, ImageDraw
T = Transformer.from_crs(7844, 7856, always_xy=True).transform; INV = Transformer.from_crs(7856, 3857, always_xy=True); ORG = 20037508.342789244
C = {}
def tile(z, tx, ty):
    k = (z, tx, ty)
    if k in C: return C[k]
    t = None
    for _ in range(3):
        try: t = np.asarray(Image.open(io.BytesIO(urllib.request.urlopen(f"https://maps.six.nsw.gov.au/arcgis/rest/services/public/NSW_Imagery/MapServer/tile/{z}/{ty}/{tx}", timeout=30).read())).convert('RGB')); break
        except Exception: pass
    if t is None: t = np.full((256, 256, 3), 128, np.uint8)
    C[k] = t; return t
def crop(cx, cy, S, PX, Z=20):
    res = 2 * ORG / 256 / 2 ** Z; xs = cx - S / 2 + (np.arange(PX) + .5) * S / PX; ys = cy + S / 2 - (np.arange(PX) + .5) * S / PX
    X, Y = np.meshgrid(xs, ys); mx, my = INV.transform(X, Y); c = ((mx + ORG) / res).astype(int); r = ((ORG - my) / res).astype(int); o = np.zeros((PX, PX, 3), np.uint8)
    for tx in range(c.min() // 256, c.max() // 256 + 1):
        for ty in range(r.min() // 256, r.max() // 256 + 1):
            t = tile(Z, tx, ty); m = (c // 256 == tx) & (r // 256 == ty); o[m] = t[r[m] % 256, c[m] % 256]
    return Image.fromarray(o)
A = [f for fn in sys.argv[1].split(":") for f in json.load(open(fn))["features"]]; LN = {f['properties']['id']: LineString([T(*c) for c in f['geometry']['coordinates']]) for f in A}
spots = [a.split(',') for a in sys.argv[3:]]
xs = [float(s[2]) for s in spots]; ys = [float(s[3]) for s in spots]; bb = (min(xs) - 300, min(ys) - 300, max(xs) + 300, max(ys) + 300)
roads = [(p, g) for p, g in km.read_any('/tmp/w/fix/in/in/roads', bb) if int(p.get('roadontype') or 1) == 1 and int(p.get('functionhierarchy') or 9) <= 9]
RG = [q for p, g in roads for q in ks.parts(g)]; RT = STRtree(RG)
lots = [g for p, g in km.read_any('/tmp/w/fix/in/in/lots', bb)]; LB = [q for g in lots for q in ks.parts(g.boundary)]; LBT = STRtree(LB)
PH = int(os.environ.get("PH", 220)); G = kerbpcw.Ground('/tmp/w/ws/g'); S, PX = float(os.environ.get("S", 50)), int(os.environ.get("PX", 500)); tiles = []
for name, lid, x, y in spots:
    x, y = float(x), float(y); L = LN[lid]; s = L.project(Point(x, y)); P = np.array(L.interpolate(s).coords[0])
    a = np.array(L.interpolate(max(s - 1, 0)).coords[0]); b = np.array(L.interpolate(min(s + 1, L.length)).coords[0]); tl = km.unit(b - a); n = np.array([-tl[1], tl[0]])
    im = crop(P[0], P[1], S, PX); d = ImageDraw.Draw(im); B = box(P[0] - S / 2, P[1] - S / 2, P[0] + S / 2, P[1] + S / 2)
    Q = lambda u, v: ((u - P[0] + S / 2) * PX / S, (P[1] + S / 2 - v) * PX / S)
    for k in LBT.query(B): d.line([Q(*c[:2]) for c in LB[k].coords], fill=(0, 255, 255), width=1)
    for k in RT.query(B): d.line([Q(*c[:2]) for c in RG[k].coords], fill=(60, 120, 255), width=2)
    for k, g in LN.items():
        if g.intersects(B): d.line([Q(*c) for c in g.coords], fill=(255, 0, 255) if k == lid else (255, 230, 0), width=4 if k == lid else 2)
    tt = np.arange(-20, 20.01, 0.25); d.line([Q(*(P + n * -20)), Q(*(P + n * 20))], fill=(255, 255, 255), width=1)
    d.text((5, 5), f"{name} {lid}", fill=(255, 255, 255))
    H = G.height(P[0] + n[0] * tt, P[1] + n[1] * tt); pr = Image.new('RGB', (PX, PH), (20, 20, 20)); dp = ImageDraw.Draw(pr)
    ok = np.isfinite(H); lo = np.nanpercentile(H, 5) if ok.any() else 0; hi = lo + 1.0
    X = lambda t: (t + 20) * PX / 40; Yv = lambda h: PH - 20 - (h - lo) / (hi - lo) * (PH - 40)
    for t in range(-20, 21, 5): dp.line([(X(t), 0), (X(t), PH)], fill=(60, 60, 60)); dp.text((X(t) + 2, PH - 15), str(t), fill=(150, 150, 150))
    ray = LineString([P - n * 20, P + n * 20])
    for k in LBT.query(ray):
        for g in ks.parts(LB[k].intersection(ray)):
            if g.geom_type == 'Point' and not g.is_empty: t = (np.array(g.coords[0][:2]) - P) @ n; dp.line([(X(t), 0), (X(t), PH - 20)], fill=(0, 200, 200))
    for k in RT.query(ray):
        for g in ks.parts(RG[k].intersection(ray)):
            if g.geom_type == 'Point' and not g.is_empty: t = (np.array(g.coords[0][:2]) - P) @ n; dp.line([(X(t), 0), (X(t), PH - 20)], fill=(60, 120, 255), width=2)
    dp.line([(X(0), 0), (X(0), PH - 20)], fill=(255, 0, 255), width=2)
    for i in range(len(tt) - 1):
        if ok[i] and ok[i + 1]: dp.line([(X(tt[i]), Yv(H[i])), (X(tt[i + 1]), Yv(H[i + 1]))], fill=(255, 255, 255), width=2)
        elif ok[i]: dp.point((X(tt[i]), Yv(H[i])), fill=(255, 255, 255))
    dp.text((5, 5), f"+n = left of line dir; 1.0 m tall; lo {lo:.2f}", fill=(200, 200, 200))
    # LiDAR step map: per 0.25 m pixel, height range over a 0.75 m window (0 black .. 0.25 m white); nan dark red
    g = np.arange(PX) + 0.5; gx = P[0] - S / 2 + g * S / PX; gy = P[1] + S / 2 - g * S / PX; GX, GY = np.meshgrid(gx, gy); Hm = G.height(GX, GY)
    w = 3; pad = np.pad(Hm, w, constant_values=np.nan); st = np.stack([pad[w + i:w + i + PX, w + j:w + j + PX] for i in range(-w, w + 1, w) for j in range(-w, w + 1, w)])
    rng = np.nanmax(st, 0) - np.nanmin(st, 0); v = np.clip(np.nan_to_num(rng, nan=0) / 0.25, 0, 1) * 255
    rgb = np.stack([v, v, v], -1).astype(np.uint8); rgb[~np.isfinite(Hm)] = (70, 0, 0); sm = Image.fromarray(rgb); ds = ImageDraw.Draw(sm)
    for k in LBT.query(B): ds.line([Q(*c[:2]) for c in LB[k].coords], fill=(0, 255, 255), width=1)
    for k in RT.query(B): ds.line([Q(*c[:2]) for c in RG[k].coords], fill=(60, 120, 255), width=1)
    for k, g_ in LN.items():
        if g_.intersects(B): ds.line([Q(*c) for c in g_.coords], fill=(255, 0, 255) if k == lid else (255, 230, 0), width=1)
    t2 = Image.new('RGB', (2 * PX, PX + PH)); t2.paste(im, (0, 0)); t2.paste(sm, (PX, 0)); t2.paste(pr, (0, PX)); tiles.append(t2)
cols = min(2, len(tiles)); rows = (len(tiles) + cols - 1) // cols; sh = Image.new('RGB', (cols * 2 * PX, rows * (PX + PH)), (0, 0, 0))
for i, t in enumerate(tiles): sh.paste(t, ((i % cols) * 2 * PX, (i // cols) * (PX + PH)))
sh.save(sys.argv[2], quality=85); print('ok', len(tiles))
