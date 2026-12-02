"""Stage 7: how the platform behaves beyond each route's contract — a resubmitted job's
results, the queue with one worker, uploads while a job runs and at the same time, a
deleted job's results, pagination edge cases, the event streams' heartbeats, what the
logs and the job folders keep, and whether the token appears in any log. Writes
data/behaviour.json. Run with the daemon idle (one worker)."""
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, USER, call, check, events, upload
from jobs import datasets, done, follow, period

S = "behaviour"
GENEVE = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/Geneve"
LOGS = [p for p in os.environ.get("HYDRORISK_LOGS", "").split(":") if p]
JOBDIR = os.path.join(os.environ.get("OSMOTIC_JOBS", ""), USER)
ended = lambda ev: ev.get("level") == "error" or ev.get("msg", "")[:1] in ("✅", "❌")
out = {}


def short(name, minutes=5, results=("hmax",)):
    """A short Geneva run: elevation and hyetogram, a maximum kept in the database."""
    ds = datasets()
    return {"job": {"name": name},
            "source": {"from": {"db": {}}, "extent": {"temporal": period("2026-12-02T08:00:00", f"2026-12-02T08:{minutes:02d}:00")},
                       "inputs": {"altitude": {"id": ds["dem"]}, "precipitation": {"id": ds["hyetogram"]}}},
            "general": {"param": {"tC": 60 * minutes}},
            "save": {"results": list(results)}}


def results_of(jid):
    return [d for d in call("GET", "/datasets?usage=simulation", step=S).json() if d.get("job_id_hash") == jid]


# ── A. a resubmitted job: its results again, or twice? ─────────────────────────────────
r = call("POST", "/jobs", short("resubmit-results"), step=S)
jid = r.json()["id_hash"]
follow(jid, done, timeout=1800, step=S)
first = results_of(jid)
rp = call("PATCH", f"/jobs/{jid}", {"status": "resubmitted"}, step=S)
t0 = time.time()
while time.time() - t0 < 600:      # until the daemon has taken it again (its first run's rows say completed)
    if call("GET", f"/jobs/{jid}", step=S).json().get("status") == "running":
        break
    time.sleep(1)
follow(jid, done, timeout=1800, step=S)
time.sleep(3)
again = results_of(jid)
out["resubmit"] = {"after_first_run": [d["data_table"] for d in first], "after_resubmit": [d["data_table"] for d in again]}
check("PATCH /jobs/{id_hash}", "resubmitted job with database results", rp, 202, len(again) == len(first),
      note=f"result datasets: {len(first)} after its run, {len(again)} after the resubmitted run"
           + (" (the first run's kept: duplicates)" if len(again) > len(first) else ""))

# ── E. a deleted job's results ────────────────────────────────────────────────────────
tables = [d["data_table"] for d in again]
r = call("DELETE", f"/jobs/{jid}", step=S)
left = [t for t in tables if call("GET", f"/datasets/{t}/bands", step=S).status == 200]
out["delete_job_results_left"] = left
check("DELETE /jobs/{id_hash}", "its result datasets go with it (documented)", r, 204, not left,
      note=f"{len(tables)} result dataset(s), {len(left)} left; folder {'LEFT' if os.path.exists(os.path.join(JOBDIR, jid)) else 'gone'}")

# ── B. the queue, one worker: two jobs submitted at once ──────────────────────────────
t0 = time.time()
ids = [call("POST", "/jobs", short(f"queue-{k}"), step=S).json()["id_hash"] for k in (1, 2)]
states = []
while True:
    js = {j["id_hash"]: j for j in call("GET", "/jobs", step=S).json() if j["id_hash"] in ids}
    states.append((round(time.time() - t0, 1), [js[i]["status"] for i in ids]))
    if all(done(js[i]) for i in ids):
        break
    if time.time() - t0 > 1800:
        break
    time.sleep(2)
both_running = any(s == ["running", "running"] for _, s in states)
second_waited = next((t for t, s in states if s[1] not in ("submitted", "fetched")), None)
out["queue"] = {"states": states[::5], "second_started_after_s": second_waited, "both_running_at_once": both_running}
check("GET /jobs", "two jobs, one worker: run one after the other", call("GET", "/jobs", step=S), 200, not both_running,
      note=f"the second left the queue after {second_waited} s; final {states[-1][1]}")
for i in ids:
    for d in results_of(i):
        call("DELETE", f"/datasets/{d['data_table']}", step=S)
    call("DELETE", f"/jobs/{i}", step=S)

# ── C. an upload while a job computes, D. three uploads at once ──────────────────────
def timed_upload(path, category, into, key):
    t = time.perf_counter()
    r, uid = upload(path, category, step=S)
    events(f"/uploads/{uid}/events", ended, timeout=900, step=S)
    st = call("GET", f"/uploads/{uid}", step=S).json()
    into[key] = {"seconds": round(time.perf_counter() - t, 2), "status": st["status"],
                 "tables": [d["data_table"] for d in st["datasets"]]}

idle = {}
timed_upload(f"{GENEVE}/landuse.tif", "landuse", idle, "idle")
jid = call("POST", "/jobs", short("busy", minutes=10), step=S).json()["id_hash"]
follow(jid, lambda j: done(j) or any(x["name"] == "execute" and x["status"] == "in-progress" for x in j.get("tasks", [])), step=S)
busy = {}
timed_upload(f"{GENEVE}/landuse.tif", "landuse", busy, "busy")
together, threads = {}, []
for k in range(3):
    th = threading.Thread(target=timed_upload, args=(f"{GENEVE}/landuse.tif", "landuse", together, k))
    th.start()
    threads.append(th)
