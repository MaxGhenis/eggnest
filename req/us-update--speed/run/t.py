"""Seconds for the page's default US simulation, its drawdown example and one household."""
import sys, time, importlib.metadata as m
t0 = time.time(); clock = {}
def lap(name):
    global t0
    clock[name] = round(time.time() - t0, 1); t0 = time.time()
import json, eggnest
from eggnest.models import SimulationInput, HouseholdInput, PersonInput
from eggnest.models_us_drawdown import USDrawdownYearInput
from eggnest.drawdown_us import run_us_drawdown_year
from eggnest.household import HouseholdCalculator
from eggnest.simulation import MonteCarloSimulator
import policyengine_us; lap("load")
example = USDrawdownYearInput.model_validate(dict(state="NC", you=dict(birth_year=1952, social_security=24000.0, traditional_balance=250000.0), cash_savings=15000.0, draw_amount=30000.0))
r = run_us_drawdown_year(example); lap("drawdown")
run_us_drawdown_year(example); lap("drawdown again")
HouseholdCalculator().calculate(HouseholdInput(state="CA", year=2026, people=[PersonInput(age=40, employment_income=40000, is_tax_unit_head=True)])); lap("household")
params = SimulationInput(initial_capital=500_000, annual_spending=60_000, social_security_monthly=2000, social_security_start_age=67, retirement_age=65, current_age=65, max_age=95, gender="male", state="CA", filing_status="single", n_simulations=1000)
MonteCarloSimulator(params).run(); lap("simulation, 1,000 runs x 30 years")
print(m.version("policyengine-us"), m.version("policyengine-core"), eggnest.__file__, json.dumps(clock), flush=True)
