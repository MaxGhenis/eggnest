"""The one-year UK drawdown calculator on the real rules engine.

These need the Axiom rules engine and a rulespec-uk checkout
(EGGNEST_AXIOM_ENGINE_BIN / EGGNEST_RULESPEC_UK_ROOT). Locally they skip when
those are absent; CI installs the pinned engine and sets
EGGNEST_REQUIRE_AXIOM=1, which turns a missing engine into a failure.

The expected figures are calculated by hand from the statutory rates:
- 2026/27 Personal Allowance £12,570; basic rate band £37,700.
- Standard minimum guarantee £238.00 a week (SI 2002/1792 reg 6).
- Ordinary and upper dividend rates of 10.75% and 35.75% from 2026-27
  (Income Tax Act 2007 s.8 as amended by Finance Act 2026 s.4).
"""

from __future__ import annotations

import importlib.util
import json
import os
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from eggnest import axiom_uk
from eggnest.core.uk_drawdown_year import (
    build_uk_drawdown_year_scenario,
    extract_uk_drawdown_year_result,
    run_uk_drawdown_year_scenario,
)
from eggnest.drawdown_uk import default_engines, run_uk_drawdown_year
from eggnest.models_uk_drawdown import UKDrawdownYearInput
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

from .test_drawdown_bands import noisy_fits
from .test_drawdown_uk import noisy_tax

REQUIRED = os.environ.get("EGGNEST_REQUIRE_AXIOM") == "1"

pytestmark = pytest.mark.skipif(
    not REQUIRED and not axiom_uk.available(),
    reason="Axiom rules engine not configured",
)

BORN = date(1958, 6, 15)  # 67 on 6 April 2026


def test_engine_is_available():
    assert axiom_uk.available()


def _inputs(**overrides) -> UKYearInputs:
    base = {
        "age": 67,
        "year": 2026,
        "state_pension": np.zeros(1),
        "private_pension_income": np.zeros(1),
        "savings_interest": np.zeros(1),
        "dividend_income": np.zeros(1),
        "employment_income": np.zeros(1),
    }
    return UKYearInputs(**{**base, **overrides})


class TestScenariosByHand:
    def test_small_pot_regular_draw(self):
        # Draw £2,500 from £20,000. £180 + £48.08 = £228.08 counted, so
        # credit of £9.92 a week. Taxable £11,235 sits below the allowance.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=9_360.0,
                sipp_balance=20_000.0,
                draw_amount=2_500.0,
            )
        )
        assert result.income_tax.amount == 0.0
        assert result.pension_credit.amount == pytest.approx(516.0, abs=0.01)
        assert result.money_to_spend == pytest.approx(12_376.0, abs=0.01)
        # With no draw: £180 + £30.77 notional, so £27.23 a week.
        assert result.with_no_draw.pension_credit == pytest.approx(1_416.0, abs=0.01)
        assert result.pension_credit_working.annuity_income_per_1000 == 80.0

    def test_turning_points_land_on_the_pound(self):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=9_360.0,
                sipp_balance=20_000.0,
                draw_amount=2_500.0,
            )
        )
        edges = [round(b.draw_to) for b in result.bands]
        # Annuity income, credit gone at £180 + D/52 = £238, then tax once
        # 0.75 D passes the £3,210 of allowance left.
        assert edges == [1_600, 3_016, 4_280, 20_000]
        assert [round(b.kept, 2) for b in result.bands] == [1.0, 0.0, 1.0, 0.85]

    def test_same_draw_taken_as_a_one_off(self):
        # DMG 85457-85458: capital, and the pot is re-valued at £17,500.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=9_360.0,
                sipp_balance=20_000.0,
                draw_amount=2_500.0,
                sipp_draw_pattern="one_off",
            )
        )
        assert result.pension_credit.amount == pytest.approx(1_616.0, abs=0.01)
        assert result.money_to_spend == pytest.approx(13_476.0, abs=0.01)

    def test_savings_draw_spreads_deemed_income_over_the_year(self):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=9_360.0,
                isa_balance=30_000.0,
                draw_source="isa",
                draw_amount=15_000.0,
            )
        )
        working = result.pension_credit_working
        assert working.deemed_income_first_week == 40.0
        assert working.deemed_income_last_week == 11.0
        assert result.income_tax.amount == 0.0
        # With no draw: £20,000 over £10,000 deems £40 a week, £18 of credit.
        assert result.with_no_draw.pension_credit == pytest.approx(936.0, abs=0.01)

    def test_large_pot_full_new_state_pension(self):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_547.60,
                sipp_balance=400_000.0,
                draw_amount=30_000.0,
            )
        )
        # (£12,547.60 + £22,500 - £12,570) x 20%
        assert result.income_tax.amount == pytest.approx(4_495.52, abs=0.01)
        assert result.pension_credit.amount == 0.0
        assert result.money_to_spend == pytest.approx(38_052.08, abs=0.01)
        edges = [b.draw_to for b in result.bands]
        # 0.75 D reaches the higher-rate threshold at D = £50,296.53, a change
        # of rate from 15p to 30p, so within 1p plus 0.5p / 0.15.
        assert any(abs(edge - 50_296.5333) <= 0.01 + 0.005 / 0.15 for edge in edges)
        # Adjusted net income passes £100,000 at D = £116,603.20, but the
        # allowance rounds up to the pound (ITA 2007 s.35(3)), so its first
        # pound goes at £100,002, D = £116,605.87, and the edge is the penny
        # before.
        assert 116_605.86 in edges

    def test_employee_ni_stops_at_state_pension_age(self):
        # 66th birthday on 15 June 2026; qualifying date in the same year.
        younger = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=date(1960, 6, 15),
                state_pension=0.0,
                employment_income=30_000.0,
            )
        )
        past_spa = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN, state_pension=0.0, employment_income=30_000.0
            )
        )
        assert past_spa.employee_ni.amount == 0.0
        assert younger.employee_ni.amount > 0.0


