"""Tests for mortality, inflation, and dividend correctness in the US simulator."""

import numpy as np
import pytest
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
    MonteCarloSimulator,
    _household_social_security,
    compare_to_annuity,
)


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


def _run_with_gain_taxes(simulator, federal_rate=0.0, state_rate=0.0):
    """Use deterministic taxes on realized gains only, zero by default."""

    def calculate_batch_taxes(
        capital_gains_array,
        social_security_array,
        ages,
        filing_status="SINGLE",
        dividend_income_array=None,
        employment_income_array=None,
        year=None,
    ):
        federal = capital_gains_array * federal_rate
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
            result, 632.0, 1, 1, simulator._total_withdrawn, simulator._total_taxes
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
        result = tracker.withdraw(np.zeros(10), age=80, alive=alive)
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
