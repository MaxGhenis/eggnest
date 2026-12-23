import numpy as np
from eggnest.models import SimulationInput
from eggnest.simulation import MonteCarloSimulator
g = np.zeros((100, 1)); g[:40] = -0.2; g[40:70] = 0.7; g[70:] = 1.0
s = MonteCarloSimulator(SimulationInput(current_age=65, max_age=66, state="TX", n_simulations=100, random_seed=1, include_mortality=False,
    initial_capital=10000, annual_spending=28000, employment_income=12000, retirement_age=100, inflation_rate=0), return_paths=(g, g*0))
def f(capital_gains_array, employment_income_array, **_):
    t = capital_gains_array*0.15 + employment_income_array*0.1
    return dict(federal_income_tax=t, state_income_tax=t*0, total_tax=t)
s.tax_calc.calculate_batch_taxes = f
print("RATE", s.run().year_breakdown[0].effective_tax_rate, "per path .12; ratio of medians", 3600/29000)
