"""Send the same random requests to the synchronous addresses, with a simulator
that answers from a hash of its exact inputs. On the new code also run each as a job."""
import hashlib, json, os, random, sys, time
sys.path.insert(0, os.environ["PYTHONPATH"])
import main, eggnest
from eggnest import simulation_jobs
from eggnest.models import SimulationResult
from fastapi.testclient import TestClient
print("using", eggnest.__file__, main.__file__)
seen = []


class Sim:
    def __init__(self, p):
        self.p = p

    def run(self):
        d = json.dumps(self.p.model_dump(mode="json"), sort_keys=True)
        seen.append(d)
        r = random.Random(int(hashlib.sha256(d.encode()).hexdigest()[:12], 16))
        return SimulationResult(
            success_rate=round(r.random(), 3), median_final_value=r.uniform(0, 2e6), mean_final_value=1,
            percentiles={"p5": r.uniform(0, 1e5), "p95": r.uniform(1e6, 5e6)}, total_withdrawn_median=r.uniform(0, 1e6),
            total_taxes_median=r.uniform(0, 1e5), net_withdrawn_median=r.uniform(0, 1e6), percentile_paths={"p50": [1.0]},
            initial_withdrawal_rate=4)

    def run_with_progress(self):
        yield {"type": "progress", "year": 1, "total_years": 3, "progress": .3}
        yield {"type": "complete", "result": self.run().model_dump()}


main.MonteCarloSimulator = Sim
simulation_jobs.MonteCarloSimulator = Sim
c = TestClient(main.app, raise_server_exceptions=False)
R = random.Random(7)
out = []
jobs = hasattr(main, "comparison_jobs")
diff = n = wrong = 0
jobcodes = {}
if jobs:
    main.comparison_jobs = main.ComparisonJobManager(4, 3600, 10**9, 10**9, 10**9)
STATES = ["CA", "TX", "FL", "NY", "ny", "WA", "NH", "OR", "ZZ"]
for i in range(600):
    age = R.randint(30, 85)
    b = dict(initial_capital=R.choice([0, 1000, 5e5, 123456.78]), annual_spending=R.choice([1, 4e4, 71234.5]), current_age=age,
             max_age=R.choice([age + 1, 63, 66, 90, 95, 120]), state=R.choice(STATES[:-1]), n_simulations=R.choice([100, 1000, 5000, 5001, 100000]),
             social_security_monthly=R.choice([0, 1500]), stock_allocation=R.choice([.1, .333, .6]), random_seed=R.choice([None, 0, 5]))
    if R.random() < .3:
        b.update(has_spouse=True, spouse=dict(age=R.randint(30, 80), gender="female"), filing_status="married_filing_jointly")
    if R.random() < .2:
        b.update(has_annuity=True, annuity=dict(monthly_payment=500, annuity_type="life_only"))
    if R.random() < .2:
        b.update(holdings=R.choice([[], [dict(account_type="taxable", fund="vt", balance=1e5)]]))
    k = i % 3
    if k == 0:
        path, body = "/compare-states", dict(base_input=b, compare_states=[R.choice(STATES[:-1] if R.random() < .97 else STATES) for _ in range(R.randint(1, 5))])
    elif k == 1:
        lo, hi = (61, 71) if R.random() < .1 else (62, 70)
        path, body = "/compare-ss-timing", dict(base_input=b, birth_year=R.randint(1935, 1970), pia_monthly=R.choice([0, 1, 1999.99, 2000, 3500]), claiming_ages=[R.randint(lo, hi) for _ in range(R.randint(1, 9))])
    else:
        path, body = "/compare-allocations", dict(base_input=b, allocations=[R.choice([0, 1, .2, .25, 1 / 3, .6, .8, .5]) for _ in range(R.randint(1, 6))])
    seen.clear()
    r = c.post(path, json=body)
    sync = list(seen)
    try:
        answer = r.json()
    except ValueError:
        answer = r.text
    out.append([path, body, r.status_code, answer, sync])
    if not jobs:
        continue
    seen.clear()
    j = c.post(path + "/jobs", json=body)
    jobcodes[(path, r.status_code, j.status_code)] = jobcodes.get((path, r.status_code, j.status_code), 0) + 1
    if j.status_code != 202 or r.status_code != 200:
        continue
    for _ in range(1000):
        g = c.get("/comparison-jobs/" + j.json()["job_id"]).json()
        if g["completed_at"]:
            break
        time.sleep(.005)
    n += 1
    if sorted(set(sync)) != sorted(set(seen)):
        diff += 1
        if diff < 3:
            print("job inputs differ from sync", path, body, sorted(set(sync))[0], sorted(set(seen))[0], sep="\n   ")

    def rows(x):
        return {json.dumps(q, sort_keys=True) for q in x["results"]}

    def rest(x):
        return {a: v for a, v in x.items() if a != "results"}
    if g["result"] is None or rows(g["result"]) != rows(answer) or rest(g["result"]) != rest(answer):
        wrong += 1
        if wrong < 3:
            print("JOB RESULT DIFFERS", path, body, g, answer, sep="\n   ")
if jobs:
    print("jobs compared", n, "with different inputs", diff, "with different results", wrong)
    for k, v in sorted(jobcodes.items()):
        print("   (path, sync status, job status)", k, v)
json.dump(out, open(sys.argv[1], "w"))
