"""Ordinary inputs, the pages' defaults first, to compare base with the change."""
import json, os, sys
import eggnest; print(eggnest.__file__)
from fastapi.testclient import TestClient
from main import app
c = TestClient(app, raise_server_exceptions=False)
US = dict(initial_capital=500000, annual_spending=60000, home_value=0, current_age=65, max_age=95, gender="male", social_security_monthly=2000, social_security_start_age=67, pension_annual=0, employment_income=0, employment_growth_rate=0.03, retirement_age=65, state="CA", filing_status="single", has_spouse=False, has_annuity=False, n_simulations=200, include_mortality=True, expected_return=0.07, return_volatility=0.16, dividend_yield=0.02, stock_allocation=0.8, random_seed=1)
UK = dict(current_age=65, max_age=90, gender="male", region="London", isa_balance=150000, sipp_balance=300000, gia_balance=50000, annual_spending=30000, spending_mode="real", state_pension_annual=12547.6, state_pension_start_age=67, employment_income=0, retirement_age=67, return_source="historical_block_bootstrap", equity_weight=0.6, expected_return=0.055, return_volatility=0.15, dividend_yield=0.025, inflation_rate=0.025, n_simulations=800, include_mortality=True)
DD = dict(tax_year=2026, state="NC", filing_status="single", you=dict(birth_year=1952, social_security=24000, traditional_balance=250000), taxable_gain_share=0.5, cash_savings=15000, draw_source="traditional", draw_owner="you", draw_account="ira", draw_amount=30000)
HH = dict(state="CA", year=2025, people=[dict(age=35, employment_income=75000, is_tax_unit_head=True)])
cases = {
 "us sim defaults": ("/simulate", US),
 "us sim normal": ("/simulate", {**US, "return_model": "normal"}),
 "us sim spouse, NY": ("/simulate", {**US, "state": "NY", "filing_status": "married_filing_jointly", "has_spouse": True, "spouse": dict(age=63, gender="female", social_security_monthly=1500)}),
 "uk sim defaults": ("/simulate-uk", UK),
 "uk sim gaussian": ("/simulate-uk", {**UK, "return_source": "gaussian"}),
 "drawdown defaults": ("/core/simulate", dict(engine="us_drawdown_year", country="USA", inputs=DD)),
 "drawdown $1m draw": ("/core/simulate", dict(engine="us_drawdown_year", country="USA", inputs={**DD, "you": {**DD["you"], "traditional_balance": 5000000}, "draw_amount": 1000000})),
 "household single": ("/calculate-household", HH),
 "household couple with child": ("/calculate-household", dict(state="TX", people=[dict(age=40, employment_income=60000, is_tax_unit_head=True), dict(age=38, employment_income=20000, is_tax_unit_spouse=True), dict(age=8)])),
 "household 18-year-old with baby": ("/calculate-household", dict(state="GA", people=[dict(age=0), dict(age=18, employment_income=20000)])),
 "tie, NY, wages first": ("/calculate-household", dict(state="NY", people=[dict(age=18, employment_income=20000), dict(age=18, self_employment_income=20000)])),
 "tie, NY, self-employed first": ("/calculate-household", dict(state="NY", people=[dict(age=18, self_employment_income=20000), dict(age=18, employment_income=20000)])),
}
out = {}
for name, (path, body) in cases.items():
    r = c.post(path, json=body)
    out[name] = [r.status_code, r.json() if r.status_code == 200 else r.text[:300]]
    b = r.json() if r.status_code == 200 else {}
    print(name, r.status_code, {k: b[k] for k in ("success_rate", "median_final_value", "net_income") if k in b}, flush=True)
json.dump(out, open(os.environ["OUT"] + "/figures.json", "w"), sort_keys=True)
