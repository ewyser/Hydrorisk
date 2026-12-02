"""The report's figures, from data/ (python3 figures.py, from scripts/). Colors: the
reference palette of the dataviz guidance (categorical blue, orange; sequential blue;
diverging blue - gray - red), every series labeled."""
import json
import os
import re
import statistics

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
FIGS = os.path.join(HERE, "..", "figs")
os.makedirs(FIGS, exist_ok=True)
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
SEQ = LinearSegmentedColormap.from_list("seq", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])
DIV = LinearSegmentedColormap.from_list("div", ["#0e3d7e", "#338ced", "#efefef", "#ec4647", "#8f1d1e"])
plt.rcParams.update({"font.size": 8, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
                     "savefig.dpi": 200, "savefig.bbox": "tight", "font.family": "serif"})


def jsonl(name):
    path = os.path.join(DATA, name)
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def route(method, path):
    """A call's route, as the specification names it."""
    p = re.sub(r"^/datasets/(raster|vector|table)_[0-9a-f_]+", "/datasets/{table}", path)
    p = re.sub(r"^/jobs/(?!events$)[A-Za-z0-9_-]+", "/jobs/{id_hash}", p)
    p = re.sub(r"/bands/[^/]+$", "/bands/{rid}", p)
    p = re.sub(r"/columns/[^/]+/bounds", "/columns/{col}/bounds", p)
    p = re.sub(r"/uploads/[^/]+/events", "/uploads/{upload_id}/events", p)
    p = re.sub(r"^/uploads/(?!\{)[^/]+$", "/uploads/{upload_id}", p)
    p = re.sub(r"/files/[^/]+$", "/files/{name}", p)
    p = re.sub(r"/catalogs/[^/]+", "/catalogs/{name}", p)
    return f"{method} {p}"


def latency():
    """Response time of every request, by route: warm (all stages), and the first
    requests after Gateway started (cold)."""
    warm = [c for c in jsonl("calls.jsonl") if c.get("method") != "SSE" and c.get("seconds") is not None]
    cold = [c for c in jsonl("calls_cold.jsonl") if c.get("method") != "SSE"]
    routes = {}
    for c in warm:
        routes.setdefault(route(c["method"], c["path"]), []).append(c["seconds"])
    names = sorted(routes, key=lambda r: statistics.median(routes[r]))
    fig, ax = plt.subplots(figsize=(6.3, 0.19 * len(names) + 0.8))
    for i, r in enumerate(names):
        ax.scatter(routes[r], [i] * len(routes[r]), s=9, color=BLUE, alpha=0.55, linewidths=0, zorder=3)
        ax.plot([statistics.median(routes[r])] * 2, [i - 0.32, i + 0.32], color=INK, lw=1.2, zorder=4)
    first = {}
    for c in cold:
        first.setdefault(route(c["method"], c["path"]), c["seconds"])
    for r, s in first.items():
        if r in names:
            ax.scatter([s], [names.index(r)], s=16, marker="D", color=ORANGE, linewidths=0, zorder=5)
    ax.set_yticks(range(len(names)), [n.replace("{", r"{").replace("}", r"}") for n in names], fontsize=6.5)
    ax.set_xscale("log")
    ax.set_xlabel("response time [s] (log scale)")
    ax.scatter([], [], s=9, color=BLUE, label="request (warm)")
    ax.plot([], [], color=INK, lw=1.2, label="median (warm)")
    ax.scatter([], [], s=16, marker="D", color=ORANGE, label="first request after start (cold)")
    ax.legend(loc="lower right", fontsize=7)
    ax.grid(axis="y", visible=False)
    fig.savefig(os.path.join(FIGS, "latency.pdf"))
    plt.close(fig)
    return {r: {"n": len(routes[r]), "median_s": statistics.median(routes[r]), "max_s": max(routes[r])} for r in names}


