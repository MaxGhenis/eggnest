"""The second review of the US simulator's stack: its cases, as tests.

Taxes are flat rates or nothing here, so every figure can be worked out by hand.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from eggnest import holdings, simulation
from eggnest.comparisons import compare_withdrawal_strategies
from eggnest.core.router import run_core_scenario
from eggnest.core.us_retirement import build_us_retirement_scenario
from eggnest.models import (
    AnnuityInput,
    Holding,
    SimulationInput,
    WithdrawalStrategyComparisonInput,
)
from eggnest.simulation import MonteCarloSimulator
from eggnest.tax import TaxCalculator
from main import app

from .stand_in_taxes import flat_tax, no_tax

client = TestClient(app)


def simulator_for(taxes=no_tax, **inputs) -> MonteCarloSimulator:
    simulator = MonteCarloSimulator(
        SimulationInput(
            **{"state": "TX", "n_simulations": 100, "random_seed": 42, **inputs}
        )
    )
    simulator.tax_calc.calculate_batch_taxes = taxes
    return simulator


def holding(fund, balance, account_type="taxable"):
    return {"account_type": account_type, "fund": fund, "balance": balance}


class TestTotalIncome:
    """A year's income is worked out on each path, then the median taken."""

    COUPLE = {
        "current_age": 78,
        "annual_spending": 90_000,
        "pension_annual": 60_000,
        "has_spouse": True,
        "spouse": {
            "age": 76,
            "gender": "female",
            "employment_income": 90_000,
            "retirement_age": 90,
            "social_security_monthly": 2_000,
        },
    }

    def test_the_reviewers_couple(self):
        # The tax engine is told each path's income, so it knows the answer.
        told = []

        def taxes(households):
            told.append(
                households.total(
                    "pension",
                    "wages",
                    "social_security",
                    "qualified_dividends",
                    "ordinary_dividends",
                )[households.alive.any(axis=1)]
            )
            return flat_tax(households, ordinary=0.2, gains=0.1, dividends=0.1)

        result = simulator_for(
            taxes,
            **self.COUPLE,
            state="CA",
            max_age=90,
            initial_capital=500_000,
            stock_allocation=0.8,
        ).run()
        assert len(told) == 12
        for row, incomes in zip(result.year_breakdown, told, strict=True):
            assert row.total_income == pytest.approx(np.median(incomes))

    def test_by_hand(self, monkeypatch):
        # In year two, 40 paths have the $60,000 pension, 35 the $90,000 of
        # wages, and 25 both. Half have less than $90,000 or exactly that. Both
        # medians are the full amounts, and add up to $150,000.
        primary, spouse = np.ones((2, 100, 3), dtype=bool)
        primary[40:75, 1:] = False
        spouse[:40, 1:] = False
        monkeypatch.setattr(
            "eggnest.simulation.generate_joint_alive_mask",
            lambda *args: (primary, spouse, primary | spouse),
        )
        couple = {
            **self.COUPLE,
            "spouse": {
                **self.COUPLE["spouse"],
                "employment_growth_rate": 0,
                "social_security_monthly": 0,
            },
        }
        result = simulator_for(**couple, max_age=80, initial_capital=0).run()
        second = result.year_breakdown[1]
        assert (second.pension, second.employment_income) == (60_000, 90_000)
        assert second.total_income == 90_000


