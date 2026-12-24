"""A seed gives one answer in every process (#68)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from eggnest.holdings import HoldingsTracker
from eggnest.models import Holding

FUNDS = ["vt", "bnd", "treasury", "sp500"]

# Prints the process's own set order, and a whole run. A stand-in that charges
# no tax replaces eggnest.tax, so neither process has to load PolicyEngine.
SCRIPT = """
import json, sys, types
import numpy as np

class NoTax:
    def __init__(self, state):
        pass
    def calculate_batch_taxes(self, capital_gains_array, **others):
        zeros = np.zeros_like(capital_gains_array)
        names = ("total_tax", "federal_income_tax", "state_income_tax")
        return {name: zeros for name in names}

sys.modules["eggnest.tax"] = types.SimpleNamespace(TaxCalculator=NoTax)

from eggnest.models import Holding, SimulationInput
from eggnest.simulation import MonteCarloSimulator

funds = json.loads(sys.argv[1])
result = MonteCarloSimulator(SimulationInput(
    holdings=[Holding(account_type="taxable", fund=f, balance=100_000) for f in funds],
    annual_spending=30_000, current_age=65, max_age=85, state="TX",
    n_simulations=100, random_seed=42,
)).run()
print(json.dumps({"order": list(set(funds)), "result": result.model_dump()}))
"""


def _run_in_new_process(hash_seed: int) -> dict:
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, json.dumps(FUNDS)],
        env={**os.environ, "PYTHONHASHSEED": str(hash_seed)},
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout.splitlines()[-1])


def test_two_processes_agree():
    first, second = _run_in_new_process(0), _run_in_new_process(1)
    # Without this, the two processes might agree by luck.
    assert first["order"] != second["order"]
    assert first["result"] == second["result"]


def test_the_order_accounts_are_listed_in_does_not_change_the_markets():
    def returns(funds):
        holdings = [Holding(account_type="taxable", fund=f, balance=1) for f in funds]
        return HoldingsTracker(
            holdings, 5, 4, rng=np.random.default_rng(3)
        )._fund_returns

    listed, reversed_ = returns(FUNDS), returns(FUNDS[::-1])
    for fund in FUNDS:
        np.testing.assert_array_equal(listed[fund], reversed_[fund])