t = time.perf_counter()
for th in threads:
    th.join()
wall = time.perf_counter() - t
follow(jid, done, timeout=1800, step=S)
out["uploads"] = {"idle": idle["idle"], "while_job_runs": busy["busy"], "three_at_once": together, "three_wall_s": round(wall, 2)}
check("POST /datasets", "an upload while a job computes", call("GET", "/users/me", step=S), 200, busy["busy"]["status"] == "completed",
      note=f"{busy['busy']['seconds']} s (idle {idle['idle']['seconds']} s)")
check("POST /datasets", "three uploads at once", call("GET", "/users/me", step=S), 200,
      all(v["status"] == "completed" and len(v["tables"]) == 1 for v in together.values()),
      note=f"each {', '.join(str(v['seconds']) for v in together.values())} s, {wall:.1f} s in all")
for v in [idle["idle"], busy["busy"], *together.values()]:
    for t_ in v["tables"]:
        call("DELETE", f"/datasets/{t_}", step=S)
for d in results_of(jid):
    call("DELETE", f"/datasets/{d['data_table']}", step=S)
call("DELETE", f"/jobs/{jid}", step=S)

# ── F. pagination edge cases ─────────────────────────────────────────────────────────
for q, expected in [("limit=0", 400), ("limit=-1", 400), ("limit=abc", 400), ("offset=-5", 400),
                    ("offset=1000", 200), ("limit=1000000", 200)]:
    r = call("GET", f"/datasets?{q}", step=S)
    check("GET /datasets", q, r, expected, note=f"{r.status} X-Total-Count {r.headers.get('X-Total-Count')}, {len(r.body)} bytes: {r.body.decode()[:60]}")
r = call("GET", "/datasets?usage=nonsense", step=S)
check("GET /datasets", "usage=nonsense", r, 400, note=r.body.decode()[:80])

# ── I. requests at once: 16 listings in parallel; the user while a 567 MB download runs ─
def timed_get(path, into, key):
    t = time.perf_counter()
    r = call("GET", path, step=S)
    into[key] = (r.status, round(time.perf_counter() - t, 3), len(r.body))

alone = {}
for k in range(8):
    timed_get("/datasets", alone, k)
par, threads = {}, [threading.Thread(target=timed_get, args=("/datasets", {}, 0))]
threads = [threading.Thread(target=timed_get, args=("/datasets", par, k)) for k in range(16)]
t = time.perf_counter()
[th.start() for th in threads]
[th.join() for th in threads]
par_wall = time.perf_counter() - t
radar = next(d["data_table"] for d in call("GET", "/datasets", step=S).json() if d["name"].startswith("CHCPC"))
big, during = {}, {}
th = threading.Thread(target=timed_get, args=(f"/datasets/{radar}/file", big, "radar"))
th.start()
k = 0
while th.is_alive():
    timed_get("/users/me", during, k)
    k += 1
    time.sleep(0.2)
th.join()
out["concurrency"] = {"alone_s": sorted(v[1] for v in alone.values()), "parallel_16_s": sorted(v[1] for v in par.values()),
                      "parallel_16_wall_s": round(par_wall, 2), "download": big["radar"],
                      "user_during_download_s": [v[1] for v in during.values()]}
check("GET /datasets", "16 at once", call("GET", "/users/me", step=S), 200, all(v[0] == 200 for v in par.values()),
      note=f"each {min(v[1] for v in par.values()):.2f}-{max(v[1] for v in par.values()):.2f} s, {par_wall:.2f} s in all "
           f"(alone {sorted(v[1] for v in alone.values())[4]:.2f} s)")
check("GET /users/me", "while 567 MB download", call("GET", "/users/me", step=S), 200, True,
      note=f"{len(during)} requests, {min(v[1] for v in during.values()):.2f}-{max(v[1] for v in during.values()):.2f} s "
           f"during the {big['radar'][1]:.1f} s download")

# ── H. the event streams' heartbeats (from the client's log) ─────────────────────────
sse = [json.loads(l) for l in open(os.path.join(DATA, "calls.jsonl")) if '"SSE"' in l]
long_ = [c for c in sse if c.get("seconds", 0) > 60]
out["heartbeats"] = {"streams": len(sse), "longer_than_60_s": len(long_),
                     "seconds_per_heartbeat": [round(c["seconds"] / c["heartbeats"], 1) for c in long_ if c.get("heartbeats")][:20]}

# ── G. the token in a log? ───────────────────────────────────────────────────────────
token = open(os.path.expanduser(f"~/.hydrorisk/{USER}.token")).read().strip()
found = {}
for p in LOGS:
    for root, _, files in os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), None, [os.path.basename(p)])]:
        for f in files:
            path = os.path.join(root, f)
            try:
                if token in open(path, errors="ignore").read():
                    found[path] = True
            except OSError:
                pass
out["token_in_logs"] = sorted(found)
print(f"{'PASS' if not found else 'FAIL'}  the token in no log ({len(LOGS)} places searched): {sorted(found)}")

with open(os.path.join(DATA, "behaviour.json"), "w") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)
print(json.dumps({k: v for k, v in out.items() if k != "queue"}, ensure_ascii=False)[:1500])
