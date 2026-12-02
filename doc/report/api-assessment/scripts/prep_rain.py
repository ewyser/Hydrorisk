"""The rain at Geneva in each radar step of the simulated window, from the series as the
API returns it (data/downloads/radar_event.tif, GET /datasets/{table}/file?start&end, and
the steps' times from GET /datasets/{table}/bands). Writes data/geneva_rain.json."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call
from rasters import info, read

X, Y = 2500019.0, 1112965.0          # the middle of the Geneva elevation grid (EPSG:2056)
radar = next(d for d in call("GET", "/datasets", step="figures").json() if d["name"].startswith("CHCPC"))
steps = call("GET", f"/datasets/{radar['data_table']}/bands", step="figures").json()["timestamps"]
kept = [s for s in steps if s["start"] >= "2024-06-25T16:50:00" and s["end"] <= "2024-06-25T19:40:00"]
path = os.path.join(DATA, "downloads", "radar_event.tif")
gt = info(path)["gt"]
col, row = int((X - gt[0]) // gt[1]), int((Y - gt[3]) // gt[5])
mm_h = [float(read(path, k + 1)[row, col]) for k in range(len(kept))]
with open(os.path.join(DATA, "geneva_rain.json"), "w") as f:
    json.dump({"x": X, "y": Y, "row": row, "col": col, "end": [s["end"] for s in kept], "mm_h": mm_h}, f, indent=1)
print(f"{len(kept)} steps, pixel row {row} col {col}, max {max(mm_h):.2f} mm/h, total {sum(mm_h) / 12:.2f} mm")