class TestReviewCounterexamples:
    """Inputs from the 2026-11-11 review, by hand from the statutory rates."""

    # State Pension age 15 November 2026 (Pensions Act 2014 s.26): 142 of the
    # year's 365 days, and the 20 weeks that start on or after it.
    REACHES_SPA_IN_YEAR = date(1960, 7, 15)

    def test_full_state_pension_from_november_leaves_no_credit(self):
        # £12,547.60 a year is £241.30 a week, over the £238 minimum guarantee
        # in every eligible week (reg 17(1) weekly amounts).
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=self.REACHES_SPA_IN_YEAR, state_pension=12_547.60
            )
        )
        paid = 12_547.60 * 142 / 365
        assert result.state_pension_paid == pytest.approx(paid, abs=0.01)
        assert result.pension_credit_working.eligible_weeks == 20
        assert result.pension_credit.amount == 0.0
        assert result.income_tax.amount == 0.0
        assert result.money_to_spend == pytest.approx(paid, abs=0.01)

    def test_lower_state_pension_from_november_earns_credit_in_20_weeks(self):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=self.REACHES_SPA_IN_YEAR, state_pension=9_360.0
            )
        )
        assert result.pension_credit.amount == pytest.approx(20 * 58.0, abs=0.01)

    def test_deferred_state_pension_still_counts_for_credit(self):
        claimed = run_uk_drawdown_year(
            UKDrawdownYearInput(birth_date=BORN, state_pension=9_360.0)
        )
        deferred = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN, state_pension=9_360.0, state_pension_deferred=True
            )
        )
        assert claimed.pension_credit.amount == pytest.approx(52 * 58.0, abs=0.01)
        assert deferred.pension_credit.amount == claimed.pension_credit.amount
        assert deferred.money_to_spend == pytest.approx(52 * 58.0, abs=0.01)

    def test_tax_free_cash_first_pays_no_tax_on_a_quarter_of_the_pot(self):
        # uk-law-5: £25,000 of a £100,000 pot as a pension commencement lump
        # sum is tax free; £12,547.60 of State Pension sits under the allowance.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=date(1956, 1, 10),
                state_pension=12_547.60,
                sipp_balance=100_000.0,
                draw_amount=25_000.0,
                sipp_draw_pattern="one_off",
                sipp_tax_free_cash_first=True,
            )
        )
        assert result.income_tax.amount == 0.0
        assert result.money_to_spend == pytest.approx(37_547.60, abs=0.01)

    def test_two_credit_kinks_276_apart(self):
        # uk-law-3: aged 90 (GAD £155 per £1,000), so £3,100 of annuity
        # income; credit of £276 runs out at £3,376; tax from £4,760.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=date(1936, 1, 10),
                state_pension=9_000.0,
                sipp_balance=20_000.0,
            )
        )
        edges = [band.draw_to for band in result.bands]
        assert edges == pytest.approx([3_100.0, 3_376.0, 4_760.0, 20_000.0], abs=2.0)
        assert result.bands[1].to_pension_credit == pytest.approx(1.0, abs=0.01)


