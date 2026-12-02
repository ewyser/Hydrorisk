"""A client of the Hydrorisk API for the re-assessment (the first assessment's, the user
and the log file chosen by environment variables).

Standard library only (urllib), like the QGIS plugin, and the same multipart upload
body. Every call is timed and appended to data/calls.jsonl (HYDRORISK_CALLS: another
file, e.g. the cold-start calls); the token is read from ~/.hydrorisk/<user>.token
(HYDRORISK_USER, default claude2) and never logged.
"""
import http.client
import io
import json
import os
import time
import urllib.error
import urllib.request
import uuid
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.normpath(os.path.join(HERE, "..", "data"))
BASE = os.environ.get("HYDRORISK_URL", "http://127.0.0.1:8000")
USER = os.environ.get("HYDRORISK_USER", "claude2")
CALLS = os.environ.get("HYDRORISK_CALLS", "calls.jsonl")
TOKEN = open(os.path.expanduser(f"~/.hydrorisk/{USER}.token")).read().strip()
os.makedirs(DATA, exist_ok=True)


class Response:
    def __init__(self, status, headers, body, seconds):
        self.status = status
        self.headers = headers
        self.body = body
        self.seconds = seconds

    def json(self):
        return json.loads(self.body.decode("utf-8"))


def log(entry, name=None):
    with open(os.path.join(DATA, name or CALLS), "a") as f:
        f.write(json.dumps(entry) + "\n")


def call(method, path, body=None, headers=None, token=TOKEN, timeout=1800, step=""):
    """One request; returns a Response whatever its status."""
    h = dict(headers or {})
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, rh, data = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        try:
            status, rh, data = e.code, dict(e.headers), e.read()
        except http.client.IncompleteRead as cut:
            # the server answered, then closed the connection before the end of its body (L1)
            status, rh, data = e.code, dict(e.headers), cut.partial + b" [body cut: connection closed]"
    seconds = time.perf_counter() - t0
    log({"t": time.time(), "step": step, "method": method, "path": path.split("?")[0],
         "query": path.split("?")[1] if "?" in path else "", "status": status,
         "seconds": round(seconds, 4), "sent": len(body or b""), "received": len(data)})
    return Response(status, rh, data, seconds)


def check(route, case, r, expected, ok=None, note=""):
    """Record a check of `route`: status `expected` (and `ok`, when given); prints it."""
    passed = r.status == expected and (ok is None or bool(ok))
    log({"t": time.time(), "route": route, "case": case, "expected": expected, "status": r.status,
         "seconds": round(r.seconds, 4), "passed": passed, "note": note}, "checks.jsonl")
    print(f"{'PASS' if passed else 'FAIL'}  {route:44s} {case:40s} {r.status} ({r.seconds * 1000:.0f} ms) {note}")
    return passed


def multipart(fields, filename, payload):
    """The plugin's multipart body: fields, then the file part."""
    boundary = "----HydroriskBoundary" + os.urandom(16).hex()
    out = b""
    for k, v in fields.items():
        out += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    out += payload + f"\r\n--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


def zipped(paths):
    """A zip of `paths`, flat, as the plugin bundles a shapefile or a folder."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            z.write(p, os.path.basename(p))
    return buf.getvalue()


def upload(path, category, source_type="file", step="", upload_id=None):
    """POST /datasets as the plugin does: a .shp with its sidecar files zipped, a
    folder zipped as a time series (source_type folder), any other file as is."""
    if os.path.isdir(path):
        files = sorted(os.path.join(path, f) for f in os.listdir(path) if not f.startswith("."))
        payload, filename, source_type = zipped(files), os.path.basename(path.rstrip("/")) + ".zip", "folder"
    elif path.lower().endswith(".shp"):
        stem = path[:-4]
        side = [stem + e for e in (".shp", ".shx", ".dbf", ".prj", ".cpg") if os.path.exists(stem + e)]
        payload, filename = zipped(side), os.path.basename(stem) + ".zip"
    else:
        payload, filename = open(path, "rb").read(), os.path.basename(path)
    upload_id = upload_id or str(uuid.uuid4())
    body, ctype = multipart({"source_type": source_type, "category": category, "upload_id": upload_id},
                            filename, payload)
    r = call("POST", "/datasets", body, {"Content-Type": ctype}, step=step)
    return r, upload_id


def events(path, stop, timeout=7200, step="", keep=None):
    """Read the server-sent events of `path` until `stop(event)` is true (or the
    stream ends, or `timeout` seconds pass); returns [(seconds since start, event)]."""
    req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {TOKEN}"})
    t0 = time.perf_counter()
    seen, heartbeats = [], 0
    with urllib.request.urlopen(req, timeout=timeout) as r:
        while time.perf_counter() - t0 < timeout:
            line = r.readline()
            if not line:
                break
            line = line.decode("utf-8").rstrip("\n")
            if line.startswith(":"):
                heartbeats += 1
                continue
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            t = time.perf_counter() - t0
            seen.append((t, ev))
            if keep:
                keep(t, ev)
            if stop(ev):
                break
    log({"t": time.time(), "step": step, "method": "SSE", "path": path, "events": len(seen),
         "heartbeats": heartbeats, "seconds": round(time.perf_counter() - t0, 3)})
    return seen
