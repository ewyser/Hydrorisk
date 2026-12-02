"""Stage 1: the routes that need no data — service, documentation, the user, catalogs,
workflow, empty lists — and authentication and ownership errors."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import DATA, call, check, events

S = "basics"

r = call("GET", "/", token=None, step=S)
check("GET /", "no token", r, 200)
r = call("GET", "/health", token=None, step=S)
check("GET /health", "no token", r, 200, note=r.body.decode()[:60])
r = call("GET", "/docs", token=None, step=S)
check("GET /docs", "Swagger UI, no token", r, 200, b"swagger" in r.body.lower())
r = call("GET", "/openapi.yaml", token=None, step=S)
check("GET /openapi.yaml", "no token", r, 200, b"openapi:" in r.body)

r = call("GET", "/users/me", token=None, step=S)
check("GET /users/me", "no token", r, 401, "Bearer" in r.headers.get("WWW-Authenticate", ""))
r = call("GET", "/users/me", token="not-a-token", step=S)
check("GET /users/me", "unknown token", r, 401)
r = call("GET", "/users/me", step=S)
check("GET /users/me", "claude", r, 200, r.status == 200 and r.json().get("user", {}).get("name") == "claude", note=r.body.decode()[:80])
r = call("GET", "/users/me/stats", step=S)
check("GET /users/me/stats", "claude, nothing yet", r, 200, note=r.body.decode()[:100])

r = call("GET", "/catalogs", step=S)
check("GET /catalogs", "all", r, 200)
catalogs = r.json() if r.status == 200 else {}
with open(os.path.join(DATA, "catalogs.json"), "w") as f:
    json.dump(catalogs, f, indent=1)
names = list(catalogs.keys()) if isinstance(catalogs, dict) else [c.get("name") for c in catalogs]
for name in names:
    r = call("GET", f"/catalogs/{name}", step=S)
    check("GET /catalogs/{name}", name, r, 200)
r = call("GET", "/catalogs/no_such_catalog", step=S)
check("GET /catalogs/{name}", "unknown name", r, 404)
r = call("GET", "/workflow", step=S)
check("GET /workflow", "tasks and statuses", r, 200, note=r.body.decode()[:100])
with open(os.path.join(DATA, "workflow.json"), "w") as f:
    f.write(r.body.decode())

r = call("GET", "/datasets", step=S)
check("GET /datasets", "claude has none", r, 200, "X-Total-Count" in r.headers, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
r = call("GET", "/jobs", step=S)
check("GET /jobs", "claude has none", r, 200, note=f"X-Total-Count {r.headers.get('X-Total-Count')}")
seen = events("/jobs/events", stop=lambda ev: True, timeout=30, step=S)
print(f"{'PASS' if seen else 'FAIL'}  GET /jobs/events: first event after {seen[0][0]:.2f} s" if seen else "FAIL  GET /jobs/events: no event")

r = call("GET", "/jobs/no-such-job-12345678", step=S)
check("GET /jobs/{id_hash}", "unknown job", r, 404)
r = call("GET", "/datasets/raster_00000000_0000_0000_0000_000000000000/bands", step=S)
check("GET /datasets/{table}/bands", "unknown table", r, 404)
# another user's dataset (the local elevation of user madmax): as if it did not exist
r = call("GET", "/datasets/raster_1a7b877c_23ac_44d8_8146_01eb4b460c2f/file", step=S)
check("GET /datasets/{table}/file", "another user's dataset", r, 404)
r = call("DELETE", "/datasets/raster_1a7b877c_23ac_44d8_8146_01eb4b460c2f", step=S)
check("DELETE /datasets/{table}", "another user's dataset", r, 404)
