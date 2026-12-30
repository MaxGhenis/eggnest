"""The State Pension in the UK simulator, and the tax limits it is set against
(issue #84): when it starts, what waiting adds, and how both rise with prices.

Expected figures are worked by hand from the law cited beside them. Every run has
a fixed date and, unless a test says otherwise, prices that rise 2.5% every year.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

import eggnest.simulation_uk as simulation_uk
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows, run_uk_simulation
from eggnest.state_pension_age import deferral_increase
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

FULL_PENSION = 12_547.60  # £241.30 x 52
IN_2026 = date(2026, 12, 24)
IN_2027 = date(2027, 1, 1)


@pytest.fixture
def prices(monkeypatch):
    """Sets each year's price rise, the same on every path."""

    def set_prices(rate):
        def inflation(n_sims, n_years, *_):
            return np.broadcast_to(rate, (n_sims, n_years)).astype(float)

        monkeypatch.setattr(simulation_uk, "_simulate_inflation_gaussian", inflation)

    set_prices(0.025)
    return set_prices


def _inputs(**changes) -> UKSimulationInput:
    return UKSimulationInput(
        **{
            "current_age": 67,
            "max_age": 90,
            "annual_spending": 12_000,
            "state_pension_annual": FULL_PENSION,
            "return_source": "gaussian",
            "expected_return": 0.0,
            "return_volatility": 0.0,
            "dividend_yield": 0.0,
            "n_simulations": 100,
            "include_mortality": False,
        }
        | changes
    )


def _flows(today=IN_2026, **changes):
    return list(iterate_uk_year_flows(_inputs(**changes), today=today))


def _by_age(flows, name):
    values = {}
    for year in flows:
        path_values = getattr(year, name)
        assert np.all(path_values == path_values[0])
        values[year.age] = float(path_values[0])
    return values


class TestYearlyRises:
    @pytest.mark.parametrize("today", [IN_2026, IN_2027])
    def test_the_pension_keeps_up_with_prices(self, prices, today):
        paid = _by_age(_flows(today), "state_pension")
        # 12,547.60 x 1.025, x 1.025 again, and x 1.025^20.
        assert paid[67] == pytest.approx(12_547.60, abs=0.005)
        assert paid[68] == pytest.approx(12_861.29, abs=0.005)
        assert paid[69] == pytest.approx(13_182.82, abs=0.005)
        assert paid[87] == pytest.approx(20_560.70, abs=0.05)

    @pytest.mark.parametrize("today", [IN_2026, IN_2027])
    def test_the_first_year_is_today_s_money(self, prices, today):
        flows = _flows(today)
        spending = _by_age(flows, "spending_target")
        assert spending[67] == 12_000
        assert spending[68] == pytest.approx(12_300, abs=0.005)
        assert spending[69] == pytest.approx(12_607.50, abs=0.005)

    def test_cash_spending_never_rises(self, prices):
        spending = _by_age(_flows(spending_mode="nominal"), "spending_target")
        assert set(spending.values()) == {12_000}

    def test_a_full_pension_covers_12_000_for_life(self, prices):
        """Issue #84's example, where every path used to fail at about 68."""
        assert run_uk_simulation(_inputs(), today=IN_2026).success_rate == 1.0

    def test_neither_the_pension_nor_the_limits_fall_with_prices(self, prices):
        """The orders in SSAA 1992 s.150A(2) only increase the pension, and ITA
        2007 ss.21(1) and 57(2) only raise the limits. Spending does follow prices
        down."""
        rates = np.full(24, -0.05)
        rates[[0, 6]] = 0.10
        prices(rates)
        flows = _flows(IN_2027)
        paid = _by_age(flows, "state_pension")
        assert paid[68] == pytest.approx(FULL_PENSION * 1.10)
        assert paid[73] == pytest.approx(FULL_PENSION * 1.10)
        assert paid[74] == paid[90] == pytest.approx(FULL_PENSION * 1.21)
        assert _by_age(flows, "spending_target")[69] == pytest.approx(
            12_000 * 1.10 * 0.95
        )
        # Limits last set for 2030/31, at 71, rise once, for 2033/34, at 74.
        # £13,827 rounds up to £13,830. 20% of (£15,182.60 - £13,830).
        assert _by_age(flows, "income_tax")[90] == pytest.approx(270.52, abs=0.005)