class TestIndependentReviewCounterexamples:
    """Inputs from the 2026-11-16 independent review, by hand from the law."""

    def test_cash_first_sweep_passes_the_additional_rate_threshold(self):
        # R1: £100,000 of tax-free cash comes first, then every pound drawn is
        # taxable. With £12,547.60 of State Pension, the allowance tapers from
        # a draw of £187,452.40, where adjusted net income passes £100,000
        # (ITA 2007 s.35(2)), and the additional rate starts at £212,592.40,
        # where it passes £125,140 (s.10(3A), (5A)).
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_547.60,
                sipp_balance=400_000.0,
                draw_amount=25_000.0,
                sipp_draw_pattern="one_off",
                sipp_tax_free_cash_first=True,
            )
        )
        assert result.at_chosen_draw.income_tax == 0.0
        assert result.sweep[-1].draw > 212_592.40
        rates = [round(band.to_tax, 2) for band in result.bands]
        assert rates == [0.0, 0.2, 0.4, 0.6, 0.45]
        assert result.bands[-1].to_tax == pytest.approx(0.45, abs=1e-6)
        # The allowance's first pound goes at £100,002 (s.35(3)), a draw of
        # £187,454.40, so the 60p band starts the penny before; its last goes
        # at £125,140, where the additional rate starts.
        starts = dict(zip(rates, (b.draw_from for b in result.bands), strict=True))
        assert starts[0.6] == 187_454.39
        assert starts[0.45] == 212_592.40

    @pytest.mark.parametrize("investment", ["savings_interest", "dividend_income"])
    def test_tax_off_counted_income_keeps_the_tapered_allowance(self, investment):
        # R2: £90,000 of interest or dividends takes adjusted net income to
        # £102,000, so the allowance is £11,570 (ITA 2007 s.35(2)). It comes
        # off in the order that gives the least tax (s.25(2)): the State
        # Pension first, leaving £430 taxed at 20%. That is £86 of tax on
        # income Pension Credit counts (SI 2002/1792 reg 17(10)). Savings and
        # dividends sit on top (s.16), so none of that £86 is theirs.
        # Credit: £238 x 52 - (£12,000 - £86) = £462.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_000.0,
                draw_source="cash",
                draw_amount=0.0,
                **{investment: 90_000.0},
            )
        )
        assert result.pension_credit_working.tax_deducted == pytest.approx(
            86.0 / 52, abs=0.01
        )
        assert result.pension_credit.amount == pytest.approx(462.0, abs=0.01)

    def test_interest_below_the_taper_leaves_counted_income_untaxed(self):
        # £88,000 takes adjusted net income to exactly £100,000: no taper, and
        # the £12,570 allowance covers the State Pension. Tax on the interest:
        # £5,500 at nil (s.12 starting rate, s.12B allowance), £32,200 at 20%
        # and £49,730 at 40%.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_000.0,
                savings_interest=88_000.0,
                draw_source="cash",
                draw_amount=0.0,
            )
        )
        assert result.income_tax.amount == pytest.approx(26_332.0, abs=0.01)
        assert result.pension_credit_working.tax_deducted == 0.0
        assert result.pension_credit.amount == pytest.approx(376.0, abs=0.01)

    def test_one_off_draw_keeps_the_tapered_allowance_on_counted_income(self):
        # The same £86 on the State Pension. The one-off draw is capital, so
        # its own tax comes off the capital, not the income (DMG 85457); the
        # £500 left in the pot yields £40 a year at £80 per £1,000.
        # Credit: £12,376 - (£12,000 - £86) - £40 = £422.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_000.0,
                savings_interest=90_000.0,
                sipp_balance=1_000.0,
                draw_amount=500.0,
                sipp_draw_pattern="one_off",
            )
        )
        assert result.pension_credit_working.tax_deducted == pytest.approx(
            86.0 / 52, abs=0.01
        )
        assert result.pension_credit.amount == pytest.approx(422.0, abs=0.01)


