"""Cash the portfolio pays out and the household doesn't spend goes back in (#32),
the surviving spouse's age sets required withdrawals (#33), and income left after
spending pays tax before the portfolio does (#67).

Taxes are flat rates here, so every expected figure can be worked out by hand.
"""

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from eggnest.holdings import HoldingsTracker, holds_money
from eggnest.models import Holding, SimulationInput, SpouseInput
from eggnest.simulation import MonteCarloSimulator

from .stand_in_taxes import flat_tax, held


def make_simulator(yields=0.0, **overrides) -> MonteCarloSimulator:
    """A market with flat prices, where each holding pays a fixed dividend.

    ``yields`` is one rate, or a list with one rate for each holding given.
    """
    inputs = {
        "initial_capital": 100_000,
        "annual_spending": 40_000,
        "current_age": 60,
        "max_age": 63,
        "retirement_age": 100,
        "employment_growth_rate": 0.0,
        "state": "TX",
        "n_simulations": 100,
        "random_seed": 1,
        "include_mortality": False,
        "inflation_rate": 0.0,
        **overrides,
    }
    params = SimulationInput(**inputs)
    shape = (params.n_simulations, params.max_age - params.current_age)
    if not holds_money(params):
        # Holdings with nothing in them run as a single savings figure of $0.
        return MonteCarloSimulator(
            params,
            return_paths=(
                np.zeros(shape),
                np.full(shape, float(yields)),
                np.zeros(shape),
            ),
        )
    simulator = MonteCarloSimulator(params)
    given = [(h.account_type, h.fund) for h in params.holdings]
    for holding in simulator.tracker.holdings:
        rate = yields
        if isinstance(yields, list):
            rates = dict(zip(given, yields, strict=True))
            rate = rates.get((holding.account_type, holding.fund), 0.0)
        holding.price_growth = np.zeros(shape)
        holding.div_yields = np.full(shape, float(rate))
    return simulator


def run(simulator, wages=0.0, gains=0.0, dividends=0.0, payroll=0.0, seen=None):
    """Run with flat tax rates, noting what the tax calculator was given."""

    def taxes(households):
        if seen is not None:
            seen.append(households)
        return flat_tax(
            households,
            ordinary=wages,
            gains=gains,
            dividends=dividends,
            payroll=payroll,
        )

    simulator.tax_calc.calculate_batch_taxes = taxes
    return simulator.run()


def closing_balances(result):
    return [row.portfolio_end for row in result.year_breakdown]


def taxable(balance, fund="vt"):
    return Holding(account_type="taxable", fund=fund, balance=balance)


def traditional(balance, fund="vt"):
    return Holding(account_type="traditional_ira", fund=fund, balance=balance)


BOTH_MODES = pytest.mark.parametrize(
    "portfolio", [{}, {"holdings": [taxable(100_000)]}], ids=["single", "holdings"]
)


