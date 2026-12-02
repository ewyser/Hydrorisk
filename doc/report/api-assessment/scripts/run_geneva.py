"""Stage 5: the Geneva simulation of the 25 June 2024 storm, rain from the CombiPrecip
radar series (5 min), 16:50-19:40 (radar time), results in the database; then the
results read back. Writes data/geneva.json; the results go to data/downloads/
(prep_geneva_maps.py makes the figure's data)."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check
from jobs import datasets, follow, geneva, task
from rasters import info

S = "geneva"
DL = os.path.join(DATA, "downloads")
radar = next(n for n in datasets() if n.startswith("CHCPC"))
cfg = geneva("geneva-storm", "2024-06-25T16:50:00", "2024-06-25T19:40:00", radar, tC=300,
             results=("h", "v", "hmax", "vhmax", "tmax"), save_as="db")
t0 = time.time()
r = call("POST", "/jobs", cfg, step=S)
check("POST /jobs", "Geneva storm, radar rain", r, 201)
jid = r.json()["id_hash"]
job = follow(jid, lambda j: j.get("status") in ("completed", "failed", "aborted"), timeout=12 * 3600, step=S)
out = {"id": jid, "status": job.get("status"), "wall_s": round(time.time() - t0, 1), "err": job.get("err_msg"),
       "tasks": job.get("tasks")}
check("GET /jobs/{id_hash}/events", "Geneva storm to its end", r, 201, job.get("status") == "completed",
      note=f"{job.get('status')} after {out['wall_s'] / 60:.1f} min")

# the results, read back
results = [d for d in call("GET", "/datasets?usage=simulation", step=S).json() if d.get("job_id_hash") == jid]
out["results"] = []
for d in results:
    t = d["data_table"]
    rb = call("GET", f"/datasets/{t}/bands", step=S)
    b = rb.json()
    rid = b["rids"][len(b["rids"]) // 2] if b.get("rids") else 1
    r1 = call("GET", f"/datasets/{t}/bands/{rid}", step=S)
    rf = call("GET", f"/datasets/{t}/file", step=S)
    p = os.path.join(DL, f"geneva_{d['category']}.tif")
    open(p, "wb").write(rf.body)
    m = info(p)
    check("GET /datasets/{table}/file", f"Geneva result {d['category']}", rf, 200, len(m["bands"]) == max(1, b.get("n_bands") or 1),
          note=f"{m['size']} x {len(m['bands'])} bands, {len(rf.body) / 1e6:.1f} MB in {rf.seconds:.2f} s")
    out["results"].append({"category": d["category"], "name": d["name"], "n_bands": b.get("n_bands"), "size": m["size"],
                           "bands_s": round(rb.seconds, 3), "band_s": round(r1.seconds, 3), "file_s": round(rf.seconds, 3),
                           "bytes": len(rf.body)})
r = call("GET", f"/jobs/{jid}", step=S)
out["job"] = r.json()
with open(os.path.join(DATA, "geneva.json"), "w") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)
print(json.dumps({k: v for k, v in out.items() if k not in ("job", "tasks")}, ensure_ascii=False)[:800])
