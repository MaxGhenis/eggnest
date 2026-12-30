"""The UK limits that Eggnest puts in place of the tax engine's (issue #88).

Every expected figure is worked out by hand from the law or the announcement in
eggnest/data/uk_tax_years.yaml, and written out beside it.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest
import yaml
from policyengine_uk_compiled import Simulation

from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows
from eggnest.tax_uk import (
    _TAX_YEARS_PATH,
    LATEST_PARAMETER_YEAR,
    UKYearInputs,
    _income_tax_parameters,
    calculate_uk_tax,
)

FIGURES = yaml.safe_load(_TAX_YEARS_PATH.read_text())


def _tax(pay=0.0, *, year, region="London", pension=0.0, dividends=0.0):
    return calculate_uk_tax(
        UKYearInputs(
            age=60,
            year=year,
            state_pension=np.zeros(1),
            private_pension_income=np.array([float(pension)]),
            savings_interest=np.zeros(1),
            dividend_income=np.array([float(dividends)]),
            employment_income=np.array([float(pay)]),
            region=region,
        )
    )


class TestScotland:
    """Limits of £3,967, £16,956, £31,092, £62,430 and £125,140 in 2026/27, and
    the first two at £4,106 and £17,547 in the 2027/28 proposal."""

    @pytest.mark.parametrize(
        ("year", "pay", "income_tax"),
        [
            # £27,430 taxable: £3,967 at 19%, £12,989 at 20%, £10,474 at 21%.
            # 753.73 + 2,597.80 + 2,199.54. The old bands charged £31.75 more.
            (2026, 40_000, 5_551.07),
            # £47,430 taxable: 753.73 + 2,597.80, £14,136 at 21% is 2,968.56,
            # £16,338 at 42% is 6,861.96.
            (2026, 60_000, 13_182.05),
            # £27,430 taxable: £4,106 at 19%, £13,441 at 20%, £9,883 at 21%.
            # 780.14 + 2,688.20 + 2,075.43.
            (2027, 40_000, 5_543.77),
            # £47,430 taxable: 780.14 + 2,688.20, £13,545 at 21% is 2,844.45,
            # £16,338 at 42% is 6,861.96. The old bands charged £96.41 less.
            (2027, 60_000, 13_174.75),
            # No allowance left. 780.14 + 2,688.20 + 2,844.45, £31,338 at 42% is
            # 13,161.96, £62,710 at 45% is 28,219.50, £24,860 at 48% is 11,932.80.
            (2027, 150_000, 59_627.05),
            # Nobody has set the bands after 2027/28, so they stay there.
            (2030, 60_000, 13_174.75),
        ],
    )
    def test_income_tax_by_hand(self, year, pay, income_tax):
        result = _tax(pay, year=year, region="Scotland")
        assert result.income_tax[0] == pytest.approx(income_tax, abs=0.006)

    def test_a_pension_is_taxed_like_pay(self):
        assert _tax(pension=60_000, year=2027, region="Scotland").income_tax[
            0
        ] == pytest.approx(13_174.75, abs=0.006)

    def test_the_bands_are_only_for_scotland(self):
        # £47,430 taxable: £37,700 at 20%, £9,730 at 40%.
        for region in ("London", "Wales", "Northern Ireland"):
            assert _tax(60_000, year=2027, region=region).income_tax[
                0
            ] == pytest.approx(11_432.0, abs=0.006)


class TestFrozenLimits:
    """£12,570 and £50,270 until April 2031, for income tax by law and for
    National Insurance as announced."""

    @pytest.mark.parametrize("year", [2026, 2027, 2028, 2029, 2030])
    @pytest.mark.parametrize(
        ("pay", "income_tax", "national_insurance"),
        [
            # £27,430 at 20%, and at 8%.
            (40_000, 5_486.00, 2_194.40),
            # £37,700 at 20% and £9,730 at 40%; £37,700 at 8% and £9,730 at 2%.
            (60_000, 11_432.00, 3_210.60),
            # No allowance: £37,700 at 20%, £87,440 at 40%, £24,860 at 45%;
            # £37,700 at 8% and £99,730 at 2%.
            (150_000, 53_703.00, 5_010.60),
        ],
    )
    def test_tax_on_pay_by_hand(self, year, pay, income_tax, national_insurance):
        result = _tax(pay, year=year)
        assert result.income_tax[0] == pytest.approx(income_tax, abs=0.006)
        assert result.employee_ni[0] == pytest.approx(national_insurance, abs=0.006)

    def test_the_higher_rate_limit_is_twice_the_allowance_plus_100_000(self):
        # ITA 2007 s.10(5A), which sets it from 2028/29.
        for year in range(2026, 2031):
            params = _income_tax_parameters(year)
            assert params["uk_brackets"][2]["threshold"] == (
                2 * params["personal_allowance"] + 100_000
            )


class TestDividends:
    """10.75% and 35.75% from 2026/27: Finance Act 2026 s.4. The first £500 is
    free (ITA 2007 s.13A)."""

    @pytest.mark.parametrize(
        ("year", "pension", "income_tax"),
        [
            # £1,500 over the free £500, on top of £7,430 of pension at 20%.
            (2025, 20_000, 1_486.00 + 131.25),  # 8.75%
            (2026, 20_000, 1_486.00 + 161.25),
            (2027, 20_000, 1_486.00 + 161.25),
            # The same dividends above £50,270: £37,700 at 20%, £9,730 at 40%.
            (2025, 60_000, 11_432.00 + 506.25),  # 33.75%
            (2026, 60_000, 11_432.00 + 536.25),
            (2030, 60_000, 11_432.00 + 536.25),
        ],
    )
    def test_2_000_of_dividends_by_hand(self, year, pension, income_tax):
        result = _tax(year=year, pension=pension, dividends=2_000)
        assert result.income_tax[0] == pytest.approx(income_tax, abs=0.006)


class TestTheSimulatorUsesThem:
    """The examples in issue #88, through the simulator, on fixed run dates."""

    def _flows(self, today, **inputs):
        return list(
            iterate_uk_year_flows(
                UKSimulationInput(
                    annual_spending=0,
                    savings_rate=0,
                    n_simulations=100,
                    include_mortality=False,
                    **inputs,
                ),
                today=today,
            )
        )

    @pytest.mark.parametrize(
        ("today", "income_tax"),
        [
            (date(2026, 12, 24), 5_551.07),
            (date(2026, 12, 31), 5_551.07),
            (date(2027, 1, 1), 5_551.07),
            (date(2027, 4, 5), 5_551.07),
            (date(2027, 4, 6), 5_543.77),
        ],
    )
    def test_scotland_on_40_000(self, today, income_tax):
        (flows,) = self._flows(
            today,
            region="Scotland",
            current_age=60,
            max_age=60,
            employment_income=40_000,
        )
        assert flows.income_tax == pytest.approx(income_tax, abs=0.006)

    @pytest.mark.parametrize(
        ("pay", "national_insurance", "total"),
        # 11,432 + 3,210.60, and 5,486 + 2,194.40.
        [(60_000, 3_210.60, 14_642.60), (40_000, 2_194.40, 7_680.40)],
    )
    def test_no_thaw_in_2029_30(self, pay, national_insurance, total):
        flows = self._flows(
            date(2026, 12, 24), current_age=55, max_age=58, employment_income=pay
        )
        assert flows[3].employee_ni == pytest.approx(national_insurance, abs=0.006)
        assert flows[3].total_tax == pytest.approx(total, abs=0.006)


