"""PolicyEngine taxes: $0 against one cent on each path, repeated runs, and the endpoints."""
import json
import numpy as np
import eggnest
from fastapi.testclient import TestClient
from main import app
from eggnest.models import AnnuityInput, Holding, SimulationInput, SpouseInput
from eggnest.simulation import MonteCarloSimulator
print(eggnest.__file__)
rng = np.random.default_rng(77); bad = 0; f0 = 0
def pk(hi, p=.6): return float(rng.integers(0, hi)) if rng.random() < p else 0.0
for c in range(40):
    age = int(rng.integers(55, 85)); sp = c % 2 == 0; w = pk(90000); ssm = pk(3500)
    kw = dict(current_age=age, max_age=age+6, state=str(rng.choice(["CA", "TX", "NY", "PA"])), n_simulations=100, random_seed=c, include_mortality=c % 3 > 0,
        annual_spending=float(rng.integers(8000, 80000)), pension_annual=pk(60000), employment_income=w, retirement_age=min(100, age+3), social_security_monthly=ssm, inflation_rate=.025)
    if sp: kw |= dict(has_spouse=True, filing_status="married_filing_jointly", spouse=SpouseInput(age=age, social_security_monthly=pk(3000), pension_annual=pk(20000)))
    if c % 5 == 0: kw |= dict(has_annuity=True, annuity=AnnuityInput(monthly_payment=700, annuity_type="life_with_guarantee", guarantee_years=3))
    if c % 4 == 1: kw["annual_spending"] = max(1000., w + kw["pension_annual"] + ssm*12*(age >= 67))
    s = [MonteCarloSimulator(SimulationInput(**kw, withdrawal_strategy=["taxable_first", "pro_rata", "roth_first", "traditional_first"][c % 4],
        holdings=[Holding(account_type=a, fund="vt", balance=b) for a, b in (("traditional_ira", x), ("taxable", 0))])) for x in (0, .01)]
    r = [q.run() for q in s]; f0 += int((s[0]._failure_year <= 6).sum())
    d = int((s[0]._failure_year != s[1]._failure_year).sum()); t = float(np.abs(s[0]._total_taxes-s[1]._total_taxes).max())
    y = max(abs(getattr(a, k)-getattr(b, k)) for a, b in zip(r[0].year_breakdown, r[1].year_breakdown) for k in type(a).model_fields if k != "portfolio_return")
    if d or t > .05 or y > .05 or r[0].success_rate != r[1].success_rate: bad += 1; print("DIFF", c, d, t, y, r[0].success_rate, r[1].success_rate, kw, flush=True)
print("zero against cent: 40 plans, differing", bad, "failed paths", f0)
api = TestClient(app)
base = dict(annual_spending=60000, current_age=60, max_age=68, state="CA", n_simulations=100, random_seed=3, include_mortality=False, employment_income=50000, retirement_age=66, filing_status="single")
for name, extra in dict(zero=dict(holdings=[dict(account_type="taxable", fund="vt", balance=0)]), small=dict(holdings=[dict(account_type="traditional_ira", fund="vt", balance=30000)]), one=dict(initial_capital=30000)).items():
    b = {**base, **extra}; one = api.post("/simulate", json=b).json()
    st = api.post("/compare-states", json=dict(base_input=b, compare_states=["TX"])).json(); an = api.post("/compare-annuity", json=dict(simulation_input=b, annuity_monthly_payment=500, annuity_guarantee_years=5)).json()
    ev = [json.loads(l[6:]) for l in api.post("/simulate/stream", json=b).text.splitlines() if l.startswith("data: ")]
    g = [e["progress"] for e in ev if e["type"] == "progress"]
    last = ev[-1].get("result")
    print(name, one["success_rate"], one["median_depletion_age"], "sum of yearly tax", round(sum(q["total_tax"] for q in one["year_breakdown"]), 2), "lifetime", round(one["total_taxes_median"], 2), "net", round(one["net_withdrawn_median"], 2),
        "| states", [(q["state"], round(q["total_taxes_median"]), round(q["net_after_tax_median"])) for q in st["results"]], st["tax_savings_vs_base"], "| annuity", an["simulation_median_total_income"], an["probability_simulation_beats_annuity"], an["comparison_summary"][:70],
        "| stream same", last == one, "progress rises", g == sorted(g), "events", len(ev))
