"""How a household lists its holdings changes nothing (the review of #61 and #69).

Holdings of one fund in one account type are one holding, and a surplus required
withdrawal goes back into the fund it came out of. So a plan gives the same
result in any order, and however its holdings are split.
"""

from typing import get_args

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from eggnest.holdings import HoldingsTracker, merge_holdings
from eggnest.models import (
    AccountType,
    FundType,
    Holding,
    SimulationInput,
    WithdrawalStrategy,
)
from eggnest.simulation import MonteCarloSimulator

from .stand_in_taxes import flat_tax, held, no_tax


def holding(account_type, fund, balance):
    return Holding(account_type=account_type, fund=fund, balance=balance)


def simulator_for(holdings, taxes=no_tax, **overrides) -> MonteCarloSimulator:
    simulator = MonteCarloSimulator(
        SimulationInput(
            **{
                "holdings": holdings,
                "state": "TX",
                "n_simulations": 1_000,
                "random_seed": 42,
                "include_mortality": False,
                "inflation_rate": 0.0,
                "employment_growth_rate": 0.0,
                **overrides,
            }
        )
    )
    simulator.tax_calc.calculate_batch_taxes = taxes
    return simulator


def set_market(simulator, dividends):
    """Flat prices, and these dividends each year from each fund named."""
    for h in simulator.tracker.holdings:
        h.price_growth = np.zeros_like(h.price_growth)
        h.div_yields = np.zeros_like(h.div_yields) + dividends.get(h.fund, 0.0)


class TestReviewersCases:
    VT = holding("traditional_ira", "vt", 800_000)
    BND = holding("traditional_ira", "bnd", 200_000)
    RETIREE = {
        "current_age": 75,
        "max_age": 85,
        "pension_annual": 40_000,
        "annual_spending": 40_000,
    }

    def test_swapping_two_funds_changes_nothing(self):
        first = simulator_for([self.VT, self.BND], **self.RETIREE)
        second = simulator_for([self.BND, self.VT], **self.RETIREE)
        assert first.run() == second.run()
        np.testing.assert_array_equal(first._paths, second._paths)

    def test_a_surplus_goes_back_into_its_own_fund(self):
        # The pension covers spending, so the whole required withdrawal goes
        # back: 1/24.6 at 75 of $800,000 of VT and of $200,000 of BND.
        simulator = simulator_for(
            [self.VT, self.BND], **{**self.RETIREE, "max_age": 76}
        )
        set_market(simulator, {})
        simulator.run()
        for fund, balance in (("vt", 32_520.33), ("bnd", 8_130.08)):
            np.testing.assert_allclose(
                held(simulator.tracker, "taxable", fund).balance, balance, atol=0.01
            )

    @pytest.mark.parametrize("parts", [[1], [0.11, 0.89]])
    def test_half_a_cent_left_is_a_success_however_it_is_split(self, parts):
        # $1 and half a cent of dividends pay for $1, which leaves half a cent.
        simulator = simulator_for(
            [holding("taxable", "vt", part) for part in parts],
            current_age=60,
            max_age=61,
            annual_spending=1,
        )
        set_market(simulator, {"vt": 0.005})
        result = simulator.run()
        assert result.success_rate == 1
        assert result.median_final_value == pytest.approx(0.005)

    @pytest.mark.parametrize("parts", [[1], [0.01] * 100])
    def test_small_balances_stay_in_their_own_fund(self, parts):
        # Year one takes $1.44 - $0.84 = $0.60 from VT and leaves $0.40. Year
        # two's dividend is 20% of that, $0.08. The other $1.36 of spending
        # comes from the $0.40 and the $1 of Roth, which leaves $0.04.
        simulator = simulator_for(
            [
                *(holding("taxable", "vt", part) for part in parts),
                holding("roth_ira", "bnd", 1),
            ],
            current_age=60,
            max_age=62,
            retirement_age=61,
            employment_income=0.84,
            annual_spending=1.44,
        )
        set_market(simulator, {"vt": np.array([0, 0.2])})
        result = simulator.run()
        assert result.success_rate == 1
        assert result.median_final_value == pytest.approx(0.04)


@st.composite
def listings(draw):
    """One household's holdings, listed in two ways."""
    totals = draw(
        st.dictionaries(
            st.tuples(
                st.sampled_from(get_args(AccountType)),
                st.sampled_from(get_args(FundType)),
            ),
            # Cents, from less than a dollar to $500,000
            st.one_of(st.integers(1, 100), st.integers(1, 50_000_000)),
            min_size=1,
            max_size=6,
        )
    )
    split = []
    for (account_type, fund), total in totals.items():
        cuts = draw(st.lists(st.integers(0, total), max_size=4))
        ends = [0, *sorted(cuts), total]
        split += [
            holding(account_type, fund, (end - start) / 100)
            for start, end in zip(ends[:-1], ends[1:], strict=True)
        ]
    # An empty account in any fund is no money either.
    empty = draw(st.lists(st.sampled_from(get_args(FundType)), max_size=2))
    split += [holding("roth_401k", fund, 0) for fund in empty]
    whole = [holding(*key, total / 100) for key, total in totals.items()]
    return whole, draw(st.permutations(split))


@pytest.mark.parametrize("strategy", get_args(WithdrawalStrategy))
@settings(max_examples=40, deadline=None)
@example(
    listing=(
        [holding("traditional_ira", "vt", 8e5), holding("traditional_ira", "bnd", 2e5)],
        [
            holding("traditional_ira", "bnd", 2e5),
            holding("traditional_ira", "vt", 657),
            holding("traditional_ira", "vt", 799_343),
        ],
    ),
    age=75,
    income=40_000,
    spending=40_000,
    rate=0.2,
    mortality=False,
)
@given(
    listing=listings(),
    age=st.integers(60, 90),
    income=st.integers(0, 60_000),
    spending=st.integers(1, 80_000),
    rate=st.sampled_from([0.0, 0.1, 0.35]),
    mortality=st.booleans(),
)
def test_no_order_or_split_changes_anything(
    strategy, listing, age, income, spending, rate, mortality
):
    def taxes(households):
        return flat_tax(households, ordinary=rate, gains=rate / 2, dividends=rate / 3)

    simulators = [
        simulator_for(
            holdings,
            taxes,
            n_simulations=100,
            current_age=age,
            max_age=age + 8,
            pension_annual=income,
            annual_spending=spending,
            withdrawal_strategy=strategy,
            include_mortality=mortality,
        )
        for holdings in listing
    ]
    # Every figure the API gives, exactly, and every path's own.
    first, second = (simulator.run() for simulator in simulators)
    assert first == second
    for name in ("_paths", "_failure_year", "_net_withdrawn", "_total_taxes"):
        np.testing.assert_array_equal(*(getattr(s, name) for s in simulators))


@given(listing=listings())
def test_merging_keeps_every_cent(listing):
    whole, split = listing
    expected = {(h.account_type, h.fund): h.balance for h in whole}
    merged = merge_holdings(split)
    assert list(merged) == sorted(merged)
    assert {key: total for key, total in merged.items() if total > 0} == expected


def test_the_half_cent_rule_clears_under_ten_cents():
    # Every fund in every account type, each just under the line.
    tracker = HoldingsTracker(
        [
            holding(account_type, fund, 1)
            for account_type in get_args(AccountType)
            for fund in get_args(FundType)
        ]
        * 3,
        1,
        1,
    )
    assert len(tracker.holdings) == 20
    for h in tracker.holdings:
        h.balance[:] = 0.0049
    before = tracker.total_balance
    tracker.clear_leftovers()
    assert before - tracker.total_balance == pytest.approx(0.098)
