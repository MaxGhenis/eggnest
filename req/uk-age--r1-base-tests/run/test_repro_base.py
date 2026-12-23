"""The new date tests, run against base/src to show the fault."""
from datetime import date
import numpy as np, pytest
import eggnest
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows
assert "/base/src/" in eggnest.__file__, eggnest.__file__


def _sipp_only(current_age: int, max_age: int) -> UKSimulationInput:
    """Someone with £20,000 a year to spend and only a SIPP to spend it from."""
    return UKSimulationInput(
        current_age=current_age,
        max_age=max_age,
        annual_spending=20000,
        sipp_balance=500000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )


@pytest.mark.parametrize(
    ("current_age", "today", "locked_ages"),
    [
        # 55 on 5 April 2028, the last day that 55 is enough. Shut out at 56,
        # on 5 April 2029, and 57 a year later.
        (54, date(2027, 4, 5), [54, 56]),
        # 55 on 6 April 2028, the day the minimum rises.
        (54, date(2027, 4, 6), [54, 55, 56]),
        # 55 already, but 56 only on 6 April 2028.
        (55, date(2027, 4, 6), [56]),
        # 56 on 5 April 2028, so 57 before the next draw: no locked year.
        (55, date(2027, 4, 5), []),
        # 56 on the day it rises, then 57.
        (56, date(2028, 4, 6), [56]),
        (56, date(2028, 4, 5), []),
        # The first runs of 2027: 55 falls after the rise for a 45-year-old.
        (45, date(2027, 1, 1), list(range(45, 57))),
        (57, date(2028, 4, 6), []),
        (65, date(2027, 1, 1), []),
    ],
)
def test_sipp_opens_at_the_minimum_age_in_force(current_age, today, locked_ages):
    """Finance Act 2004 s.279(1): 55 before 6 April 2028 and 57 from then,
    for a draw on the birthday that starts each simulated year. Locked years
    draw nothing and count as SIPP-locked failures; open ones are covered."""
    inp = _sipp_only(current_age, max(current_age, 58))
    for flows in iterate_uk_year_flows(inp, today=today):
        locked = flows.age in locked_ages
        assert np.all((flows.withdrawal_sipp == 0) == locked), flows.age
        assert np.all(flows.failed == locked), flows.age
        assert np.all(flows.sipp_locked == locked), flows.age


