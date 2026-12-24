"""The annuity comparison counts the annuity on one side only (#66).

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


@pytest.fixture
def tax_calls(monkeypatch):
    """Flat taxes, noting how many paths each call covers."""
    calls = []

    def calculate(
        self,
        capital_gains_array,
        dividend_income_array,
        employment_income_array,
        **others,
    ):
        calls.append(len(capital_gains_array))
        tax = 0.10 * employment_income_array + 0.15 * (
            capital_gains_array + dividend_income_array
        )
        return {
            "total_tax": tax,
            "federal_income_tax": tax,
            "state_income_tax": np.zeros_like(tax),
        }

    monkeypatch.setattr(TaxCalculator, "calculate_batch_taxes", calculate)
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

    def no_tax(self, capital_gains_array, **others):
        zeros = np.zeros_like(capital_gains_array)
        return {
            "total_tax": zeros,
            "federal_income_tax": zeros,
            "state_income_tax": zeros,
        }

    monkeypatch.setattr(TaxCalculator, "calculate_batch_taxes", no_tax)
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
        json={
            "simulation_input": params.model_dump(mode="json"),
            "annuity_monthly_payment": 1_000,
            "annuity_guarantee_years": 1,
        },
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
    result, portfolio_result, net_withdrawn = run_with_and_without_annuity(params)
    together = list(tax_calls)

    without = MonteCarloSimulator(plan(**overrides, has_annuity=False, annuity=None))
    assert result == MonteCarloSimulator(params).run()
    assert portfolio_result == without.run()
    np.testing.assert_array_equal(net_withdrawn, without._net_withdrawn)
    assert result != portfolio_result

    # One tax call a year covers both plans. Paths with the same income share a
    # row, so once households die there are fewer rows than the 400 paths.
    assert len(together) <= 15
    assert max(together) <= 400
    assert together[-1] < 400


@PLANS
def test_both_sides_share_markets_and_deaths_without_a_seed(tax_calls, overrides):
    # An annuity too small to matter leaves only luck to tell them apart.
    annuity = AnnuityInput(monthly_payment=1e-9, guarantee_years=10)
    results = [
        run_with_and_without_annuity(
            plan(random_seed=None, annuity=annuity, **overrides)
        )
        for _ in range(2)
    ]
    for result, portfolio_result, _ in results:
        assert result.mean_final_value == pytest.approx(
            portfolio_result.mean_final_value, rel=1e-9
        )
        assert result.success_rate == portfolio_result.success_rate
    # Without a seed, each request still draws its own markets.
    assert results[0][0].mean_final_value != results[1][0].mean_final_value


def test_a_plan_without_an_annuity_runs_once(tax_calls):
    result, portfolio_result, _ = run_with_and_without_annuity(
        plan(has_annuity=False, annuity=None)
    )
    assert result is portfolio_result
    assert set(tax_calls) == {200}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"state": "CA"}, "state"),
        (
            {"filing_status": "married_filing_jointly"},
            "filing_status",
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
    result, portfolio_result, _ = run_with_and_without_annuity(params)
    assert result.total_taxes_median > 0
    assert result == MonteCarloSimulator(params).run()
    assert (
        portfolio_result
        == MonteCarloSimulator(
            params.model_copy(update={"has_annuity": False, "annuity": None})
        ).run()
    )
