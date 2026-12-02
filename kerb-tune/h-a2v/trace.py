"""trace.py <out.json> [x0,y0,x1,y1]: run kerbmain on the A2 boxes with logging of side pieces (with per-station e), jogs, extends, end-rule steps"""
import json, sys, os, numpy as np
sys.path.insert(0, '/tmp/w/fix/derive/openfetch/tools/derive')
import kerbmain as km, kerbpcw
from shapely.geometry import LineString, Polygon, box
os.chdir('/tmp/w/ws')
LOG = {'pieces': [], 'joins': [], 'ext': [], 'median': []}
W = tuple(float(v) for v in sys.argv[2].split(',')) if len(sys.argv) > 2 else None
inW = lambda P: W is None or LineString(P).intersects(box(*W))
o_sp = km.Main.side_pieces
def sp(self, s, C, N, e, sg, existing, ET, **kw):
    out = o_sp(self, s, C, N, e, sg, existing, ET, **kw)
    for st, P in out:
        if inW(P):
            idx = np.searchsorted(s, st); LOG['pieces'].append(dict(tag=kw.get('tag', 'main'), sg=sg, s=[float(x) for x in st], e=[float(x) for x in e[idx]], P=[list(map(float, p)) for p in P]))
    return out
km.Main.side_pieces = sp
o_ext = km._extend
def ext(self, out, i, k):
    r = o_ext(self, out, i, k)
    if r is not None and inW(out[i]['P']): LOG['ext'].append(dict(end=list(map(float, out[i]['P'][k])), pts=[list(map(float, p)) for p in r]))
    return r
km.Main.extend = lambda self, out, i, k: ext(self, out, i, k)
o_join = km.Main.join
def join(self, acc):
    for m in acc:
        if m['road'] == 'median' and 'S' in m and inW(m['P']): LOG['median'].append(dict(P=[list(map(float, p)) for p in m['P']], sg=m['sg']))
    r = o_join(self, acc)
    LOG['joins'] = [dict(road=p['road'], P=[list(map(float, q)) for q in p['P']]) for p in self.pieces if p['road'] in ('join', 'nose', 'stub') and inW(p['P'])]
    return r
km.Main.join = join
a = ['/tmp/w/fix/trace-out.geojson', '--roads', '/tmp/w/fix/in/in/roads', '--ground', 'g', '--kerbs', '/mnt/project-files/derived-layers/kerbs/nsw-2026-12-02/kerbs-nsw.geojson.gz',
     '--box', '334000,6250000,336000,6252000', '--box', '332000,6252000,336000,6256000', '--tram', 'a2rail.json', '--buildings', 'a2bld.json', '--lots', '/tmp/w/fix/in/in/lots']
km.main(a); json.dump(LOG, open(sys.argv[1], 'w'))