def uploads():
    """Each upload: accepted (the 202 answer) and imported (the stream's last message)."""
    u = [x for x in json.load(open(os.path.join(DATA, "uploads.json")))]
    u = sorted(u, key=lambda x: x["bytes"])
    fig, ax = plt.subplots(figsize=(6.3, 0.22 * len(u) + 0.7))
    for i, x in enumerate(u):
        ax.plot([x["accepted_s"], x["imported_s"]], [i, i], color=GRID, lw=2, zorder=2)
        ax.scatter([x["accepted_s"]], [i], s=14, color=BLUE, zorder=3, linewidths=0)
        ax.scatter([x["imported_s"]], [i], s=14, color=ORANGE if x["ok"] else INK2, marker="o" if x["ok"] else "x", zorder=3)
    labels = [f"{x['file'][:34]}  ({x['bytes'] / 1e6:.2f} MB)" for x in u]
    ax.set_yticks(range(len(u)), labels, fontsize=6.5)
    ax.set_xscale("log")
    ax.set_xlabel("time from the request [s] (log scale)")
    ax.scatter([], [], s=14, color=BLUE, label="accepted (202)")
    ax.scatter([], [], s=14, color=ORANGE, label="imported (done on the stream)")
    ax.scatter([], [], s=14, color=INK2, marker="x", label="failed")
    ax.legend(loc="upper left", fontsize=7)
    ax.grid(axis="y", visible=False)
    fig.savefig(os.path.join(FIGS, "uploads.pdf"))
    plt.close(fig)


def timeline(name, out, title):
    """A job's tasks, progress [%] against time from its submission, as its event
    stream reported them; pausing and paused shaded, a transient `completed` marked."""
    rows = jsonl(name)
    if not rows:
        return None
    t0 = rows[0]["t"]
    fig, ax = plt.subplots(figsize=(6.3, 2.2))
    colors = {"prepare": BLUE, "execute": ORANGE, "inverse": ORANGE, "post": AQUA}
    series = {}
    for r in rows:
        for x in r["tasks"]:
            if x.get("percent") is not None:
                series.setdefault(x["name"], []).append(((r["t"] - t0) / 60, x["percent"]))
    if not series:
        plt.close(fig)
        return None
    for task, pts in series.items():
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=colors.get(task, INK2), lw=2, label=task, drawstyle="steps-post")
    paused = [(r["t"] - t0) / 60 for r in rows if r["status"] in ("pausing", "paused")]
    if paused:
        ax.axvspan(min(paused), max(paused), color=GRID, zorder=0, label="pausing / paused")
    early = [(r["t"] - t0) / 60 for r in rows if r["status"] == "completed" and not any(
        x["name"] == "post" and x["status"] == "completed" for x in r["tasks"])]
    for t in early:
        ax.axvline(t, color=INK, lw=0.8, ls=":")
    if early:
        ax.plot([], [], color=INK, lw=0.8, ls=":", label="job reads 'completed' (post not done)")
    ax.set_xlabel("time from submission [min]")
    ax.set_ylabel("task progress [%]")
    ax.set_ylim(-3, 103)
    ax.set_title(title, fontsize=8, loc="left", color=INK)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.28), fontsize=6.5, ncol=4)
    fig.savefig(os.path.join(FIGS, out))
    plt.close(fig)
    end = rows[-1]["t"] - t0
    return {"minutes": end / 60, "early_completed": len(early)}


def hillshade(z, dx):
    gy, gx = np.gradient(z, dx)
    slope, aspect = np.arctan(np.hypot(gx, gy)), np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(45)
    return np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect), 0, 1)


