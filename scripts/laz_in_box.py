"""Copies the LAZ tiles of an ELVIS zip whose extent touches a box (plus a margin) into a folder, reading only each header.
    python3 scripts/laz_in_box.py <zip url> xmin ymin xmax ymax <folder>"""
import sys, struct, os, shutil
from remotezip import RemoteZip

url, b, out = sys.argv[1], list(map(float, sys.argv[2:6])), sys.argv[6]
pad = float(os.environ.get("BOX_PAD", "60"))
os.makedirs(out, exist_ok=True)
with RemoteZip(url) as z:
    for n in [n for n in z.namelist() if n.lower().endswith(".laz")]:
        with z.open(n) as f:
            h = f.read(227)
        xmax, xmin, ymax, ymin = struct.unpack("<4d", h[179:211])
        if xmin < b[2] + pad and xmax > b[0] - pad and ymin < b[3] + pad and ymax > b[1] - pad:
            with z.open(n) as s, open(os.path.join(out, os.path.basename(n)), "wb") as d:
                shutil.copyfileobj(s, d, 16 << 20)
print(len(os.listdir(out)), "tiles")
