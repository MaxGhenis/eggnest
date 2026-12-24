"""Tests for mortality, inflation, and dividend correctness in the US simulator."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st

from eggnest.holdings import HoldingsTracker
from eggnest.models import (
    AnnuityInput,
    Holding,
    SimulationInput,
    SimulationResult,
    SpouseInput,
)
from eggnest.returns import generate_blended_returns
from eggnest.simulation import (
    SHORTFALL,
    MonteCarloSimulator,
    _household_social_security,
    compare_to_annuity,
)
from main import app


def _flat_market_input(**overrides) -> SimulationInput:
    """Deterministic zero-return, zero-dividend market for isolating cash flows."""
    base = {
        "initial_capital": 1_000_000,
        "annual_spending": 40_000,
        "current_age": 65,
        "max_age": 75,
        "gender": "male",
        "state": "TX",
        "filing_status": "single",
        "n_simulations": 100,
        "random_seed": 42,
        "include_mortality": False,
        "return_model": "normal",
        "expected_return": 0.0,
        "return_volatility": 0.0,
        "dividend_yield": 0.0,
        "inflation_rate": 0.0,
    }
    base.update(overrides)
    return SimulationInput(**base)


def _run_with_gain_taxes(simulator, federal_rate=0.0, state_rate=0.0, wage_rate=0.0):
    """Use flat taxes on gains and on ordinary income, zero by default."""

    def calculate_batch_taxes(
        capital_gains_array,
        social_security_array,
        ages,
        filing_status="SINGLE",
        dividend_income_array=None,
        employment_income_array=None,
        pension_income_array=None,
        year=None,
    ):
        federal = (
            capital_gains_array * federal_rate + employment_income_array * wage_rate
        )
        state = capital_gains_array * state_rate
        return {
            "federal_income_tax": federal,
            "state_income_tax": state,
            "taxable_income": capital_gains_array,
            "total_tax": federal + state,
            "effective_tax_rate": np.where(
                capital_gains_array > 0, federal_rate + state_rate, 0.0
            ),
        }

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            simulator.tax_calc, "calculate_batch_taxes", calculate_batch_taxes
        )
        return simulator.run()


class TestFundedWithdrawals:
    def test_spending_exceeds_portfolio(self):
        params = _flat_market_input(
            initial_capital=10_000, annual_spending=12_000, max_age=68
        )
        simulator = MonteCarloSimulator(params)
        result = _run_with_gain_taxes(simulator)

        np.testing.assert_array_equal(simulator._failure_year, 1)
        assert result.success_rate == 0
        assert result.median_depletion_age == 66
        assert [row.withdrawal for row in result.year_breakdown] == [10_000, 0, 0]
        assert [row.net_income for row in result.year_breakdown] == [10_000, 0, 0]
        assert result.total_withdrawn_median == 10_000

    @settings(max_examples=12)
    @example(capital=5_000, spending=2_000, years=4)
    @example(capital=6_000, spending=2_000, years=3)
    @given(
        capital=st.integers(1, 50_000),
        spending=st.integers(1, 20_000),
        years=st.integers(1, 6),
    )
    def test_flat_market_conserves_cash(self, capital, spending, years):
        params = _flat_market_input(
            initial_capital=capital, annual_spending=spending, max_age=65 + years
        )
        simulator = MonteCarloSimulator(params)
        result = _run_with_gain_taxes(simulator)

        # The old balance floor marked even an exact spend-down as failure.
        failure_year = min((capital + spending - 1) // spending, years + 1)
        np.testing.assert_array_equal(simulator._failure_year, failure_year)
        assert result.success_rate == float(failure_year > years)
        expected_age = 65 + failure_year if failure_year <= years else None
        assert result.median_depletion_age == expected_age

        # Every path has identical zero growth, so the reported median draw
        # must reconcile every path's opening and closing balances each year.
        starts = simulator._paths[:, :-1]
        ends = simulator._paths[:, 1:]
        withdrawals = np.array([row.withdrawal for row in result.year_breakdown])
        assert np.all(withdrawals <= starts)
        np.testing.assert_array_equal(ends, starts - withdrawals)
        assert np.all(ends >= 0)
        np.testing.assert_array_equal(simulator._total_withdrawn, withdrawals.sum())

    def test_growth_and_taxes_on_partially_funded_paths(self):
        params = _flat_market_input(
            initial_capital=10_000, annual_spending=8_000, max_age=67
        )
        # Some paths cannot cover spending, some fall short only on taxes,
        # and the remainder keep the simulation running after the others fail.
        growth = np.zeros((params.n_simulations, 2))
        growth[:60, 0] = -0.5
        growth[60:80, 0] = -0.125
        growth[80:, 0] = 1.0
        simulator = MonteCarloSimulator(
            params, return_paths=(growth, np.zeros_like(growth))
        )
        result = _run_with_gain_taxes(simulator, federal_rate=0.10, state_rate=0.05)

        np.testing.assert_array_equal(simulator._failure_year, [1] * 80 + [3] * 20)
        assert result.success_rate == 0.2
        assert result.median_depletion_age == 66
        first, second = result.year_breakdown
        assert first.federal_tax == 500
        assert first.state_tax == 250
        assert first.total_tax == result.total_taxes_median == 750
        assert first.withdrawal == 5_000
        assert first.net_income == 4_250
        assert second.withdrawal == second.net_income == second.total_tax == 0
        np.testing.assert_array_equal(
            simulator._total_withdrawn, [5_000] * 60 + [8_750] * 20 + [18_400] * 20
        )
        np.testing.assert_array_equal(
            simulator._total_taxes, [750] * 60 + [1_200] * 20 + [2_400] * 20
        )


class TestPairedMedians:
    """Derived figures come from whole paths, not from separate medians."""

    # One year of three markets. The middle draw, tax, dividend and closing
    # balance belong to different paths, so combining their medians gives
    # $7,770 of net income and a -12.6% return, which no path had.
    PRICE = np.repeat([-0.103, -0.20, -0.103], [30, 30, 40])[:, None]
    DIVIDEND = np.repeat([0.02, 0.0, 0.04], [30, 30, 40])[:, None]

    def _run(self, **overrides):
        params = _flat_market_input(
            initial_capital=10_000, annual_spending=8_000, max_age=66, **overrides
        )
        simulator = MonteCarloSimulator(
            params, return_paths=(self.PRICE, self.DIVIDEND)
        )
        result = _run_with_gain_taxes(simulator, federal_rate=0.10, state_rate=0.05)
        return simulator, result

    def test_breakdown_uses_each_paths_own_figures(self):
        simulator, result = self._run()
        row = result.year_breakdown[0]
        dividends = 10_000 * self.DIVIDEND[:, 0]
        net = dividends + simulator._total_withdrawn - simulator._total_taxes

        assert row.net_income == pytest.approx(np.median(net)) == pytest.approx(8_000)
        assert row.portfolio_return == pytest.approx(-0.103)

    def test_after_tax_withdrawals_pair_each_paths_tax(self):
        simulator, result = self._run()
        net = simulator._total_withdrawn - simulator._total_taxes
        gap = result.total_withdrawn_median - result.total_taxes_median

        assert result.net_withdrawn_median == pytest.approx(np.median(net))
        assert result.net_withdrawn_median == pytest.approx(7_600)
        assert gap == pytest.approx(7_570)

        # The median and the share of paths ahead must describe the same
        # totals: a guarantee between the two figures splits them.
        comparison = compare_to_annuity(
            result, 632.0, 1, 1, net_withdrawn=simulator._net_withdrawn
        )
        assert comparison["annuity_total_guaranteed"] == 7_584
        assert comparison["simulation_median_total_income"] == pytest.approx(7_600)
        assert comparison["probability_simulation_beats_annuity"] == pytest.approx(0.7)

    def test_return_leaves_out_paths_with_no_balance(self):
        growth = np.zeros((100, 2))
        growth[:60, 0] = -0.5  # Depletes in the first year.
        growth[60:, 0] = 1.0
        growth[60:, 1] = 0.25
        params = _flat_market_input(
            initial_capital=10_000, annual_spending=8_000, max_age=67
        )
        simulator = MonteCarloSimulator(
            params, return_paths=(growth, np.zeros_like(growth))
        )
        second = _run_with_gain_taxes(simulator).year_breakdown[1]

        assert second.portfolio_start == 0
        assert second.portfolio_return == pytest.approx(0.25)

    def test_annuity_comparison_refuses_a_result_from_an_earlier_release(self):
        result = MonteCarloSimulator(_flat_market_input(max_age=66)).run()
        saved = result.model_dump(exclude={"net_withdrawn_median"})
        with pytest.raises(ValueError, match="Run the simulation again"):
            compare_to_annuity(SimulationResult.model_validate(saved), 100, 10, 1)

    def test_return_leaves_out_frozen_estates(self, monkeypatch):
        alive = np.ones((100, 3), dtype=bool)
        alive[:60, 1:] = False  # Most paths die after the first year.
        monkeypatch.setattr(
            "eggnest.simulation.generate_alive_mask", lambda *args: alive
        )
        growth = np.zeros((100, 2))
        growth[:, 1] = 0.25
        params = _flat_market_input(
            initial_capital=100_000,
            annual_spending=8_000,
            max_age=67,
            include_mortality=True,
        )
        simulator = MonteCarloSimulator(
            params, return_paths=(growth, np.zeros_like(growth))
        )
        second = _run_with_gain_taxes(simulator).year_breakdown[1]

        # Estates keep their balance but earn nothing.
        assert second.portfolio_start == second.portfolio_end == 92_000
        assert second.portfolio_return == pytest.approx(0.25)

    def test_holdings_breakdown_uses_each_paths_own_figures(self):
        params = _flat_market_input(
            holdings=[Holding(account_type="taxable", fund="vt", balance=17_000)],
            annual_spending=8_000,
            max_age=67,
        )
        simulator = MonteCarloSimulator(params)
        holding = simulator.tracker.holdings[0]
        paths = [30, 30, 40]
        # Every path has $7,800 after the first year's draw, then $9,360,
        # $6,240 or $11,700 after growth, and draws again before growing 25%.
        holding.price_growth = np.column_stack(
            [np.repeat([0.2, -0.2, 0.5], paths), np.full(100, 0.25)]
        )
        holding.div_yields = np.column_stack(
            [np.zeros(100), np.repeat([0.0, 0.05, 0.1], paths)]
        )
        result = _run_with_gain_taxes(simulator, federal_rate=0.10, state_rate=0.05)
        second = result.year_breakdown[1]

        # Net: 0 + 9,200 - 1,200; 312 + 6,240 - 936; 1,170 + 7,854.50 - 1,024.50.
        assert second.net_income == pytest.approx(
            np.median([8_000] * 70 + [5_616] * 30)
        )
        # Adding the separate medians would give 312 + 7,854.50 - 1,024.50.
        assert second.dividends + second.withdrawal - second.total_tax == pytest.approx(
            7_142
        )
        # Gains on what stays invested: 25% of $160, $0 and $3,845.50.
        assert second.portfolio_return == pytest.approx(40 / 9_360)
        assert result.net_withdrawn_median == pytest.approx(8_000 + 6_830)


class TestLifetimeTax:
    """Lifetime tax counts every living path, with a balance or without one."""

    # $10,000 invested, $20,000 of spending, $12,000 of wages taxed at 10%.
    WAGES = {
        "initial_capital": 10_000,
        "annual_spending": 20_000,
        "employment_income": 12_000,
        "employment_growth_rate": 0.0,
        "retirement_age": 100,
        "max_age": 67,
    }

    def _growth(self):
        growth = np.zeros((100, 2))
        growth[:60, 0] = -0.5  # $5,000 can't cover the $8,000 gap.
        growth[60:, 0] = 1.0
        return growth, np.zeros_like(growth)

    def test_wage_tax_counts_after_the_portfolio_runs_out(self):
        simulator = MonteCarloSimulator(
            _flat_market_input(**self.WAGES), return_paths=self._growth()
        )
        result = _run_with_gain_taxes(simulator, wage_rate=0.10)

        assert [row.total_tax for row in result.year_breakdown] == [1_200, 1_200]
        np.testing.assert_allclose(simulator._total_taxes, 2_400)
        assert result.total_taxes_median == pytest.approx(2_400)

        # The 60 paths draw $5,000 once, and $1,200 of it covers that year's
        # tax. Wages pay the second year's tax, so it isn't taken off again.
        # The others draw $8,000 for spending and $1,200 for tax, twice.
        np.testing.assert_allclose(
            simulator._net_withdrawn, [3_800] * 60 + [16_000] * 40
        )
        assert result.net_withdrawn_median == pytest.approx(3_800)

        # The annuity comparison uses the same totals.
        comparison = compare_to_annuity(
            result, 300, 1, 2, net_withdrawn=simulator._net_withdrawn
        )
        assert comparison["simulation_median_total_income"] == pytest.approx(3_800)
        assert comparison["probability_simulation_beats_annuity"] == 1.0

    def test_no_tax_after_death(self, monkeypatch):
        alive = np.ones((100, 3), dtype=bool)
        alive[:60, 1:] = False
        monkeypatch.setattr(
            "eggnest.simulation.generate_alive_mask", lambda *args: alive
        )
        simulator = MonteCarloSimulator(
            _flat_market_input(**self.WAGES, include_mortality=True),
            return_paths=self._growth(),
        )
        _run_with_gain_taxes(simulator, wage_rate=0.10)
        np.testing.assert_allclose(simulator._total_taxes, [1_200] * 60 + [2_400] * 40)

    @settings(max_examples=25)
    @given(
        capital=st.integers(1, 100_000),
        spending=st.integers(1, 40_000),
        wages=st.integers(0, 40_000),
        years=st.integers(1, 5),
        wage_rate=st.sampled_from([0.0, 0.1, 0.4]),
        gain_rate=st.sampled_from([0.0, 0.15]),
        account=st.sampled_from([None, "taxable", "roth_ira"]),
    )
    def test_lifetime_totals_add_up_the_years(
        self, capital, spending, wages, years, wage_rate, gain_rate, account
    ):
        overrides = {
            "initial_capital": capital,
            "annual_spending": spending,
            "employment_income": wages,
            "max_age": 65 + years,
        }
        if account:
            overrides["holdings"] = [
                Holding(account_type=account, fund="vt", balance=capital)
            ]
        params = _flat_market_input(**{**self.WAGES, **overrides})
        simulator = MonteCarloSimulator(params)
        if account:
            for holding in simulator.tracker.holdings:
                holding.price_growth = np.zeros_like(holding.price_growth)
                holding.div_yields = np.zeros_like(holding.div_yields)
        result = _run_with_gain_taxes(
            simulator, federal_rate=gain_rate, wage_rate=wage_rate
        )

        # Nothing varies between paths, so every median is every path's figure.
        rows = result.year_breakdown
        assert all(row.total_tax >= wages * wage_rate - 1e-6 for row in rows)
        assert result.total_taxes_median == pytest.approx(
            sum(row.total_tax for row in rows)
        )
        assert result.total_withdrawn_median == pytest.approx(
            sum(row.withdrawal for row in rows)
        )
        # What withdrawals leave to spend, worked out from the other side:
        # the year's net income less what other income leaves after the tax
        # that withdrawals couldn't pay.
        left = sum(
            row.net_income - (wages - max(0.0, row.total_tax - row.withdrawal))
            for row in rows
        )
        assert result.net_withdrawn_median == pytest.approx(left, abs=1e-6)
        assert -1e-6 <= result.net_withdrawn_median
        assert result.net_withdrawn_median <= result.total_withdrawn_median + 1e-6


class TestEffectiveTaxRate:
    """Tax over all the cash that came in: income plus withdrawals."""

    @staticmethod
    def _portfolio(holdings):
        if not holdings:
            return {"initial_capital": 1_000_000}
        return {
            "holdings": [
                Holding(account_type="traditional_ira", fund="vt", balance=1_000_000)
            ]
        }

    @pytest.mark.parametrize("holdings", [False, True])
    @pytest.mark.parametrize(
        ("benefit", "spending", "expected"),
        [
            # $70,000 gap, $7,000 of tax, $77,000 drawn, on $30,000 of benefits.
            (2_500, 100_000, 7_000 / 107_000),
            # No other income: $5,000 of tax on $55,000 drawn.
            (0, 50_000, 5_000 / 55_000),
        ],
    )
    def test_counts_withdrawals(self, holdings, benefit, spending, expected):
        params = _flat_market_input(
            **self._portfolio(holdings),
            annual_spending=spending,
            social_security_monthly=benefit,
            social_security_start_age=65,
            max_age=66,
        )
        row = _run_with_gain_taxes(
            MonteCarloSimulator(params), federal_rate=0.10, wage_rate=0.10
        ).year_breakdown[0]
        assert row.effective_tax_rate == pytest.approx(expected)

    def test_is_zero_when_nothing_comes_in(self):
        params = _flat_market_input(initial_capital=1_000, max_age=67)
        second = _run_with_gain_taxes(
            MonteCarloSimulator(params), federal_rate=0.10
        ).year_breakdown[1]
        assert second.total_income == second.withdrawal == 0
        assert second.effective_tax_rate == 0

    def test_is_a_median_of_each_paths_own_rate(self):
        # $12,000 of wages taxed at 10%, and gains at 15%. The $16,000 gap is
        # funded as far as the balance allows, then tax takes what is left.
        #   40 paths, $8,000 left:  $2,400 of tax on $20,000, 12.0%
        #   30 paths, $17,000 left: $3,600 of tax on $29,000, 12.4%
        #   30 paths, $20,000 left: $3,600 of tax on $31,600, 11.4%
        # Median tax over median cash is $3,600 on $29,000, so it gives 12.4%.
        growth = np.zeros((100, 1))
        growth[:40, 0] = -0.2
        growth[40:70, 0] = 0.7
        growth[70:, 0] = 1.0
        params = _flat_market_input(
            initial_capital=10_000,
            annual_spending=28_000,
            employment_income=12_000,
            retirement_age=100,
            max_age=66,
        )
        simulator = MonteCarloSimulator(
            params, return_paths=(growth, np.zeros_like(growth))
        )
        row = _run_with_gain_taxes(
            simulator, federal_rate=0.15, wage_rate=0.10
        ).year_breakdown[0]
        assert row.total_tax == pytest.approx(3_600)
        assert row.effective_tax_rate == pytest.approx(2_400 / 20_000)

    @pytest.mark.parametrize("holdings", [False, True])
    def test_policyengine_rate_stays_below_the_top_of_the_scale(self, holdings):
        """$30,000 of benefits and $100,000 of spending: the rate on benefits
        alone was 35.6% with holdings, above any federal rate this case pays."""
        params = _flat_market_input(
            **self._portfolio(holdings),
            annual_spending=100_000,
            social_security_monthly=2_500,
            social_security_start_age=65,
            max_age=66,
        )
        row = MonteCarloSimulator(params).run().year_breakdown[0]
        assert row.total_tax > 0
        assert row.effective_tax_rate == pytest.approx(
            row.total_tax / (30_000 + 70_000 + row.total_tax)
        )
        assert row.effective_tax_rate < 0.15


class TestRepeatedRuns:
    HOLDINGS = [
        Holding(account_type="traditional_ira", fund="vt", balance=300_000),
        Holding(account_type="taxable", fund="bnd", balance=100_000),
    ]

    @pytest.mark.parametrize("portfolio", ["holdings", "initial_capital"])
    @pytest.mark.parametrize("seed", [42, None])
    def test_each_run_starts_over(self, portfolio, seed):
        params = _flat_market_input(
            initial_capital=400_000,
            holdings=self.HOLDINGS if portfolio == "holdings" else None,
            return_model="bootstrap",
            include_mortality=True,
            random_seed=seed,
        )
        simulator = MonteCarloSimulator(params)
        first = _run_with_gain_taxes(simulator, federal_rate=0.10, wage_rate=0.10)
        # A client that stops listening leaves a run half done.
        progress = simulator.run_with_progress()
        for _ in range(8):
            next(progress)
        second = _run_with_gain_taxes(simulator, federal_rate=0.10, wage_rate=0.10)

        assert first.percentile_paths["p50"][0] == 400_000
        assert second == first
        if seed is not None:
            fresh = MonteCarloSimulator(params)
            assert (
                _run_with_gain_taxes(fresh, federal_rate=0.10, wage_rate=0.10) == first
            )


class TestEmptyPortfolio:
    """No savings gives the same answer as next to none."""

    @staticmethod
    def _run(balance, wage_rate=0.0, **overrides):
        params = _flat_market_input(
            **{"initial_capital": None, **overrides},
            holdings=[
                Holding(account_type="taxable", fund="vt", balance=balance),
                Holding(account_type="roth_ira", fund="bnd", balance=0),
            ],
        )
        simulator = MonteCarloSimulator(params)
        return simulator, _run_with_gain_taxes(simulator, wage_rate=wage_rate)

    def test_pension_that_cannot_cover_spending_fails(self):
        for balance in (0, 0.01):
            simulator, result = self._run(balance, pension_annual=30_000)
            assert result.success_rate == 0
            assert result.prob_10_year_failure == 1
            assert result.median_depletion_age == 66
            for row in result.year_breakdown:
                assert row.pension == 30_000
                assert row.net_income == pytest.approx(30_000, abs=0.02)

    def test_pension_that_covers_spending_succeeds(self):
        for balance in (0, 0.01):
            _, result = self._run(balance, pension_annual=40_000)
            assert result.success_rate == 1
            assert result.median_depletion_age is None

    def test_two_cents_short_fails(self):
        for balance in (0, 0.01):
            simulator, _ = self._run(balance, pension_annual=39_999.98)
            np.testing.assert_array_equal(simulator._failure_year, 1)

    # $30,000 less $29,999.99 is 0.00999999999839929 in floats, and $1,000,000
    # less $999,999.99 is 0.010000000009313226.
    @pytest.mark.parametrize("spending", [30_000, 1_000_000, 5_000_000])
    def test_exactly_one_cent_short_fails(self, spending):
        simulator, result = self._run(
            0, annual_spending=spending, pension_annual=spending - 0.01
        )
        np.testing.assert_array_equal(simulator._failure_year, 1)
        assert result.success_rate == 0

    @pytest.mark.parametrize("spending", [30_000, 1_000_000, 5_000_000])
    @pytest.mark.parametrize("short", [0, 0.005])
    def test_less_than_one_cent_short_is_covered(self, spending, short):
        _, result = self._run(
            0, annual_spending=spending, pension_annual=spending - short
        )
        assert result.success_rate == 1

    @settings(max_examples=60)
    @given(cents=st.integers(200, 1_000_000_000))
    def test_the_one_cent_test_holds_for_any_amount(self, cents):
        spending = cents / 100
        assert spending - (cents - 1) / 100 > SHORTFALL
        assert spending - (cents - 0.5) / 100 <= SHORTFALL

    @settings(max_examples=15)
    @example(benefit=2_000, spouse_benefit=1_000)
    @example(benefit=1_700, spouse_benefit=800)
    @given(benefit=st.integers(500, 3_500), spouse_benefit=st.integers(500, 3_500))
    def test_benefits_that_add_up_to_spending_succeed(self, benefit, spouse_benefit):
        # Each figure grows with inflation, so their sum can round differently.
        for balance in (0, 0.01):
            _, result = self._run(
                balance,
                current_age=67,
                max_age=77,
                annual_spending=12 * (benefit + spouse_benefit),
                inflation_rate=0.025,
                filing_status="married_filing_jointly",
                social_security_monthly=benefit,
                has_spouse=True,
                spouse=SpouseInput(age=67, social_security_monthly=spouse_benefit),
            )
            assert result.success_rate == 1
            assert result.median_depletion_age is None

    def test_fails_in_the_year_inflation_opens_a_gap(self):
        # Spending passes a flat $41,000 pension in year two, at $42,000.
        for balance in (0, 0.01):
            simulator, _ = self._run(
                balance, pension_annual=41_000, inflation_rate=0.05
            )
            np.testing.assert_array_equal(simulator._failure_year, 2)

    @settings(max_examples=25)
    @given(
        pension=st.integers(0, 60_000),
        wages=st.integers(0, 60_000),
        inflation=st.sampled_from([0.0, 0.03, 0.1]),
        wage_rate=st.sampled_from([0.0, 0.2]),
    )
    def test_matches_a_one_cent_balance(self, pension, wages, inflation, wage_rate):
        cases = [
            self._run(
                balance,
                wage_rate=wage_rate,
                pension_annual=pension,
                employment_income=wages,
                retirement_age=68,
                inflation_rate=inflation,
                max_age=71,
            )
            for balance in (0, 0.01)
        ]
        (empty, none), (cent, some) = cases
        np.testing.assert_array_equal(empty._failure_year, cent._failure_year)
        for left, right in zip(none.year_breakdown, some.year_breakdown, strict=True):
            # The rate and return of a single cent mean nothing.
            for field in type(left).model_fields:
                if field != "portfolio_return":
                    assert getattr(left, field) == pytest.approx(
                        getattr(right, field), abs=0.05
                    ), field
        assert none.total_taxes_median == pytest.approx(some.total_taxes_median)


def test_income_continues_after_every_portfolio_runs_out():
    params = _flat_market_input(
        initial_capital=5_000, pension_annual=30_000, max_age=68
    )
    result = _run_with_gain_taxes(MonteCarloSimulator(params))
    assert [row.pension for row in result.year_breakdown] == [30_000] * 3
    assert [row.net_income for row in result.year_breakdown] == [35_000, 30_000, 30_000]


class TestAnnuityAfterDeath:
    """Annuity payments are household income only while someone is alive."""

    @staticmethod
    def _run(monkeypatch, primary_alive, spouse_alive=None, **annuity):
        years = primary_alive.shape[1] - 1
        overrides = {}
        if spouse_alive is None:
            monkeypatch.setattr(
                "eggnest.simulation.generate_alive_mask", lambda *args: primary_alive
            )
        else:
            monkeypatch.setattr(
                "eggnest.simulation.generate_joint_alive_mask",
                lambda *args: (
                    primary_alive,
                    spouse_alive,
                    primary_alive | spouse_alive,
                ),
            )
            overrides = {
                "has_spouse": True,
                "spouse": SpouseInput(age=65),
                "filing_status": "married_filing_jointly",
            }
        params = _flat_market_input(
            initial_capital=100_000,
            annual_spending=12_000,
            max_age=65 + years,
            include_mortality=True,
            has_annuity=True,
            annuity=AnnuityInput(monthly_payment=1_000, **annuity),
            **overrides,
        )
        simulator = MonteCarloSimulator(params)
        return simulator, _run_with_gain_taxes(simulator)

    @pytest.mark.parametrize("kind", ["fixed_period", "life_with_guarantee"])
    @pytest.mark.parametrize("dead", [40, 60, 100])
    def test_a_guarantee_stops_being_income_when_everyone_has_died(
        self, monkeypatch, kind, dead
    ):
        alive = np.ones((100, 3), dtype=bool)
        alive[:dead, 1:] = False
        simulator, result = self._run(
            monkeypatch, alive, annuity_type=kind, guarantee_years=10
        )
        first, second = result.year_breakdown
        assert first.annuity == first.net_income == 12_000
        # The median household is alive with 40 deaths and dead with 60.
        expected = 12_000 if dead == 40 else 0
        assert second.annuity == second.total_income == expected
        assert second.net_income == expected
        # The annuity covers spending, so no estate or survivor draws anything.
        np.testing.assert_array_equal(simulator._total_withdrawn, 0)
        np.testing.assert_array_equal(simulator._final_values, 100_000)

        # The comparison still counts the whole guarantee, dead or alive.
        comparison = compare_to_annuity(
            result, 1_000, 10, 2, net_withdrawn=simulator._net_withdrawn
        )
        assert comparison["annuity_total_guaranteed"] == 120_000

    @pytest.mark.parametrize(
        ("kind", "after_primary_dies"),
        [
            ("fixed_period", [12_000, 0]),
            ("life_with_guarantee", [12_000, 0]),
            ("life_only", [0, 0]),
        ],
    )
    def test_a_surviving_spouse_keeps_a_guarantee(
        self, monkeypatch, kind, after_primary_dies
    ):
        # The primary dies after one year. The guarantee lasts two.
        primary = np.ones((100, 4), dtype=bool)
        primary[:, 1:] = False
        spouse = np.ones((100, 4), dtype=bool)
        _, result = self._run(
            monkeypatch, primary, spouse, annuity_type=kind, guarantee_years=2
        )
        assert [row.annuity for row in result.year_breakdown] == [
            12_000,
            *after_primary_dies,
        ]


class TestAnnuityEndpoint:
    # $10,000 invested and $12,000 of wages taxed at 10%, for $20,000 of
    # spending. Year one draws $8,000 and $1,200 of tax. Year two draws the
    # last $800, which that year's tax takes. Withdrawals after tax: $8,000.
    # Withdrawals before tax are $10,000, and less all tax they are $7,600.
    @pytest.mark.parametrize(("monthly", "beats"), [(650, 1.0), (750, 0.0)])
    def test_uses_the_simulators_own_net_withdrawals(self, monkeypatch, monthly, beats):
        def wage_tax(self, capital_gains_array, employment_income_array, **kwargs):
            tax = 0.10 * employment_income_array
            return {
                "total_tax": tax,
                "federal_income_tax": tax,
                "state_income_tax": np.zeros_like(tax),
            }

        monkeypatch.setattr("eggnest.tax.TaxCalculator.calculate_batch_taxes", wage_tax)
        params = _flat_market_input(**TestLifetimeTax.WAGES)
        response = TestClient(app).post(
            "/compare-annuity",
            json={
                "simulation_input": params.model_dump(mode="json"),
                "annuity_monthly_payment": monthly,
                "annuity_guarantee_years": 1,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["annuity_total_guaranteed"] == monthly * 12
        assert body["simulation_median_total_income"] == pytest.approx(8_000)
        # Without the per-path figures, the share would be a guess: 25% or 75%.
        assert body["probability_simulation_beats_annuity"] == beats


class TestInitialWithdrawalRate:
    @pytest.mark.parametrize(
        ("primary_age", "primary_start", "spouse_age", "spouse_start", "expected_ss"),
        [(62, 70, 65, 65, 12_000), (65, 65, 62, 70, 24_000)],
    )
    def test_only_counts_claimed_benefits(
        self, primary_age, primary_start, spouse_age, spouse_start, expected_ss
    ):
        params = _flat_market_input(
            current_age=primary_age,
            max_age=primary_age + 1,
            social_security_monthly=2_000,
            social_security_start_age=primary_start,
            filing_status="married_filing_jointly",
            has_spouse=True,
            spouse=SpouseInput(
                age=spouse_age,
                social_security_monthly=1_000,
                social_security_start_age=spouse_start,
            ),
        )
        result = _run_with_gain_taxes(MonteCarloSimulator(params))
        first = result.year_breakdown[0]
        assert first.social_security == expected_ss
        assert result.initial_withdrawal_rate == pytest.approx(
            100 * first.withdrawal / params.total_capital
        )

    def test_zero_year_fixed_annuity_excludes_payments_but_counts_pension(self):
        params = _flat_market_input(
            max_age=66,
            pension_annual=5_000,
            has_annuity=True,
            annuity=AnnuityInput(
                annuity_type="fixed_period", monthly_payment=1_000, guarantee_years=0
            ),
        )
        result = _run_with_gain_taxes(MonteCarloSimulator(params))
        first = result.year_breakdown[0]
        assert first.annuity == 0
        assert first.pension == 5_000
        assert result.initial_withdrawal_rate == pytest.approx(3.5)


@pytest.mark.parametrize(
    "years, capital, success, failure",
    [
        (1, 114_000, 1.0, 0.0),
        (9, 114_000, 1.0, 0.0),
        (9, 90_000, 0.0, 1.0),
        (10, 114_000, 0.0, 1.0),
        (11, 126_000, 0.0, 0.0),
    ],
)
def test_failure_probability_horizon(years, capital, success, failure, monkeypatch):
    params = _flat_market_input(
        initial_capital=capital,
        annual_spending=12_000,
        max_age=65 + years,
    )
    simulator = MonteCarloSimulator(params)

    def zero_taxes(capital_gains_array, **kwargs):
        zeros = np.zeros_like(capital_gains_array)
        return {
            "total_tax": zeros,
            "federal_income_tax": zeros,
            "state_income_tax": zeros,
        }

    monkeypatch.setattr(simulator.tax_calc, "calculate_batch_taxes", zero_taxes)
    result = simulator.run()

    assert result.success_rate == success
    assert result.prob_10_year_failure == failure
    assert result.prob_10_year_failure <= 1 - result.success_rate + 1e-12
    if years <= 10:
        assert result.prob_10_year_failure == pytest.approx(1 - result.success_rate)


class TestMortalityAccounting:
    def test_depletion_while_alive_is_failure_even_if_dead_at_horizon(self):
        """A path that runs out of money while alive must count as a failure,
        even when the household later dies before the planning horizon."""
        params = _flat_market_input(
            initial_capital=50_000,
            annual_spending=200_000,  # Depletes in year one, while alive
            current_age=90,
            max_age=110,
            include_mortality=True,
            n_simulations=200,
        )
        result = MonteCarloSimulator(params).run()
        # Nearly every path is dead by 110, but all depleted while alive.
        assert result.success_rate < 0.05

    def test_dead_paths_stop_spending(self):
        """After household death the portfolio freezes instead of being
        drained by phantom spending."""
        params = _flat_market_input(
            initial_capital=1_000_000,
            annual_spending=50_000,
            current_age=95,
            max_age=120,
            include_mortality=True,
            n_simulations=300,
        )
        result = MonteCarloSimulator(params).run()
        # Most paths die within ~10 years; their estates should retain most
        # of the starting capital rather than being spent down to zero.
        assert result.median_final_value > 300_000

    def test_spouse_income_included_when_mortality_disabled(self):
        """Spouse income must flow into the household even with mortality off."""
        params = _flat_market_input(
            social_security_monthly=1_000,
            social_security_start_age=62,
            filing_status="married_filing_jointly",
            has_spouse=True,
            spouse=SpouseInput(
                age=65,
                social_security_monthly=1_000,
                social_security_start_age=62,
            ),
        )
        result = MonteCarloSimulator(params).run()
        assert result.year_breakdown[0].social_security == pytest.approx(
            24_000, rel=0.01
        )

    def test_household_social_security_survivor_rule(self):
        """Both alive -> sum; exactly one alive -> max (survivor); none -> 0."""
        primary_alive = np.array([True, True, False, False])
        spouse_alive = np.array([True, False, True, False])
        ss = _household_social_security(
            4, 24_000.0, 12_000.0, primary_alive, spouse_alive
        )
        np.testing.assert_allclose(ss, [36_000.0, 24_000.0, 24_000.0, 0.0])

    def test_household_social_security_single(self):
        primary_alive = np.array([True, False])
        ss = _household_social_security(2, 24_000.0, 0.0, primary_alive, None)
        np.testing.assert_allclose(ss, [24_000.0, 0.0])


class TestInflation:
    def test_social_security_cola(self):
        """SS benefits should grow with the assumed inflation rate."""
        params = _flat_market_input(
            social_security_monthly=1_000,
            social_security_start_age=62,
            inflation_rate=0.03,
        )
        result = MonteCarloSimulator(params).run()
        assert result.year_breakdown[0].social_security == pytest.approx(
            12_000, rel=0.01
        )
        assert result.year_breakdown[5].social_security == pytest.approx(
            12_000 * 1.03**5, rel=0.01
        )

    def test_spending_grows_with_inflation(self):
        params = _flat_market_input(inflation_rate=0.03)
        result = MonteCarloSimulator(params).run()
        wd0 = result.year_breakdown[0].withdrawal
        wd5 = result.year_breakdown[5].withdrawal
        # Withdrawal covers spending plus taxes; spending alone grows at 3%.
        assert wd5 / wd0 >= 1.03**5 * 0.95

    def test_zero_inflation_keeps_spending_flat(self):
        params = _flat_market_input(inflation_rate=0.0)
        result = MonteCarloSimulator(params).run()
        wd0 = result.year_breakdown[0].withdrawal
        wd5 = result.year_breakdown[5].withdrawal
        assert wd5 == pytest.approx(wd0, rel=0.02)

    def test_inflation_rate_defaults_on(self):
        assert SimulationInput(
            initial_capital=100_000, annual_spending=10_000, current_age=65
        ).inflation_rate == pytest.approx(0.025)


class TestTaxAdvantagedDividends:
    def _tracker(self) -> HoldingsTracker:
        holdings = [
            Holding(account_type="traditional_401k", fund="vt", balance=100_000),
            Holding(account_type="roth_ira", fund="vt", balance=100_000),
            Holding(account_type="taxable", fund="vt", balance=100_000),
        ]
        return HoldingsTracker(
            holdings=holdings,
            n_simulations=10,
            n_years=5,
            rng=np.random.default_rng(0),
        )

    def test_tax_advantaged_dividends_reinvest(self):
        """Traditional and Roth holdings grow at total return (dividends
        reinvested); taxable holdings grow at price-only return because their
        dividends are paid out as cash income."""
        tracker = self._tracker()
        trad, roth, taxable = tracker.holdings
        price = trad.price_growth[:, 0]
        divs = trad.div_yields[:, 0]

        tracker.apply_growth(0)

        np.testing.assert_allclose(trad.balance, 100_000 * (1 + price + divs))
        np.testing.assert_allclose(roth.balance, 100_000 * (1 + price + divs))
        np.testing.assert_allclose(taxable.balance, 100_000 * (1 + price))

    def test_apply_growth_freezes_dead_paths(self):
        tracker = self._tracker()
        alive = np.zeros(10, dtype=bool)
        alive[:5] = True
        tracker.apply_growth(0, alive=alive)
        for holding in tracker.holdings:
            np.testing.assert_allclose(holding.balance[~alive[: len(alive)]], 100_000)

    def test_withdraw_skips_rmd_for_dead_paths(self):
        tracker = self._tracker()
        alive = np.zeros(10, dtype=bool)
        alive[:5] = True
        result = tracker.withdraw(np.zeros(10), age=80, birth_year=1946, alive=alive)
        assert np.all(result["traditional_rmd"][~alive] == 0)
        assert np.all(result["traditional_rmd"][alive] > 0)
        trad = tracker.holdings[0]
        np.testing.assert_allclose(trad.balance[~alive], 100_000)


class TestHoldingsModeTaxes:
    def test_taxes_are_deducted_from_holdings_portfolio(self):
        """Holdings-mode taxes must actually leave the portfolio, mirroring
        legacy mode's gross withdrawal accounting."""
        params = SimulationInput(
            holdings=[
                Holding(account_type="traditional_401k", fund="vt", balance=1_000_000)
            ],
            annual_spending=50_000,
            current_age=65,
            max_age=70,
            state="TX",
            filing_status="single",
            n_simulations=100,
            random_seed=7,
            include_mortality=False,
            inflation_rate=0.0,
        )
        simulator = MonteCarloSimulator(params)

        fixed_tax = 10_000.0

        def fake_taxes(**kwargs):
            n = len(kwargs["capital_gains_array"])
            return {
                "total_tax": np.full(n, fixed_tax),
                "federal_income_tax": np.full(n, fixed_tax),
                "state_income_tax": np.zeros(n),
            }

        simulator.tax_calc.calculate_batch_taxes = fake_taxes

        holding = simulator.tracker.holdings[0]
        price0 = holding.price_growth[:, 0].copy()
        divs0 = holding.div_yields[:, 0].copy()

        result = simulator.run()

        # Year 0: withdraw spending need + taxes, then grow at total return
        # (traditional dividends reinvest).
        expected_year1 = (1_000_000 - 50_000 - fixed_tax) * (1 + price0 + divs0)
        np.testing.assert_allclose(simulator._paths[:, 1], expected_year1, rtol=1e-9)
        assert result.total_taxes_median == pytest.approx(fixed_tax * 5, rel=1e-6)


class TestNormalModelDividendYield:
    def test_dividend_yield_input_is_used(self):
        _, divs = generate_blended_returns(
            n_simulations=4,
            n_years=3,
            stock_allocation=1.0,
            method="normal",
            dividend_yield=0.05,
            rng=np.random.default_rng(0),
        )
        np.testing.assert_allclose(divs, 0.05)

    def test_dividend_yield_affects_price_mean(self):
        price, _ = generate_blended_returns(
            n_simulations=2_000,
            n_years=10,
            stock_allocation=1.0,
            method="normal",
            expected_stock_return=0.07,
            stock_volatility=0.0,
            dividend_yield=0.05,
            rng=np.random.default_rng(0),
        )
        np.testing.assert_allclose(price, 0.02, atol=1e-9)
