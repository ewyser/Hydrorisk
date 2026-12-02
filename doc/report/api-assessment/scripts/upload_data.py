"""Stage 2: every input and observation of the two cases uploaded through POST /datasets,
each followed on /uploads/{upload_id}/events until it ends; then the upload errors and
the listing. Writes data/uploads.json (times, sizes, final messages) and
data/datasets.json (the user's datasets as GET /datasets lists them)."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check, events, multipart, upload, zipped

GENEVE = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/Geneve"
SURVEY = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/StreamFlow_Surveyor"
CPC = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/precip/Morges 25_06_2024/CPC_5min"
S = "upload"

UPLOADS = [  # (case, file, category)
    ("geneve", f"{GENEVE}/dem.tif", "altitude"),
    ("geneve", f"{GENEVE}/landuse.tif", "landuse"),
    ("geneve", f"{GENEVE}/drains.shp", "point"),
    ("geneve", f"{GENEVE}/sewers.shp", "link"),
    ("geneve", f"{GENEVE}/manning.csv", "manning"),
    ("geneve", f"{GENEVE}/infiltration.csv", "infiltration"),
    ("geneve", f"{GENEVE}/hyetogram.csv", "precipitation"),
    ("geneve", CPC, "CPC"),
    ("survey", f"{SURVEY}/altimetry.tif", "altitude"),
    ("survey", f"{SURVEY}/flux_input.shp", "point"),
    ("survey", f"{SURVEY}/reference_ux_cropped.tif", "velocity_x"),
    ("survey", f"{SURVEY}/reference_uy_cropped.tif", "velocity_y"),
    ("survey", f"{SURVEY}/observed_water_surface.tif", "water_surface"),
]


def ended(ev):
    msg = ev.get("msg", "")
    return ev.get("level") == "error" or msg.startswith("✅") or msg.startswith("❌")


def size(path):
    if os.path.isdir(path):
        return sum(os.path.getsize(os.path.join(path, f)) for f in os.listdir(path))
    if path.endswith(".shp"):
        stem = path[:-4]
        return sum(os.path.getsize(stem + e) for e in (".shp", ".shx", ".dbf", ".prj", ".cpg") if os.path.exists(stem + e))
    return os.path.getsize(path)


results = []
for case, path, category in UPLOADS:
    t0 = time.perf_counter()
    r, upload_id = upload(path, category, step=S)
    accepted = time.perf_counter() - t0
    seen = events(f"/uploads/{upload_id}/events", ended, timeout=3600, step=S) if r.status == 202 else []
    total = time.perf_counter() - t0
    last = seen[-1][1].get("msg", "") if seen else r.body.decode()[:200]
    ok = r.status == 202 and last.startswith("✅")
    check("POST /datasets", f"{case} {os.path.basename(path)} as {category}", r, 202, ok,
          note=f"{size(path) / 1e6:.2f} MB, accepted {accepted:.1f} s, imported {total:.1f} s: {last[:70]}")
    results.append({"case": case, "file": os.path.basename(path.rstrip("/")), "category": category,
                    "bytes": size(path), "accepted_s": round(accepted, 2), "imported_s": round(total, 2),
                    "events": len(seen), "status": r.status, "ok": ok, "last": last})
with open(os.path.join(DATA, "uploads.json"), "w") as f:
    json.dump(results, f, indent=1, ensure_ascii=False)

# upload errors
body, ctype = multipart({"category": "altitude"}, "empty.txt", b"")
r = call("POST", "/datasets", body, {"Content-Type": ctype}, token=None, step=S)
check("POST /datasets", "no token", r, 401)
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
check("GET /datasets", f"after {len(UPLOADS)} uploads", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
with open(os.path.join(DATA, "datasets.json"), "w") as f:
    f.write(r.body.decode())
for usage in ("input", "observation", "simulation"):
    r = call("GET", f"/datasets?usage={usage}", step=S)
    check("GET /datasets", f"usage={usage}", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
r = call("GET", "/datasets?limit=2&offset=1", step=S)
check("GET /datasets", "limit=2&offset=1", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}, {len(r.body)} bytes")
r = call("GET", "/users/me/stats", step=S)
check("GET /users/me/stats", "after the uploads", r, 200, note=r.body.decode()[:120])
