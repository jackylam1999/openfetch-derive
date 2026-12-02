# runa2v18.sh <outdir>: kerbmain v18 (a6d876b) on the A2 boxes (CBD + North Sydney), baseline nsw-2026-12-02; run from /tmp/w/ws
o=$1; D=/tmp/w/derive/openfetch/tools/derive; mkdir -p $o
python3 $D/kerbmain.py $o/a2a.geojson --roads in/in/roads --ground g --kerbs /mnt/project-files/derived-layers/kerbs/nsw-2026-12-02/kerbs-nsw.geojson.gz \
  --box 334000,6250000,336000,6252000 --box 332000,6252000,336000,6256000 --tram a2rail.json --buildings a2bld.json --lots in/in/lots \
  --why $o/why.json --ends $o/ends.json --pieces $o/pieces.geojson > $o/log.txt 2>&1
