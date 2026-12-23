import sys, pathlib, os
sys.path.insert(0, os.environ["RUN"])
from datetime import date
import numpy as np
from test_r2 import people
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows, LSA_CAP
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

def test_sizes():
    worst = 0
    for i, today, inp in people():
        fs = {f.age: f for f in iterate_uk_year_flows(inp, today=today)}
        a, b = fs[55], fs[56]
        need = np.maximum(b.spending_target + b.contributions - b.net_income - b.gia_start - b.isa_start - b.contribution_isa, 0)
        full = a.sipp_start + a.contribution_sipp - a.withdrawal_sipp > 1e-6
        over = (b.cash_start - need).max(); gap = np.abs(b.cash_start - need)[full].max() if full.any() else 0
        worst = max(worst, over, gap)
        print("SIZE", i, "over", round(over, 3), "gap", round(gap, 3), "leftover", round(b.cash_end.max(), 3), "failed with money", int(b.failed[full].sum()))
        # published totals include the cash
        assert np.allclose(a.portfolio_end, a.gia_end + a.isa_end + a.sipp_end + a.cash_end)
        assert np.allclose(b.portfolio_start, a.portfolio_end)
        assert not b.failed[full].any()
    print("WORST", worst)
    assert worst <= 1.0
