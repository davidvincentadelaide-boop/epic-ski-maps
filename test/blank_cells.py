"""Count blank cells in offline-test screenshots.
The map area (top bar, bottom readout and right-hand buttons cut away) is split into 48 CSS px cells. A cell is BLANK
when it is one flat colour (standard deviation under 2 in every channel) AND that colour is the map background
(#f3f1ea; #1b1f24 with --dark, for Dark map), or black (a photo tile made where the source has no data): nothing
real drew there. A cell that is flat but some other
colour is counted separately as FLAT: a tile that drew but shows no detail at this zoom (e.g. 10 m Sentinel-2 photo
of forest seen at z17, or hillshade on level ground). Prints {screenshot: {"blankCells": n, "flatCells": m}} as JSON.
Usage: python3 test/blank_cells.py [--dark] outDir shot1.png shot2.png ..."""
import json, sys
import numpy as np
from PIL import Image

args = sys.argv[1:]
dark = '--dark' in args; args = [a for a in args if a != '--dark']
BG = [np.array((0x1b, 0x1f, 0x24) if dark else (0xf3, 0xf1, 0xea), np.float32),
      np.array((0, 0, 0), np.float32)]   # black: photo tile drawn from a source with no data there
out, shots = args[0], args[1:]
res = {}
for s in shots:
    a = np.asarray(Image.open(f'{out}/{s}').convert('RGB')).astype(np.float32)
    k = a.shape[1] / 390                       # device pixels per CSS px
    top, bottom, right = int(60 * k), int(a.shape[0] - 70 * k), int(a.shape[1] - 64 * k)
    cell = int(48 * k); blank = flat = 0
    for y in range(top, bottom - cell + 1, cell):
        for x in range(0, right - cell + 1, cell):
            c = a[y:y + cell, x:x + cell].reshape(-1, 3)
            if (c.std(axis=0) < 2).all():
                if any(np.abs(c.mean(axis=0) - b).max() < 8 for b in BG): blank += 1
                else: flat += 1
    res[s] = {'blankCells': blank, 'flatCells': flat}
print(json.dumps(res))