def geneva():
    """The Geneva storm: rain at Geneva per radar step, and the maximum depth."""
    path = os.path.join(DATA, "geneva_maps.npz")
    rain = os.path.join(DATA, "geneva_rain.json")
    if not os.path.exists(path):
        return
    m = np.load(path)
    fig = plt.figure(figsize=(6.3, 3.4))
    series = os.path.join(DATA, "geneva_series.json")
    if os.path.exists(rain) and os.path.exists(series):
        import datetime as dt
        import matplotlib.dates as mdates
        r, s = json.load(open(rain)), json.load(open(series))
        top = fig.add_axes([0.09, 0.56, 0.36, 0.36])
        low = fig.add_axes([0.09, 0.12, 0.36, 0.36], sharex=top)
        ends = [dt.datetime.fromisoformat(e) for e in r["end"]]
        top.bar(ends, r["mm_h"], width=dt.timedelta(minutes=4), align="edge", color=BLUE)
        top.set_ylabel("rain [mm/h]")
        top.set_title("radar rain at Geneva (CombiPrecip, 5 min)", fontsize=7.5, loc="left")
        top.grid(axis="x", visible=False)
        plt.setp(top.get_xticklabels(), visible=False)
        times = [dt.datetime.fromisoformat(t) for t in s["start"]]
        low.plot(times, [v / 1e3 for v in s["volume_m3"]], color=ORANGE, lw=2, marker="o", ms=3)
        low.set_ylabel("water [10$^3$ m$^3$]")
        low.set_title("water on the ground, each saved state", fontsize=7.5, loc="left")
        low.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
        low.set_xlabel("25 June 2024")
    h = m["height_max"]
    ax = fig.add_axes([0.52, 0.06, 0.46, 0.9])
    ax.imshow(m["hillshade"], cmap="gray", vmin=0, vmax=306)
    h = h.astype(np.float32)
    show = np.where(h > 0.02, h, np.nan)
    im = ax.imshow(show, cmap=SEQ, vmin=0.02, vmax=np.nanpercentile(show, 99))
    ax.set_xticks([]), ax.set_yticks([])
    ax.set_title("maximum water depth [m] (≥ 2 cm shown)", fontsize=7.5, loc="left")
    fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    fig.savefig(os.path.join(FIGS, "geneva.pdf"))
    plt.close(fig)


def misfits():
    """The inversion's misfit after each iteration, as its progress messages on the job's
    stream report it: 'previous: velocity off by .. m/s (.. %) · water surface off by .. cm (.. %)'."""
    names = [n for n in os.listdir(DATA) if n.startswith("timeline_streamflow-bed")]
    if not names:
        return None
    pat = re.compile(r"iteration (\d+)/(\d+).*?previous: velocity off by ([0-9.]+) m/s \(([0-9.]+) %\)"
                     r"(?: · water surface off by ([0-9.]+) cm \(([0-9.]+) %\))?")
    its = {}
    for r in jsonl(sorted(names)[-1]):
        for x in r["tasks"]:
            m = pat.search(x.get("step") or "")
            if m:
                k = int(m.group(1)) - 1
                its[k] = {"velocity_m_s": float(m.group(3)), "velocity_pct": float(m.group(4)),
                          "surface_cm": float(m.group(5)) if m.group(5) else None,
                          "surface_pct": float(m.group(6)) if m.group(6) else None}
    if not its:
        return None
    return its


