# nsw-2026-12-02-b = nsw-2026-12-02 + the kerbmain v18 (derive a6d876b) LiDAR main-road kerb sides in the A2 boxes (Sydney CBD, North Sydney); card M-V18
# python3 build.py <a2a.geojson> ['{"kerbmain id":"why"}' guard fails]   writes the version file, a2-ids.json, a2-spots.json, left-out list
import gzip,json,sys,os
import numpy as np
from shapely.geometry import shape,box
from shapely.ops import unary_union
from pyproj import Transformer
T=Transformer.from_crs(7844,7856,always_xy=True)
B='/mnt/project-files/derived-layers/kerbs/'; V=B+'nsw-2026-12-02-b/'; os.makedirs(V,exist_ok=True)
h=json.load(gzip.open(B+'nsw-2026-12-02/kerbs-nsw.geojson.gz'))
rows=[l.split(',') for l in open(B+'ship-nsw/top60.md') if l[:1].isdigit()]
b0=[(r[1].title(),box(*map(float,r[5:9]))) for r in rows]; pad=0.013
b1=[(r[1].title(),box(float(r[5])-pad,float(r[6])-pad,float(r[7])+pad,float(r[8])+pad)) for r in rows]
U=unary_union([b for _,b in b1])
def mga_len(g):
    c=np.array(g.coords); x,y=T.transform(c[:,0],c[:,1]); return float(np.hypot(np.diff(x),np.diff(y)).sum())
def areas(g):
    a=[n for n,b in b0 if g.intersects(b)] or [n for n,b in b1 if g.intersects(b)]
    return ', '.join(dict.fromkeys(a))
guardfail=json.loads(sys.argv[2]) if len(sys.argv)>2 else {}
base=h['features']; n0=len(base); outbox=[]; gf=[]; add=[]
for f in json.load(open(sys.argv[1]))['features']:
    g=shape(f['geometry']); kid=f['properties']['id']; L=round(mga_len(g),1)
    if not U.contains(g): outbox.append((kid,L)); continue
    if kid in guardfail: gf.append((kid,L,guardfail[kid])); continue
    assert abs(L-f['properties']['len'])<=0.101,(kid,L,f['properties']['len'])
    assert f['properties']['road'] in ('main','median') and f['geometry']['type']=='LineString'
    road=f['properties']['road']
    if road=='median': road='main'   # lead decision 2 Dec (M-V18): kerb faces of main-road medians publish as road "main"; kerbs-check ROADS unchanged
    add.append((kid,{'type':'Feature','properties':{'road':road,'kerbmain_road':f['properties']['road'],'source':'model','length_m':L,'areas':areas(g)},'geometry':{'type':'LineString','coordinates':f['geometry']['coordinates']}}))
ids={}; spots=[]; med=[]
for i,(kid,f) in enumerate(add):
    ids[str(n0+i)]=kid
    if f['properties'].pop('kerbmain_road')=='median': med.append(n0+i)
    base.append(f)
    g=shape(f['geometry']); p=g.interpolate(0.5,normalized=True)
    spots.append({'index':n0+i,'kerbmain':kid,'road':f['properties']['road'],'kerbmain_road':'median' if n0+i in med else f['properties']['road'],'lon':round(p.x,7),'lat':round(p.y,7),'length_m':f['properties']['length_m'],'areas':f['properties']['areas']})
h['features']=base
with gzip.open(V+'kerbs-nsw.geojson.gz','wt') as o: json.dump(h,o)
json.dump(ids,open(V+'a2-ids.json','w'),indent=0); json.dump(spots,open(V+'a2-spots.json','w'),indent=0)
json.dump({'out_of_box':outbox,'guard_fail':gf},open('/tmp/w/b-leftout.json','w'))
print('median -> main',med); print('base',n0,'added',len(add),round(sum(f['properties']['length_m'] for _,f in add)/1000,3),'km; outbox',outbox,'; guard',gf,'; final',len(base))
