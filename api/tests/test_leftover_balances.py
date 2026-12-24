"""Money that isn't there counts as nothing (#67's comment, from the review of #61).

After each year, a balance under half a cent is $0, for the portfolio and for
every holding. A real balance of one cent stays. Taxes are flat amounts here.
"""

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from eggnest.holdings import HALF_CENT, HoldingsTracker
from eggnest.models import Holding, SimulationInput
from eggnest.simulation import MonteCarloSimulator

from .stand_in_taxes import bill, held
from .test_surplus_income import closing_balances, make_simulator, taxable, traditional
from .test_surplus_income import run as run_flat_market

STRATEGIES = ["taxable_first", "traditional_first", "roth_first", "pro_rata"]


def simulate(tax=0.0, **overrides):
    """Run with historical returns and the same tax bill every year."""
    inputs = {
        "annual_spending": 40_000,
        "employment_income": 40_000,
        "employment_growth_rate": 0.0,
        "retirement_age": 100,
        "current_age": 60,
        "max_age": 61,
        "state": "TX",
        "n_simulations": 1_000,
        "random_seed": 42,
        "include_mortality": False,
        "inflation_rate": 0.0,
        **overrides,
    }
    simulator = MonteCarloSimulator(SimulationInput(**inputs))

    def fixed_tax(households):
        return bill(np.full(len(households.alive), float(tax)))

    simulator.tax_calc.calculate_batch_taxes = fixed_tax
    seen = []
    if simulator.tracker:
        dividends = simulator.tracker.taxable_dividends_by_holding

        def note_opening_balances(year):
            seen.append([h.balance.copy() for h in simulator.tracker.holdings])
            return dividends(year)

        simulator.tracker.taxable_dividends_by_holding = note_opening_balances
    result = simulator.run()
    if simulator.tracker:
        seen.append([h.balance.copy() for h in simulator.tracker.holdings])
    return simulator, result, np.array(seen)


def assert_real(balances):
    assert np.all((balances == 0) | (balances >= HALF_CENT))


def test_splitting_a_fund_does_not_hide_that_it_ran_out():
    # Wages cover spending. Tax of $10,200 takes the $10,000 and a $200
    # dividend, which VT pays at 2% in some of the years drawn.
    whole, one, _ = simulate(10_200, holdings=[taxable(10_000)])
    split, two, held = simulate(10_200, holdings=[taxable(657), taxable(9_343)])
    # Only a year that pays more than $200 leaves anything.
    leaves_some = whole.tracker.holdings[0].div_yields[:, 0] > 0.02 + 1e-9
    np.testing.assert_array_equal(whole._success_mask, leaves_some)
    np.testing.assert_array_equal(split._success_mask, leaves_some)
    assert one.success_rate == two.success_rate
    assert_real(held)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_spending_everything_leaves_nothing(strategy):
    simulator = make_simulator(
        holdings=[taxable(15), traditional(7)],
        withdrawal_strategy=strategy,
        annual_spending=22,
        max_age=62,
    )
    result = run_flat_market(simulator)
    assert closing_balances(result) == [0, 0]
    np.testing.assert_array_equal(simulator._failure_year, 1)


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize(
    ("balance", "left"),
    # $100 of spending. Binary fractions, so no rounding moves the boundary.
    [(100.0078125, 0.0078125), (100.00390625, 0), (100.01, 0.01)],
)
def test_the_line_is_half_a_cent(held, balance, left):
    portfolio = {"holdings": [taxable(balance)]} if held else {}
    simulator = make_simulator(
        initial_capital=balance, annual_spending=100, max_age=61, **portfolio
    )
    result = run_flat_market(simulator)
    assert closing_balances(result) == pytest.approx([left], abs=1e-9)
    assert result.success_rate == (left > 0)


@pytest.mark.parametrize("held", [False, True])
def test_one_cent_stays(held):
    portfolio = {"holdings": [taxable(0.01)]} if held else {}
    simulator = make_simulator(
        initial_capital=0.01, employment_income=40_000, **portfolio
    )
    result = run_flat_market(simulator)
    assert closing_balances(result) == [0.01] * 3
    assert result.success_rate == 1


