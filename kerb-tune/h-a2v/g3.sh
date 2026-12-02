# lab script, H-A2v (kerb lead card, 2 Dec 2026); paths are the maker workspace /tmp/w/fix
# g3.sh <a2a.geojson> <outdir>: kerbreview check on nsw-2026-12-02 lines in the A2 boxes, alone and with the new lines
o=$2; mkdir -p $o; D=/tmp/w/fix/derive/openfetch/tools/derive
python3 - $1 $o <<'P'
import json,gzip,sys
from shapely.geometry import shape, box
B=box(151.17,-33.89,151.25,-33.80)
F=[f for f in json.load(gzip.open('/mnt/project-files/derived-layers/kerbs/nsw-2026-12-02/kerbs-nsw.geojson.gz'))['features'] if shape(f['geometry']).intersects(B)]
N=json.load(open(sys.argv[1]))['features']
json.dump({"type":"FeatureCollection","features":F},open(sys.argv[2]+'/base.json','w')); json.dump({"type":"FeatureCollection","features":F+N},open(sys.argv[2]+'/plus.json','w'))
print('base',len(F),'new',len(N))
P
for k in base plus; do python3 $D/kerbreview.py check $o/$k.json $o/$k --roads /tmp/w/fix/in/in/roads --no-photo > $o/$k.log 2>&1; python3 -c "import json;r=json.load(open('$o/$k/review.json'));print('$k',r['km'],r['count'],'fails',r['fails'])"; done