def inversion(its):
    """The inversion: the recovered bed's change from the prior, on the reach (hillshade of
    the recovered bed), and the misfit after each iteration (`its`, from misfits())."""
    path = os.path.join(DATA, "inversion_maps.npz")
    if not os.path.exists(path):
        return
    m = np.load(path)
    if "recovered_bed" not in m.files or "prior" not in m.files:
        return
    zb, zp = m["recovered_bed"], m["prior"]
    gb, gp = m["recovered_bed_gt"], m["prior_gt"]
    # the prior on the recovered bed's grid (same pixel size; offset in whole pixels)
    dc, dr = round((gb[0] - gp[0]) / gp[1]), round((gb[3] - gp[3]) / gp[5])
    zp = zp[dr:dr + zb.shape[0], dc:dc + zb.shape[1]]
    d = zb - zp
    changed = np.abs(d) > 1e-3
    rows, cols = np.where(changed)
    r0, r1 = max(rows.min() - 25, 0), min(rows.max() + 25, d.shape[0])
    c0, c1 = max(cols.min() - 25, 0), min(cols.max() + 25, d.shape[1])
    fig = plt.figure(figsize=(6.3, 3.3))
    ax = fig.add_axes([0.02, 0.08, 0.36, 0.84])
    ax.imshow(hillshade(zb, gb[1])[r0:r1, c0:c1], cmap="gray", vmin=0, vmax=1.2)
    lim = np.nanpercentile(np.abs(d[changed]), 99)
    im = ax.imshow(np.where(changed, d, np.nan)[r0:r1, c0:c1], cmap=DIV, vmin=-lim, vmax=lim)
    ax.set_xticks([]), ax.set_yticks([])
    ax.grid(False)
    ax.set_title("recovered bed − prior [m]", fontsize=7.5, loc="left")
    fig.colorbar(im, ax=ax, fraction=0.05, pad=0.02)
    if its:
        ks = sorted(its, key=int)
        ax2 = fig.add_axes([0.55, 0.16, 0.43, 0.74])
        ax2.plot([int(k) for k in ks], [its[k]["velocity_pct"] for k in ks], color=BLUE, lw=2, marker="o", ms=3, label="velocity")
        if all(its[k]["surface_pct"] is not None for k in ks):
            ax2.plot([int(k) for k in ks], [its[k]["surface_pct"] for k in ks], color=ORANGE, lw=2, marker="s", ms=3, label="water surface")
        ax2.set_yscale("log")
        ax2.set_xlabel("iteration")
        ax2.set_ylabel("misfit [%] (log scale)")
        ax2.set_title("misfit after each iteration (progress messages)", fontsize=7.5, loc="left")
        best = min(ks, key=lambda k: its[k]["velocity_pct"] + (its[k]["surface_pct"] or 0))
        ax2.axvline(int(best), color=INK, lw=0.8, ls=":", label=f"bed kept (iteration {best})")
        ax2.legend(loc="upper right", fontsize=6.5)
    fig.savefig(os.path.join(FIGS, "inversion.pdf"))
    plt.close(fig)
    return {"changed_cells": int(changed.sum()), "min_m": float(np.nanmin(d)), "max_m": float(np.nanmax(d))}


FIRST = os.path.join(HERE, "..", "..", "api-assessment", "data")    # the first assessment's logs


