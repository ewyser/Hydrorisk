"""The Geneva map's data, small: the maximum depth (half precision) and the hillshade of
the stored elevation (one byte per cell), at half resolution, from the downloads of check_datasets.py and
run_geneva.py. Writes data/geneva_maps.npz."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA
from rasters import info, read

DL = os.path.join(DATA, "downloads")


def hillshade(z, dx):
    gy, gx = np.gradient(z, dx)
    slope, aspect = np.arctan(np.hypot(gx, gy)), np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(45)
    return np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect), 0, 1)


h = read(os.path.join(DL, "geneva_height_max.tif")).astype(np.float32)
nd = info(os.path.join(DL, "geneva_height_max.tif"))["bands"][0][1]
if nd is not None:
    h[h == np.float32(nd)] = np.nan
z = read(os.path.join(DL, "dem.tif")).astype(np.float64)
assert z.shape == h.shape, "the results are on the stored elevation's grid"
# at half resolution, as printed: the depth's maximum over each 2x2 block (thin streams kept),
# the hillshade's mean
ny, nx = (h.shape[0] // 2) * 2, (h.shape[1] // 2) * 2
blocks = lambda a: a[:ny, :nx].reshape(ny // 2, 2, nx // 2, 2)
with np.errstate(all="ignore"):
    hmax = np.nanmax(blocks(np.where(np.isnan(h), -np.inf, h)), axis=(1, 3))
hmax[np.isinf(hmax)] = np.nan
shade = blocks(hillshade(z, 2.0)).mean(axis=(1, 3))
np.savez_compressed(os.path.join(DATA, "geneva_maps.npz"), height_max=hmax.astype(np.float16),
                    hillshade=np.round(255 * shade).astype(np.uint8))
print(f"{os.path.getsize(os.path.join(DATA, 'geneva_maps.npz')) / 1e6:.2f} MB")
# the report's numbers, at full resolution
import json
wet = np.nan_to_num(h) > 0.02
with open(os.path.join(DATA, "geneva_stats.json"), "w") as f:
    json.dump({"cells": int(h.size), "wet_cells_2cm": int(wet.sum()), "wet_ha": float(wet.sum() * 4.0 / 1e4),
               "deeper_10cm": int((np.nan_to_num(h) > 0.1).sum()), "max_depth_m": float(np.nanmax(h))}, f, indent=1)
