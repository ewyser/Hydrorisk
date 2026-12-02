"""Stage 2b: the radar series again, its .h5 files only. The folder as it is holds a
GDAL sidecar (CPC2417717009_00005.001.h5.aux.xml, written 2026-11-19 by a viewer), which
the importer reads as a radar file: the upload fails with "Error in add_from_folder" and
no cause (upload_data.py). The QGIS plugin zips every file of a folder, as upload()
does. Then the upload error cases upload_data.py stopped before, and the listing."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check, events, multipart, zipped

CPC = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/precip/Morges 25_06_2024/CPC_5min"
GENEVE = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/Geneve"
S = "upload"

files = sorted(os.path.join(CPC, f) for f in os.listdir(CPC) if f.endswith(".h5"))
payload = zipped(files)
body, ctype = multipart({"source_type": "folder", "category": "CPC", "upload_id": "radar-h5-only"}, "CPC_5min.zip", payload)
t0 = time.perf_counter()
r = call("POST", "/datasets", body, {"Content-Type": ctype}, step=S)
accepted = time.perf_counter() - t0
uid = r.json().get("upload_id", "radar-h5-only") if r.status == 202 else None
seen = events(f"/uploads/{uid}/events", lambda ev: ev.get("level") == "error" or ev.get("msg", "")[:1] in ("✅", "❌"),
              timeout=3600, step=S) if uid else []
total = time.perf_counter() - t0
last = seen[-1][1].get("msg", "") if seen else r.body.decode()[:200]
ok = last.startswith("✅")
check("POST /datasets", f"geneve CPC_5min ({len(files)} .h5 only) as CPC", r, 202, ok,
      note=f"{sum(map(os.path.getsize, files)) / 1e6:.1f} MB, zip {len(payload) / 1e6:.1f} MB, accepted {accepted:.1f} s, imported {total:.1f} s: {last[:90]}")
uploads = json.load(open(os.path.join(DATA, "uploads.json")))
uploads.append({"case": "geneve", "file": "CPC_5min (.h5 only)", "category": "CPC",
                "bytes": sum(map(os.path.getsize, files)), "accepted_s": round(accepted, 2), "imported_s": round(total, 2),
                "events": len(seen), "status": r.status, "ok": ok, "last": last,
                "messages": [ev.get("msg", "") for _, ev in seen]})
with open(os.path.join(DATA, "uploads.json"), "w") as f:
    json.dump(uploads, f, indent=1, ensure_ascii=False)

# upload errors
body, ctype = multipart({"category": "altitude"}, "empty.txt", b"")
r = call("POST", "/datasets", body, {"Content-Type": ctype}, token=None, step=S)
check("POST /datasets", "no token", r, 401, note=r.body.decode(errors="replace")[:80])
r = call("POST", "/datasets", b"not multipart", {"Content-Type": "text/plain"}, step=S)
check("POST /datasets", "not multipart", r, 400, note=r.body.decode()[:80])
body, ctype = multipart({"category": "no_such_category"}, "landuse.tif", open(f"{GENEVE}/landuse.tif", "rb").read())
r = call("POST", "/datasets", body, {"Content-Type": ctype}, step=S)
check("POST /datasets", "unknown category", r, 422, note=r.body.decode()[:80])
body, ctype = multipart({"category": "point"}, "nothing.zip", zipped([f"{GENEVE}/manning.csv"]))
r = call("POST", "/datasets", body, {"Content-Type": ctype}, step=S)
check("POST /datasets", "zip without a .shp", r, 400, note=r.body.decode()[:80])
body, ctype = multipart({"category": "altitude"}, "dem.xyz", b"1 2 3\n")
r = call("POST", "/datasets", body, {"Content-Type": ctype}, step=S)
check("POST /datasets", "unknown file extension", r, 422, note=r.body.decode()[:80])

# the listing
r = call("GET", "/datasets", step=S)
check("GET /datasets", "after the uploads", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
with open(os.path.join(DATA, "datasets.json"), "w") as f:
    f.write(r.body.decode())
for usage in ("input", "observation", "simulation"):
    r = call("GET", f"/datasets?usage={usage}", step=S)
    check("GET /datasets", f"usage={usage}", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
r = call("GET", "/datasets?limit=2&offset=1", step=S)
check("GET /datasets", "limit=2&offset=1", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}, {len(r.body)} bytes")
r = call("GET", "/users/me/stats", step=S)
check("GET /users/me/stats", "after the uploads", r, 200, note=r.body.decode()[:120])
