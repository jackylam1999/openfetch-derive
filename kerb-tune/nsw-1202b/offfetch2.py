# (copy of .notes/kerb-top10/nsw-next/scripts/offfetch2.py with retries, 100 ids a page, skips a file already fetched)
# Liverpool and Woollahra kerbs (served 7844, registry): MapServer, paged by object ids
import json,urllib.request,urllib.parse,sys,time,os
L={'liverpool':'https://gis.liverpool.nsw.gov.au/server/rest/services/Public/Dial_Before_You_Dig/MapServer/3',
   'woollahra':'https://maps.woollahra.nsw.gov.au/server/rest/services/basemap/basemap_eng_assets/MapServer/43'}
def get(u,p):
    r=urllib.request.Request(u+'/query?'+urllib.parse.urlencode(p),headers={'User-Agent':'curl/8.5.0'})
    for k in range(6):
        try: return json.load(urllib.request.urlopen(r,timeout=180))
        except Exception:
            if k==5: raise
            time.sleep(3*(k+1))
for n,u in L.items():
    if os.path.exists(f'off/{n}.json'): continue
    ids=sorted(get(u,{'where':'1=1','returnIdsOnly':'true','f':'json'})['objectIds']); out=[]
    for i in range(0,len(ids),100):
        d=get(u,{'objectIds':','.join(map(str,ids[i:i+100])),'outSR':7844,'outFields':'OBJECTID','f':'geojson'})
        assert 'error' not in d,d
        out+=[{'type':'Feature','properties':{},'geometry':f['geometry']} for f in d['features'] if f.get('geometry')]
    json.dump({'type':'FeatureCollection','features':out},open(f'off/{n}.json','w')); print(n,len(ids),len(out),flush=True)