class TestSurplusDividends:
    @BOTH_MODES
    def test_wages_cover_spending_so_every_dividend_returns(self, portfolio):
        simulator = make_simulator(0.02, employment_income=50_000, **portfolio)
        result = run(simulator)
        # 2% a year, compounding. The $10,000 of spare wages stays outside.
        assert closing_balances(result) == pytest.approx([102_000, 104_040, 106_120.80])
        assert [row.reinvested for row in result.year_breakdown] == pytest.approx(
            [2_000, 2_040, 2_080.80]
        )
        assert result.total_reinvested_median == pytest.approx(6_120.80)
        assert result.total_withdrawn_median == 0

    @BOTH_MODES
    def test_only_what_spending_leaves_returns(self, portfolio):
        simulator = make_simulator(0.02, employment_income=39_000, **portfolio)
        result = run(simulator)
        # Spending takes $1,000 of each year's dividend: $2,000, then $2,020.
        assert closing_balances(result)[:2] == pytest.approx([101_000, 102_020])

    @BOTH_MODES
    def test_nothing_returns_when_spending_takes_every_dividend(self, portfolio):
        result = run(make_simulator(0.02, employment_income=30_000, **portfolio))
        # $10,000 gap less $2,000 of dividends.
        assert closing_balances(result)[0] == pytest.approx(92_000)
        assert result.total_reinvested_median == 0

    @BOTH_MODES
    @pytest.mark.parametrize(
        ("wages", "closing"),
        # The whole $2,000 returns, and it is taxed $300. The portfolio pays
        # that, less whatever wages leave after $40,000 of spending.
        [(40_000, 101_700), (40_100, 101_800), (50_000, 102_000)],
    )
    def test_dividends_are_taxed_once(self, portfolio, wages, closing):
        seen = []
        simulator = make_simulator(0.02, employment_income=wages, **portfolio)
        result = run(simulator, dividends=0.15, seen=seen)
        assert closing_balances(result)[0] == pytest.approx(closing)
        assert result.year_breakdown[0].total_tax == pytest.approx(300)
        np.testing.assert_allclose(seen[0].total("qualified_dividends"), 2_000)
        np.testing.assert_allclose(seen[0].total("wages"), wages)
        np.testing.assert_allclose(seen[0].total("long_term_gains"), 0)

    @pytest.mark.parametrize("portfolio", [{}, {"holdings": [taxable(100)]}])
    def test_the_worked_case_in_the_appendix(self, portfolio):
        # $100 of wages pays for $90 of spending and $5 of tax, so the $2
        # dividend goes back and nothing leaves the $100.
        simulator = make_simulator(
            0.02,
            **{"initial_capital": 100, **portfolio},
            employment_income=100,
            annual_spending=90,
            max_age=61,
        )
        assert closing_balances(run(simulator, wages=0.05)) == pytest.approx([102])

    def test_each_holding_gets_its_share_of_what_it_paid(self):
        # Dividends of $600 and $1,600. Spending takes $1,100, half of them.
        simulator = make_simulator(
            [0.01, 0.04],
            holdings=[taxable(60_000), taxable(40_000, "bnd")],
            employment_income=38_900,
            max_age=61,
        )
        run(simulator)
        tracker = simulator.tracker
        np.testing.assert_allclose(held(tracker, "taxable", "vt").balance, 60_300)
        np.testing.assert_allclose(held(tracker, "taxable", "bnd").balance, 40_800)

    @BOTH_MODES
    def test_returned_dividends_pay_tax_the_balance_cannot(self, portfolio):
        simulator = make_simulator(0.02, employment_income=100_000, **portfolio)
        result = run(simulator, wages=2.0)
        # $200,000 of tax takes the $100,000 and the $2,000 dividend.
        first = result.year_breakdown[0]
        assert first.withdrawal == pytest.approx(102_000)
        assert first.reinvested == pytest.approx(2_000)
        assert first.portfolio_end == 0
        np.testing.assert_array_equal(simulator._failure_year, 1)

    def test_single_balance_matches_one_taxable_holding(self):
        inputs = {"employment_income": 39_500, "max_age": 70}
        single = run(make_simulator(0.03, **inputs), dividends=0.15, gains=0.15)
        held = run(
            make_simulator(0.03, holdings=[taxable(100_000)], **inputs),
            dividends=0.15,
            gains=0.15,
        )
        assert closing_balances(single) == pytest.approx(closing_balances(held))

    def test_the_years_return_leaves_out_returned_dividends(self):
        result = run(make_simulator(0.02, employment_income=50_000))
        assert result.year_breakdown[0].portfolio_return == pytest.approx(0)

    @pytest.mark.parametrize("holdings", [False, True])
    def test_a_dividend_joins_after_the_years_price_growth(self, holdings):
        # Total return is the price return plus the yield: 10% + 2%.
        portfolio = {"holdings": [taxable(100_000)]} if holdings else {}
        simulator = make_simulator(
            0.02, employment_income=50_000, max_age=61, **portfolio
        )
        growth = np.full((100, 1), 0.10)
        if holdings:
            simulator.tracker.holdings[0].price_growth = growth
        else:
            simulator.return_paths = (growth, *simulator.return_paths[1:])
        assert closing_balances(run(simulator)) == pytest.approx([112_000])

    def test_dead_paths_get_nothing_back(self, monkeypatch):
        alive = np.ones((100, 4), dtype=bool)
        alive[:40, 1:] = False
        monkeypatch.setattr(
            "eggnest.simulation.generate_alive_mask", lambda *args: alive
        )
        simulator = make_simulator(
            0.02,
            holdings=[taxable(100_000)],
            social_security_monthly=5_000,
            social_security_start_age=62,
            current_age=62,
            max_age=65,
            include_mortality=True,
        )
        run(simulator)
        np.testing.assert_allclose(simulator._paths[:40, -1], 102_000)
        np.testing.assert_allclose(simulator._paths[40:, -1], 106_120.80)


