# lab script, H-A2v (kerb lead card, 2 Dec 2026); paths are the maker workspace /tmp/w/fix
set -x
cd /tmp/w/fix
sed -i 's#D=/tmp/w/fix/derive/openfetch/tools/derive#D=${D:-/tmp/w/fix/derive/openfetch/tools/derive}#' runa2.sh
export D=/tmp/w/fix/v19code
bash runa2.sh /tmp/w/fix/out/a2-v19f; tail -1 out/a2-v19f/log.txt
bash runka2.sh /tmp/w/fix/out/ka-v19; python3 kascore.py /tmp/w/fix/out/ka-v19 > out/ka-v19/table.txt 2>&1
mapfile -t C < /tmp/w/l1/in/cells.txt
O=/tmp/w/fix/out/l1-v19 D=/tmp/w/fix/v19code bash /mnt/project-files/.notes/kerb-top10/lanes-l1/scripts/run2.sh "${C[@]}" > out/l1-v19.log 2>&1
echo ALLDONE