class TestEarningsForPensionCredit:
    """indep-24 #7 (2026-11-17), by hand from the law. Net earnings are gross
    less the income tax and NI deducted from them, and then the £5 a week
    disregard applies (SI 2002/1792 reg 17(10), Sch VI para 5(a); DMG
    86038-86039, 86110). Earnings carry the tax they add on top of the other
    income; the State Pension carries the rest."""

    @pytest.mark.parametrize(
        ("earnings", "income_tax"), [(260.0, 13.20), (270.0, 15.20)]
    )
    def test_tax_on_earnings_the_disregard_covers_leaves_no_credit(
        self, earnings, income_tax
    ):
        # £12,376 of State Pension, the £238 guarantee for 52 weeks. £260 of
        # earnings take income £66 past the £12,570 allowance: £13.20 of tax,
        # £246.80 net, under £5 a week, so none count. £270: £15.20 of tax,
        # £254.80 net. The State Pension alone pays no tax, so it counts in
        # full and no credit is due either way: £12,622.80 and £12,630.80 to
        # spend. Taking the earnings' tax off the State Pension gave £13.20
        # and £5.20 of credit.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_376.0,
                employment_income=earnings,
                draw_source="cash",
            )
        )
        assert result.income_tax.amount == pytest.approx(income_tax, abs=0.005)
        assert result.pension_credit.amount == 0.0
        assert result.money_to_spend == pytest.approx(
            12_376.0 + earnings - income_tax, abs=0.005
        )
        working = result.pension_credit_working
        assert (working.earnings_counted, working.tax_deducted) == (0.0, 0.0)

    def test_earnings_past_the_disregard_after_their_tax_count(self):
        # £12,000 of State Pension and £620 of earnings: £10 of tax on the
        # £50 past the allowance, £610 net, £350 a year past £5 a week. The
        # State Pension pays none. Credit: £12,376 - (£12,000 + £350) = £26.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_000.0,
                employment_income=620.0,
                draw_source="cash",
            )
        )
        assert result.income_tax.amount == pytest.approx(10.0, abs=0.005)
        assert result.pension_credit.amount == pytest.approx(26.0, abs=0.01)
        working = result.pension_credit_working
        assert working.earnings_counted == pytest.approx(350.0 / 52, abs=0.005)
        assert working.tax_deducted == 0.0

    @pytest.mark.parametrize("earnings", [0.0, 260.0])
    def test_earnings_under_the_taper_carry_only_the_tax_they_add(self, earnings):
        # £100,000 of interest takes adjusted net income to £112,000 and the
        # allowance to £6,570 (ITA 2007 s.35(2)). Every order gives the same
        # tax (s.25(2)), so the State Pension takes it first, as s.25(3A) will
        # require from 2027/28: £1,086 of tax on it. Credit: £12,376 -
        # (£12,000 - £1,086) = £1,462. £260 of earnings take the allowance
        # to £6,440 and add £78 of tax, leaving £182 net, under £5 a week:
        # none count, and the State Pension keeps its £1,086, so the credit
        # stays £1,462. Taking all £1,164 off the State Pension gave £1,540,
        # so earning £260 raised Pension Credit by £78.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_000.0,
                savings_interest=100_000.0,
                employment_income=earnings,
                draw_source="cash",
            )
        )
        assert result.pension_credit.amount == pytest.approx(1_462.0, abs=0.01)
        working = result.pension_credit_working
        assert working.tax_deducted == pytest.approx(1_086.0 / 52, abs=0.005)
        assert working.earnings_counted == 0.0