class TestDeferring:
    """Pensions Act 2014 s.17 and SI 2015/173 regs 10 and 12."""

    @pytest.mark.parametrize(
        ("claimed", "weeks"),
        [
            (date(2028, 12, 24), 0),
            # 8 weeks: 8/9 of 1% is under 1%, so nothing (s.17(2)).
            (date(2029, 2, 18), 0),
            # 8 weeks and a day: the part week counts as a whole one (reg 12).
            (date(2029, 2, 19), 9),
            # 52 weeks: "just under 5.8%", as GOV.UK puts it.
            (date(2029, 12, 23), 52),
            # Three years are 1,095 days: 156 weeks and 3 days.
            (date(2031, 12, 24), 157),
        ],
    )
    def test_a_ninth_of_1_percent_a_week(self, claimed, weeks):
        assert deferral_increase(date(2028, 12, 24), claimed) == pytest.approx(
            weeks / 900
        )

    def test_the_old_state_pension_has_other_rules(self):
        """Pensions Act 2014 s.1(2)."""
        assert deferral_increase(date(2016, 4, 5), date(2020, 4, 5)) == 0.0
        assert deferral_increase(date(2016, 4, 6), date(2017, 4, 5)) > 0.05

    def test_delaying_to_70_raises_the_pension_for_life(self, prices):
        # 65 on 24 December 2026, so State Pension age is 67, on 24 December 2028.
        # At 70: £12,547.60 x (1 + 157/900) is £14,736.46 in today's money.
        flows = _flows(current_age=65, state_pension_start_age=70)
        paid = _by_age(flows, "state_pension")
        assert [paid[age] for age in range(65, 70)] == [0.0] * 5
        assert paid[70] == pytest.approx(14_736.46 * 1.025**5, abs=0.05)
        assert paid[90] == pytest.approx(14_736.46 * 1.025**25, abs=0.05)

    def test_someone_past_state_pension_age_can_still_wait(self, prices):
        # Born 24 December 1957, so 66 on 24 December 2023. To 24 December 2028 is
        # 1,827 days: 261 weeks.
        paid = _by_age(
            _flows(current_age=69, state_pension_start_age=71), "state_pension"
        )
        assert paid[70] == 0.0
        assert paid[71] == pytest.approx(
            FULL_PENSION * (1 + 261 / 900) * 1.025**2, abs=0.05
        )

    def test_claiming_today_after_waiting_counts_the_wait(self, prices):
        # 70 today, and 66 on 24 December 2022: 1,461 days, so 209 weeks.
        paid = _by_age(
            _flows(current_age=70, state_pension_start_age=70), "state_pension"
        )
        assert paid[70] == pytest.approx(FULL_PENSION * (1 + 209 / 900), abs=0.005)

    @pytest.mark.parametrize("claim_age", [None, 67, 70])
    def test_a_pension_in_payment_is_what_the_person_enters(self, prices, claim_age):
        paid = _by_age(
            _flows(current_age=72, state_pension_start_age=claim_age), "state_pension"
        )
        assert paid[72] == pytest.approx(FULL_PENSION, abs=0.005)


class TestStatePensionAge:
    """Pensions Act 1995 Sch 4 para 1."""

    @pytest.mark.parametrize("claim_age", [None, 55, 67, 68])
    @pytest.mark.parametrize("today", [IN_2026, IN_2027])
    def test_nothing_is_paid_before_68_at_40(self, prices, claim_age, today):
        paid = _by_age(
            _flows(today, current_age=40, state_pension_start_age=claim_age),
            "state_pension",
        )
        assert {age for age, amount in paid.items() if amount == 0} == set(
            range(40, 68)
        )
        assert paid[68] == pytest.approx(FULL_PENSION * 1.025**28, abs=0.05)

    def test_a_pension_that_starts_part_way_through_a_year(self, prices):
        # Born 24 December 1977, so State Pension age falls on 6 September 2045.
        # From there to the birthday on 24 December is 109 of the year's 365 days.
        paid = _by_age(_flows(current_age=49), "state_pension")
        assert paid[66] == 0.0
        assert paid[67] == pytest.approx(FULL_PENSION * 1.025**18 * 109 / 365, abs=0.05)
        assert paid[68] == pytest.approx(FULL_PENSION * 1.025**19, abs=0.05)

    def test_waiting_starts_from_state_pension_age_not_a_birthday(self, prices):
        # The same person, claiming at 68: 109 days are 15 weeks and 4 days, so 16.
        paid = _by_age(
            _flows(current_age=49, state_pension_start_age=68), "state_pension"
        )
        assert paid[67] == 0.0
        assert paid[68] == pytest.approx(
            FULL_PENSION * (1 + 16 / 900) * 1.025**19, abs=0.05
        )


