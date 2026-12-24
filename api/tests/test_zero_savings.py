"""A single savings figure of $0 works like a list of accounts at $0 (#64).

Taxes are a flat 10% of wages and 15% of gains and dividends here, so every
expected figure can be worked out by hand.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from eggnest.models import Holding, SimulationInput
from eggnest.simulation import MonteCarloSimulator
from eggnest.tax import TaxCalculator
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def flat_taxes(monkeypatch):
    def calculate(
        self,
        capital_gains_array,
        dividend_income_array,
        employment_income_array,
        **others,
    ):
        tax = 0.10 * employment_income_array + 0.15 * (
            capital_gains_array + dividend_income_array
        )
        return {
            "total_tax": tax,
            "federal_income_tax": tax,
            "state_income_tax": np.zeros_like(tax),
        }

    monkeypatch.setattr(TaxCalculator, "calculate_batch_taxes", calculate)


def inputs(**overrides) -> dict:
    return {
        "initial_capital": 0,
        "annual_spending": 40_000,
        "current_age": 65,
        "max_age": 75,
        "state": "TX",
        "n_simulations": 200,
        "random_seed": 7,
        "inflation_rate": 0.0,
        **overrides,
    }


def as_accounts(values: dict) -> dict:
    """The same person, with their $0 listed as accounts.

    One fund draws random numbers in the same order as the single figure, so
    each path dies in the same year.
    """
    accounts = [
        Holding(account_type=kind, fund="vt", balance=0)
        for kind in ("taxable", "traditional_ira", "roth_ira")
    ]
    return {**values, "initial_capital": None, "holdings": accounts}


# Wages of $44,000 for five years, and pensions either side of the $40,000 spent.
INCOMES = {
    "nothing": {},
    "pension covers it": {"pension_annual": 40_000},
    "pension falls short": {"pension_annual": 39_000},
    "wages, then too little": {
        "employment_income": 44_000,
        "employment_growth_rate": 0.0,
        "retirement_age": 70,
        "social_security_monthly": 2_000,
    },
    "inflation opens a gap": {"pension_annual": 41_000, "inflation_rate": 0.05},
}


@pytest.mark.parametrize("mortality", [False, True])
@pytest.mark.parametrize("income", INCOMES.values(), ids=INCOMES)
def test_matches_a_list_of_accounts_at_zero(income, mortality):
    values = inputs(include_mortality=mortality, **income)
    with np.errstate(divide="raise", invalid="raise"):
        single, listed = (
            MonteCarloSimulator(SimulationInput(**each))
            for each in (values, as_accounts(values))
        )
        assert single.run() == listed.run()
    np.testing.assert_array_equal(single._failure_year, listed._failure_year)


@pytest.mark.parametrize(
    ("income", "failure_year"),
    [
        # Nothing to spend in year one.
        ("nothing", 1),
        ("pension falls short", 1),
        # Never short in ten years, recorded as year 11.
        ("pension covers it", 11),
        # $44,000 of wages less $4,400 of tax leaves $39,600: $400 short, and
        # no savings to make it up.
        ("wages, then too little", 1),
        # Spending is $42,000 in year two, past the flat $41,000 pension.
        ("inflation opens a gap", 2),
    ],
)
def test_fails_in_the_first_year_income_falls_short(income, failure_year):
    values = inputs(include_mortality=False, **INCOMES[income])
    simulator = MonteCarloSimulator(SimulationInput(**values))
    result = simulator.run()
    np.testing.assert_array_equal(simulator._failure_year, failure_year)
    assert result.success_rate == (failure_year == 11)
    assert result.initial_withdrawal_rate == 0
    assert result.median_final_value == 0


def test_taxes_and_income_are_still_counted():
    values = inputs(include_mortality=False, **INCOMES["wages, then too little"])
    result = MonteCarloSimulator(SimulationInput(**values)).run()
    first, sixth = result.year_breakdown[0], result.year_breakdown[5]
    assert first.employment_income == 44_000
    assert first.total_tax == pytest.approx(4_400)
    assert first.effective_tax_rate == pytest.approx(0.10)
    assert first.net_income == pytest.approx(39_600)
    assert sixth.employment_income == 0
    assert sixth.social_security == 24_000
    assert result.total_taxes_median == pytest.approx(5 * 4_400)


def test_a_negative_figure_is_still_refused():
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        SimulationInput(**inputs(initial_capital=-0.01))


class TestComparisons:
    """Each endpoint gives the same answer both ways, without savings."""

    @staticmethod
    def _post(path, body):
        response = client.post(path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def _both(self, path, key="base_input", **others):
        values = inputs(**INCOMES["wages, then too little"], n_simulations=100)
        listed = as_accounts(values)
        listed["holdings"] = [h.model_dump() for h in listed["holdings"]]
        single, accounts = (
            self._post(path, {key: each, **others}) for each in (values, listed)
        )
        assert single == accounts
        return single

    def test_simulate(self):
        values = inputs(pension_annual=40_000)
        assert self._post("/simulate", values)["success_rate"] == 1

    def test_states(self):
        result = self._both("/compare-states", compare_states=["CA"])
        assert result["tax_savings_vs_base"] == {"TX": 0, "CA": 0}

    def test_claiming_ages(self):
        self._both(
            "/compare-ss-timing",
            birth_year=1961,
            pia_monthly=2_000,
            claiming_ages=[62, 67],
        )

    def test_allocations(self):
        # A list of accounts has no single mix, but no mix matters at $0.
        self._both("/compare-allocations", allocations=[0.4, 1.0])

    def test_annuity(self):
        result = self._both(
            "/compare-annuity",
            key="simulation_input",
            annuity_monthly_payment=1_000,
            annuity_guarantee_years=10,
        )
        assert result["simulation_median_total_income"] == 0
        assert result["probability_simulation_beats_annuity"] == 0

    @pytest.mark.parametrize(("pension", "rate"), [(40_000, 1), (39_000, 0)])
    def test_historical_cohorts(self, pension, rate):
        # This comparison takes a single figure only.
        result = self._post(
            "/compare-historical-cohorts",
            {
                "base_input": inputs(pension_annual=pension),
                "include_mortality": False,
            },
        )
        assert result["cohort_success_rate"] == rate
        assert result["worst_final_value"] == result["best_final_value"] == 0