class TestJobThatEnds:
    """Round 2 U2, by hand from the law: earnings run from 6 April to the last
    day of work, on a 52-week year of 365 days."""

    # State Pension age 15 November 2026 (Pensions Act 2014 s.26).
    REACHES_SPA_IN_YEAR = date(1960, 7, 15)

    @pytest.mark.parametrize(
        ("born", "earnings", "pension_credit"),
        [
            # The job ended before the 20 eligible weeks, so it counts in none
            # (SI 2002/1792 Sch VI para 6): 20 x (£238 - £180).
            (REACHES_SPA_IN_YEAR, 4_800.0, 1_160.0),
            # 67 all year: £337 or more in each of the 26 weeks that start by 30
            # September, nothing in the 26 after: 26 x £58.
            (BORN, 20_000.0, 1_508.0),
        ],
    )
    def test_pension_credit_after_a_job_ends(self, born, earnings, pension_credit):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=born,
                state_pension=9_360.0,
                employment_income=earnings,
                employment_ends=date(2026, 9, 30),
                draw_source="cash",
            )
        )
        assert result.pension_credit.amount == pytest.approx(pension_credit, abs=0.005)

    @pytest.mark.parametrize(
        ("born", "earnings", "ends", "ni"),
        [
            # 178 days to 30 September are 25 weeks at £786.52, 8% of the
            # £544.79 past £241.73, £43.58 a week (SSCBA 1992 s.8), and three
            # days at £337.08, £7.63. Spread over the year, £384.62 a week paid
            # £594.40.
            (date(1964, 6, 15), 20_000.0, date(2026, 9, 30), 1_097.20),
            # The job ends before State Pension age, so every week pays NI.
            (REACHES_SPA_IN_YEAR, 20_000.0, date(2026, 9, 30), 1_097.20),
            # 73 days are ten weeks at £997.26, 8% of £725.27 up to £967 and 2%
            # of £30.26, £58.63 a week, and three days at £427.40, £14.85.
            (date(1964, 6, 15), 10_400.0, date(2026, 6, 17), 601.12),
            # A job past State Pension age: NI only on the 223 days before it,
            # 31.857 weeks. Over 270 days to 31 December a week pays £518.52:
            # 8% of £276.79, £22.14.
            (REACHES_SPA_IN_YEAR, 20_000.0, date(2026, 12, 31), 705.42),
            # State Pension age on 20 May 2026: a job that ends the day before
            # pays the NI anyone younger pays, its last two days' included.
            # £60,000 over 44 days is £9,545.45 a week and £2,727.27.
            (date(1960, 4, 20), 60_000.0, date(2026, 5, 19), 1_470.77),
            (date(1964, 6, 15), 60_000.0, date(2026, 5, 19), 1_470.77),
            # Two days longer, and the last part week is half exempt.
            (date(1960, 4, 20), 60_000.0, date(2026, 5, 21), 1399.26),
            # State Pension age on 5 April 2027, the year's last day. A job to
            # 4 April ends before it, so all 52 weeks pay the NI anyone younger
            # pays: 8% of £725.27 and 2% of £33 on £1,000 a week, £58.68 (round
            # 4). One to 5 April is a job through the year, whose last 365th is
            # exempt.
            (date(1960, 10, 5), 52_000.0, date(2027, 4, 4), 3_051.44),
            (date(1964, 6, 15), 52_000.0, date(2027, 4, 4), 3_051.44),
            (date(1960, 10, 5), 52_000.0, date(2027, 4, 5), 3_043.08),
            (date(1964, 6, 15), 52_000.0, date(2027, 4, 5), 3_051.44),
            (date(1960, 10, 5), 52_000.0, None, 3_043.08),
            (date(1960, 10, 5), 52_000.0, date(2027, 4, 3), 3_044.99),
            # Whole weeks, no part week (round 3): two at £900 and 51 at £400.
            (date(1964, 6, 15), 1_800.0, date(2026, 4, 19), 105.32),
            (date(1964, 6, 15), 20_400.0, date(2027, 3, 28), 645.74),
            # A job of one day is its week's pay, never a share of a week at a
            # higher rate: £240 is under £241.73, and £900 is 8% of £658.27.
            (date(1964, 1, 15), 240.0, date(2026, 4, 6), 0.0),
            (date(1964, 1, 15), 900.0, date(2026, 4, 8), 52.66),
        ],
    )
    def test_ni_on_the_weeks_worked(self, born, earnings, ends, ni):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=born,
                state_pension=0.0,
                employment_income=earnings,
                employment_ends=ends,
                draw_source="cash",
            )
        )
        assert result.employee_ni.amount == pytest.approx(ni, abs=0.005)

    @settings(max_examples=10)
    @given(
        ends=st.dates(date(2026, 4, 6), date(2027, 4, 4)),
        earnings=st.integers(1, 120_000).map(float),
    )
    @example(ends=date(2027, 4, 4), earnings=52_000.0)
    def test_a_job_that_ends_before_state_pension_age_pays_ni_on_every_week(
        self, ends, earnings
    ):
        """The same NI as someone younger, whatever the last day (round 4)."""
        older, younger = (
            run_uk_drawdown_year(
                UKDrawdownYearInput(
                    birth_date=born,
                    state_pension=0.0,
                    employment_income=earnings,
                    employment_ends=ends,
                    draw_source="cash",
                )
            ).employee_ni.amount
            for born in (date(1960, 10, 5), date(1964, 6, 15))
        )
        assert older == pytest.approx(younger, abs=0.005)


def _jumps(result) -> list[tuple[float, float, float]]:
    """Each jump band's ends and how far income tax moves across it."""
    rows = {row.draw: row for row in result.sweep}
    return [
        (
            band.draw_from,
            band.draw_to,
            round(rows[band.draw_to].income_tax - rows[band.draw_from].income_tax, 2),
        )
        for band in result.bands
        if band.jump
    ]