class TestSurplusRequiredWithdrawals:
    # At 73 the Uniform Lifetime Table divides by 26.5: $265,000 gives $10,000.
    RETIREE = {"current_age": 73, "max_age": 74, "annual_spending": 4_000}

    def test_surplus_opens_a_taxable_holding(self):
        seen = []
        simulator = make_simulator(
            holdings=[
                Holding(account_type="roth_ira", fund="treasury", balance=0),
                traditional(265_000, "bnd"),
                traditional(0, "vt"),
            ],
            **self.RETIREE,
        )
        result = run(simulator, wages=0.10, seen=seen)
        # $10,000 out, taxed $1,000. $4,000 is spent and $6,000 goes back, and
        # the tax then comes out of that $6,000.
        np.testing.assert_allclose(seen[0].total("ira_withdrawals"), 10_000)
        np.testing.assert_allclose(seen[0].total("wages"), 0)
        tracker = simulator.tracker
        np.testing.assert_allclose(tracker.traditional_balance, 255_000)
        np.testing.assert_allclose(tracker.taxable_balance, 5_000)
        np.testing.assert_allclose(held(tracker, "taxable", "bnd").balance, 5_000)
        assert result.total_withdrawn_median == pytest.approx(11_000)
        assert result.total_reinvested_median == pytest.approx(6_000)
        # What withdrawals left to spend is the spending, not the round trip.
        assert result.net_withdrawn_median == pytest.approx(4_000)

    def test_the_new_holding_draws_no_new_returns(self):
        def generator_state(holdings):
            rng = np.random.default_rng(3)
            tracker = HoldingsTracker(holdings, 5, 4, rng=rng)
            return tracker, rng.bit_generator.state

        alone, state = generator_state([traditional(100)])
        _, expected = generator_state([traditional(100), taxable(100)])
        assert state == expected
        assert len(alone.holdings) == 2
        original = held(alone, "traditional_ira")
        opened = held(alone, "taxable")
        np.testing.assert_array_equal(opened.price_growth, original.price_growth)
        np.testing.assert_array_equal(opened.div_yields, original.div_yields)
        np.testing.assert_array_equal(opened.balance, 0)

    def test_surplus_stays_in_the_funds_it_came_out_of(self):
        # The surplus is $100 less $20. One path holds $1,590 of VT in an IRA
        # and $1,060 of BND in a workplace plan, so $48 and $32 go back. One
        # has only the BND, whose $40 pays the $20 and puts $20 back. What the
        # taxable holdings already have plays no part.
        tracker = HoldingsTracker(
            [
                traditional(1_590),
                Holding(account_type="traditional_401k", fund="bnd", balance=1_060),
                taxable(300),
                taxable(100, "sp500"),
            ],
            2,
            1,
        )
        held(tracker, "traditional_ira").balance[1] = 0
        result = tracker.withdraw(np.full(2, 20.0), 73, 1953)
        np.testing.assert_allclose(result["reinvested"], [80, 20])
        for fund, balances in (
            ("vt", [348, 300]),
            ("bnd", [32, 20]),
            ("sp500", [100, 100]),
        ):
            np.testing.assert_allclose(
                held(tracker, "taxable", fund).balance, balances, err_msg=fund
            )

    def test_running_again_starts_the_new_holding_empty(self):
        simulator = make_simulator(holdings=[traditional(265_000)], **self.RETIREE)
        assert closing_balances(run(simulator)) == closing_balances(run(simulator))

    def test_a_zero_balance_still_acts_like_a_cent(self):
        for balance in (0, 0.01):
            simulator = make_simulator(
                0.02, holdings=[traditional(balance)], **self.RETIREE
            )
            run(simulator)
            np.testing.assert_array_equal(simulator._failure_year, 1)


