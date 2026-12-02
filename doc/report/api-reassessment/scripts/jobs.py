"""Jobs through the API: the configurations of the two cases, started from the job
catalog's templates (GET /catalogs/job_catalog, `templates`: no field guessed, no
job.json) and filled with the user's datasets as GET /datasets lists them, with the solver
and inversion settings of the first assessment, so that the runs compare; submission, and
following a job on its event stream (each event written to data/timeline_<id>.jsonl, for
the performance figures)."""
import json
import os
import time

from client import DATA, call, events, log

# the first assessment's solver settings (over the template's: the rest are its defaults)
SOLVER = {
    "save": {"cond": True, "what": ["U", "Umax", "tmax"]},
    "time": {"CFL": 0.5, "vmax": 20, "adapt": True, "ϵdry": 1e-6},
    "dtype": 32,
    "solver": {"rheo": "newtonian", "state": "CN", "scheme": "collocated", "update": "split"},
    "backend": {"select": "device", "distributed": False},
}
# the bathymetry inversion's settings of the November runs on this reach (job sunny-delta)
INVERSE = {"leg": 30, "alpha": 1, "memory": 3, "lateral": 1.5, "max_time": 1800, "min_depth": 0.01, "smoothing": 1,
           "tolerance": 0.02, "continuity": 0, "iterations": 30, "relaxation": 0.5, "steady_tol": 0.005,
           "window": {"srid": 2056, "xmin": 2499163.1707, "xmax": 2499331.5195, "ymin": 1112676.7071, "ymax": 1113076.3043}}
_templates = {}


def template(workflow):
    """A copy of the job catalog's template of `workflow`."""
    if not _templates:
        _templates.update(call("GET", "/catalogs/job_catalog", step="jobs").json()["templates"])
    return json.loads(json.dumps(_templates[workflow]))


def merged(base, over):
    """`over` over `base`, section by section."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merged(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def datasets():
    """The user's datasets by name: name -> data_table."""
    return {d["name"]: d["data_table"] for d in call("GET", "/datasets", step="jobs").json()}


def period(start, end):
    """The temporal extent from two 'yyyy-mm-ddTHH:MM:SS' strings."""
    (d0, t0), (d1, t1) = start.split("T"), end.split("T")
    return {"date": {"start": d0, "end": d1, "format": "yyyy-mm-dd"}, "time": {"start": t0, "end": t1, "format": "HH:MM:SS"}}


def filled(cfg):
    """`cfg`, checked: no placeholder of the template left."""
    assert "<" not in json.dumps(cfg, ensure_ascii=False), "a placeholder of the template is left"
    return cfg


def geneva(name, start, end, rain, tC=300, results=("h", "hmax", "v", "tmax"), save_as="db"):
    """The Geneva simulation: elevation, land use with its Manning and infiltration
    tables, drains (point inflows), sewers (links), and `rain` (a dataset name)."""
    ds = datasets()
    cfg = template("simulation")
    cfg["job"]["name"] = name
    cfg["source"]["extent"]["temporal"] = period(start, end)
    cfg["source"]["inputs"] = {
        "altitude": {"id": ds["dem"], "name": "dem"},
        "landuse": {"id": ds["landuse"], "name": "landuse"},
        "manning": {"id": ds["manning"], "name": "manning", "field": "CODE_OTEMO"},
        "infiltration": {"id": ds["infiltration"], "name": "infiltration", "field": "CODE_OTEMO"},
        "point": {"id": ds["drains"], "name": "drains"},
        "link": {"id": ds["sewers"], "name": "sewers"},
        "precipitation": {"id": ds[rain], "name": rain},
    }
    cfg["general"]["param"]["tC"] = tC
    cfg["general"]["instr"] = merged(cfg["general"]["instr"], SOLVER)
    cfg["save"] = {"as": save_as, "results": list(results)}
    return filled(cfg)


def inversion(name, save_as="db"):
    """The bathymetry inversion of the StreamFlow Surveyor reach: the altimetry as prior
    bed, the inflow point, the observed velocities and water surface."""
    ds = datasets()
    cfg = template("inversion")
    cfg["job"]["name"] = name
    cfg["source"]["extent"]["temporal"] = period("2026-12-02T12:00:00", "2026-12-02T12:10:00")
    cfg["source"]["inputs"] = {"altitude": {"id": ds["altimetry"], "name": "altimetry"},
                               "point": {"id": ds["flux_input"], "name": "flux_input"}}
    cfg["source"]["observations"] = {
        "velocity_x": {"id": ds["reference_ux_cropped"], "name": "reference_ux_cropped"},
        "velocity_y": {"id": ds["reference_uy_cropped"], "name": "reference_uy_cropped"},
        "water_surface": {"id": ds["observed_water_surface"], "name": "observed_water_surface"}}
    cfg["general"]["instr"] = merged(cfg["general"]["instr"], SOLVER)
    cfg["general"]["inverse"] = merged(cfg["general"]["inverse"], INVERSE)
    cfg["save"]["as"] = save_as
    return filled(cfg)


def task(job, name):
    return next((x for x in job.get("tasks", []) if x.get("name") == name), {})


def done(job):
    """Really over: failed, aborted, or completed with its last task (post) completed.
    Between two tasks the job reads `completed` (Gateway derives it from the task rows,
    all completed so far), and its event stream ends there."""
    if job.get("status") in ("failed", "aborted"):
        return True
    return job.get("status") == "completed" and task(job, "post").get("status") == "completed"


def computing(min_percent):
    """The solver task (execute or inverse) in progress, at `min_percent` or more; or over."""
    def test(job):
        solver = task(job, "execute") or task(job, "inverse")
        return done(job) or (solver.get("status") == "in-progress" and (solver.get("percent") or 0) >= min_percent)
    return test


def follow(id_hash, until, timeout=4 * 3600, step="jobs"):
    """Follow /jobs/{id_hash}/events until `until(job)`; every event goes to
    data/timeline_<id_hash>.jsonl. The stream also ends when the job reads `completed`
    between two tasks: then, unless GET /jobs/{id_hash} shows `until` met, reconnect
    (each such early end counted in data/evidence.jsonl). Returns the last job seen."""
    path = os.path.join(DATA, f"timeline_{id_hash}.jsonl")
    last = {}
    t0 = time.time()

    def keep(t, ev):
        nonlocal last
        last = ev
        with open(path, "a") as f:
            f.write(json.dumps({"t": time.time(), "status": ev.get("status"),
                                "tasks": [{k: x.get(k) for k in ("name", "status", "percent", "step")} for x in ev.get("tasks", [])]}) + "\n")

    while time.time() - t0 < timeout:
        events(f"/jobs/{id_hash}/events", until, timeout=timeout - (time.time() - t0), step=step, keep=keep)
        if last and until(last):
            return last
        r = call("GET", f"/jobs/{id_hash}", step=step)
        if r.status != 200:
            return last
        now = r.json()
        if until(now):
            keep(0, now)
            return now
        log({"t": time.time(), "evidence": "job stream ended before the job did", "job": id_hash,
             "last_event": {"status": last.get("status"), "tasks": [(x["name"], x["status"]) for x in last.get("tasks", [])]},
             "get_after": {"status": now.get("status"), "tasks": [(x["name"], x["status"]) for x in now.get("tasks", [])]}},
            "evidence.jsonl")
        time.sleep(1)
    return last