class TestStepsInIncomeTax:
    """R3 and R7 from the 2026-11-16 independent review, by hand from the law.

    The Personal Savings Allowance is £1,000, £500 once any income is taxed at
    the higher rate, and nothing at the additional rate (ITA 2007 s.12B), so
    income tax jumps where a draw crosses either threshold. Through the taper
    the allowance rounds up to the pound (s.35(3)), so tax rises 40p at a time.
    """

    def test_each_savings_allowance_step_is_a_one_penny_jump(self):
        # R3's probe: £48,000 of other pension and £1,500 of interest. At a
        # draw of £770.01, taxable income passes £37,700, so £500 of interest
        # is taxed at 20%: £100. At £75,640.01 it passes £125,140, so the last
        # £500 is taxed at 40%: £200.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=0.0,
                other_pension_income=48_000.0,
                savings_interest=1_500.0,
                sipp_balance=100_000.0,
                sipp_tax_free_fraction=0.0,
                draw_amount=770.0,
            )
        )
        assert _jumps(result) == [(770.0, 770.01, 100.0), (75_640.0, 75_640.01, 200.0)]
        # Between them the Personal Allowance leaves £500 of interest taxable
        # for the £500 left of the savings allowance (s.25(2)), so pension
        # alone fills the basic rate: 20p until it reaches £37,700 at a draw
        # of £1,270, then 40p, and 60p from the penny before the allowance's
        # first pound goes at £100,002 (£50,502).
        rates = [
            (band.draw_from, round(band.to_tax, 4))
            for band in result.bands
            if not band.jump
        ]
        assert rates == [
            (0.0, 0.2),
            (770.01, 0.2),
            (1_270.0, 0.4),
            (50_501.99, 0.6),
            (75_640.01, 0.45),
        ]

    def test_a_jump_beside_a_change_of_rate(self):
        # £800 of interest on the full new State Pension: at a draw of
        # £49,229.87 taxable income passes £37,700 and £300 more income is
        # taxed at 20%, £60. With £500 of interest at the 0% the savings
        # allowance still gives, 15p a pound until taxable income passes
        # £38,200 at £49,896.53, then 30p.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=12_547.60,
                savings_interest=800.0,
                sipp_balance=200_000.0,
                draw_amount=10_000.0,
            )
        )
        jumps = _jumps(result)
        assert jumps[0] == (49_229.86, 49_229.87, 60.0)
        near = [
            (band.draw_from, round(band.to_tax, 4))
            for band in result.bands
            if 49_229.87 <= band.draw_from < 51_000.0
        ]
        assert [rate for _, rate in near] == [0.15, 0.3]
        assert near[1][0] == pytest.approx(49_896.5333, abs=0.01 + 0.005 / 0.15)

    def test_a_change_of_rate_the_grid_took_for_a_jump(self):
        # The stand-in counterexample (test_drawdown_uk.py): £714 of interest
        # and a one-off draw with a quarter tax free. £214 more is taxed at 20%
        # from £66,074.67, where taxable income passes £37,700, then 15p a
        # pound until it passes £38,200 at £66,741.33, and 30p.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=0.0,
                savings_interest=714.0,
                sipp_balance=799_884.0,
                draw_amount=399_942.0,
                sipp_draw_pattern="one_off",
            )
        )
        assert _jumps(result)[0] == (66_074.66, 66_074.67, 42.8)
        near = [
            (band.draw_from, round(band.to_tax, 4))
            for band in result.bands
            if 66_074.67 <= band.draw_from < 67_100.0
        ]
        assert [rate for _, rate in near] == [0.15, 0.3]
        assert near[1][0] == pytest.approx(66_741.3333, abs=0.01 + 0.005 / 0.15)

    def test_a_change_of_rate_a_24th_past_a_jump(self):
        # The stand-in's first crowded case (test_drawdown_uk.py): £719 of
        # interest, £32 of Lump Sum Allowance left and £400,000.50 drawn at
        # once from £800,001, so the grid's 24ths are £208.33 apart. Taxable
        # income passes £37,700 at a draw of £49,583.01 and £219 more is taxed
        # at 20%, £43.80. Then 20p a pound until taxable income passes £38,200
        # at £50,083, and 40p.
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=0.0,
                savings_interest=719.0,
                sipp_balance=800_001.0,
                draw_amount=400_000.50,
                sipp_draw_pattern="one_off",
                sipp_tax_free_cash_first=True,
                lump_sum_allowance_remaining=32.0,
            )
        )
        assert _jumps(result)[0] == (49_583.0, 49_583.01, 43.8)
        near = [
            (band.draw_from, round(band.to_tax, 4))
            for band in result.bands
            if 49_583.01 <= band.draw_from < 50_400.0
        ]
        assert [rate for _, rate in near] == [0.2, 0.4]
        assert near[1][0] == pytest.approx(50_083.0, abs=0.01 + 0.005 / 0.2)

    @pytest.mark.parametrize(
        ("state_pension", "pot", "tax_free", "first_step", "last_step"),
        [
            # R7: the allowance's first pound goes where (1 - tax free) D plus
            # the State Pension reaches £100,002, its last at £125,140.
            (12_547.60, 2_000_000.0, 0.25, 116_605.87, 150_123.20),
            (9_410.70, 2_000_000.0, 0.25, 120_788.40, 154_305.74),
            (0.0, 400_000.0, 0.25, 133_336.0, 166_853.34),
            # Fractions whose grid samples each 40p step at the same point.
            (12_547.60, 2_000_000.0, 0.04, 91_098.34, 117_283.75),
            (9_410.70, 2_000_000.0, 0.16, 107_846.79, 137_772.98),
        ],
    )
    def test_the_taper_band_runs_from_its_first_step_to_its_last(
        self, state_pension, pot, tax_free, first_step, last_step
    ):
        result = run_uk_drawdown_year(
            UKDrawdownYearInput(
                birth_date=BORN,
                state_pension=state_pension,
                sipp_balance=pot,
                draw_amount=10_000.0,
                sipp_tax_free_fraction=tax_free,
            )
        )
        starts = [band.draw_from for band in result.bands]
        assert round(first_step - 0.01, 2) in starts
        assert last_step in starts
        inside = [b for b in result.bands if 100_000.0 < b.draw_from < 1_073_100.0]
        assert all(b.draw_to - b.draw_from >= 1_000.0 for b in inside)
        assert not any(band.jump for band in result.bands)


