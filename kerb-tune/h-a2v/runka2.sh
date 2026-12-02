# lab script, H-A2v (kerb lead card, 2 Dec 2026); paths are the maker workspace /tmp/w/fix
# runka.sh <out>: kerbmain known-answer (council hidden, fh 2-6), one 1 km cell per run, 4 at a time
o=$1; D=${D:-/tmp/w/fix/derive/openfetch/tools/derive}; cd /tmp/w/fix/ka
for S in "bankstown 318 6243 320 6247" "riverwood 322 6240 324 6244" "parramatta 314 6254 316 6257"; do set -- $S
 for i in $(seq $2 $(($4-1))); do for j in $(seq $3 $(($5-1))); do echo "$1 $i $j"; done; done; done > cells.txt
mkdir -p $o
cat cells.txt | xargs -P 4 -L 1 sh -c 'mkdir -p '$o'/$0; python3 '$D'/kerbmain.py '$o'/$0/$1_$2.geojson --roads /tmp/w/fix/in/in/roads --ground /tmp/w/ws/g --kerbs empty.json --box ${1}000,${2}000,$(($1+1))000,$(($2+1))000 --tram $0-rail.json --buildings $0-bld.json --lots /tmp/w/fix/in/in/lots --fh 2,6 --why '$o'/$0/$1_$2.why.json --ends '$o'/$0/$1_$2.ends.json --pieces '$o'/$0/$1_$2.pieces.geojson > '$o'/$0/$1_$2.log 2>&1'
