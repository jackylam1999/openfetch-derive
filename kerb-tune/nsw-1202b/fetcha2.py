# fetcha2.py: NSW railways (layer 7) and Overture footprint inputs for the A2 kerbmain boxes (CBD + North Sydney), into /tmp/w/ws
import sys, json
sys.path.insert(0,'/tmp/w/derive/openfetch/tools/derive')
import kerbstate_fetch as kf
from pyproj import Transformer
t=Transformer.from_crs(7856,4326,always_xy=True).transform
BOX=[(334000,6250000,336000,6252000),(332000,6252000,336000,6256000)]
x0=min(b[0] for b in BOX); y0=min(b[1] for b in BOX); x1=max(b[2] for b in BOX); y1=max(b[3] for b in BOX)
a=t(x0-300,y0-300); b=t(x1+300,y1+300); bb=[a[0],a[1],b[0],b[1]]
L=kf.query(kf.NSW+"/7",bb,7844)
json.dump({"type":"FeatureCollection","features":L},open("/tmp/w/ws/a2rail.json","w"))
cells=sorted({(x,y) for (bx0,by0,bx1,by1) in BOX for x in range(bx0,bx1,1000) for y in range(by0,by1,1000)})
json.dump([list(c) for c in cells],open("/tmp/w/ws/a2-cells.json","w"))
print('rail',len(L),'cells',len(cells))
