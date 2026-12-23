"""Two assertions that would close the gaps, on the author's own strategy."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import numpy as np
from hypothesis import given, settings, HealthCheck
from test_simulation_uk_properties import uk_runs, progressive_tax
from eggnest.simulation_uk import _SIPP_SOLVER_TOLERANCE, iterate_uk_year_flows, run_uk_simulation

@settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck))
@given(run=uk_runs())
def test_set_aside_is_what_56_lacks(run):
    inputs, today = run
    flows = list(iterate_uk_year_flows(inputs, progressive_tax, today))
    for f, n in zip(flows, flows[1:]):
        if not (f.sipp_open and not n.sipp_open):
            continue
        need = np.maximum(n.spending_target + n.contributions - n.net_income - n.gia_start - n.isa_start - n.contribution_isa, 0)
        tol = 2 * _SIPP_SOLVER_TOLERANCE
        assert np.all(f.cash_set_aside <= need + tol)
        full = f.sipp_start + f.contribution_sipp - f.withdrawal_sipp > 1e-6
        assert np.all(np.abs(f.cash_set_aside - need)[full] <= tol)

@settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
@given(run=uk_runs())
def test_published_totals_count_cash(run):
    inputs, today = run
    r = run_uk_simulation(inputs, progressive_tax, today)
    flows = list(iterate_uk_year_flows(inputs, progressive_tax, today))
    for f, b in zip(flows, r.year_breakdown):
        assert np.isclose(b.portfolio_start, np.median(f.gia_start + f.isa_start + f.sipp_start + f.cash_start))
        assert np.isclose(b.portfolio_end, np.median(f.gia_end + f.isa_end + f.sipp_end + f.cash_end))
        assert np.isclose(b.total_income, np.median(f.net_income + f.withdrawals + f.cash_used - f.cash_set_aside))
    f = flows[-1]
    assert np.isclose(r.median_final_value, np.median(f.gia_end + f.isa_end + f.sipp_end + f.cash_end))
