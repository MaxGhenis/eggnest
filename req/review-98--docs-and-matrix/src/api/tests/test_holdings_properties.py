"""Per-path accounting properties for holdings withdrawals and growth."""

from itertools import combinations
from typing import get_args

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.testing import assert_allclose, assert_array_equal

from eggnest.holdings import HoldingsTracker
from eggnest.models import AccountType, FundType, Holding, WithdrawalStrategy
from eggnest.rmd import UNIFORM_LIFETIME_TABLE

STRATEGIES = get_args(WithdrawalStrategy)
ORDERS = {
    "taxable_first": ("taxable", "traditional", "roth"),
    "traditional_first": ("traditional", "taxable", "roth"),
    "roth_first": ("roth", "taxable", "traditional"),
}
# Allow roundoff from summing and apportioning up to six million dollars.
ATOL = 1e-8
MONEY = st.one_of(
    st.just(0.0), st.integers(1, 100_000_000).map(lambda cents: cents / 100)
)


@st.composite
def withdrawal_path(draw, total):
    # Include depleted paths without increasing the $6M portfolio bound.
    multiplier = draw(st.sampled_from([1.0, 0.5, 0.0]))
    available = total * multiplier
    amounts = st.one_of(
        MONEY, st.sampled_from([available / 2, available, available + 1])
    )
    return draw(amounts), draw(amounts), draw(st.booleans()), multiplier


@st.composite
def withdrawal_cases(draw):
    holdings = draw(
        st.lists(
            st.builds(
                Holding,
                account_type=st.sampled_from(get_args(AccountType)),
                fund=st.sampled_from(get_args(FundType)),
                balance=MONEY,
            ),
            min_size=1,
            max_size=6,
        )
    )
    total = sum(h.balance for h in holdings)
    paths = draw(st.lists(withdrawal_path(total), min_size=1, max_size=5))
    # An age and a birth year, on both sides of the change in start age.
    who = draw(st.integers(60, 100)), draw(st.integers(1951, 1968))
    return holdings, paths, who


def tracker_for(case, strategy):
    holdings, paths, who = case
    tracker = HoldingsTracker(
        holdings,
        n_simulations=len(paths),
        n_years=1,
        withdrawal_strategy=strategy,
        rng=np.random.default_rng(0),
    )
    amounts, taxes, alive, multipliers = zip(*paths, strict=True)
    for holding in tracker.holdings:
        holding.balance *= multipliers
    return tracker, np.array(amounts), np.array(taxes), np.array(alive), who


def by_category(tracker, values):
    totals = {key: np.zeros(tracker.n_simulations) for key in ORDERS["taxable_first"]}
    for holding, value in zip(tracker.holdings, values, strict=True):
        totals[holding.account_type.split("_")[0]] += value
    return totals


@pytest.mark.parametrize("strategy", STRATEGIES)
@given(case=withdrawal_cases())
def test_withdrawal_accounting(strategy, case):
    tracker, amount, taxes, alive, who = tracker_for(case, strategy)
    for need, apply_rmd in ((amount, True), (taxes, False)):
        before = tracker.total_balance
        starting_iras = sum(
            (
                h.balance
                for h in tracker.holdings
                if h.account_type == "traditional_ira"
            ),
            np.zeros_like(before),
        )
        categories = by_category(tracker, (h.balance for h in tracker.holdings))
        result = tracker.withdraw(need, *who, alive=alive, apply_rmd=apply_rmd)

        assert_allclose(
            before - result["total"] + result["reinvested"],
            tracker.total_balance,
            rtol=0,
            atol=ATOL,
        )
        surplus = np.maximum(0, result["traditional_rmd"] - np.where(alive, need, 0))
        assert_allclose(result["reinvested"], surplus, rtol=0, atol=ATOL)
        assert all(np.all(h.balance >= 0) for h in tracker.holdings)
        ending = by_category(tracker, (h.balance for h in tracker.holdings))
        for key, starting in categories.items():
            drawn = result[key]
            if key == "traditional":
                drawn = drawn + result["traditional_rmd"]
            assert np.all((drawn >= 0) & (drawn <= starting + ATOL))
            returned = result["reinvested"] if key == "taxable" else 0
            assert_allclose(starting - drawn + returned, ending[key], rtol=0, atol=ATOL)
        # Each dollar from a traditional account is known to be from an IRA or not.
        ending_iras = sum(
            (
                h.balance
                for h in tracker.holdings
                if h.account_type == "traditional_ira"
            ),
            np.zeros_like(before),
        )
        assert_allclose(
            starting_iras - result["traditional_ira"], ending_iras, rtol=0, atol=ATOL
        )
        flows = sum(
            value
            for key, value in result.items()
            if key not in ("total", "reinvested", "traditional_ira")
        )
        assert_allclose(result["total"], flows, rtol=0, atol=ATOL)
        assert np.all(result["total"] <= before + ATOL)


@pytest.mark.parametrize("strategy", STRATEGIES)
@given(case=withdrawal_cases())
def test_withdrawal_meets_need_subject_to_rmd_and_available_balance(strategy, case):
    tracker, amount, taxes, alive, who = tracker_for(case, strategy)
    for need, apply_rmd in ((amount, True), (taxes, False)):
        need = np.where(alive, need, 0)
        available = tracker.total_balance
        result = tracker.withdraw(need, *who, alive=alive, apply_rmd=apply_rmd)
        expected = np.maximum(result["traditional_rmd"], np.minimum(need, available))
        assert_allclose(result["total"], expected, rtol=0, atol=ATOL)


