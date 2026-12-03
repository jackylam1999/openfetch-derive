# nsw-2026-12-03 = nsw-2026-12-02-b + kerbs lead 7's LiDAR main-road kerb sides that passed the lean gate (kerbs lead 9, 3 Dec 2026):
# per-line verify (kerbverify 8d23561, bridge rule), disputed holds, whole-file gates (lean/l7-gates.json). Copy of nsw-1202b/build.py.
# python3 build.py <l7-pass.geojson>   writes the version file, new-ids.json, new-spots.json; left-out list to /tmp/w/b1203-leftout.json
import gzip,json,sys,os
import numpy as np
from shapely.geometry import shape,box
from shapely.ops import unary_union
from pyproj import Transformer
T=Transformer.from_crs(7844,7856,always_xy=True)
B='/mnt/project-files/derived-layers/kerbs/'; V=B+'nsw-2026-12-03/'; os.makedirs(V,exist_ok=True)
h=json.load(gzip.open(B+'nsw-2026-12-02-b/kerbs-nsw.geojson.gz'))
rows=[l.split(',') for l in open(B+'ship-nsw/top60.md') if l[:1].isdigit()]
b0=[(r[1].title(),box(*map(float,r[5:9]))) for r in rows]; pad=0.013
b1=[(r[1].title(),box(float(r[5])-pad,float(r[6])-pad,float(r[7])+pad,float(r[8])+pad)) for r in rows]
U=unary_union([b for _,b in b1])
def mga_len(g):
    c=np.array(g.coords); x,y=T.transform(c[:,0],c[:,1]); return float(np.hypot(np.diff(x),np.diff(y)).sum())
def areas(g):
    a=[n for n,b in b0 if g.intersects(b)] or [n for n,b in b1 if g.intersects(b)]
    return ', '.join(dict.fromkeys(a))
base=h['features']; n0=len(base); outbox=[]; add=[]
for f in json.load(open(sys.argv[1]))['features']:
    g=shape(f['geometry']); kid=f['properties']['id']; L=round(mga_len(g),1)
    if not U.contains(g): outbox.append((kid,L)); continue
    assert f['properties']['road'] in ('main','median') and f['geometry']['type']=='LineString'
    road=f['properties']['road']
    if road=='median': road='main'   # lead decision 2 Dec (M-V18): kerb faces of main-road medians publish as road "main"
    add.append((kid,f['properties']['road'],{'type':'Feature','properties':{'road':road,'source':'model','length_m':L,'areas':areas(g)},'geometry':{'type':'LineString','coordinates':[c[:2] for c in f['geometry']['coordinates']]}}))
ids={}; spots=[]
for i,(kid,kr,f) in enumerate(add):
    ids[str(n0+i)]=kid; base.append(f)
    g=shape(f['geometry']); p=g.interpolate(0.5,normalized=True)
    spots.append({'index':n0+i,'kerbmain':kid,'road':f['properties']['road'],'kerbmain_road':kr,'lon':round(p.x,7),'lat':round(p.y,7),'length_m':f['properties']['length_m'],'areas':f['properties']['areas']})
h['features']=base
with gzip.open(V+'kerbs-nsw.geojson.gz','wt') as o: json.dump(h,o)
json.dump(ids,open(V+'new-ids.json','w'),indent=0); json.dump(spots,open(V+'new-spots.json','w'),indent=0)
json.dump({'out_of_box':outbox},open('/tmp/w/b1203-leftout.json','w'))
print('base',n0,'added',len(add),round(sum(f['properties']['length_m'] for _,_,f in add)/1000,3),'km (median->main %d); outbox %d lines %.3f km; final %d'%(sum(1 for _,r,_ in add if r=='median'),len(outbox),sum(l for _,l in outbox)/1e3,len(base)))