class TestComparisonsPairPaths:
    """A difference between two plans is worked out on each path too."""

    # Three kinds of path. The medians are 20 and 20, so they differ by 0, but
    # the middle path of the 100 saves 15.
    FIRST = np.repeat([10.0, 20.0, 90.0], [30, 40, 30])
    SECOND = np.repeat([20.0, 5.0, 60.0], [40, 30, 30])

    @pytest.fixture
    def seeds(self, monkeypatch):
        """Two plans whose taxes and final values are the figures above."""
        seeds = []

        def run(simulator):
            p = simulator.params
            seeds.append(p.random_seed)
            base = (p.state, p.withdrawal_strategy) == ("CA", "taxable_first")
            figures = self.FIRST if base else self.SECOND
            result = real_run(simulator)
            simulator._total_taxes = simulator._final_values = figures
            return result.model_copy(
                update={
                    "total_taxes_median": float(np.median(figures)),
                    "median_final_value": float(np.median(figures)),
                }
            )

        real_run = MonteCarloSimulator.run
        monkeypatch.setattr(MonteCarloSimulator, "run", run)
        monkeypatch.setattr(
            TaxCalculator, "calculate_batch_taxes", lambda _, year: no_tax(year)
        )
        return seeds

    PLAN = {
        "current_age": 65,
        "max_age": 66,
        "annual_spending": 10_000,
        "n_simulations": 100,
        "holdings": [holding("vt", 100_000)],
    }

    def test_states(self, seeds):
        # Savings: -10 on 30 paths, 0 on 10, 15 on 30 and 30 on 30.
        saved = np.median(self.FIRST - self.SECOND)
        assert saved == 15
        body = client.post(
            "/compare-states",
            json={"base_input": self.PLAN, "compare_states": ["TX"]},
        ).json()
        assert body["tax_savings_vs_base"] == {"CA": 0, "TX": 15}
        # The page sends no seed, and each state still sees the same markets.
        assert len(seeds) == 2
        assert seeds[0] == seeds[1] is not None

    def test_withdrawal_strategies(self, seeds):
        result = compare_withdrawal_strategies(
            WithdrawalStrategyComparisonInput(
                base_input=self.PLAN, strategies=["roth_first"], random_seed=None
            )
        )
        base, other = result.results
        assert base.total_taxes_delta_vs_base == 0
        assert base.median_final_value_delta_vs_base == 0
        assert other.total_taxes_delta_vs_base == -15
        assert other.median_final_value_delta_vs_base == -15
        assert seeds == [result.shared_random_seed] * 2
        assert result.shared_random_seed is not None


class TestNothingInvested:
    PLAN = {
        "current_age": 80,
        "max_age": 95,
        "annual_spending": 20_000,
        "inflation_rate": 0,
        "has_annuity": True,
        "annuity": {
            "monthly_payment": 2_500,
            "annuity_type": "fixed_period",
            "guarantee_years": 5,
        },
    }

    @pytest.mark.parametrize(
        "model", ["bootstrap", "block_bootstrap", "historical", "normal"]
    )
    @pytest.mark.parametrize(
        "listed",
        [
            [holding("vt", 0)],
            [holding("vt", 0), holding("bnd", 0)],
            [holding(f, 0) for f in ("sp500", "treasury", "bnd")],
            [holding("vt", 0, "traditional_ira")],
        ],
    )
    def test_empty_holdings_are_a_single_zero(self, model, listed):
        """The third review: historical and normal plans still met other deaths."""
        plan = {**self.PLAN, "return_model": model}
        single = simulator_for(**plan, initial_capital=0)
        empty = simulator_for(**plan, holdings=listed)
        assert empty.run() == single.run()
        np.testing.assert_array_equal(empty._failure_year, single._failure_year)

    def test_holdings_under_half_a_cent_are_empty_too(self):
        """Each is $0, whatever they add up to. The API refuses such amounts, so
        this goes around its check."""
        listed = [
            Holding.model_construct(**holding("vt", 0.004)),
            Holding.model_construct(**holding("vt", 0.004, "roth_ira")),
            Holding.model_construct(**holding("bnd", 0.004)),
        ]
        single = simulator_for(**self.PLAN, initial_capital=0)
        dust = MonteCarloSimulator(
            single.params.model_copy(update={"holdings": listed})
        )
        dust.tax_calc.calculate_batch_taxes = no_tax
        assert dust.tracker is None
        assert dust.run() == single.run()


def one_year(listed, savings, spending, dividend_yield, **inputs):
    """A year of flat prices and this yield, for one savings figure or a list."""
    simulator = simulator_for(
        current_age=60,
        max_age=61,
        annual_spending=spending,
        include_mortality=False,
        **(
            {"holdings": [holding("vt", savings)]}
            if listed
            else {
                "initial_capital": savings,
                "return_model": "normal",
                "expected_return": dividend_yield,
                "return_volatility": 0,
                "dividend_yield": dividend_yield,
                "stock_allocation": 1,
            }
        ),
        **inputs,
    )
    if simulator.tracker:
        for h in simulator.tracker.holdings:
            h.price_growth = np.zeros_like(h.price_growth)
            h.div_yields = np.full_like(h.div_yields, dividend_yield)
    return simulator.run()


