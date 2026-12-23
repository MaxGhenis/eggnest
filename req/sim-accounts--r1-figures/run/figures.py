"""One line per case: run on the unfixed code and on the fix."""
import json
import time

import eggnest
import numpy as np
from eggnest.models import Holding, SimulationInput
from eggnest.simulation import MonteCarloSimulator

print(eggnest.__file__)
PAGE = dict(  # DEFAULT_PARAMS in app/src/lib/constants.ts
    initial_capital=500_000, annual_spending=60_000, current_age=65, max_age=95,
    gender="male", social_security_monthly=2_000, social_security_start_age=67,
    retirement_age=65, state="CA", filing_status="single", n_simulations=1_000,
    include_mortality=True, expected_return=0.07, return_volatility=0.16,
    dividend_yield=0.02, stock_allocation=0.8, random_seed=42,
)
FLAT = dict(
    annual_spending=40_000, current_age=65, max_age=67, state="TX", n_simulations=100,
    random_seed=42, include_mortality=False, inflation_rate=0.0,
)


def show(name, sim):
    t = time.time()
    r = sim.run()
    rates = [round(y.effective_tax_rate, 4) for y in r.year_breakdown]
    print(name, json.dumps(dict(
        success=r.success_rate, final=round(r.median_final_value, 2),
        withdrawn=round(r.total_withdrawn_median), taxes=round(r.total_taxes_median),
        mean_taxes=round(float(np.mean(sim._total_taxes))),
        net=round(r.net_withdrawn_median), initial_rate=round(r.initial_withdrawal_rate, 2),
        start=r.percentile_paths["p50"][0], rates=rates,
        pension=[round(y.pension) for y in r.year_breakdown],
        net_income=[round(y.net_income) for y in r.year_breakdown],
        year_tax=[round(y.total_tax) for y in r.year_breakdown],
        seconds=round(time.time() - t, 1),
    )), flush=True)
    return r


def ira(balance, account="traditional_ira"):
    return [Holding(account_type=account, fund="vt", balance=balance)]


show("page-default", MonteCarloSimulator(SimulationInput(**PAGE)))
show("page-default-as-ira", MonteCarloSimulator(SimulationInput(
    **{**PAGE, "initial_capital": None}, holdings=ira(500_000))))
show("page-default-pension-60k-spend-90k", MonteCarloSimulator(SimulationInput(
    **{**PAGE, "initial_capital": 100_000, "annual_spending": 90_000}, pension_annual=60_000)))
ISSUE = {**FLAT, "annual_spending": 100_000, "max_age": 66,
         "social_security_monthly": 2_500, "social_security_start_age": 65}
show("issue-51-ira", MonteCarloSimulator(SimulationInput(**ISSUE, holdings=ira(1_000_000))))
show("issue-51-single-balance", MonteCarloSimulator(SimulationInput(**ISSUE, initial_capital=1_000_000)))
for balance in (0, 0.01):
    show(f"issue-51-zero-{balance}", MonteCarloSimulator(SimulationInput(
        **FLAT, pension_annual=30_000, holdings=ira(balance, "taxable"))))
sim = MonteCarloSimulator(SimulationInput(**FLAT, holdings=ira(300_000)))
show("issue-43-run-1", sim)
show("issue-43-run-2", sim)

growth = np.zeros((100, 2))
growth[:60, 0] = -0.5
growth[60:, 0] = 1
sim = MonteCarloSimulator(SimulationInput(
    **{**FLAT, "annual_spending": 20_000}, initial_capital=10_000, employment_income=12_000,
    employment_growth_rate=0, retirement_age=100), return_paths=(growth, growth * 0))


def wage_tax(employment_income_array, **_):
    t = employment_income_array * 0.1
    return dict(total_tax=t, federal_income_tax=t, state_income_tax=t * 0)


sim.tax_calc.calculate_batch_taxes = wage_tax
show("issue-43-wages", sim)