class TestTheDataFile:
    def _entries(self):
        for group, figures in FIGURES.items():
            for name, entries in figures.items():
                yield group, name, entries

    def test_every_figure_says_where_it_comes_from(self):
        for group, name, entries in self._entries():
            for entry in entries:
                assert set(entry) == {"from", "value", "status", "source", "url"}, name
                assert entry["status"] in ("law", "announced", "proposed", "assumed")
                assert entry["source"] and entry["url"].startswith("https://"), name
            years = [entry["from"] for entry in entries]
            assert years == sorted(set(years)), name
            # The simulator's first tax year when this was written.
            assert years[0] == 2026, (group, name)

    def test_a_figure_without_an_entry_yet_is_the_engine_s(self):
        # 2025/26, before the file starts: Scotland's own limits that year.
        assert [
            band["threshold"]
            for band in _income_tax_parameters(2025)["scottish_brackets"]
        ] == [0, 2_827, 14_921, 31_092, 62_430, 125_140]

    def test_the_engine_still_needs_these_figures(self):
        """When this fails, a new policyengine-uk-compiled has caught up on
        something: drop that entry from the file, and the docs' list."""
        params = {
            year: Simulation(year=year).get_baseline_params()
            for year in range(2026, LATEST_PARAMETER_YEAR + 1)
        }
        assert params[2026]["income_tax"]["scottish_brackets"][1]["threshold"] == 2_827
        assert params[2027]["income_tax"]["scottish_brackets"][1]["threshold"] == 2_884
        assert params[2028]["income_tax"]["personal_allowance"] == 12_815
        assert params[2028]["income_tax"]["uk_brackets"][1]["threshold"] == 38_435
        assert params[2029]["income_tax"]["dividend_basic_rate"] == 0.0875
        assert (
            params[2028]["national_insurance"]["primary_threshold_annual"],
            params[2028]["national_insurance"]["upper_earnings_limit_annual"],
        ) == (12_815, 51_250)
