"""The annuity comparison counts the annuity on one side only (#66), and counts
what it really pays on each path (the review of #69).

Taxes are a flat 10% of wages and 15% of gains and dividends, or nothing.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from eggnest.models import AnnuityInput, Holding, SimulationInput, SpouseInput
from eggnest.simulation import (
    MonteCarloSimulator,
    run_together,
    run_with_and_without_annuity,
)
from eggnest.tax import TaxCalculator
from main import app

from .stand_in_taxes import flat_tax, no_tax


@pytest.fixture
def tax_calls(monkeypatch):
    """Flat taxes, noting how many households PolicyEngine-US would be sent."""
    calls = []

    def calculate(self, households):
        calls.append(len(households.alive))
        taxes = flat_tax(households, ordinary=0.10, gains=0.15, dividends=0.15)
        del taxes["total_tax"]
        return taxes

    monkeypatch.setattr(TaxCalculator, "_evaluate", calculate)
    return calls


def plan(**overrides) -> SimulationInput:
    return SimulationInput(
        **{
            "initial_capital": 400_000,
            "annual_spending": 30_000,
            "current_age": 70,
            "max_age": 85,
            "state": "TX",
            "n_simulations": 200,
            "random_seed": 5,
            "has_annuity": True,
            "annuity": AnnuityInput(monthly_payment=1_000, guarantee_years=10),
            **overrides,
        }
    )


HOLDINGS = [
    Holding(account_type="traditional_ira", fund="vt", balance=300_000),
    Holding(account_type="taxable", fund="bnd", balance=100_000),
]
COUPLE = {
    "has_spouse": True,
    "spouse": SpouseInput(age=66, social_security_monthly=900),
    "filing_status": "married_filing_jointly",
}
PLANS = pytest.mark.parametrize(
    "overrides",
    [{}, {"holdings": HOLDINGS}, {"holdings": HOLDINGS, **COUPLE}],
    ids=["single figure", "holdings", "couple"],
)


def test_the_portfolio_side_leaves_the_annuity_out(monkeypatch):
    """The issue's example. $100,000 pays for $20,000 of spending, with no
    returns and no tax. The annuity pays $12,000 for the year."""

    monkeypatch.setattr(
        TaxCalculator, "calculate_batch_taxes", lambda _, year: no_tax(year)
    )
    params = plan(
        initial_capital=100_000,
        annual_spending=20_000,
        max_age=71,
        include_mortality=False,
        return_model="normal",
        expected_return=0,
        return_volatility=0,
        dividend_yield=0,
        annuity=AnnuityInput(
            monthly_payment=1_000, annuity_type="fixed_period", guarantee_years=1
        ),
    )
    response = TestClient(app).post(
        "/compare-annuity",
        json={"simulation_input": params.model_dump(mode="json")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["annuity_total_guaranteed"] == 12_000
    assert body["simulation_median_total_income"] == pytest.approx(20_000)
    assert body["probability_simulation_beats_annuity"] == 1
    # The results panel shows the plan as entered: the annuity pays $12,000.
    entered = body["simulation_result"]
    assert entered["year_breakdown"][0]["annuity"] == 12_000
    assert entered["total_withdrawn_median"] == pytest.approx(8_000)
    assert entered["median_final_value"] == pytest.approx(92_000)


@PLANS
def test_both_sides_match_separate_runs(tax_calls, overrides):
    params = plan(**overrides)
    result, portfolio_result, net_withdrawn, _ = run_with_and_without_annuity(params)
    together = list(tax_calls)

    without = MonteCarloSimulator(plan(**overrides, has_annuity=False, annuity=None))
    assert result == MonteCarloSimulator(params).run()
    assert portfolio_result == without.run()
    np.testing.assert_array_equal(net_withdrawn, without._net_withdrawn)
    assert result != portfolio_result

    # One tax call a year covers both plans' 400 paths. Each distinct household
    # goes in once, and one where everyone has died doesn't go in at all.
    assert len(together) <= 15
    assert max(together) <= 400
    assert together[-1] < 400


@PLANS
def test_both_sides_share_markets_and_deaths_without_a_seed(tax_calls, overrides):
    # The smallest annuity we accept, a cent a month, moves nothing by more
    # than a few dollars. Another seed moves far more.
    annuity = AnnuityInput(monthly_payment=0.01, guarantee_years=10)
    results = [
        run_with_and_without_annuity(
            plan(random_seed=None, annuity=annuity, **overrides)
        )
        for _ in range(2)
    ]
    for result, portfolio_result, *_ in results:
        assert result.mean_final_value == pytest.approx(
            portfolio_result.mean_final_value, abs=10
        )
        assert result.success_rate == portfolio_result.success_rate
    # Without a seed, each request still draws its own markets.
    first, second = (result.mean_final_value for result, *_ in results)
    assert abs(first - second) > 10


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"state": "CA"}, "state"),
        (
            {"filing_status": "head_of_household"},
            "alone_files_as",
        ),
        ({"max_age": 90, "include_mortality": False}, "same years"),
    ],
)
def test_plans_that_cannot_share_a_tax_call_are_refused(tax_calls, change, message):
    first = plan(include_mortality=False)
    second = plan(**{"include_mortality": False, **change})
    with pytest.raises(ValueError, match=message):
        run_together([MonteCarloSimulator(first), MonteCarloSimulator(second)])


def test_policyengine_gives_the_same_tax_together_and_apart():
    params = plan(
        max_age=72,
        state="CA",
        n_simulations=100,
        annual_spending=150_000,
        social_security_monthly=2_000,
    )
    result, portfolio_result, *_ = run_with_and_without_annuity(params)
    assert result.total_taxes_median > 0
    assert result == MonteCarloSimulator(params).run()
    assert (
        portfolio_result
        == MonteCarloSimulator(
            params.model_copy(update={"has_annuity": False, "annuity": None})
        ).run()
    )


# --- What the annuity pays on each path ---

YEARS = 5
# When the primary person is alive: all five years on 40 paths, only the first
# on 30, and the first four on 30.
LIVES = [(40, 5), (30, 1), (30, 4)]


def alive_mask(lives):
    """Who reaches the start of each year, and the end of the last one."""
    rows = [
        np.tile(np.arange(YEARS + 1) < (YEARS + 1 if n == YEARS else n), (paths, 1))
        for paths, n in lives
    ]
    return np.concatenate(rows)


@pytest.fixture
def no_taxes(monkeypatch):
    monkeypatch.setattr(
        TaxCalculator, "calculate_batch_taxes", lambda _, year: no_tax(year)
    )


def compare(monkeypatch, primary, spouse=None, monthly=1_500, annuity=None, **request):
    """$1 million pays $20,000 a year, with flat prices, while anyone lives."""
    everyone = primary if spouse is None else primary | spouse
    monkeypatch.setattr("eggnest.simulation.generate_alive_mask", lambda *_: primary)
    monkeypatch.setattr(
        "eggnest.simulation.generate_joint_alive_mask",
        lambda *_: (primary, spouse, everyone),
    )
    params = plan(
        initial_capital=1_000_000,
        annual_spending=20_000,
        inflation_rate=0,
        max_age=70 + YEARS,
        n_simulations=100,
        return_model="normal",
        expected_return=0,
        return_volatility=0,
        dividend_yield=0,
        annuity=AnnuityInput(monthly_payment=monthly, **annuity),
        **({} if spouse is None else COUPLE | {"spouse": SpouseInput(age=66)}),
    )
    return TestClient(app).post(
        "/compare-annuity",
        json={"simulation_input": params.model_dump(mode="json"), **request},
    )


LIFE_ONLY = {"annuity_type": "life_only", "guarantee_years": 15}


@pytest.mark.parametrize(
    ("annuity", "median", "ahead", "years", "guaranteed"),
    # $18,000 a year. The portfolio pays $100,000, $20,000 and $80,000.
    [
        # $90,000, $54,000 with the guarantee after death, and $72,000.
        pytest.param(
            {"annuity_type": "life_with_guarantee", "guarantee_years": 3},
            72_000,
            70,
            3,
            54_000,
            id="life with guarantee",
        ),
        # $90,000, $18,000 and $72,000. The 15 years sent mean nothing.
        pytest.param(LIFE_ONLY, 72_000, 100, 0, None, id="life only"),
        # $54,000 on every path.
        pytest.param(
            {"annuity_type": "fixed_period", "guarantee_years": 3},
            54_000,
            70,
            3,
            54_000,
            id="fixed period",
        ),
        # A guarantee longer than the plan pays all five of its years.
        pytest.param(
            {"annuity_type": "life_with_guarantee", "guarantee_years": 15},
            90_000,
            40,
            5,
            90_000,
            id="guarantee past the plan",
        ),
        pytest.param(
            {"annuity_type": "life_with_guarantee", "guarantee_years": 0},
            72_000,
            100,
            0,
            None,
            id="no guarantee",
        ),
    ],
)
def test_each_type_pays_what_it_promises(
    monkeypatch, no_taxes, annuity, median, ahead, years, guaranteed
):
    body = compare(monkeypatch, alive_mask(LIVES), annuity=annuity).json()
    assert body["annuity_type"] == annuity["annuity_type"]
    assert body["annuity_median_total_paid"] == median
    assert body["simulation_median_total_income"] == pytest.approx(80_000)
    assert body["probability_simulation_beats_annuity"] == ahead / 100
    assert body["annuity_guaranteed_years"] == years
    assert body["annuity_total_guaranteed"] == guaranteed
    # The summary gives these figures and nothing else.
    assert body["comparison_summary"] == (
        "Without the annuity, the portfolio's withdrawals after tax add up to more "
        f"than the annuity pays before tax in {ahead} of 100 simulated paths. The "
        f"median is $80,000 of withdrawals and ${median:,} of annuity payments. "
        "Without the annuity, the plan succeeds in 100 of 100 paths."
    )


def test_a_guarantee_outlives_everyone(monkeypatch, no_taxes):
    # Nobody is alive after year one, and the annuity still pays three.
    annuity = {"annuity_type": "life_with_guarantee", "guarantee_years": 3}
    body = compare(monkeypatch, alive_mask([(100, 1)]), annuity=annuity).json()
    assert body["annuity_median_total_paid"] == 54_000
    assert body["simulation_median_total_income"] == pytest.approx(20_000)


@pytest.mark.parametrize(
    ("annuity", "paid"),
    [
        (LIFE_ONLY, 18_000),
        ({"annuity_type": "life_with_guarantee", "guarantee_years": 3}, 54_000),
    ],
)
def test_a_life_annuity_depends_on_the_primary(monkeypatch, no_taxes, annuity, paid):
    # The primary dies after year one. The spouse lives, and keeps spending.
    body = compare(
        monkeypatch, alive_mask([(100, 1)]), alive_mask([(100, 5)]), annuity=annuity
    ).json()
    assert body["annuity_median_total_paid"] == paid
    assert body["simulation_median_total_income"] == pytest.approx(100_000)


def test_paying_the_same_is_not_paying_more(monkeypatch, no_taxes):
    # Both sides pay $20,000 a year while the primary lives.
    body = compare(
        monkeypatch, alive_mask(LIVES), monthly=20_000 / 12, annuity=LIFE_ONLY
    ).json()
    assert body["probability_simulation_beats_annuity"] == 0


def test_the_old_fields_may_repeat_the_plans_annuity(monkeypatch, no_taxes):
    # What the page sent for a life-only annuity before this change.
    response = compare(
        monkeypatch,
        alive_mask(LIVES),
        monthly=3_000,
        annuity=LIFE_ONLY,
        annuity_monthly_payment=3_000,
        annuity_guarantee_years=15,
    )
    assert response.status_code == 200
    assert response.json()["annuity_total_guaranteed"] is None


@pytest.mark.parametrize(
    "sent", [{"annuity_monthly_payment": 1_400}, {"annuity_guarantee_years": 20}]
)
def test_the_old_fields_may_not_change_it(monkeypatch, no_taxes, sent):
    response = compare(monkeypatch, alive_mask(LIVES), annuity=LIFE_ONLY, **sent)
    assert response.status_code == 422
    assert f"Leave {next(iter(sent))} out" in response.text


def test_a_plan_without_an_annuity_is_refused(tax_calls):
    params = plan(has_annuity=False, annuity=None)
    with pytest.raises(ValueError, match="no annuity"):
        run_with_and_without_annuity(params)
    response = TestClient(app).post(
        "/compare-annuity",
        json={
            "simulation_input": params.model_dump(mode="json"),
            "annuity_monthly_payment": 1_000,
            "annuity_guarantee_years": 10,
        },
    )
    assert response.status_code == 422
    assert "set has_annuity" in response.text
    assert tax_calls == []
