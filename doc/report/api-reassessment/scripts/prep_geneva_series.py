"""The Geneva storm's water on the ground at each saved state: volume [m3] and wet area
(depth over 2 cm), from the depth series as the API returns it
(data/downloads/geneva_height.tif) and the states' times (GET /datasets/{table}/bands).
Writes data/geneva_series.json."""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call
from rasters import info, read

job = json.load(open(os.path.join(DATA, "geneva.json")))["id"]
height = next(d for d in call("GET", "/datasets?usage=simulation", step="figures").json()
              if d.get("job_id_hash") == job and d["category"] == "height")
steps = call("GET", f"/datasets/{height['data_table']}/bands", step="figures").json()["timestamps"]
path = os.path.join(DATA, "downloads", "geneva_height.tif")
meta = info(path)
cell = abs(meta["gt"][1] * meta["gt"][5])
volume, wet = [], []
for k in range(len(meta["bands"])):
    h = read(path, k + 1).astype(np.float64)
    nd = meta["bands"][k][1]
    if nd is not None:
        h[h == nd] = 0.0
    h = np.nan_to_num(h)
    volume.append(float(h.sum() * cell))
    wet.append(float((h > 0.02).sum() * cell))
with open(os.path.join(DATA, "geneva_series.json"), "w") as f:
    json.dump({"start": [s["start"] for s in steps], "volume_m3": volume, "wet_m2": wet}, f, indent=1)
print(f"{len(volume)} states; volume max {max(volume):.0f} m3 at {steps[int(np.argmax(volume))]['start']}; "
      f"wet area max {max(wet) / 1e4:.2f} ha")
