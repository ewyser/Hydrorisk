"""Stage 6: the bathymetry inversion of the StreamFlow Surveyor reach — prior bed the
altimetry, inflow 3 m3/s at the point, observed velocities and water surface — with
the settings of the November runs on this reach; then its results read back. Writes
data/inversion.json and data/inversion_maps.npz (for the figures)."""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check
from jobs import follow, inversion
from rasters import info, read

S = "inversion"
DL = os.path.join(DATA, "downloads")
t0 = time.time()
r = call("POST", "/jobs", inversion("streamflow-bed"), step=S)
check("POST /jobs", "StreamFlow Surveyor inversion", r, 201)
jid = r.json()["id_hash"]
job = follow(jid, lambda j: j.get("status") in ("completed", "failed", "aborted"), timeout=12 * 3600, step=S)
out = {"id": jid, "status": job.get("status"), "wall_s": round(time.time() - t0, 1), "err": job.get("err_msg"),
       "tasks": job.get("tasks")}
check("GET /jobs/{id_hash}/events", "inversion to its end", r, 201, job.get("status") == "completed",
      note=f"{job.get('status')} after {out['wall_s'] / 60:.1f} min")

results = [d for d in call("GET", "/datasets", step=S).json() if d.get("job_id_hash") == jid]
out["results"] = []
maps = {}
for d in results:
    t = d["data_table"]
    rb = call("GET", f"/datasets/{t}/bands", step=S)
    b = rb.json()
    rf = call("GET", f"/datasets/{t}/file", step=S)
    entry = {"category": d["category"], "name": d["name"], "format": d["format"], "usage": d["usage"],
             "n_bands": b.get("n_bands"), "timestamps": b.get("timestamps"), "file_s": round(rf.seconds, 3), "bytes": len(rf.body)}
    if d["format"] == "raster":
        p = os.path.join(DL, f"inversion_{t}.tif")
        open(p, "wb").write(rf.body)
        m = info(p)
        entry.update(size=m["size"], bands=len(m["bands"]))
        if len(m["bands"]) == 1 and d["category"] == "altitude":
            a = read(p).astype(np.float32)
            maps["recovered_bed"], maps["recovered_bed_gt"] = a, np.array(m["gt"])
    else:
        entry["text"] = rf.body.decode(errors="replace")[:2000]
    check("GET /datasets/{table}/file", f"inversion result {d['category']} ({d['format']})", rf, 200,
          note=f"{d['name'][:60]}, {len(rf.body) / 1e3:.0f} kB")
    out["results"].append(entry)
prior = os.path.join(DL, "altimetry.tif")
if os.path.exists(prior):
    maps["prior"], maps["prior_gt"] = read(prior).astype(np.float32), np.array(info(prior)["gt"])
np.savez_compressed(os.path.join(DATA, "inversion_maps.npz"), **maps)
out["job"] = call("GET", f"/jobs/{jid}", step=S).json()
with open(os.path.join(DATA, "inversion.json"), "w") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)
print(json.dumps({k: v for k, v in out.items() if k not in ("job", "tasks", "results")}, ensure_ascii=False)[:600])
for e in out["results"]:
    print(" ", e["category"], e["format"], e.get("n_bands"), e["name"][:70])
