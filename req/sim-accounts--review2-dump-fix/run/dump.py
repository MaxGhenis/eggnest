"""Every field of the page-default result, with and without a pension, for a base-to-fix comparison."""
import json, os
import eggnest
from eggnest.models import SimulationInput, Holding
from eggnest.simulation import MonteCarloSimulator
print(eggnest.__file__)
PAGE = dict(annual_spending=60_000, current_age=65, max_age=95, gender="male", social_security_monthly=2_000, social_security_start_age=67, retirement_age=65, state="CA", filing_status="single", n_simulations=1_000,
    include_mortality=True, expected_return=0.07, return_volatility=0.16, dividend_yield=0.02, stock_allocation=0.8, random_seed=42)
R = {"single": MonteCarloSimulator(SimulationInput(**PAGE, initial_capital=500_000)).run().model_dump()}
R["mixed"] = MonteCarloSimulator(SimulationInput(**PAGE, withdrawal_strategy="pro_rata", holdings=[Holding(account_type=a, fund=f, balance=b) for a, f, b in (("traditional_401k", "sp500", 300_000), ("roth_ira", "vt", 100_000), ("taxable", "bnd", 100_000))])).run().model_dump()
json.dump(R, open(os.environ["OUT"]+"/r.json", "w"))