@pytest.mark.parametrize("held", [False, True])
def test_a_market_fall_alone_is_not_a_failure(held):
    # Wages cover spending. The market takes one cent down to 0.4 cents, which
    # is $0, and a household that starts with $0 and needs nothing succeeds.
    portfolio = {"holdings": [taxable(0.01)]} if held else {}
    simulator = make_simulator(
        initial_capital=0.01, employment_income=40_000, **portfolio
    )
    fall = np.full((100, 3), -0.6)
    if held:
        simulator.tracker.holdings[0].price_growth = fall
    else:
        simulator.return_paths = (fall, *np.zeros((2, 100, 3)))
    result = run_flat_market(simulator)
    assert closing_balances(result) == [0, 0, 0]
    assert result.success_rate == 1


def test_a_cent_split_within_one_fund_and_account_stays():
    # The API takes no amount between $0 and a cent, so skip its check.
    parts = [
        Holding.model_construct(account_type="taxable", fund="vt", balance=balance)
        for balance in (0.003, 0.004, 0.003)
    ]
    tracker = HoldingsTracker(parts, 2, 1)
    np.testing.assert_array_equal(tracker.total_balance, 0.01)


def test_a_leftover_never_moves_to_another_account_or_fund():
    tracker = HoldingsTracker([taxable(1), taxable(1, "bnd"), traditional(1)], 1, 1)
    held(tracker, "taxable", "vt").balance[:] = 0.004
    held(tracker, "traditional_ira", "vt").balance[:] = 0.003
    tracker.clear_leftovers()
    np.testing.assert_array_equal(held(tracker, "taxable", "bnd").balance, 1)
    np.testing.assert_array_equal(tracker.total_balance, 1)


KINDS = st.sampled_from(["taxable", "traditional_ira", "roth_ira"])
FUNDS = st.sampled_from(["vt", "bnd"])
PARTS = st.lists(st.integers(1, 2_000_000), min_size=2, max_size=4)


@settings(max_examples=60)
@example([("taxable", "vt", [65_700, 934_300])], 40_000, 10_200, 1, "taxable_first")
@example([("taxable", "vt", [65_700, 934_300])], 40_000, 10_250, 3, "pro_rata")
@example([("taxable", "vt", [500, 1_000])], 40_015, 0, 3, "pro_rata")
@given(
    portfolio=st.lists(
        st.tuples(KINDS, FUNDS, PARTS),
        min_size=1,
        max_size=3,
        unique_by=lambda h: h[:2],
    ),
    spending=st.integers(30_000, 60_000),
    tax=st.integers(0, 15_000),
    years=st.integers(1, 8),
    strategy=st.sampled_from(STRATEGIES),
)
def test_splitting_a_holding_changes_nothing(portfolio, spending, tax, years, strategy):
    def plan(holdings):
        return simulate(
            tax,
            holdings=holdings,
            annual_spending=spending,
            current_age=72,
            max_age=72 + years,
            withdrawal_strategy=strategy,
            n_simulations=100,
        )

    whole, one, _ = plan(
        [
            Holding(account_type=kind, fund=fund, balance=sum(parts) / 100)
            for kind, fund, parts in portfolio
        ]
    )
    split, two, held = plan(
        [
            Holding(account_type=kind, fund=fund, balance=part / 100)
            for kind, fund, parts in portfolio
            for part in parts
        ]
    )
    np.testing.assert_array_equal(whole._failure_year, split._failure_year)
    assert one.success_rate == two.success_rate
    np.testing.assert_array_equal(whole._paths, split._paths)
    # No balance is ever between $0 and half a cent.
    assert_real(held)
    assert_real(split._paths)
    assert_real(whole._paths)


@settings(max_examples=40)
@given(
    cents=st.integers(1, 5_000_000),
    spending=st.integers(30_000, 60_000),
    tax=st.integers(0, 15_000),
)
def test_a_single_balance_is_never_a_leftover(cents, spending, tax):
    simulator, _, _ = simulate(
        tax,
        initial_capital=cents / 100,
        annual_spending=spending,
        max_age=66,
        n_simulations=100,
    )
    assert_real(simulator._paths)
