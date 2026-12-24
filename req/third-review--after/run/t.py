import json, os, numpy as np
from eggnest.models import SimulationInput; from eggnest.models_uk import UKSimulationInput
from eggnest.simulation import MonteCarloSimulator; from eggnest.simulation_uk import run_uk_simulation
u = dict(current_age=65, max_age=90, gender="male", region="LONDON", isa_balance=150000, sipp_balance=300000, gia_balance=50000, annual_spending=30000, state_pension_annual=12547.6, state_pension_start_age=67, n_simulations=800, random_seed=42)
for x in ("LONDON", "London", "london"):
    try: ui = UKSimulationInput(**dict(u, region=x)); break
    except Exception as e: err = e
else: print(str(err)[:500]); u.pop("region"); ui = UKSimulationInput(**u)
r = run_uk_simulation(ui); print("UK", r.median_final_value_real, r.lifetime_tax_median, r.success_rate, ui.model_dump(exclude_defaults=True), flush=True)
r = run_uk_simulation(ui.model_copy(update={"include_mortality": False})); print("UK no deaths", r.lifetime_tax_median, flush=True)
an = dict(current_age=80, max_age=95, annual_spending=20000, inflation_rate=0, state="TX", gender="male", n_simulations=100, random_seed=42, has_annuity=True, annuity=dict(monthly_payment=2500, annuity_type="fixed_period", guarantee_years=5))
for m in ("bootstrap", "block_bootstrap", "historical", "normal"):
    a, b = (MonteCarloSimulator(SimulationInput(**an, return_model=m, **k)).run() for k in (dict(initial_capital=0), dict(holdings=[dict(account_type="taxable", fund=f, balance=0) for f in ("vt", "bnd")]))); print(m, a.success_rate, b.success_rate, a == b, flush=True)
b = json.load(open(os.environ["RUN"] + "/one.json")); b["random_seed"] = 42; r = MonteCarloSimulator(SimulationInput(**b)).run(); print("defaults", r.success_rate, round(r.median_final_value), round(r.total_taxes_median), flush=True)
b.pop("initial_capital"); b.update(annual_spending=40000, state="CA", holdings=[dict(account_type="traditional_ira", fund="vt", balance=800000), dict(account_type="traditional_ira", fund="bnd", balance=200000)]); r = MonteCarloSimulator(SimulationInput(**b)).run(); print("CA IRA", r.success_rate, round(r.median_final_value), round(r.total_taxes_median), flush=True)
