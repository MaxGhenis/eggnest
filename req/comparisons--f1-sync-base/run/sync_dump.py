"""Answers of the three synchronous endpoints to 300 seeded random requests."""
import hashlib, json, random, sys
from types import SimpleNamespace
from fastapi.testclient import TestClient
import eggnest, main
print(eggnest.__file__, file=sys.stderr)
class Fake:
    def __init__(self, p): self.p = p
    def run(self):
        d = self.p.model_dump(mode="json")
        r = random.Random(hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest())
        return SimpleNamespace(success_rate=round(r.random(), 1), median_final_value=r.random()*1e6,
            total_taxes_median=r.random()*1e5, total_withdrawn_median=r.random()*1e6, net_withdrawn_median=r.random()*1e6,
            percentiles={"p5": r.random(), "p95": r.random()*1e6})
main.MonteCarloSimulator = Fake
c = TestClient(main.app, raise_server_exceptions=False)
r = random.Random(49)
out = []
for i in range(300):
    age = r.randint(30, 80)
    base = dict(initial_capital=1e5, annual_spending=3e4, current_age=age, max_age=r.randint(max(50, age+1), 100),
                state=r.choice(["CA", "tx", "NY"]), n_simulations=r.choice([100, 20000]))
    k = i % 3
    if k == 0: q = ("/compare-states", dict(base_input=base, compare_states=r.choices(["CA", "TX", "tx", "FL", "NY", "WA"], k=r.randint(1, 8))))
    elif k == 1: q = ("/compare-ss-timing", dict(base_input=base, birth_year=r.randint(1930, 1970), pia_monthly=r.choice([1, 999.5, 2000, 10000]),
                       claiming_ages=r.choices(range(61 if r.random() < .1 else 62, 71), k=r.randint(1, 9))))
    else: q = ("/compare-allocations", dict(base_input=base, allocations=[round(r.random(), 2) for _ in range(r.randint(1, 10))]))
    a = c.post(q[0], json=q[1])
    out.append([a.status_code, a.text])
json.dump(out, sys.stdout)
