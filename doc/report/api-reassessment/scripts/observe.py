"""For the restart tests (stage 8): submit a short Geneva job, or watch one, through the API.

  python3 observe.py submit <name> [minutes]          prints its id_hash
  python3 observe.py until <id_hash> <percent>        waits until execute is at <percent> or more
  python3 observe.py watch <id_hash> <seconds> <tag>  its status and tasks every 2 s, to data/restart_<tag>.jsonl
  python3 observe.py follow <id_hash> <seconds> <tag> its event stream, reconnecting when it drops,
                                                      each connection and event to data/restart_<tag>.jsonl
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import BASE, DATA, TOKEN, call
from jobs import datasets, period, task

S = "restart"


def record(tag, entry):
    with open(os.path.join(DATA, f"restart_{tag}.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")


def brief(job):
    return {"status": job.get("status"), "err": (job.get("err_msg") or "")[:200],
            "tasks": [(x["name"], x["status"], x.get("percent")) for x in job.get("tasks", [])]}


cmd = sys.argv[1]
if cmd == "submit":
    name, minutes = sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 10
    ds = datasets()
    cfg = {"job": {"name": name},
           "source": {"from": {"db": {}}, "extent": {"temporal": period("2026-12-02T08:00:00", f"2026-12-02T08:{minutes:02d}:00")},
                      "inputs": {"altitude": {"id": ds["dem"]}, "precipitation": {"id": ds["hyetogram"]}}},
           "general": {"param": {"tC": 60}},
           "save": {"results": ["hmax"]}}
    print(call("POST", "/jobs", cfg, step=S).json()["id_hash"])
elif cmd == "until":
    jid, pct = sys.argv[2], float(sys.argv[3])
    while True:
        j = call("GET", f"/jobs/{jid}", step=S).json()
        e = task(j, "execute")
        if (e.get("status") == "in-progress" and (e.get("percent") or 0) >= pct) or j.get("status") in ("failed", "aborted"):
            print(json.dumps(brief(j)))
            break
        time.sleep(1)
elif cmd == "watch":
    jid, seconds, tag = sys.argv[2], float(sys.argv[3]), sys.argv[4]
    t0, last = time.time(), None
    while time.time() - t0 < seconds:
        try:
            r = call("GET", f"/jobs/{jid}", step=S)
            b = brief(r.json()) if r.status == 200 else {"http": r.status}
        except (urllib.error.URLError, ConnectionError) as e:
            b = {"unreachable": str(e)[:80]}
        if b != last:
            record(tag, {"t": round(time.time() - t0, 1), **b})
            print(round(time.time() - t0, 1), json.dumps(b)[:240], flush=True)
            last = b
        time.sleep(2)
elif cmd == "follow":
    jid, seconds, tag = sys.argv[2], float(sys.argv[3]), sys.argv[4]
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            req = urllib.request.Request(f"{BASE}/jobs/{jid}/events", headers={"Authorization": f"Bearer {TOKEN}"})
            with urllib.request.urlopen(req, timeout=30) as r:
                record(tag, {"t": round(time.time() - t0, 1), "connected": r.status})
                for line in r:
                    line = line.decode().strip()
                    if line.startswith("data: "):
                        ev = json.loads(line[6:])
                        record(tag, {"t": round(time.time() - t0, 1), "event": brief(ev)})
                record(tag, {"t": round(time.time() - t0, 1), "stream_ended": True})
        except Exception as e:   # the server gone, or refusing while it starts
            record(tag, {"t": round(time.time() - t0, 1), "error": type(e).__name__, "msg": str(e)[:100]})
        time.sleep(2)
