"""Real engine, no Modal: each job's answer against the synchronous endpoint's, and how the rows arrive."""
import sys, time
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)
base = dict(initial_capital=300_000, annual_spending=40_000, current_age=84, max_age=89, state="CA", social_security_monthly=1500,
            n_simulations=100, random_seed=7, pension_annual=30_000)
Q = {"/compare-states": dict(base_input=base, compare_states=["TX", "NY"]),
     "/compare-ss-timing": dict(base_input={**base, "current_age": 62, "max_age": 72}, birth_year=1960, pia_monthly=2000, claiming_ages=[62, 67, 70]),
     "/compare-allocations": dict(base_input=base, allocations=[0, 0.6, 1])}
bad = 0
for path, body in Q.items():
    t = time.time(); r = c.post(path + "/jobs", json=body); print(path, r.status_code, f"answered in {time.time()-t:.2f} s", flush=True)
    seen = None
    while True:
        s = c.get("/comparison-jobs/" + r.json()["job_id"]).json()
        now = (s["status"], [o["status"] for o in s["options"]], len(s["result"]["results"]) if s["result"] else 0)
        if now != seen: print(f"  {time.time()-t:6.1f} s", *now, f"progress {s['progress']:.2f}", flush=True); seen = now
        if s["completed_at"]: break
        time.sleep(.2)
    t = time.time(); sync = c.post(path, json=body).json(); same = sync == s["result"]
    print(f"  synchronous answer in {time.time()-t:.1f} s; same as the job's: {same}", flush=True); bad |= not same
    print("  ", [list(x.values())[:3] for x in sync["results"]])
sys.exit(bad)
