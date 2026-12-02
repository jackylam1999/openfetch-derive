# official council kerb files for kerbguard --official, lon/lat GDA2020, read the fixed way (kerbstate_fetch.query: registry served/stored)
# (copy of .notes/kerb-top10/nsw-next/scripts/offfetch.py, paths for this workspace; run in /tmp/w/ws)
import gzip,json,sys
sys.path.insert(0,'/tmp/w/derive/openfetch/tools/derive')
from kerbstate_fetch import query, COUNCILS
from pyproj import Transformer
back=Transformer.from_crs(7856,7844,always_xy=True)
F=json.load(gzip.open('/mnt/project-files/derived-layers/kerbs/nsw-2026-12-02-b/kerbs-nsw.geojson.gz'))['features']
xs=[c[0] for f in F for c in f['geometry']['coordinates']]; ys=[c[1] for f in F for c in f['geometry']['coordinates']]
bb=[min(xs)-0.01,min(ys)-0.01,max(xs)+0.01,max(ys)+0.01]
L={'parramatta':COUNCILS['parramatta']['kerb'],'canterbury-bankstown':COUNCILS['canterbury-bankstown']['kerb'],
   'liverpool':('https://gis.liverpool.nsw.gov.au/server/rest/services/Public/Dial_Before_You_Dig/MapServer/3',7844),
   'woollahra':('https://maps.woollahra.nsw.gov.au/server/rest/services/basemap/basemap_eng_assets/MapServer/43',7844)}
def ll(c): return [round(v,8) for v in back.transform(c[0],c[1])] if isinstance(c[0],(int,float)) else [ll(e) for e in c]
for n,e in L.items():
    fs=query(e[0],bb,*e[1:])
    out=[{'type':'Feature','properties':{},'geometry':{'type':f['geometry']['type'],'coordinates':ll(f['geometry']['coordinates'])}} for f in fs]
    json.dump({'type':'FeatureCollection','features':out},open(f'off/{n}.json','w')); print(n,len(out),flush=True)
