import json, hashlib
import numpy as np
import eggnest
from eggnest.models import Holding, SimulationInput, SpouseInput
from eggnest.simulation import MonteCarloSimulator
print(eggnest.__file__)
def h(b, a="taxable", f="vt"): return Holding(account_type=a, fund=f, balance=b)
BASE = dict(current_age=67, state="TX", n_simulations=100, random_seed=1, include_mortality=False)
def show(name, sim, rows=(0, 1, -1)):
    r = sim.run()
    print(name, json.dumps(dict(success=r.success_rate, depl=r.median_depletion_age, p10=r.prob_10_year_failure,
        fail=sorted(set(sim._failure_year.tolist()))[:4], taxes=round(r.total_taxes_median,2), net=round(r.net_withdrawn_median,2),
        rows=[(round(r.year_breakdown[i].net_income,2), round(r.year_breakdown[i].total_tax,2), round(r.year_breakdown[i].effective_tax_rate,4)) for i in rows])), flush=True)
# D: figures the patch should leave alone, random plans, flat tax
def stub(sim, g, w):
    def f(capital_gains_array, social_security_array, ages, filing_status="single", dividend_income_array=None, employment_income_array=None, year=None):
        t = capital_gains_array * g + employment_income_array * w
        return dict(federal_income_tax=t, state_income_tax=t*0, total_tax=t, taxable_income=t*0, effective_tax_rate=t*0)
    sim.tax_calc.calculate_batch_taxes = f
rng = np.random.default_rng(9)
for i in range(60):
    age = int(rng.integers(40, 80)); hold = i % 2
    kw = dict(holdings=[h(float(rng.integers(1, 400000)), a) for a in ("taxable", "roth_ira", "traditional_ira")],
              withdrawal_strategy=str(rng.choice(["taxable_first", "traditional_first", "roth_first"]))) if hold else dict(initial_capital=float(rng.integers(1, 900000)))
    sim = MonteCarloSimulator(SimulationInput(current_age=age, max_age=age+20 if age > 30 else 50, state="TX", n_simulations=200, random_seed=i,
        include_mortality=bool(i % 3), annual_spending=float(rng.integers(20000, 90000)), pension_annual=float(rng.integers(0, 30000)),
        employment_income=float(rng.integers(0, 60000)), retirement_age=age+5, **kw))
    stub(sim, 0.15, 0.2)
    r = sim.run()
    def R(x):
        if isinstance(x, dict): return {k: R(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)): return [R(v) for v in x]
        return round(x, 3) if isinstance(x, float) else x
    key = json.dumps(R([r.success_rate, r.median_final_value, r.mean_final_value, r.percentiles, r.percentile_paths, r.median_depletion_age,
        r.prob_10_year_failure, r.initial_withdrawal_rate, r.total_withdrawn_median, sim._failure_year.tolist(), sim._total_withdrawn.tolist()]), sort_keys=True)
    print("D", i, hashlib.sha256(key.encode()).hexdigest()[:16], r.success_rate, repr(r.total_withdrawn_median), flush=True)
    if hasattr(sim, "_net_withdrawn"):
        first = r.model_dump_json(); t = sim._total_taxes.copy()
        assert sim.run().model_dump_json() == first and (sim._total_taxes == t).all()
        assert (sim._net_withdrawn >= 0).all() and (sim._net_withdrawn <= sim._total_withdrawn + 1e-6).all()
        assert (sim._net_withdrawn >= sim._total_withdrawn - sim._total_taxes - 1e-6).all()
        assert all(0 <= y.effective_tax_rate <= 1 for y in r.year_breakdown)
print("END")
