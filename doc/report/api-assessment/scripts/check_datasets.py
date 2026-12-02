"""Stage 3: each uploaded dataset read back — its bands, one band, a column's bounds, the
file download — and compared with its source file; the read errors; deleting a dataset.
Downloads go to data/downloads/ (not kept in git)."""
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check, events, upload
from rasters import info, read, same

GENEVE = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/Geneve"
SURVEY = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/StreamFlow_Surveyor"
CPC = "/Users/manuwyser/Dropbox/Jobs/crealp/collaborateur_geoinformatique/Projet_Innosuisse_HydroRisk/data/precip/Morges 25_06_2024/CPC_5min"
DL = os.path.join(DATA, "downloads")
os.makedirs(DL, exist_ok=True)
S = "datasets"
SOURCES = {"dem": f"{GENEVE}/dem.tif", "landuse": f"{GENEVE}/landuse.tif", "drains": f"{GENEVE}/drains.shp",
           "sewers": f"{GENEVE}/sewers.shp", "manning": f"{GENEVE}/manning.csv", "infiltration": f"{GENEVE}/infiltration.csv",
           "hyetogram": f"{GENEVE}/hyetogram.csv", "altimetry": f"{SURVEY}/altimetry.tif", "flux_input": f"{SURVEY}/flux_input.shp",
           "reference_ux_cropped": f"{SURVEY}/reference_ux_cropped.tif", "reference_uy_cropped": f"{SURVEY}/reference_uy_cropped.tif",
           "observed_water_surface": f"{SURVEY}/observed_water_surface.tif"}


def features(path):
    """A vector's features, sorted: (WKT, attributes by lower-case name, without the
    database's own `gid`), through ogr2ogr."""
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "f.csv")
        subprocess.run(["ogr2ogr", "-f", "CSV", out, path, "-lco", "GEOMETRY=AS_WKT"], check=True, capture_output=True)
        rows = list(csv.DictReader(open(out)))
    out = []
    for row in rows:
        attrs = {}
        for k, v in row.items():
            if k in ("WKT", "gid") or v in ("", None):
                continue
            try:
                attrs[k.lower()] = float(v)       # numbers compared as numbers (widths differ)
            except ValueError:
                attrs[k.lower()] = v
        # a Z line comes back ZM, with M = 0 added (a shapefile's Z types carry M): compared without
        wkt = row["WKT"].replace(" ZM (", " Z (").replace(" 0,", ",").replace(" 0)", ")") if " ZM (" in row["WKT"] else row["WKT"]
        out.append((wkt, sorted(attrs.items(), key=lambda kv: kv[0])))
    return sorted(out, key=lambda f: (f[0], str(f[1])))


def kept_cells(source, stored):
    """An elevation stored without nodata: the stored cells equal to the source's at the
    same place, except the holes filled (nodata in the source)."""
    s, g = info(source), info(stored)
    dc, dr = round((g["gt"][0] - s["gt"][0]) / s["gt"][1]), round((g["gt"][3] - s["gt"][3]) / s["gt"][5])
    a = read(source)[dr:dr + g["size"][1], dc:dc + g["size"][0]]
    b = read(stored)
    nd = s["bands"][0][1]
    valid = ~np.isnan(a) if nd is None or nd == "nan" else (a != np.float32(nd)) & ~np.isnan(a)
    return bool(np.array_equal(a[valid], b[valid])), int((~valid).sum())


def table(text):
    rows = list(csv.reader(io.StringIO(text)))
    return [c.lower() for c in rows[0]], [[float(v) if v.replace(".", "", 1).replace("-", "", 1).isdigit() else v for v in r] for r in rows[1:] if r]


datasets = json.load(open(os.path.join(DATA, "datasets.json")))
results = []
for d in datasets:
    t, name, fmt = d["data_table"], d["name"], d["format"]
    r = call("GET", f"/datasets/{t}/bands", step=S)
    bands = r.json() if r.status == 200 else {}
    check("GET /datasets/{table}/bands", f"{fmt} {name}", r, 200, note=f"n_bands {bands.get('n_bands')}")
    entry = {"name": name, "format": fmt, "category": d["category"], "table": t, "n_bands": bands.get("n_bands")}
    if fmt == "raster" and name in SOURCES:
        r = call("GET", f"/datasets/{t}/bands/1", step=S)
        p = os.path.join(DL, f"{name}_rid1.tif")
        open(p, "wb").write(r.body)
        check("GET /datasets/{table}/bands/{rid}", f"{name} rid 1", r, 200, note=f"a {info(p)['size']} piece (a tile: no time steps)" if r.status == 200 else "")
        r = call("GET", f"/datasets/{t}/file", step=S)
        p = os.path.join(DL, f"{name}.tif")
        open(p, "wb").write(r.body)
        ok, why = same(SOURCES[name], p)
        if not ok and d["category"] == "altitude":
            # an elevation is stored without nodata: edge rows and columns cut, holes filled
            kept, filled = kept_cells(SOURCES[name], p)
            why = (f"stored without nodata: {info(SOURCES[name])['size']} -> {info(p)['size']}, "
                   f"cells kept {'as the source' if kept else 'DIFFERENT'}, {filled} filled")
            ok = kept
        check("GET /datasets/{table}/file", f"raster {name}", r, 200, ok,
              note=f"{len(r.body) / 1e6:.2f} MB in {r.seconds:.2f} s, {'as the source' if why.startswith(str(info(p)['size'][0])) else why}")
        entry.update(download_s=round(r.seconds, 3), bytes=len(r.body), same_as_source=ok, note=why)
    elif fmt == "vector":
        r = call("GET", f"/datasets/{t}/file", step=S)
        with tempfile.TemporaryDirectory() as tmp:
            zipfile.ZipFile(io.BytesIO(r.body)).extractall(tmp)
            shp = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".shp")][0]
            fs, fd = features(SOURCES[name]), features(shp)
        ok = fs == fd
        check("GET /datasets/{table}/file", f"vector {name}", r, 200, ok,
              note=f"{len(fd)} features (source {len(fs)}), geometries and attributes {'as the source' if ok else 'DIFFERENT'}"
                   + (" (Z lines returned as ZM, M = 0)" if name == "sewers" else ""))
        entry.update(download_s=round(r.seconds, 3), features=len(fd), same_as_source=fs == fd)
    elif fmt == "table":
        r = call("GET", f"/datasets/{t}/file", step=S)
        hs, rs = table(open(SOURCES[name]).read())
        hd, rd = table(r.body.decode())
        check("GET /datasets/{table}/file", f"table {name}", r, 200, hs == hd and rs == rd, note=f"{len(rd)} rows, {len(hd)} columns")
        col = "M0"
        r = call("GET", f"/datasets/{t}/columns/{col}/bounds", step=S)
        values = [row[hs.index("m0")] for row in rs]
        check("GET /datasets/{table}/columns/{col}/bounds", f"{name}.{col}", r, 200,
              note=f"{r.body.decode()[:80]} (source {min(values)}..{max(values)})")
        entry.update(download_s=round(r.seconds, 3), same_as_source=hs == hd and rs == rd)
    results.append(entry)

