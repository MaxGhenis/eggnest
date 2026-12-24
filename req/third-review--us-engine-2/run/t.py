import sys, numpy as np
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
import main
from eggnest.models import SimulationInput
from eggnest.simulation import MonteCarloSimulator
from tests.stand_in_taxes import no_tax
c = TestClient(main.app)
hs = [dict(account_type="taxable", fund="vt", balance=500000)]
b = dict(state="TX", current_age=65, max_age=85, annual_spending=30000, n_simulations=100, random_seed=42, include_mortality=False)
for p in (dict(holdings=hs), dict(initial_capital=500000)):
    r = c.post("/compare-allocations", json=dict(base_input=dict(b, **p), allocations=[0, .5, 1])).json()
    print([(x["stock_allocation"], x["success_rate"], x["median_final_value"]) for x in r["results"]], r["comparison_summary"], flush=True)
for m in ("bootstrap", "historical", "normal", "block_bootstrap"):
    r = c.post("/compare-withdrawal-strategies", json=dict(base_input=dict(b, return_model=m, holdings=[*hs, dict(account_type="traditional_ira", fund="bnd", balance=200000)]), strategies=["taxable_first", "traditional_first"])).json()
    print(m, list(r), [(x["withdrawal_strategy"], x["success_rate"], round(x["median_final_value"], 2)) for x in r["results"]], flush=True)
# the balance is an exact number of cents and a half; fund balances under a billion, spread and pro rata
from eggnest import holdings as H
H.generate_fund_returns = lambda fund, n_simulations, n_years, method="bootstrap", rng=None, **k: (np.zeros((n_simulations, n_years)),) * 2
from decimal import Decimal as D
rnd = np.random.default_rng(3)
for total in (1e8, 3e8, 5e8, 7e8):
    f = 0; ex = None; N = 60
    for _ in range(N):
        s = round(total / 60 * rnd.uniform(.9, .999), 2); B = D(str(s)) * 60 + D("0.005"); q = round(float(B) * .37, 2)
        x = MonteCarloSimulator(SimulationInput(state="TX", n_simulations=100, random_seed=1, current_age=40, max_age=100, inflation_rate=0, include_mortality=False, annual_spending=s, withdrawal_strategy="taxable_first", holdings=[dict(account_type="taxable", fund="vt", balance=q), dict(account_type="roth_ira", fund="vt", balance=float(B - D(str(q))))]))
        x.tax_calc.calculate_batch_taxes = no_tax
        r = x.run()
        if r.success_rate == 0: f += 1; ex = ex or (s, q, float(B - D(str(q))))
    print(total, "taxable then roth, fails", f, "of", N, ex, flush=True)
