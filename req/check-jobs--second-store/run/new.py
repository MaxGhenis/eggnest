import json, os, sys, collections, hashlib, random
from common import shift, Store
import main
from eggnest import simulation_jobs as sj, comparison_jobs as cj
from eggnest.models import SimulationResult
from fastapi.testclient import TestClient
print("NEW code:", main.__file__)
class Sim:
    def __init__(s, p): pass
    def run_with_progress(s):
        yield {"type": "complete", "result": SimulationResult(success_rate=.5, median_final_value=1, mean_final_value=1,
            percentiles={"p5": 1., "p95": 2.}, total_withdrawn_median=1, total_taxes_median=1, net_withdrawn_median=1,
            percentile_paths={"p50": [1.0]}, initial_withdrawal_rate=4).model_dump()}
sj.MonteCarloSimulator = Sim
body = {"base_input": dict(initial_capital=123456, annual_spending=40000, current_age=65, max_age=70, state="CA", n_simulations=100), "compare_states": ["TX", "NV"]}
def kinds(d): return dict(collections.Counter(k.split(":")[0] + (":end" if k.endswith(":end") else "") for k in d))
def container(store):
    """A fresh container's managers over the shared store; main's own wiring."""
    main.comparison_jobs = main.ComparisonJobManager(2, 3600, 1000, 4, 60)
    main.simulation_jobs = main.SimulationJobManager(2, 3600, 100)
    main.core_jobs = main.CoreJobManager(2, 3600, 100)
    main.configure_job_snapshot_store(store)
    started = []
    main.configure_job_external_runners(lambda *a: None, lambda *a: None, lambda j, p: started.append((j, p)))
    return TestClient(main.app, raise_server_exceptions=False), started

print("\n#1 a finished comparison, for the old release")
st = Store(); c, w = container(st)
r = c.post("/compare-states/jobs", json=body); print("POST", r.status_code, r.json()["status"], "workers", len(w))
for j, p in w: sj.run_simulation_job_to_store(j, p, st, snapshot_prefix=cj.OPTION_PREFIX, summary_only=True)
print("GET ->", c.get("/comparison-jobs/" + r.json()["job_id"]).json()["status"], kinds(st._data))
json.dump(st._data, open(os.environ["OUT"] + "/store.json", "w"))
for h in (1.1, 2.1):
    s2 = Store(); s2._data = shift(st._data, h * 3600); c, _ = container(s2)
    c.get("/simulate/jobs/x"); print(f"control: NEW release, any job request {h} h later, left:", kinds(s2._data))

print("\n#2 store errors around the claim")
class Flaky(Store):
    mode = None; claimed = False; n = 0
    def put_if_absent(s, k, v):
        r = super().put_if_absent(k, v)
        if k.startswith(cj.CLAIM_PREFIX) and v["job_id"]:
            s.claimed = True
            if s.mode == "claim answer lost": raise ConnectionError("lost")
        return r
    def get(s, k):
        if s.claimed and s.mode == "read-back fails": raise ConnectionError("lost")
        return super().get(k)
for mode in ("claim answer lost", "read-back fails", "option 1 spawn error, then its end not written"):
    st = Flaky(); st.mode = mode; c, w = container(st)
    if mode.startswith("option"):
        def spawn(j, p):
            st.put_if_absent = lambda k, v: (_ for _ in ()).throw(ConnectionError("lost"))
            raise ConnectionError("spawn")
        main.comparison_jobs.set_external_runner(spawn)
    a = c.post("/compare-states/jobs", json=body)
    st.mode = None; st.__dict__.pop("put_if_absent", None)
    main.comparison_jobs.set_external_runner(lambda j, p: w.append((j, p)))
    print(mode, "\n   first POST:", a.status_code, a.text[:60], "| workers", len(w))
    c2, w2 = container(st)
    b = c2.post("/compare-states/jobs", json=body).json()
    print("   repeat, another container:", b["status"], "| workers", len(w) + len(w2))
    base = st._data
    for s in (890, 910):
        s2 = Store(); s2._data = shift(base, s); c3, w3 = container(s2)
        # claims are keyed by hour: put them where the shifted hour expects
        print(f"   {s} s later: GET", c3.get("/comparison-jobs/" + b["job_id"]).json()["status"], end="")
        o = [k for k in s2._data if k.startswith(cj.CLAIM_PREFIX)]
        d = c3.post("/compare-states/jobs", json=body).json()
        print(" | repeat:", d["status"], "same id" if d["job_id"] == b["job_id"] else "NEW id", "workers", len(w3))