def memory():
    """Resident memory of Gateway, the daemon and its worker over the run (data/resources.log,
    sampled about every 20 s), with the stages of the client marked."""
    path = os.path.join(DATA, "resources.log")
    if not os.path.exists(path):
        return None
    rows = [l.split() for l in open(path) if l.split()[1:2] == ["ps"]]
    if not rows:
        return None
    t0 = int(rows[0][0])
    # what each process is, from its command line (cut at 80 characters by the sampler): a
    # worker is started by Distributed with Julia's full path; the benchmarks run their script
    def kind(cmd):
        if "Gateway" in cmd:
            return "Gateway"
        if "Daemon.run" in cmd:
            return "daemon"
        if cmd.startswith("/Applications/Julia"):
            return "worker"
        if "post_" in cmd or "-t_8" in cmd:
            return "benchmark"
        return None
    series = {}     # (name, pid) -> points: each process its own line (Gateway and the daemon were restarted)
    for r in rows:
        t, pid, cmd = int(r[0]), r[2], r[6] if len(r) > 6 else ""
        name = kind(cmd)
        if name:
            series.setdefault((name, pid), []).append(((t - t0) / 60, int(r[4]) / 1024 ** 2))
    fig, ax = plt.subplots(figsize=(6.3, 2.4))
    colors = {"Gateway": BLUE, "daemon": INK2, "worker": ORANGE, "benchmark": AQUA}
    labelled = set()
    for (name, pid), pts in series.items():
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color=colors[name], lw=1.6,
                label=None if name in labelled else name)
        labelled.add(name)
    calls = jsonl("calls.jsonl")
    steps = {}
    for c in calls:
        steps.setdefault(c.get("step"), []).append(c["t"])
    shown = {"upload": "uploads", "datasets": "reads (567 MB)", "jobs": "lifecycle", "geneva": "Geneva storm",
             "inversion": "inversion", "behaviour": "behaviour", "stall": "stalls", "restart": "restarts"}
    for k, (step, ts) in enumerate(sorted(((s, t) for s, t in steps.items() if s in shown), key=lambda kv: min(kv[1]))):
        x = (min(ts) - t0) / 60
        if x < 0:
            continue
        ax.axvline(x, color=GRID, lw=0.8, zorder=0)
        ax.text(x, 0.98 - 0.1 * (k % 3), " " + shown[step], va="top", ha="left", fontsize=6, color=INK2,
                transform=ax.get_xaxis_transform())
    ax.set_xlabel("time from Gateway's start [min]")
    ax.set_ylabel("resident memory [GB]")
    ax.legend(loc="upper left", fontsize=7, bbox_to_anchor=(0.0, -0.25), ncol=4)
    fig.savefig(os.path.join(FIGS, "memory.pdf"))
    plt.close(fig)
    return {f"{name} {pid}": {"max_GB": max(p[1] for p in pts), "last_GB": pts[-1][1], "from_min": pts[0][0], "to_min": pts[-1][0]}
            for (name, pid), pts in series.items()}


def compare():
    """The first assessment and this one, side by side: each upload's import time, and each
    job's task times (as the client saw them on the stream)."""
    def uploads(d):
        p = os.path.join(d, "uploads.json")
        return {u["file"].replace(" (.h5 only)", ""): u["imported_s"] for u in json.load(open(p)) if u["ok"]} if os.path.exists(p) else {}
    def tasks(d):
        p = os.path.join(d, "summary.json")
        if not os.path.exists(p):
            return {}
        out = {}
        for job, v in json.load(open(p)).get("durations", {}).items():
            base = re.sub(r"-[a-z0-9]{8}$", "", job)
            for t, s in v["tasks"].items():
                out[f"{base}: {t}"] = s
        return out
    a, b = uploads(FIRST), uploads(DATA)
    ta, tb = tasks(FIRST), tasks(DATA)
    # task times come from the job's stream, sampled every 2 s: only those of 10 s or more
    rows = [(f"upload {k}", a[k], b[k]) for k in a if k in b] + \
           [(k, ta[k], tb[k]) for k in ta if k in tb and min(ta[k], tb[k]) >= 10]
    if not rows:
        return None
    rows.sort(key=lambda r: r[1])
    fig, ax = plt.subplots(figsize=(6.3, 0.2 * len(rows) + 0.8))
    for i, (name, x0, x1) in enumerate(rows):
        ax.plot([x0, x1], [i, i], color=GRID, lw=2, zorder=1)
        ax.scatter([x0], [i], s=14, color=INK2, zorder=2, linewidths=0)
        ax.scatter([x1], [i], s=14, color=BLUE, zorder=3, linewidths=0)
    ax.set_yticks(range(len(rows)), [r[0][:44] for r in rows], fontsize=6.5)
    ax.set_xscale("log")
    ax.set_xlabel("seconds (log scale)")
    ax.scatter([], [], s=14, color=INK2, label="first assessment")
    ax.scatter([], [], s=14, color=BLUE, label="this one")
    ax.legend(loc="lower right", fontsize=7)
    ax.grid(axis="y", visible=False)
    fig.savefig(os.path.join(FIGS, "compare.pdf"))
    plt.close(fig)
    return [{"what": r[0], "first_s": r[1], "now_s": r[2]} for r in rows]