@pytest.mark.parametrize("strategy", STRATEGIES)
@given(case=withdrawal_cases())
def test_dead_paths_do_not_withdraw_even_with_positive_need(strategy, case):
    tracker, amount, taxes, alive, who = tracker_for(case, strategy)
    alive[0] = False
    before = tracker.total_balance[~alive]
    for need, apply_rmd in ((amount, True), (taxes, False)):
        result = tracker.withdraw(need, *who, alive=alive, apply_rmd=apply_rmd)
        assert not np.any(result["total"][~alive])
        assert_array_equal(tracker.total_balance[~alive], before)


@pytest.mark.parametrize(("strategy", "order"), ORDERS.items())
@given(case=withdrawal_cases())
def test_sequential_withdrawals_exhaust_earlier_categories(strategy, order, case):
    tracker, amount, taxes, alive, who = tracker_for(case, strategy)
    for need, apply_rmd in ((amount, True), (taxes, False)):
        result = tracker.withdraw(need, *who, alive=alive, apply_rmd=apply_rmd)
        ending = by_category(tracker, (h.balance for h in tracker.holdings))
        for earlier, later in combinations(order, 2):
            # The mandatory RMD is independent of discretionary withdrawal order.
            assert not np.any((result[later] > ATOL) & (ending[earlier] > ATOL))


@pytest.mark.parametrize("strategy", STRATEGIES)
@given(case=withdrawal_cases())
def test_rmd_age_balance_and_alive_mask(strategy, case):
    tracker, amount, taxes, alive, who = tracker_for(case, strategy)
    traditional = by_category(tracker, (h.balance for h in tracker.holdings))[
        "traditional"
    ]
    expected = np.zeros_like(traditional)
    age, birth_year = who
    if age >= (73 if birth_year < 1960 else 75):
        expected = traditional / UNIFORM_LIFETIME_TABLE[age]
    assert_allclose(tracker.calculate_rmd(*who), expected, rtol=0, atol=ATOL)
    result = tracker.withdraw(amount, *who, alive=alive)
    expected = np.where(alive, np.minimum(expected, traditional), 0)
    assert_allclose(result["traditional_rmd"], expected, rtol=0, atol=ATOL)
    tax_result = tracker.withdraw(taxes, *who, alive=alive, apply_rmd=False)
    assert_array_equal(tax_result["traditional_rmd"], np.zeros_like(traditional))


@pytest.mark.parametrize("strategy", STRATEGIES)
@given(case=withdrawal_cases())
def test_dead_paths_with_no_need_freeze_through_withdrawal_and_growth(strategy, case):
    tracker, amount, _, alive, who = tracker_for(case, strategy)
    alive[0] = False
    before = [h.balance[~alive].copy() for h in tracker.holdings]
    tracker.withdraw(np.where(alive, amount, 0), *who, alive=alive)
    tracker.apply_growth(0, alive=alive)
    for holding, starting in zip(tracker.holdings, before, strict=True):
        assert_array_equal(holding.balance[~alive], starting)


@given(case=withdrawal_cases())
def test_growth_and_dividends_by_account(case):
    tracker, _, _, _, _ = tracker_for(case, "taxable_first")
    dividends = [h.balance * h.div_yields[:, 0] for h in tracker.holdings]
    expected_dividends = by_category(tracker, dividends)
    actual_dividends = tracker.get_dividends(0)
    expected_balances = [
        h.balance * (1 + h.price_growth[:, 0])
        + (div if h.account_type != "taxable" else 0)
        for h, div in zip(tracker.holdings, dividends, strict=True)
    ]
    tracker.apply_growth(0)
    for category, expected in expected_dividends.items():
        assert_allclose(actual_dividends[category], expected, rtol=0, atol=ATOL)
    for h, expected in zip(tracker.holdings, expected_balances, strict=True):
        assert_allclose(h.balance, expected, rtol=0, atol=ATOL)


@given(case=withdrawal_cases())
def test_pro_rata_handles_empty_paths_without_invalid_division(case):
    tracker, amount, taxes, alive, who = tracker_for(case, "pro_rata")
    with np.errstate(divide="raise", invalid="raise"):
        tracker.withdraw(amount, *who, alive=alive)
        tracker.withdraw(taxes, *who, alive=alive, apply_rmd=False)


def test_surplus_rmd_goes_to_the_taxable_holding():
    holdings = [
        Holding(account_type="traditional_ira", fund="vt", balance=2650.0),
        Holding(account_type="taxable", fund="vt", balance=500.0),
    ]
    case = holdings, [(50.0, 0.0, True, 1.0)], (73, 1953)
    tracker, amount, _, alive, who = tracker_for(case, "taxable_first")
    result = tracker.withdraw(amount, *who, alive=alive)
    # The $100 RMD pays the $50 need, and the other $50 is reinvested.
    assert_allclose(result["traditional_rmd"], 100.0, rtol=0, atol=ATOL)
    assert_allclose(result["reinvested"], 50.0, rtol=0, atol=ATOL)
    assert_allclose(tracker.traditional_balance, 2550.0, rtol=0, atol=ATOL)
    assert_allclose(tracker.taxable_balance, 550.0, rtol=0, atol=ATOL)
    assert_allclose(tracker.total_balance, 3100.0, rtol=0, atol=ATOL)


@given(case=withdrawal_cases(), data=st.data())
def test_each_path_uses_its_own_age(case, data):
    tracker, _, _, _, _ = tracker_for(case, "taxable_first")
    n = tracker.n_simulations
    ages = data.draw(st.lists(st.integers(60, 100), min_size=n, max_size=n))
    births = data.draw(st.lists(st.integers(1951, 1968), min_size=n, max_size=n))
    actual = tracker.calculate_rmd(np.array(ages), np.array(births))
    expected = [
        tracker.calculate_rmd(age, birth_year)[i]
        for i, (age, birth_year) in enumerate(zip(ages, births, strict=True))
    ]
    assert_allclose(actual, expected, rtol=0, atol=ATOL)
