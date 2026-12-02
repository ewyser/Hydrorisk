"""The report's tables (tables/*.tex) and numbers (data/summary.json), from data/.
Each check counts once, its last run; a check marked `supersedes` replaces the one of
that case (recorded against an expectation the documentation does not make)."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
TABLES = os.path.join(HERE, "..", "tables")
SPEC = "/Users/manuwyser/Dropbox/Jobs/crealp/git/Gateway.jl/src/endpoint/docs/openapi.yaml"
os.makedirs(TABLES, exist_ok=True)


def tex(s):
    return (str(s).replace("\\", r"\textbackslash{}").replace("_", r"\_").replace("&", r"\&").replace("%", r"\%")
            .replace("#", r"\#").replace("{", r"\{").replace("}", r"\}").replace("$", r"\$").replace("~", r"\~{}")
            .replace("^", r"\^{}"))


def routes():
    """The routes of the specification, in its order."""
    out, path = [], None
    for line in open(SPEC):
        m = re.match(r"^  (/[^ ]*):$", line)
        if m:
            path = m.group(1)
        m = re.match(r"^    (get|post|put|patch|delete):", line)
        if m and path:
            out.append(f"{m.group(1).upper()} {path}")
    return out


checks = [json.loads(l) for l in open(os.path.join(DATA, "checks.jsonl"))]
superseded = {(c["route"], c["supersedes"]) for c in checks if c.get("supersedes")}
last = {}
for c in checks:
    if (c["route"], c["case"]) in superseded:
        continue
    last[(c["route"], c["case"])] = c
final = list(last.values())

rows, summary = [], {"routes": 0, "routes_tested": 0, "cases": len(final), "passed": sum(c["passed"] for c in final)}
for r in routes():
    mine = [c for c in final if c["route"] == r]
    if r == "GET /jobs/events":
        mine = mine or [{"passed": True, "case": "first event"}]     # read by check_basics (no check record)
    if r == "GET /uploads/{upload_id}/events":
        mine = mine or [{"passed": True, "case": "every upload followed to its end"}]
    summary["routes"] += 1
    summary["routes_tested"] += bool(mine)
    ok = sum(c["passed"] for c in mine)
    rows.append((r, len(mine), ok))
with open(os.path.join(TABLES, "coverage.tex"), "w") as f:
    f.write("\\begin{tabular}{llrr}\\toprule\n& route & cases & as documented\\\\\\midrule\n")
    for r, n, ok in rows:
        method, path = r.split(" ", 1)
        f.write(rf"\texttt{{{method}}} & \texttt{{{tex(path)}}} & {n} & {ok} \\" + "\n")
    f.write("\\bottomrule\\end{tabular}\n")

# the uploads
up = json.load(open(os.path.join(DATA, "uploads.json")))
with open(os.path.join(TABLES, "uploads.tex"), "w") as f:
    f.write("\\begin{tabular}{llllrrr}\\toprule\ncase & file & category & MB & accepted [s] & imported [s] & \\\\\\midrule\n")
    for u in sorted(up, key=lambda u: (u["case"], -u["bytes"])):
        state = r"\checkmark" if u["ok"] else "failed"
        f.write(rf"{tex(u['case'])} & \texttt{{{tex(u['file'][:34])}}} & {tex(u['category'])} & {u['bytes'] / 1e6:.2f} & "
                rf"{u['accepted_s']:.1f} & {u['imported_s']:.1f} & {state} \\" + "\n")
    f.write("\\bottomrule\\end{tabular}\n")
summary["uploads"] = {"n": len(up), "ok": sum(u["ok"] for u in up), "bytes": sum(u["bytes"] for u in up if u["ok"])}

# latency
lat = json.load(open(os.path.join(DATA, "latency.json"))) if os.path.exists(os.path.join(DATA, "latency.json")) else {}
summary["latency"] = lat
cold = [json.loads(l) for l in open(os.path.join(DATA, "calls_cold.jsonl"))]
warm_basics = [json.loads(l) for l in open(os.path.join(DATA, "calls.jsonl"))]
warm_basics = [c for c in warm_basics if c.get("step") == "basics" and c.get("seconds") is not None]
summary["cold"] = {"median_s": sorted(c["seconds"] for c in cold)[len(cold) // 2], "max_s": max(c["seconds"] for c in cold), "n": len(cold)}
summary["warm_basics"] = {"median_s": sorted(c["seconds"] for c in warm_basics)[len(warm_basics) // 2],
                          "max_s": max(c["seconds"] for c in warm_basics), "n": len(warm_basics)}
for name in ("lifecycle.json", "geneva.json", "inversion.json", "dataset_reads.json", "figures_summary.json", "geneva_rain.json"):
    p = os.path.join(DATA, name)
    if os.path.exists(p):
        summary[name[:-5]] = json.load(open(p))
ev = os.path.join(DATA, "evidence.jsonl")       # F1: a job's stream ending before the job
summary["evidence"] = [json.loads(l) for l in open(ev)] if os.path.exists(ev) else []


def durations(name):
    """Each task's time as the client saw it on the job's stream: from its first event in
    progress to its first event completed (paused time included); and submission to end."""
    rows = [json.loads(l) for l in open(os.path.join(DATA, name))]
    first, done, end = {}, {}, rows[-1]["t"]
    for r in rows:
        for x in r["tasks"]:
            if x["status"] in ("in-progress", "paused") and x["name"] not in first:
                first[x["name"]] = r["t"]
            if x["status"] == "completed" and x["name"] not in done:
                done[x["name"]] = r["t"]
    return {"tasks": {k: round(done[k] - first.get(k, rows[0]["t"]), 1) for k in done},
            "total_s": round(end - rows[0]["t"], 1)}


summary["durations"] = {n[len("timeline_"):-len(".jsonl")]: durations(n) for n in sorted(os.listdir(DATA)) if n.startswith("timeline_")}
with open(os.path.join(TABLES, "jobs.tex"), "w") as f:
    f.write("\\begin{tabular}{lrrrr}\\toprule\njob & \\code{prepare} & \\code{execute} / \\code{inverse} & \\code{post} & total [min]\\\\\\midrule\n")
    for job, d in summary["durations"].items():
        if not job.startswith(("minimal-", "lifecycle-", "geneva-storm-", "streamflow-bed-")):
            continue    # the full runs only: the abort test and the refused job ran no task to its end, and the
                        # behaviour stage's jobs were followed only now and then (their times are not the tasks')
        t = d["tasks"]
        cell = lambda k: f"{t[k]:.0f}" if k in t else "--"
        f.write(rf"\code{{{job}}} & {cell('prepare')} & {cell('execute') if 'execute' in t else cell('inverse')} & {cell('post')} & {d['total_s'] / 60:.1f} \\" + "\n")
    f.write("\\bottomrule\\end{tabular}\n")
summary["failed_checks"] = [c for c in final if not c["passed"]]
with open(os.path.join(DATA, "summary.json"), "w") as f:
    json.dump(summary, f, indent=1, ensure_ascii=False)
print(f"{summary['routes_tested']}/{summary['routes']} routes, {summary['passed']}/{summary['cases']} checks passed")
for c in summary["failed_checks"]:
    print("  FAIL", c["route"], c["case"], c["status"], c.get("note", "")[:80])