@settings(max_examples=40)
@example(
    balances=[265_000, 0, 0],
    spending=4_000,
    income=0,
    wages=0,
    age=73,
    rates=[0.1, 0, 0],
    dividend_yield=0.0,
    payroll=0.0,
    single=False,
)
@given(
    balances=st.lists(st.integers(0, 500_000), min_size=3, max_size=3),
    spending=st.integers(1, 60_000),
    income=st.integers(0, 60_000),
    wages=st.integers(0, 60_000),
    age=st.integers(60, 95),
    rates=st.lists(st.sampled_from([0.0, 0.1, 0.4, 3.0]), min_size=3, max_size=3),
    dividend_yield=st.sampled_from([0.0, 0.02, 0.1]),
    payroll=st.sampled_from([0.0, 0.0765, 0.5]),
    single=st.booleans(),
)
def test_every_year_conserves_cash(
    balances, spending, income, wages, age, rates, dividend_yield, payroll, single
):
    portfolio = (
        {"initial_capital": balances[0] + 1}
        if single
        else {
            "holdings": [
                traditional(balances[0]),
                Holding(account_type="roth_ira", fund="vt", balance=balances[1]),
                taxable(balances[2]),
            ]
        }
    )
    simulator = make_simulator(
        dividend_yield,
        annual_spending=spending,
        pension_annual=income,
        employment_income=wages,
        current_age=age,
        max_age=age + 4,
        **portfolio,
    )
    if simulator.tracker:
        # Dividends inside retirement accounts aren't cash, so leave them out.
        for holding in simulator.tracker.holdings:
            if holding.account_type != "taxable":
                holding.div_yields = np.zeros_like(holding.div_yields)
    result = run(
        simulator,
        wages=rates[0],
        gains=rates[1],
        dividends=rates[2],
        payroll=payroll,
    )

    # Every path is the same, so each median is every path's figure.
    for row in result.year_breakdown:
        assert row.portfolio_end == pytest.approx(
            row.portfolio_start - row.withdrawal + row.reinvested, abs=1e-6
        )
        assert row.payroll_tax == pytest.approx(wages * payroll)
        assert row.total_tax == pytest.approx(
            row.federal_tax + row.state_tax + row.payroll_tax
        )
        assert row.net_income == pytest.approx(
            income + wages + row.dividends + row.withdrawal - row.total_tax, abs=1e-6
        )
        # Income pays for spending first, then dividends, then withdrawals.
        # The portfolio also pays any tax that spare income can't.
        portfolio_cash = row.withdrawal + row.dividends - row.reinvested
        need = max(0, spending + row.total_tax - income - wages)
        if row.portfolio_end > 0:
            assert portfolio_cash == pytest.approx(need, abs=1e-6)
        else:
            assert portfolio_cash <= need + 1e-6
    assert result.total_reinvested_median == pytest.approx(
        sum(row.reinvested for row in result.year_breakdown)
    )


class TestSpareIncomePaysTax:
    # $50,000 of wages and $40,000 of spending leave $10,000 for tax.
    @BOTH_MODES
    @pytest.mark.parametrize(
        ("rate", "withdrawn"),
        # Tax of $5,000, $10,000 and $15,000.
        [(0.10, 0), (0.20, 0), (0.30, 5_000)],
    )
    def test_the_portfolio_pays_only_the_rest(self, portfolio, rate, withdrawn):
        result = run(
            make_simulator(employment_income=50_000, max_age=61, **portfolio),
            wages=rate,
        )
        row = result.year_breakdown[0]
        tax = 50_000 * rate
        assert row.withdrawal == pytest.approx(withdrawn, abs=1e-9)
        assert row.portfolio_end == pytest.approx(100_000 - withdrawn)
        assert row.total_tax == pytest.approx(tax)
        assert row.net_income == pytest.approx(50_000 + withdrawn - tax)
        assert row.effective_tax_rate == pytest.approx(tax / (50_000 + withdrawn))
        # A withdrawal that only pays tax leaves nothing to spend.
        assert result.net_withdrawn_median == pytest.approx(0, abs=1e-9)

    @pytest.mark.parametrize("portfolio", [{}, {"holdings": [taxable(0)]}])
    @pytest.mark.parametrize(
        ("rate", "success"),
        # $10,000 of tax is covered, and $10,000.01 is a cent too much.
        [(0.10, 1), (0.20, 1), (0.2000002, 0)],
    )
    def test_no_savings_succeeds_when_income_covers_tax(self, portfolio, rate, success):
        inputs = {"initial_capital": 0, "employment_income": 50_000, **portfolio}
        result = run(make_simulator(**inputs), wages=rate)
        assert result.success_rate == success

    def test_a_required_withdrawal_still_goes_back_in_full(self):
        # $10,000 comes out, taxed $1,000, and all of it goes back. A $4,600
        # pension leaves $600 for the tax, so the portfolio pays $400.
        simulator = make_simulator(
            holdings=[traditional(265_000)],
            pension_annual=4_600,
            **TestSurplusRequiredWithdrawals.RETIREE,
        )
        result = run(simulator, wages=0.10)
        np.testing.assert_allclose(simulator.tracker.traditional_balance, 255_000)
        np.testing.assert_allclose(simulator.tracker.taxable_balance, 9_600)
        assert result.total_withdrawn_median == pytest.approx(10_400)
        assert result.total_reinvested_median == pytest.approx(10_000)
        assert result.net_withdrawn_median == pytest.approx(0, abs=1e-9)


