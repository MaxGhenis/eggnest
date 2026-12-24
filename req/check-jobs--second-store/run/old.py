import json, os, sys, collections
sys.path.insert(0, os.environ["PYTHONPATH"])
import main
from eggnest import simulation_jobs as sj
from fastapi.testclient import TestClient
from datetime import datetime, timedelta
print("OLD code:", main.__file__, "comparison routes:", [r.path for r in main.app.routes if "jobs" in getattr(r, "path", "")])
T = {"created_at", "updated_at", "completed_at", "deadline"}
def iso(x, s): return (datetime.fromisoformat(x.replace("Z", "+00:00")) - timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
def f(v, s): return {k: (iso(x, s) if k in T and isinstance(x, str) else f(x, s)) for k, x in v.items()} if isinstance(v, dict) else v
data = json.load(open(os.environ["OUT"] + "/store.json"))
class Store(sj.InMemorySnapshotStore if hasattr(sj, "InMemorySnapshotStore") else object):
    def __init__(s, d): s.d = d; s.listed = 0
    def put(s, k, v): s.d[k] = v
    def get(s, k): return s.d.get(k)
    def delete(s, k): s.d.pop(k, None)
    def items(s): s.listed += 1; return list(s.d.items())
B = dict(initial_capital=1, annual_spending=1, current_age=65, max_age=70, state="CA", n_simulations=100)
for h in (1.1, 2.1, 24, 167):
    st = Store({k: f(v, h * 3600) for k, v in data.items()})
    # control: an expired simulation the old sweep must delete
    st.d["simulation:ctl"] = dict(status="succeeded", completed_at=iso(datetime.utcnow().isoformat() + "+00:00", 7200), updated_at=iso(datetime.utcnow().isoformat() + "+00:00", 7200))
    main.simulation_jobs = main.SimulationJobManager(1, 3600, 100); main.core_jobs = main.CoreJobManager(1, 3600, 100)
    main.configure_job_snapshot_store(st); main.configure_job_external_runners(lambda *a: None, lambda *a: None)
    c = TestClient(main.app)
    codes = c.get("/simulate/jobs/x").status_code, c.get("/core/jobs/x").status_code, c.post("/simulate/jobs", json=B).status_code
    left = collections.Counter(k.split(":")[0] + (":end" if k.endswith(":end") else "") for k in st.d)
    parent = next((v for k, v in st.d.items() if k.startswith("comparison:")), None)
    print(f"{h} h later, OLD release, requests {codes}, sweeps listed store {st.listed}x, control gone: {'simulation:ctl' not in st.d}; left: {dict(left)}; inputs readable: {parent and parent['request']['base_input']['initial_capital']}, caller hash: {bool(parent and parent['caller'])}")