# the radar series: its time steps, one step against its source file, a period, the whole
radar = next(d for d in datasets if d["name"].startswith("CHCPC"))
t = radar["data_table"]
r = call("GET", f"/datasets/{t}/bands", step=S)
b = r.json()
check("GET /datasets/{table}/bands", "radar series", r, 200, b["n_bands"] == 312,
      note=f"{b['n_bands']} steps, {b['timestamps'][0]} .. {b['timestamps'][-1]}")
k = next(i for i, ts in enumerate(b["timestamps"]) if ts["end"] == "2024-06-25T17:25:00")
r = call("GET", f"/datasets/{t}/bands/{b['rids'][k]}", step=S)
p = os.path.join(DL, "radar_1725.tif")
open(p, "wb").write(r.body)
src = read(f"HDF5:\"{CPC}/CPC2417717259_00005.001.h5\"://dataset1/data1/data").astype(np.float32)
got = read(p)
# the radar's empty cells (NaN, outside its coverage) are stored as nodata, -9999
empty = np.isnan(src)
ok = src.shape == got.shape and np.array_equal(src[~empty], got[~empty]) and bool(np.all(got[empty] == -9999))
check("GET /datasets/{table}/bands/{rid}", "radar step ending 17:25", r, 200, ok,
      note=f"{got.shape[::-1]}, {(~empty).sum()} cells as the radar file (as Float32), {empty.sum()} empty ones as nodata -9999")
r = call("GET", f"/datasets/{t}/file?start=2024-06-25T16:50:00&end=2024-06-25T19:40:00", step=S)
p = os.path.join(DL, "radar_event.tif")
open(p, "wb").write(r.body)
check("GET /datasets/{table}/file", "radar 16:50-19:40", r, 200, len(info(p)["bands"]) == 34,
      note=f"{len(info(p)['bands'])} bands, {len(r.body) / 1e6:.1f} MB in {r.seconds:.1f} s")
r = call("GET", f"/datasets/{t}/file", step=S)
check("GET /datasets/{table}/file", "radar, all 312 steps", r, 200, note=f"{len(r.body) / 1e6:.1f} MB in {r.seconds:.1f} s")
results.append({"name": radar["name"], "format": "raster series", "n_bands": b["n_bands"], "download_s": round(r.seconds, 3), "bytes": len(r.body)})

# read errors
dem = next(d for d in datasets if d["name"] == "dem")["data_table"]
r = call("GET", f"/datasets/{dem}/bands/abc", step=S)
check("GET /datasets/{table}/bands/{rid}", "rid not a number", r, 400)
r = call("GET", f"/datasets/{dem}/bands/999999", step=S)
check("GET /datasets/{table}/bands/{rid}", "unknown rid", r, 404)
man = next(d for d in datasets if d["name"] == "manning")["data_table"]
r = call("GET", f"/datasets/{man}/columns/NO_SUCH/bounds", step=S)
check("GET /datasets/{table}/columns/{col}/bounds", "unknown column", r, 404, note=r.body.decode()[:80])

# deleting a dataset: a second hyetogram, uploaded then deleted
r, uid = upload(SOURCES["hyetogram"], "precipitation", step=S)
events(f"/uploads/{uid}/events", lambda ev: ev.get("level") == "error" or ev.get("msg", "")[:1] in ("✅", "❌"), timeout=300, step=S)
mine = call("GET", "/datasets", step=S).json()
extra = [d for d in mine if d["name"] == "hyetogram" and d["data_table"] not in [x["data_table"] for x in datasets]][0]["data_table"]
r = call("DELETE", f"/datasets/{extra}", step=S)
check("DELETE /datasets/{table}", "own dataset", r, 204)
r = call("GET", f"/datasets/{extra}/file", step=S)
check("GET /datasets/{table}/file", "deleted dataset", r, 404)
r = call("DELETE", f"/datasets/{extra}", step=S)
check("DELETE /datasets/{table}", "already deleted", r, 404)

with open(os.path.join(DATA, "dataset_reads.json"), "w") as f:
    json.dump(results, f, indent=1, ensure_ascii=False)