def _tax(pay=0.0, *, growth, region="London", pension=0.0, savings=0.0, dividends=0.0):
    growth = np.atleast_1d(np.asarray(growth, dtype=float))
    ones = np.ones(len(growth))
    return calculate_uk_tax(
        UKYearInputs(
            age=60,
            year=2045,
            state_pension=0 * ones,
            private_pension_income=pension * ones,
            savings_interest=savings * ones,
            dividend_income=dividends * ones,
            employment_income=pay * ones,
            region=region,
            limit_growth=growth,
        )
    )


class TestLimitsAfter2030:
    """With a single 50% rise: £18,855 rounds to £18,860 and £56,550 to
    £56,600 (ITA 2007 ss.57 and 21), while the £100,000 of s.35(2)
    stays, so the higher rate limit is £137,720 (s.10(5A)). National Insurance
    keeps its place beside them, from £18,855 to £75,405."""

    @pytest.mark.parametrize(
        ("pay", "income_tax", "national_insurance"),
        [
            # £56,600 at 20%, £14,540 at 40%; £56,550 at 8%, £14,595 at 2%.
            (90_000, 17_136.00, 4_815.90),
            # £10,000 of the allowance goes: £56,600 at 20%, £54,540 at 40%;
            # £56,550 at 8%, £44,595 at 2%.
            (120_000, 33_136.00, 5_415.90),
            # No allowance: £56,600 at 20%, £81,120 at 40%, £62,280 at 45%;
            # £56,550 at 8%, £124,595 at 2%.
            (200_000, 71_794.00, 7_015.90),
        ],
    )
    def test_tax_on_pay_by_hand(self, pay, income_tax, national_insurance):
        result = _tax(pay, growth=1.5)
        assert result.income_tax[0] == pytest.approx(income_tax, abs=0.02)
        assert result.employee_ni[0] == pytest.approx(national_insurance, abs=0.02)

    def test_scotland_by_hand(self):
        # No allowance. £6,159 at 19%, £20,161.50 at 20%, £20,317.50 at 21%,
        # £47,007 at 42%, £44,075 at 45% up to £137,720, £62,280 at 48%.
        result = _tax(200_000, growth=1.5, region="Scotland")
        assert result.income_tax[0] == pytest.approx(78_940.28, abs=0.02)

    @pytest.mark.parametrize(
        ("incomes", "income_tax"),
        [
            # £11,140 of pension at 20%. £500 of dividends free, £1,500 at 10.75%.
            ({"pension": 30_000, "dividends": 2_000}, 2_389.25),
            # The £7,500 starting rate limit and the £1,000 allowance cover £8,500
            # of the £21,140 of interest taxable: £12,640 at 20%.
            ({"savings": 40_000}, 2_528.00),
            # The pension takes £10,000 of the allowance. The rest comes off the
            # interest, not the dividends, because interest costs more: £11,140 of
            # interest less £8,500, at 20%, then £9,500 of dividends at 10.75%.
            ({"pension": 10_000, "savings": 20_000, "dividends": 10_000}, 1_549.25),
        ],
    )
    def test_fixed_sums_stay_fixed(self, incomes, income_tax):
        """The £500 of dividends and the £1,000 of savings (ss.13A, 12B)."""
        assert _tax(growth=1.5, **incomes).income_tax[0] == pytest.approx(
            income_tax, abs=0.02
        )

    @pytest.mark.parametrize("region", ["London", "Scotland"])
    def test_each_path_has_its_own_limits(self, region):
        growth = [1.0, 1.5, 1.2, 3.0]
        together = _tax(150_000, growth=growth, region=region)
        for path, own in enumerate(growth):
            alone = _tax(150_000, growth=own, region=region)
            assert together.income_tax[path] == pytest.approx(alone.income_tax[0])
            assert together.employee_ni[path] == pytest.approx(alone.employee_ni[0])
        assert np.all(np.diff(together.income_tax[[0, 2, 1, 3]]) < 0)

    @pytest.mark.parametrize("today", [IN_2026, IN_2027])
    def test_the_simulator_raises_them_from_2031_32(self, prices, today):
        """Tax on the full pension and nothing else. The limits stand still through
        2030/31, so prices drag it into tax, and then rise with it."""
        flows = _flows(today)
        # Both dates fall in 2026/27. Each 1/40 rise rounds up to £10.
        allowance = 12_570
        for index, flow in enumerate(flows):
            if index >= 5:
                allowance += 10 * ((allowance + 399) // 400)
            charged = flow.income_tax[0]
            pension = FULL_PENSION * 1.025**index
            assert charged == pytest.approx(
                0.20 * max(pension - allowance, 0), abs=0.02
            ), index

    def test_a_run_that_starts_later_uses_the_last_limits_as_today_s(self, prices):
        flows = _flows(date(2035, 6, 1))
        # £12,547.60 is under £12,570 in the first year, and they rise together.
        assert _by_age(flows, "income_tax")[90] == 0.0


class TestPensionCredit:
    def test_the_guarantee_rises_like_the_pension(self, prices, monkeypatch):
        """SSAA 1992 s.150A(1)(d) uprates the standard minimum guarantee by the same
        rule, so a pension below it stays below it."""
        from eggnest import axiom_uk

        calls = []

        def screen(**kwargs):
            calls.append(kwargs)
            return {
                "annual_amount": np.full(len(kwargs["capital"]), 100.0),
                "weekly_minimum_guarantee": 238.0,
                "citations": [],
            }

        monkeypatch.setattr(axiom_uk, "available", lambda: True)
        monkeypatch.setattr(axiom_uk, "pension_credit_screen", screen)
        result = run_uk_simulation(
            _inputs(state_pension_annual=6_000, max_age=69), today=IN_2026
        )
        (call,) = calls
        growth = np.repeat([1.0, 1.025, 1.025**2], 100)
        assert call["guarantee_growth"] == pytest.approx(growth)
        assert call["weekly_income"] == pytest.approx(6_000 / 52 * growth)
        # The credit comes back in today's money.
        assert result.pension_credit.median_annual_amount_by_age == pytest.approx(
            [100.0, 97.56, 95.18], abs=0.005
        )

    def test_a_deferred_pension_counts_at_what_a_claim_would_pay(self, prices):
        """SI 2002/1792 reg 18(1): the amount "to which the claimant might expect to
        be entitled if a claim for it were made", so with the increase so far."""
        flows = _flows(current_age=65, state_pension_start_age=70)
        claimable = _by_age(flows, "state_pension_claimable")
        assert claimable[67] == pytest.approx(FULL_PENSION * 1.025**2, abs=0.05)
        # A year is 365 days, so 53 weeks.
        assert claimable[68] == pytest.approx(
            FULL_PENSION * (1 + 53 / 900) * 1.025**3, abs=0.05
        )
        assert claimable[80] == _by_age(flows, "state_pension")[80]


class TestAPotInThePensionCreditCheck:
    """SI 2002/1792 reg 18(2)-(3) and DMG 85460: a pot counts as the annuity it
    could buy, less what is drawn. At a 5.25% gilt yield, GAD Table 1 gives £85 per
    £1,000 at 70 and £88 at 71."""

    def _counted(self, monkeypatch, **changes):
        from eggnest import axiom_uk

        calls = []

        def screen(**kwargs):
            calls.append(kwargs)
            return {
                "annual_amount": np.zeros(len(kwargs["capital"])),
                "weekly_minimum_guarantee": 238.0,
                "citations": [],
            }

        monkeypatch.setattr(axiom_uk, "available", lambda: True)
        monkeypatch.setattr(axiom_uk, "pension_credit_screen", screen)
        inputs = _inputs(
            **{"current_age": 70, "max_age": 71, "state_pension_annual": 10_000}
            | changes
        )
        run_uk_simulation(inputs, today=IN_2026)
        return calls[0]["weekly_income"].reshape(2, 100)[:, 0] * 52

    def test_an_untouched_pot_counts_as_its_annuity(self, prices, monkeypatch):
        prices(0.0)
        counted = self._counted(
            monkeypatch,
            isa_balance=50_000,
            sipp_balance=100_000,
            annual_spending=15_000,
        )
        # The ISA pays the £5,000 the State Pension doesn't.
        assert counted == pytest.approx([10_000 + 8_500, 10_000 + 8_800])

    def test_a_draw_below_the_annuity_makes_no_difference(self, prices, monkeypatch):
        prices(0.0)
        counted = self._counted(
            monkeypatch, sipp_balance=100_000, annual_spending=12_000
        )
        # £2,000 is drawn, tax-free: £12,000 of income is under £12,570. The pot is
        # £98,000 by the second year.
        assert counted == pytest.approx([18_500, 10_000 + 98 * 88], abs=1.0)

    def test_a_draw_above_the_annuity_counts_instead(self, prices, monkeypatch):
        prices(0.0)
        counted = self._counted(
            monkeypatch, sipp_balance=20_000, annual_spending=12_000
        )
        # £85 x 20 is £1,700, and £88 x 18 is £1,584. Both are under the £2,000 drawn.
        assert counted == pytest.approx([12_000, 12_000], abs=1.0)

    @pytest.mark.parametrize(("current_age", "max_age"), [(18, 25), (100, 120)])
    def test_every_age_can_have_a_pot(self, prices, current_age, max_age):
        """GAD's table runs from 23 to 85 or over, and the simulator from 18 to 120."""
        result = run_uk_simulation(
            _inputs(current_age=current_age, max_age=max_age, sipp_balance=1_000),
            today=IN_2026,
        )
        assert len(result.year_breakdown) == max_age - current_age + 1

    def test_nobody_with_no_pot_is_affected(self, prices, monkeypatch):
        prices(0.0)
        counted = self._counted(monkeypatch, isa_balance=50_000, annual_spending=15_000)
        assert counted == pytest.approx([10_000, 10_000])


class TestAnotherPensionInPayment:
    """£20,000 a year beside the full State Pension, with nothing else, at 70."""

    def _run(self, **changes):
        return _flows(
            current_age=70,
            max_age=71,
            annual_spending=25_000,
            other_pension_income=20_000,
            **changes,
        )

    @pytest.mark.parametrize(
        ("rises", "pension", "income_tax"),
        [
            # 20% of £33,361.29 - £12,570.
            (True, 20_500, 4_158.26),
            # 20% of £32,861.29 - £12,570.
            (False, 20_000, 4_058.26),
        ],
    )
    def test_it_is_taxed_income_that_can_rise(self, prices, rises, pension, income_tax):
        first, second = self._run(other_pension_rises=rises)
        # 20% of £32,547.60 - £12,570, and no National Insurance.
        assert first.other_pension == pytest.approx(20_000)
        assert first.total_tax == pytest.approx(3_995.52, abs=0.005)
        assert first.net_income == pytest.approx(28_552.08, abs=0.005)
        assert np.all(first.unmet_spending == 0)
        assert second.other_pension == pytest.approx(pension)
        assert second.total_tax == pytest.approx(income_tax, abs=0.005)

    def test_the_year_table_shows_it(self, prices):
        result = run_uk_simulation(
            _inputs(current_age=70, max_age=71, other_pension_income=20_000),
            today=IN_2026,
        )
        assert [year.other_pension_income for year in result.year_breakdown] == (
            pytest.approx([20_000, 20_500])
        )

    def test_pension_credit_counts_it_in_full(self, prices, monkeypatch):
        """State Pension Credit Act 2002 s.16(1)."""
        counted = TestAPotInThePensionCreditCheck()._counted(
            monkeypatch, other_pension_income=1_000, annual_spending=10_000
        )
        assert counted[0] == pytest.approx(11_000)


@pytest.mark.parametrize(
    "day", [date(2026, 12, 31), IN_2027, date(2027, 4, 5), date(2027, 4, 6)]
)
def test_freeze_boundary(prices, day):
    flows = _flows(
        day,
        current_age=55,
        max_age=61,
        employment_income=60_000,
        savings_rate=0,
        annual_spending=0,
    )
    thaw = 4 if day == date(2027, 4, 6) else 5
    # £37,700 × .2 + £9,730 × .4, then £38,700 × .2 + £8,410 × .4.
    assert flows[thaw - 1].income_tax[0] == 11_432.0000
    assert flows[thaw].income_tax[0] == 11_104.0000
    # £12,890 × 1.025 → £13,220, £38,700 × 1.025 → £39,700.
    # £39,700 × .2 + £7,080 × .4.
    assert flows[thaw + 1].income_tax[0] == 10_772.0000


def test_savings_limit_rounding():
    # ITA 2007 s.21(3A) rounds up to £10: £5,000 × 1.025 = £5,125 → £5,130.
    # (£30,000 - £12,890 - £5,130 - £1,000) × .2.
    assert _tax(savings=30_000, growth=1.025).income_tax[0] == 2_196.0000


def test_same_price_level_different_rounded_limits(prices):
    rates = np.zeros((100, 3))
    rates[0, :2] = 0.025
    rates[1, 0] = 0.050625
    prices(rates)
    flows = _flows(
        date(2030, 4, 6),
        current_age=55,
        max_age=57,
        employment_income=60_000,
        savings_rate=0,
        annual_spending=0,
    )
    # Two rises give £13,220 as above. One gives £13,210, with the same
    # £39,700 basic limit, so £10 more at 40%. No rise leaves £11,432.
    assert flows[2].income_tax[:3].tolist() == [10_772.0000, 10_776.0000, 11_432.0000]
