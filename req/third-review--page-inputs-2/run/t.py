import json
from fastapi.testclient import TestClient
from main import app
from eggnest.models import SimulationInput
from eggnest.simulation import MonteCarloSimulator
c = TestClient(app)
base = dict(initial_capital=500000, annual_spending=60000, home_value=0, current_age=65, max_age=75, gender="male",
  social_security_monthly=2000, social_security_start_age=67, pension_annual=0, employment_income=0, employment_growth_rate=.03,
  retirement_age=65, state="TX", filing_status="single", has_spouse=False, has_annuity=False, n_simulations=100, random_seed=42,
  include_mortality=False, stock_allocation=.8)
def sim(**k):
    r = MonteCarloSimulator(SimulationInput(**{**base, **k})).run()
    return r
for k in [dict(), dict(employment_income=50000), dict(employment_income=50000, retirement_age=66), dict(employment_income=50000, retirement_age=70)]:
    r = sim(**k); y = r.year_breakdown[0]
    print(k, "success", r.success_rate, "median final", round(r.median_final_value), "first-year wages", y.employment_income, "taxes", round(r.total_taxes_median))
print("--- refusals")
def post(path, body):
    r = c.post(path, json=body); print(path, r.status_code, json.dumps(r.json())[:400])
post("/simulate", {**base, "social_security_start_age": 65.5})
post("/simulate", {**base, "social_security_start_age": 55})
post("/simulate", {**base, "retirement_age": 66.5})
post("/simulate", {**base, "retirement_age": 0})
for t in ("life_only", "fixed_period"):
    post("/compare-annuity", {"simulation_input": {**base, "has_annuity": True, "annuity": dict(monthly_payment=0, annuity_type=t, guarantee_years=15)}})
for p in ("/compare-ss-timing",):
    post(p, {"base_input": base, "birth_year": 1960, "pia_monthly": 12000})
    post(p, {"base_input": base, "birth_year": 0, "pia_monthly": 2000})
print("--- IRA only in account mode, against one savings figure")
for k in [dict(holdings=[dict(account_type="traditional_ira", fund="vt", balance=500000)]), dict()]:
    r = sim(**k); print("account" if k else "simple", "taxes", round(r.total_taxes_median), "yr1", round(r.year_breakdown[0].total_tax), round(r.year_breakdown[0].withdrawal))
print("--- life-only: years sent make no difference")
from eggnest.models import AnnuityInput
for y in (0, 15): 
    r = sim(has_annuity=True, annuity=dict(monthly_payment=1000, annuity_type="life_only", guarantee_years=y)); print(y, r.success_rate, r.median_final_value)
