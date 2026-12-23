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
# A: two benefits that add up to spending exactly
for a, b in ((1700, 800), (2000, 1000)):
    for bal in (0, 0.01):
        show(f"A couple {a}+{b} bal={bal}", MonteCarloSimulator(SimulationInput(**BASE, max_age=77, annual_spending=(a+b)*12,
            social_security_monthly=a, social_security_start_age=67, filing_status="married_filing_jointly", has_spouse=True,
            spouse=SpouseInput(age=67, social_security_monthly=b, social_security_start_age=67), holdings=[h(bal)])))
# one benefit that equals spending
for bal in (0, 0.01):
    show(f"A single bal={bal}", MonteCarloSimulator(SimulationInput(**BASE, max_age=77, annual_spending=30000,
        social_security_monthly=2500, social_security_start_age=67, holdings=[h(bal)])))
