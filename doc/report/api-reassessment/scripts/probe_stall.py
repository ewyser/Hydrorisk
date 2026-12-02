"""Stage 7b: is Gateway answering while it works? GET /health every 0.25 s, each with its
start and response time, while (a) the whole radar series downloads (567 MB) and (b) the
radar folder is uploaded and imported (312 files). Writes data/stall.json. The uploaded
series is deleted at the end."""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, events, upload

S = "stall"
CPC = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/precip/Morges 25_06_2024/CPC_5min"
out = {}


def probe(work, name):
    """Run `work()` in a thread; probe /health until it ends, and 2 s after."""
    marks = {}
    th = threading.Thread(target=lambda: marks.update(work()))
    t0 = time.perf_counter()
    th.start()
    probes, end = [], None
    while end is None or time.perf_counter() - end < 2:
        s = time.perf_counter()
        r = call("GET", "/health", token=None, step=S, timeout=120)
        probes.append((round(s - t0, 2), round(time.perf_counter() - s, 3), r.status))
        time.sleep(0.25)
        if end is None and not th.is_alive():
            end = time.perf_counter()
    th.join()
    marks["work_ended_s"] = round(end - t0, 2)
    lat = [p[1] for p in probes]
    out[name] = {"marks": marks, "probes": probes, "max_s": max(lat), "over_1s": sum(l > 1 for l in lat), "n": len(lat),
                 "blocked_s": round(sum(l for l in lat if l > 0.5), 1)}
    print(f"{name}: {len(lat)} probes, max {max(lat):.2f} s, {sum(l > 1 for l in lat)} over 1 s, "
          f"blocked {out[name]['blocked_s']} s; {marks}")


radar = next(d["data_table"] for d in call("GET", "/datasets", step=S).json() if d["name"].startswith("CHCPC"))


def download():
    t = time.perf_counter()
    r = call("GET", f"/datasets/{radar}/file", step=S)
    return {"download_s": round(time.perf_counter() - t, 2), "MB": round(len(r.body) / 1e6, 1)}


def import_folder():
    t = time.perf_counter()
    r, uid = upload(CPC, "CPC", step=S)
    accepted = time.perf_counter() - t
    events(f"/uploads/{uid}/events", lambda ev: ev.get("level") == "error" or ev.get("msg", "")[:1] in ("✅", "❌"), timeout=900, step=S)
    made = call("GET", f"/uploads/{uid}", step=S).json()["datasets"]
    return {"accepted_s": round(accepted, 2), "imported_s": round(time.perf_counter() - t, 2), "tables": [d["data_table"] for d in made]}


probe(lambda: {}, "idle")
probe(download, "radar download")
probe(import_folder, "radar import")
for t in out["radar import"]["marks"].get("tables", []):
    print("cleanup DELETE", t[:24], call("DELETE", f"/datasets/{t}", step=S).status)
with open(os.path.join(DATA, "stall.json"), "w") as f:
    json.dump(out, f, indent=1)