def post():
    """Where a result band's import goes, per stage, at each grid size (data/post_bench.json):
    the stages' shares, with the daemon's progress update (a fixed cost per band), and the
    INSERT's time against the band's size."""
    path = os.path.join(DATA, "post_bench.json")
    if not os.path.exists(path):
        return None
    b = json.load(open(path))
    sizes = b["sizes"]
    progress = b["progress_update_s"]
    # an item of U is read once for its two results (h, v): half its read per band
    stages = [("read", "read the item (HDF5, gzip), half", INK2, lambda s: s["read_s"] / 2),
              ("derive", "derive (export_value)", AQUA, lambda s: s["derive_h_s"]),
              ("wkb", "build the WKB", ORANGE, lambda s: s["wkb_s"]),
              ("insert", "INSERT (PostGIS, lz4, WAL)", BLUE, lambda s: s["insert_h_s"]),
              ("progress", "progress update (a connection)", "#c13f9c", lambda s: progress)]
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(6.3, 2.7), gridspec_kw={"width_ratios": [1.25, 1], "wspace": 0.75})
    labels = [f"{s['cells'] / 1e6:.1f} M cells" for s in sizes]
    rows = []
    for i, s in enumerate(sizes):
        parts = [f(s) for _, _, _, f in stages]
        total = sum(parts)
        left = 0.0
        for (key, name, color, _), v in zip(stages, parts):
            ax.barh(i, v / total, left=left, color=color, height=0.6, edgecolor="white", linewidth=1, label=name if i == 0 else None)
            left += v / total
        ax.text(1.02, i, f"{1e3 * total:.0f} ms", va="center", fontsize=6.5, color=INK, transform=ax.get_yaxis_transform())
        rows.append({"cells": s["cells"], "total_s": total, **{k: f(s) for k, _, _, f in stages}})
    ax.set_yticks(range(len(sizes)), labels, fontsize=7)
    ax.set_xlim(0, 1)
    ax.set_xlabel("share of a band's time")
    ax.legend(loc="upper center", bbox_to_anchor=(0.6, -0.28), fontsize=6, ncol=2)
    ax.grid(axis="y", visible=False)
    cells = [s["cells"] / 1e6 for s in sizes]
    for key, name, color in [("insert_h_s", "INSERT, depth", BLUE), ("insert_v_s", "INSERT, speed", ORANGE),
                             ("insert_h_bytea_s", "INSERT as bytea", AQUA), ("insert_h_uncompressed_s", "INSERT, no lz4", INK2)]:
        ax2.plot(cells, [s[key] for s in sizes], marker="o", ms=3, lw=1.4, color=color, label=name)
    ax2.axhline(progress, color="#c13f9c", lw=1, ls=":", label="progress update")
    ax2.set_xscale("log"), ax2.set_yscale("log")
    ax2.set_xlabel("cells per band [M]")
    ax2.set_ylabel("seconds per band")
    ax2.legend(loc="upper left", fontsize=5.5)
    fig.savefig(os.path.join(FIGS, "post.pdf"))
    plt.close(fig)
    return rows

if __name__ == "__main__":
    summary = {"latency": latency()}
    uploads()
    for name in sorted(os.listdir(DATA)):
        if name.startswith("timeline_lifecycle-"):        # the one the report shows; the others in tables
            job = name[len("timeline_"):-len(".jsonl")]
            summary[job] = timeline(name, "timeline_lifecycle.pdf", f"lifecycle job ({job})")
    summary["evidence"] = timeline("evidence_timeline_lifecycle.jsonl", "timeline_evidence.pdf",
                                   "lifecycle job of the interrupted run: its stream closed on 'completed' before post")
    geneva()
    summary["misfits"] = misfits()
    summary["inversion"] = inversion(summary["misfits"])
    summary["memory"] = memory()
    summary["compare"] = compare()
    summary["post"] = post()
    with open(os.path.join(DATA, "figures_summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