@pytest.mark.parametrize(
    "inputs",
    [
        # The recorded large_pot, which had a row at £54,547.01 from Linux and at
        # £54,546.99 on a Mac: the change of rate at £54,546.67 leaves £54,547.00
        # exactly the 5p tolerance off the line below it.
        {"state_pension": 9_360.0, "sipp_balance": 400_000.0, "draw_amount": 30_000.0},
        # The recorded savings_allowance_steps: two jumps beside changes of rate.
        {
            "other_pension_income": 48_000.0,
            "savings_interest": 1_500.0,
            "sipp_balance": 100_000.0,
            "sipp_tax_free_fraction": 0.0,
            "draw_amount": 30_000.0,
        },
        # The cash runs out on a half penny, £25,000.005, and so tax starts on
        # one, £25,022.405.
        {
            "state_pension": 12_547.60,
            "sipp_balance": 100_000.02,
            "sipp_draw_pattern": "one_off",
            "sipp_tax_free_cash_first": True,
            "draw_amount": 1_000.0,
        },
    ],
)
def test_float_noise_changes_nothing(inputs):
    """Issue #38, with noise of a billionth added to the engine's figures and to
    the fitted lines here: no test compares two platforms."""
    inputs = UKDrawdownYearInput(birth_date=BORN, **inputs)
    still = run_uk_drawdown_year(inputs)
    engines = default_engines()
    for noise in (1e-9, -1e-9):
        noisy = replace(engines, tax=noisy_tax(engines.tax, noise))
        with noisy_fits(noise):
            assert run_uk_drawdown_year(inputs, noisy) == still


class TestEnvelope:
    def test_citations_come_from_the_engine_traces(self):
        inputs = UKDrawdownYearInput(
            birth_date=BORN,
            state_pension=9_360.0,
            sipp_balance=20_000.0,
            draw_amount=2_500.0,
        )
        envelope = run_uk_drawdown_year_scenario(
            build_uk_drawdown_year_scenario(inputs)
        )
        result = extract_uk_drawdown_year_result(envelope)
        assert any("legislation.gov.uk" in c.url for c in envelope.citations)
        assert any(
            "regulation/6" in ref.url or "reg 6" in ref.id
            for ref in result.pension_credit.citations
        )
        versions = envelope.reproducibility.tax_engine_versions
        assert versions["axiom-rules-engine"]
        assert versions["rulespec-uk"]


class TestDividendRates:
    """Finance Act 2026 s.4 raised two of the three rates from 2026-27."""

    def test_ordinary_rate_2026_27(self):
        # £20,000 dividends: £12,570 allowance, £500 nil rate, £6,930 at 10.75%.
        tax = axiom_uk.calculate_uk_tax_axiom(
            _inputs(dividend_income=np.array([20_000.0]))
        ).income_tax[0]
        assert tax == pytest.approx(744.98, abs=0.01)

    def test_upper_rate_2026_27(self):
        # £80,000: £37,200 at 10.75% after the nil rate, £29,730 at 35.75%.
        tax = axiom_uk.calculate_uk_tax_axiom(
            _inputs(dividend_income=np.array([80_000.0]))
        ).income_tax[0]
        assert tax == pytest.approx(3_999.0 + 10_628.48, abs=0.01)

    def test_earlier_years_keep_the_old_rates(self):
        tax = axiom_uk.calculate_uk_tax_axiom(
            _inputs(year=2025, dividend_income=np.array([20_000.0]))
        ).income_tax[0]
        assert tax == pytest.approx(606.38, abs=0.01)