class TestSurvivorAge:
    """The primary dies after two years on the first 60 paths of 100."""

    @staticmethod
    def _run(monkeypatch, primary_age, spouse_age, spouse_dies=False):
        years = 4
        primary = np.ones((100, years + 1), dtype=bool)
        spouse = primary.copy()
        (spouse if spouse_dies else primary)[:60, 2:] = False
        monkeypatch.setattr(
            "eggnest.simulation.generate_joint_alive_mask",
            lambda *args: (primary, spouse, primary | spouse),
        )
        simulator = make_simulator(
            holdings=[traditional(1_000_000)],
            annual_spending=1,
            current_age=primary_age,
            max_age=primary_age + years,
            include_mortality=True,
            filing_status="married_filing_jointly",
            has_spouse=True,
            spouse=SpouseInput(age=spouse_age),
        )
        rates, seen = [], []
        withdraw = simulator.tracker.withdraw

        def spy(amount, age, birth_year, alive=None, apply_rmd=True):
            opening = simulator.tracker.traditional_balance.copy()
            result = withdraw(amount, age, birth_year, alive=alive, apply_rmd=apply_rmd)
            if apply_rmd:
                rates.append(result["traditional_rmd"] / opening)
            return result

        simulator.tracker.withdraw = spy
        run(simulator, seen=seen)
        return rates, seen

    def test_younger_survivor_waits_for_their_own_starting_age(self, monkeypatch):
        # The issue's couple: 78 and 68. The survivor is 70 and 71 in the last
        # two years, and the primary would have been 80 and 81.
        rates, _ = self._run(monkeypatch, 78, 68)
        np.testing.assert_allclose(rates[1], 1 / 21.1)
        np.testing.assert_allclose(rates[2][:60], 0)
        np.testing.assert_allclose(rates[2][60:], 1 / 20.2)
        np.testing.assert_allclose(rates[3][:60], 0)
        np.testing.assert_allclose(rates[3][60:], 1 / 19.4)

    def test_older_survivor_starts_at_once(self, monkeypatch):
        rates, _ = self._run(monkeypatch, 60, 78)
        np.testing.assert_allclose(rates[1], 0)
        np.testing.assert_allclose(rates[2][:60], 1 / 20.2)
        np.testing.assert_allclose(rates[2][60:], 0)

    def test_the_primarys_age_stays_when_the_spouse_dies(self, monkeypatch):
        rates, _ = self._run(monkeypatch, 78, 68, spouse_dies=True)
        np.testing.assert_allclose(rates[2], 1 / 20.2)

    def test_tax_uses_each_persons_own_age(self, monkeypatch):
        _, seen = self._run(monkeypatch, 78, 60)
        # Both are on the return until the primary dies, then the survivor is.
        np.testing.assert_array_equal(seen[1].age, [[79, 61]] * 100)
        assert seen[1].alive.all()
        np.testing.assert_array_equal(seen[2].age, [[80, 62]] * 100)
        np.testing.assert_array_equal(seen[2].alive[:60], [[False, True]] * 60)
        assert seen[2].alive[60:].all()
