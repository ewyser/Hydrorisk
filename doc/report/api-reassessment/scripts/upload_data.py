"""Stage 2: every input and observation of the two cases uploaded through POST /datasets,
each followed on /uploads/{upload_id}/events until it ends, its status and datasets read
from GET /uploads/{upload_id} right after the 202 and at the end (M3); the radar folder
as it is, with its stray GDAL sidecar (F3). Then the upload errors (M1, L1) and the
listing. Writes data/uploads.json (times, sizes, messages, datasets) and data/datasets.json
(the user's datasets as GET /datasets lists them)."""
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
    first = call("GET", f"/uploads/{upload_id}", step=S) if r.status == 202 else None
    seen = events(f"/uploads/{upload_id}/events", ended, timeout=3600, step=S) if r.status == 202 else []
    total = time.perf_counter() - t0
    last = seen[-1][1].get("msg", "") if seen else r.body.decode()[:200]
    ok = r.status == 202 and last.startswith("✅")
    name = os.path.basename(path.rstrip("/"))
    check("POST /datasets", f"{case} {name} as {category}", r, 202, ok,
          note=f"{size(path) / 1e6:.2f} MB, accepted {accepted:.1f} s, imported {total:.1f} s: {last[:70]}")
    status = call("GET", f"/uploads/{upload_id}", step=S) if r.status == 202 else None
    made = status.json().get("datasets", []) if status is not None and status.status == 200 else []
    if first is not None:
        check("GET /uploads/{upload_id}", f"right after the 202 ({name})", first, 200,
              note=f"{first.json().get('status')}: {first.json().get('msg', '')[:50]}")
        check("GET /uploads/{upload_id}", f"at the end ({name})", status, 200,
              status.json().get("status") == "completed" and len(made) == 1,
              note=f"{status.json().get('status')}, datasets " + ", ".join(f"{d['name']} ({d['data_table'][:15]}…)" for d in made))
    messages = [ev.get("msg", "") for _, ev in seen]
    results.append({"case": case, "file": name, "category": category,
                    "bytes": size(path), "accepted_s": round(accepted, 2), "imported_s": round(total, 2),
                    "events": len(seen), "status": r.status, "ok": ok, "last": last, "messages": messages,
                    "status_after_202": first.json().get("status") if first is not None else None,
                    "datasets": made})
with open(os.path.join(DATA, "uploads.json"), "w") as f:
    json.dump(results, f, indent=1, ensure_ascii=False)

# L4: the messages name the files, not the server's paths
paths = [m for u in results for m in u["messages"] if "/var/" in m or "/tmp/" in m or "extracted" in m]
print(f"{'PASS' if not paths else 'FAIL'}  L4: upload messages without server paths ({len(paths)} with one)"
      + (f": {paths[0][:90]}" if paths else ""))

# upload errors
body, ctype = multipart({"category": "altitude"}, "empty.txt", b"")
r = call("POST", "/datasets", body, {"Content-Type": ctype}, token=None, step=S)
check("POST /datasets", "no token", r, 401, b"[body cut" not in r.body, note=r.body.decode(errors="replace")[:80])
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