class TestShareOfYearOverStatePensionAge:
    def test_the_caller_can_set_the_share(self):
        earnings = np.array([30_000.0])
        full = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, employment_income=earnings, share_of_year_over_spa=0.0)
        ).employee_ni[0]
        half = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, employment_income=earnings, share_of_year_over_spa=0.5)
        ).employee_ni[0]
        none = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, employment_income=earnings, share_of_year_over_spa=1.0)
        ).employee_ni[0]
        assert full > 0.0
        assert half == pytest.approx(full * 0.5, abs=0.01)
        assert none == 0.0


class TestAgainstCompiledEngine:
    """Two implementations of the same income tax must agree for 2026/27.

    Dividends are left out: policyengine-uk-compiled still applies the
    2025/26 dividend rates to 2026/27.
    """

    @staticmethod
    def tax_both_ways(draws, interest):
        n = len(draws)
        inputs = _inputs(
            state_pension=np.full(n, 12_547.60),
            private_pension_income=draws,
            savings_interest=np.full(n, interest),
            dividend_income=np.zeros(n),
            employment_income=np.full(n, 8_000.0),
        )
        return (
            axiom_uk.calculate_uk_tax_axiom(inputs).income_tax,
            calculate_uk_tax(inputs).income_tax,
        )

    def test_income_tax_matches_across_draws(self):
        axiom, compiled = self.tax_both_ways(np.arange(0.0, 200_001.0, 500.0), 0.0)
        assert np.max(np.abs(axiom - compiled)) <= 1.0

    def test_income_tax_matches_with_interest_clear_of_the_thresholds(self):
        # Total income stays clear of £50,270 and £125,140 by more than the
        # interest, where the engines part ways (see the next test).
        draws = np.concatenate(
            [np.arange(0.0, 27_001.0, 500.0), np.arange(32_000.0, 100_001.0, 500.0)]
        )
        axiom, compiled = self.tax_both_ways(draws, 1_500.0)
        assert np.max(np.abs(axiom - compiled)) <= 1.0

    def test_savings_allowance_where_interest_straddles_the_threshold(self):
        # Two intended differences from the compiled engine. ITA 2007 s.12B(8)
        # counts income that would be higher-rate but for the savings nil
        # rate, so £49,000 pension and £1,500 interest get the £500 allowance.
        # And s.25(2) sets the Personal Allowance where it saves most: £1,000
        # of it against interest, so the £500 left is nil and £37,430 of
        # pension pays 20%.
        tax = axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                private_pension_income=np.array([49_000.0]),
                savings_interest=np.array([1_500.0]),
            )
        ).income_tax[0]
        assert tax == pytest.approx(7_486.0, abs=0.01)


class TestFrontendFixture:
    """The frontend's tests read recorded runs, which must match the engine."""

    @staticmethod
    def recorder():
        path = Path(__file__).parents[1] / "scripts" / "record_uk_drawdown_fixture.py"
        spec = importlib.util.spec_from_file_location("record_fixture", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_recorded_runs_match_the_engine(self):
        recorder = self.recorder()
        recorded = json.loads(recorder.FIXTURE.read_text())
        assert set(recorded) == set(recorder.SCENARIOS)
        for name, run in recorder.record().items():
            saved = recorded[name]
            assert saved["inputs"] == run["inputs"], name
            fresh = run["envelope"]["outputs"]["uk_drawdown_year_result"]
            old = saved["envelope"]["outputs"]["uk_drawdown_year_result"]
            for field in sorted(set(fresh) | set(old)):
                assert fresh.get(field) == old.get(field), f"{name}: {field}"
            assert run["envelope"]["caveats"] == saved["envelope"]["caveats"], name
            # The engine's answers between the sweep's rows, for the page's
            # differential test (uk-page-10).
            assert run["probes"] == saved["probes"], f"{name}: probes"

    def test_probes_are_what_the_api_returns_at_their_draws(self):
        """A probe is the API's at_chosen_draw for a run at that draw."""
        recorder = self.recorder()
        recorded = json.loads(recorder.FIXTURE.read_text())
        for name in ("example", "savings_allowance_steps"):
            saved = recorded[name]
            probe = saved["probes"][len(saved["probes"]) // 2]
            result = run_uk_drawdown_year(
                UKDrawdownYearInput(**{**saved["inputs"], "draw_amount": probe["draw"]})
            )
            assert json.loads(result.at_chosen_draw.model_dump_json()) == probe, name
            assert probe["draw"] in {row.draw for row in result.sweep}, name
            assert probe["draw"] not in {
                row["draw"]
                for row in saved["envelope"]["outputs"]["uk_drawdown_year_result"][
                    "sweep"
                ]
            }, name
