"""Temporary: print where Windows draws a figure differently."""

from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

for name in sorted(p.stem[4:] for p in Path("build/image-diff").glob("emf-*.png")):
    page = np.asarray(Image.open(Path("build/image-diff") / f"emf-{name}.png").convert("L"))
    got, wanted, marked = np.split(page.astype(int), 3, axis=1)
    labels, count = ndimage.label(marked == 0, structure=np.ones((3, 3)))
    boxes = ndimage.find_objects(labels)
    sizes = ndimage.sum(marked == 0, labels, range(1, count + 1))
    print("==", name, got.shape, count)
    order = np.argsort(sizes)[::-1]
    for i in order[:14]:
        y, x = boxes[i]
        print(f"  {int(sizes[i])} px, x {x.start}-{x.stop}, y {y.start}-{y.stop}")
    for i in order[:3]:
        y, x = boxes[i]
        ys = slice(max(y.start - 4, 0), min(y.stop + 4, y.start + 24))
        xs = slice(max(x.start - 4, 0), min(x.stop + 4, x.start + 24))
        print("  region from", xs.start, ys.start, "(Windows | export)")
        for a, b in zip(got[ys, xs], wanted[ys, xs], strict=True):
            print("  ", " ".join(f"{v:3d}" for v in a), " | ", " ".join(f"{v:3d}" for v in b))
