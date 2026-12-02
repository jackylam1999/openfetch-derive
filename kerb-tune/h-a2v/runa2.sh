# lab script, H-A2v (kerb lead card, 2 Dec 2026); paths are the maker workspace /tmp/w/fix
o=$1; D=${D:-/tmp/w/fix/derive/openfetch/tools/derive}; mkdir -p $o; cd /tmp/w/ws
python3 $D/kerbmain.py $o/a2a.geojson --roads /tmp/w/fix/in/in/roads --ground g --kerbs /mnt/project-files/derived-layers/kerbs/nsw-2026-12-02/kerbs-nsw.geojson.gz \
  --box 334000,6250000,336000,6252000 --box 332000,6252000,336000,6256000 --tram a2rail.json --buildings a2bld.json --lots /tmp/w/fix/in/in/lots \
  --why $o/why.json --ends $o/ends.json --pieces $o/pieces.geojson > $o/log.txt 2>&1
