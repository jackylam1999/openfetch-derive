import sys, json
sys.path.insert(0,'/tmp/w/fix/derive/openfetch/tools/derive')
import kerbstate_fetch as kf
from pyproj import Transformer
t=Transformer.from_crs(7856,4326,always_xy=True).transform
S={"bankstown":("canterbury-bankstown",318000,6243000,320000,6247000),"riverwood":("canterbury-bankstown",322000,6240000,324000,6244000),"parramatta":("parramatta",314000,6254000,316000,6257000)}
for n,(c,x0,y0,x1,y1) in S.items():
    a=t(x0-300,y0-300); b=t(x1+300,y1+300); bb=[a[0],a[1],b[0],b[1]]
    K=kf.query(kf.COUNCILS[c]["kerb"][0],bb,*kf.COUNCILS[c]["kerb"][1:])
    L=kf.query(kf.NSW+"/7",bb,7844)
    json.dump({"type":"FeatureCollection","features":K},open(f"ka/truth/{n}-kerb.json","w"))
    json.dump({"type":"FeatureCollection","features":L},open(f"ka/{n}-rail.json","w"))
    cells=[[x,y] for x in range(x0,x1,1000) for y in range(y0,y1,1000)]; json.dump(cells,open(f"ka/{n}-cells.json","w"))
    print(n,len(K),len(L),flush=True)