@pytest.mark.parametrize("listed", [False, True])
class TestHalfACent:
    @pytest.mark.parametrize(("amount", "dividend"), [(1, 0.005), (5, 0.001)])
    def test_the_reviewers_two_amounts(self, listed, amount, dividend):
        result = one_year(listed, amount, amount, dividend)
        assert result.success_rate == 1
        assert result.median_final_value == pytest.approx(0.005)

    # From $1 to $10 million, saved and spent. The dividend is what is left.
    @settings(max_examples=60)
    @example(cents=500)
    @given(cents=st.integers(100, 1_000_000_000))
    def test_exactly_half_a_cent_left_is_money(self, listed, cents):
        amount = cents / 100
        result = one_year(listed, amount, amount, 0.005 / amount)
        assert result.success_rate == 1
        assert result.median_final_value == pytest.approx(0.005, abs=1e-6)
        # A hundredth of a cent less isn't.
        result = one_year(listed, amount, amount, 0.0049 / amount)
        assert result.success_rate == 0
        assert result.median_final_value == 0

    @settings(max_examples=60)
    @example(cents=3_000_000)
    @given(cents=st.integers(100, 1_000_000_000))
    def test_exactly_half_a_cent_short_is_covered(self, listed, cents):
        amount = cents / 100
        result = one_year(listed, 0, amount, 0, pension_annual=amount - 0.005)
        assert result.success_rate == 1
        # A hundredth of a cent more isn't.
        result = one_year(listed, 0, amount, 0, pension_annual=amount - 0.0051)
        assert result.success_rate == 0


class TestFixedPeriodLength:
    PLAN = {
        "initial_capital": 100_000,
        "annual_spending": 10_000,
        "current_age": 65,
        "max_age": 66,
        "n_simulations": 100,
        "has_annuity": True,
    }

    @pytest.mark.parametrize("path", ["/simulate", "/compare-annuity"])
    def test_zero_years_is_refused_by_name(self, path):
        annuity = {
            "monthly_payment": 1_000,
            "annuity_type": "fixed_period",
            "guarantee_years": 0,
        }
        plan = {**self.PLAN, "annuity": annuity}
        body = plan if path == "/simulate" else {"simulation_input": plan}
        response = client.post(path, json=body)
        assert response.status_code == 422
        (error,) = response.json()["detail"]
        assert error["loc"][-2:] == ["annuity", "guarantee_years"]
        assert "at least 1 year" in error["msg"]

    def test_one_year_is_the_least(self):
        fixed = {"monthly_payment": 1, "annuity_type": "fixed_period"}
        with pytest.raises(ValidationError, match="at least 1 year"):
            AnnuityInput(**fixed, guarantee_years=0)
        assert AnnuityInput(**fixed, guarantee_years=1).guaranteed_years == 1

    @pytest.mark.parametrize("kind", ["life_with_guarantee", "life_only"])
    def test_a_life_annuity_can_guarantee_nothing(self, kind):
        annuity = AnnuityInput(monthly_payment=1, annuity_type=kind, guarantee_years=0)
        assert annuity.guaranteed_years == 0


class TestReturnModelNamed:
    """The assumptions name the model that ran, and a caveat says if it isn't
    the one asked for."""

    # A single savings figure, a list with money in it, and a list without any.
    @pytest.mark.parametrize("balance", [None, 100_000, 0])
    @pytest.mark.parametrize(
        "asked", ["bootstrap", "block_bootstrap", "normal", "historical"]
    )
    def test_in_every_case(self, monkeypatch, asked, balance):
        monkeypatch.setattr(
            TaxCalculator, "calculate_batch_taxes", lambda _, year: no_tax(year)
        )
        used = []
        for module, name in (
            (holdings, "generate_fund_returns"),
            (simulation, "generate_blended_returns"),
        ):
            real = getattr(module, name)

            def noted(*args, real=real, method, **kwargs):
                used.append(method)
                return real(*args, method=method, **kwargs)

            monkeypatch.setattr(module, name, noted)

        result = run_core_scenario(
            build_us_retirement_scenario(
                {
                    "annual_spending": 10_000,
                    "current_age": 65,
                    "max_age": 66,
                    "n_simulations": 100,
                    "return_model": asked,
                    **(
                        {"initial_capital": 100_000}
                        if balance is None
                        else {"holdings": [holding("vt", balance)]}
                    ),
                }
            )
        )
        (ran,) = used
        assert result.assumptions["return_model"] == ran
        # The plain result says so too, for callers of /simulate and its jobs.
        assert result.outputs["us_simulation_result"]["return_model"] == ran
        assert ("normal_return_model" in result.assumptions) == (ran == "normal")
        caveats = [text for text in result.caveats if "return model" in text]
        if ran == asked:
            assert caveats == []
        else:
            assert balance and asked in ("normal", "historical")
            (caveat,) = caveats
            assert asked in caveat and f"ran the {ran} model" in caveat
        # A list with nothing in it runs as a single figure, and says that too.
        assert result.assumptions["holdings_based"] == bool(balance)
        single = any("Legacy single-portfolio mode" in text for text in result.caveats)
        assert single == (not balance)
