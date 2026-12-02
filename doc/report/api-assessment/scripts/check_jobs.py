"""Stage 4: the job routes. Submissions refused (and why); a short Geneva job (rain from
the hyetogram, results as files) paused, resumed, completed, its files downloaded,
resubmitted and deleted; another aborted, resubmitted, aborted again and deleted.
Writes data/lifecycle.json."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check, log
from jobs import computing, done, follow, geneva, task

S = "jobs"
HDF5 = b"\x89HDF\r\n\x1a\n"    # the first bytes of an HDF5 file
out = {}




base = geneva("lifecycle", "2026-12-02T08:00:00", "2026-12-02T08:30:00", "hyetogram", tC=60,
              results=("h", "hmax"), save_as="file")

# refused submissions
r = call("POST", "/jobs", base, token=None, step=S)
check("POST /jobs", "no token", r, 401)
r = call("POST", "/jobs", b"{not json", {"Content-Type": "application/json"}, step=S)
check("POST /jobs", "not JSON", r, 400, note=r.body.decode()[:80])
for case, edit, expected in [
    ("name with a space and !", lambda c: c["job"].update(name="bad name!"), 400),
    ("name of 49 characters", lambda c: c["job"].update(name="x" * 49), 400),
    ("unknown dataset", lambda c: c["source"]["inputs"]["landuse"].update(id="raster_00000000_0000_0000_0000_000000000000"), 422),
    ("another user's dataset", lambda c: c["source"]["inputs"]["altitude"].update(id="raster_1a7b877c_23ac_44d8_8146_01eb4b460c2f"), 422),
    ("unknown result variable", lambda c: c["save"].update(results=["h", "no_such_result"]), 422),
    ("save.as cloud", lambda c: c["save"].update({"as": "cloud"}), 422),
]:
    cfg = json.loads(json.dumps(base))
    edit(cfg)
    r = call("POST", "/jobs", cfg, step=S)
    check("POST /jobs", case, r, expected, note=r.body.decode()[:100])
big = json.loads(json.dumps(base))
big["general"]["param"]["padding"] = "x" * (1100 * 1024)
r = call("POST", "/jobs", big, step=S)
check("POST /jobs", "body over 1 MB", r, 413, note=r.body.decode(errors="replace")[:80])

# job.json left out, as the documentation allows: accepted, then failed in the daemon
cfg = json.loads(json.dumps(base))
cfg["job"].pop("json")
cfg["job"]["name"] = "without-job-json"
r = call("POST", "/jobs", cfg, step=S)
nid = r.json().get("id_hash")
job = follow(nid, done, timeout=300, step=S)
err = (job.get("err_msg") or call("GET", f"/jobs/{nid}", step=S).json().get("err_msg") or "")
check("POST /jobs", "without job.json (documented as informational)", r, 201, job.get("status") == "failed",
      note=f"accepted, then {job.get('status')} in the daemon: {err[err.find('ERROR'):][:60] if 'ERROR' in err else err[:60]} ({len(err)} characters)")
out["without_job_json_err_chars"] = len(err)
call("DELETE", f"/jobs/{nid}", step=S)

# the short job: submitted, paused, resumed, completed
t0 = time.time()
r = call("POST", "/jobs", base, step=S)
check("POST /jobs", "lifecycle job", r, 201, "Location" in r.headers, note=f"Location {r.headers.get('Location')}")
job = r.json()
jid = job.get("id_hash") or job.get("job", {}).get("hash") or r.headers.get("Location", "").rsplit("/", 1)[-1]
out["lifecycle_id"] = jid
r = call("POST", "/jobs", base, step=S)
check("POST /jobs", "same name again", r, 409, note=r.body.decode()[:80])
r = call("GET", f"/jobs/{jid}", step=S)
check("GET /jobs/{id_hash}", "the job", r, 200, note=f"status {r.json().get('status')}")
r = call("GET", "/jobs", step=S)
check("GET /jobs", "one job", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")

job = follow(jid, computing(20), step=S)
out["running_after_s"] = round(time.time() - t0, 1)
at = task(job, "execute").get("percent")
tp = time.time()
r = call("PATCH", f"/jobs/{jid}", {"status": "paused"}, step=S)
check("PATCH /jobs/{id_hash}", f"pause at {at} %", r, 200, note=r.body.decode()[:80])
job = follow(jid, lambda j: j.get("status") in ("paused", "completed", "failed", "aborted"), step=S)
out["pause_s"] = round(time.time() - tp, 1)
out["paused_at_percent"] = task(job, "execute").get("percent")
print(f"      paused {out['pause_s']} s after the request, execute at {out['paused_at_percent']} %: {job.get('status')}")
r = call("PATCH", f"/jobs/{jid}", {"status": "paused"}, step=S)
check("PATCH /jobs/{id_hash}", "pause a paused job", r, 409, note=r.body.decode()[:80])
time.sleep(5)
tr = time.time()
r = call("PATCH", f"/jobs/{jid}", {"status": "resumed"}, step=S)
check("PATCH /jobs/{id_hash}", "resume", r, 202, note=r.body.decode()[:80])
first = {}


def resumed(job):
    if not first and task(job, "execute").get("status") == "in-progress":
        first.update(percent=task(job, "execute").get("percent"), after_s=round(time.time() - tr, 1))
    return done(job)


job = follow(jid, resumed, step=S)
out["resumed_first_percent"], out["resume_running_after_s"] = first.get("percent"), first.get("after_s")
out["lifecycle_status"] = job.get("status")
out["lifecycle_total_s"] = round(time.time() - t0, 1)
print(f"      resumed at {first.get('percent')} % (paused at {out['paused_at_percent']} %), ended {job.get('status')}")
check("GET /jobs/{id_hash}/events", "the job to its end", call("GET", f"/jobs/{jid}", step=S), 200, job.get("status") == "completed",
      note=f"{job.get('status')}; tasks " + ", ".join(f"{x['name']} {x.get('status')}" for x in job.get("tasks", [])))

# its result files
r = call("GET", f"/jobs/{jid}/files", step=S)
files = r.json() if r.status == 200 else []
check("GET /jobs/{id_hash}/files", "results as files", r, 200, len(files) > 0, note=json.dumps(files)[:150])
out["files"] = files
for f in (files if isinstance(files, list) else files.get("files", [])):
    r = call("GET", f"/jobs/{jid}/files/{f['name']}", step=S)
    check("GET /jobs/{id_hash}/files/{name}", f["name"], r, 200, len(r.body) == f["size"] and r.body[:8] == b"\x89HDF\r\n\x1a\n",
          note=f"{len(r.body) / 1e6:.2f} MB in {r.seconds:.2f} s, HDF5 {'signature' if r.body[:8] == HDF5 else 'MISSING'}")
r = call("GET", f"/jobs/{jid}/files/no_such_file.h5", step=S)
check("GET /jobs/{id_hash}/files/{name}", "unknown file", r, 404)
r = call("GET", f"/jobs/{jid}/files/..%2F..%2Fconfig.json", step=S)
check("GET /jobs/{id_hash}/files/{name}", "path outside the folder", r, 404)
r = call("GET", "/datasets?usage=simulation", step=S)
check("GET /datasets", "no result datasets (save.as file)", r, 200, r.headers.get("X-Total-Count") == "0")

r = call("PATCH", f"/jobs/{jid}", {"status": "dancing"}, step=S)
check("PATCH /jobs/{id_hash}", "unknown status", r, 422, note=r.body.decode()[:80])
r = call("PATCH", "/jobs/no-such-job-12345678", {"status": "aborted"}, step=S)
check("PATCH /jobs/{id_hash}", "unknown job", r, 404)
r = call("PATCH", f"/jobs/{jid}", {"status": "resubmitted"}, step=S)
check("PATCH /jobs/{id_hash}", "resubmit a completed job", r, 202, note=r.body.decode()[:100])
job = follow(jid, done, timeout=600, step=S)
out["resubmit_completed_status"] = job.get("status")
r = call("DELETE", f"/jobs/{jid}", step=S)
check("DELETE /jobs/{id_hash}", "completed job", r, 204)
r = call("GET", f"/jobs/{jid}", step=S)
check("GET /jobs/{id_hash}", "deleted job", r, 404)
r = call("GET", f"/jobs/{jid}/files", step=S)
check("GET /jobs/{id_hash}/files", "deleted job", r, 404)

# abort, resubmit, abort again, delete
cfg = json.loads(json.dumps(base))
cfg["job"]["name"] = "abort-test"
cfg["save"]["as"] = "db"
r = call("POST", "/jobs", cfg, step=S)
aid = r.json().get("id_hash") or r.headers.get("Location", "").rsplit("/", 1)[-1]
out["abort_id"] = aid
follow(aid, computing(5), step=S)
r = call("DELETE", f"/jobs/{aid}", step=S)
check("DELETE /jobs/{id_hash}", "running job", r, 409, note=r.body.decode()[:80])
ta = time.time()
r = call("PATCH", f"/jobs/{aid}", {"status": "aborted"}, step=S)
check("PATCH /jobs/{id_hash}", "abort a running job", r, 200, note=r.body.decode()[:80])
job = follow(aid, done, step=S)
out["abort_s"] = round(time.time() - ta, 1)
print(f"      aborted {out['abort_s']} s after the request: {job.get('status')}")
r = call("PATCH", f"/jobs/{aid}", {"status": "resubmitted"}, step=S)
check("PATCH /jobs/{id_hash}", "resubmit an aborted job", r, 202, note=r.body.decode()[:80])
job = follow(aid, computing(1), step=S)
out["resubmitted_runs"] = task(job, "execute").get("status") == "in-progress"
r = call("PATCH", f"/jobs/{aid}", {"status": "aborted"}, step=S)
check("PATCH /jobs/{id_hash}", "abort it again", r, 200)
job = follow(aid, done, step=S)
r = call("DELETE", f"/jobs/{aid}", step=S)
check("DELETE /jobs/{id_hash}", "aborted job", r, 204)

with open(os.path.join(DATA, "lifecycle.json"), "w") as f:
    json.dump(out, f, indent=1)
print(json.dumps(out))
