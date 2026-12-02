"""Rasters read through the GDAL command line (no GDAL Python bindings here): the grid
from `gdalinfo -json`, the bands as numpy arrays through `gdal_translate -of ENVI`."""
import json
import os
import subprocess
import tempfile

import numpy as np

ENVI = {"Byte": np.uint8, "Int8": np.int8, "Int16": np.int16, "UInt16": np.uint16, "Int32": np.int32,
        "UInt32": np.uint32, "Float32": np.float32, "Float64": np.float64}


def info(path):
    """Size, geotransform, and each band's type and nodata."""
    j = json.loads(subprocess.run(["gdalinfo", "-json", path], check=True, capture_output=True, text=True).stdout)
    return {"size": tuple(j["size"]), "gt": tuple(j.get("geoTransform", ())),
            "bands": [(b["type"], b.get("noDataValue")) for b in j["bands"]]}


def read(path, band=1):
    """Band `band` as a 2-D array (rows, columns)."""
    meta = info(path)
    with tempfile.TemporaryDirectory() as d:
        raw = os.path.join(d, "b.raw")
        subprocess.run(["gdal_translate", "-q", "-of", "ENVI", "-b", str(band), path, raw], check=True)
        a = np.fromfile(raw, dtype=ENVI[meta["bands"][band - 1][0]])
    return a.reshape(meta["size"][1], meta["size"][0])


def same(a, b):
    """Two rasters: same grid, band types and nodata, and every pixel (NaN equal to NaN)."""
    ia, ib = info(a), info(b)
    if (ia["size"], ia["bands"]) != (ib["size"], ib["bands"]) or not np.allclose(ia["gt"], ib["gt"], rtol=0, atol=1e-9):
        return False, f"grid {ia['size']} {ia['gt'][:2]} {ia['bands']} vs {ib['size']} {ib['gt'][:2]} {ib['bands']}"
    for k in range(1, len(ia["bands"]) + 1):
        if not np.array_equal(read(a, k), read(b, k), equal_nan=np.issubdtype(read(a, k).dtype, np.floating)):
            return False, f"band {k} differs"
    return True, f"{ia['size'][0]}x{ia['size'][1]}x{len(ia['bands'])} {ia['bands'][0][0]}"
