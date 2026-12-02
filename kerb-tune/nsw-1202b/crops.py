# crops.py <version dir>: review-sheet.jpg (4 x 12 tiles) -> sheet-crop-1..4.jpg holding tiles 1-12, 13-24, 25-36, 37-48 (3 rows each), as nsw-2026-12-02
import sys
from PIL import Image
d=sys.argv[1].rstrip('/'); im=Image.open(d+'/review-sheet.jpg'); w,h=im.size; s=h//4; assert h==4*s,(w,h)
for k in range(4): im.crop((0,k*s,w,(k+1)*s)).save(f'{d}/sheet-crop-{k+1}.jpg',quality=90)
print(w,h,s)
