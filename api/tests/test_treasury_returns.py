"""Regression checks against Damodaran's US T. Bond (10-year) column."""

from statistics import mean, stdev

import pytest

from eggnest.comparisons import compare_historical_cohorts
from eggnest.core.us_retirement import _assumptions
from eggnest.models import HistoricalCohortComparisonInput, SimulationInput
from eggnest.returns import TREASURY_RETURNS


@pytest.mark.parametrize(
    ("year", "total"),
    [
        (1928, 0.0084),
        (1932, 0.0879),
        (1945, 0.0380),
        (1956, -0.0226),
        (1967, -0.0158),
        (1974, 0.0199),
        (1981, 0.0820),
        (1982, 0.3281),
        (1995, 0.2348),
        (2008, 0.2010),
        (2013, -0.0910),
        (2022, -0.1783),
        (2024, -0.0164),
    ],
)
def test_treasury_total_return(year, total):
    assert TREASURY_RETURNS[year] == total


def test_treasury_history():
    assert list(TREASURY_RETURNS) == list(range(1928, 2025))
    assert round(mean(TREASURY_RETURNS.values()), 4) == 0.0479
    assert round(stdev(TREASURY_RETURNS.values()), 4) == 0.0794


def test_1982_treasury_cohort():
    inputs = SimulationInput(
        initial_capital=10_000,
        annual_spending=2_000,
        current_age=65,
        max_age=66,
        stock_allocation=0,
        state="TX",
    )
    result = compare_historical_cohorts(
        HistoricalCohortComparisonInput(base_input=inputs, start_years=[1982])
    )
    # $10,000 x 1.3281 less $2,000 spending, with no tax due.
    assert result.results[0].final_value == pytest.approx(11_281.0000, abs=0.0001)


def test_normal_stock_inputs_and_fixed_bond_assumptions():
    inputs = SimulationInput(
        initial_capital=10_000,
        annual_spending=2_000,
        current_age=65,
        return_model="normal",
        stock_allocation=0.5,
        expected_return=0.05,
        return_volatility=0,
    )
    normal = _assumptions(inputs)["normal_return_model"]
    assert normal["expected_bond_return"] == 0.0400
    assert normal["bond_volatility"] == 0.0800
    for name in ("expected_return", "return_volatility"):
        description = SimulationInput.model_fields[name].description.lower()
        assert "stock" in description and "bond" in description
