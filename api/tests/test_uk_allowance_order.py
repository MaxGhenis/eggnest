"""The order in which the default UK tax engine's Personal Allowance comes off,
and the tax on the savings and dividends it leaves.

policyengine-uk-compiled sets the allowance against non-savings income, then
savings, then dividends. ITA 2007 s.25(2) sets it where it saves most tax, and
from 2027/28 s.25(3A) sets it against non-savings income first. These tests
charge every split themselves, from the 2025/26 rates and limits in the Act
(Scotland's from GOV.UK), and never through tax_uk's own arithmetic.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from policyengine_uk_compiled import Parameters, Simulation
from policyengine_uk_compiled.engine import (
    BENUNIT_DEFAULTS,
    HOUSEHOLD_DEFAULTS,
    PERSON_DEFAULTS,
)
from policyengine_uk_compiled.models import (
    IncomeTaxParams,
    LabourSupplyParams,
    NationalInsuranceParams,
)

from eggnest.tax_uk import (
    LATEST_PARAMETER_YEAR,
    UKYearInputs,
    _defaults_frame,
    _income_tax_parameters,
    calculate_uk_tax,
    split_allowance,
)

# 2025/26: ITA 2007 s.10 (UK rates and limits) and s.8 (dividends); GOV.UK,
# "Income Tax rates and allowances: current and past", for Scotland's.
UK_BANDS = [
    (0.0, 37_700.0, 0.20),
    (37_700.0, 125_140.0, 0.40),
    (125_140.0, np.inf, 0.45),
]
DIVIDEND_BANDS = [
    (0.0, 37_700.0, 0.0875),
    (37_700.0, 125_140.0, 0.3375),
    (125_140.0, np.inf, 0.3935),
]
SCOTTISH_BANDS = [
    (0.0, 2_827.0, 0.19),
    (2_827.0, 14_921.0, 0.20),
    (14_921.0, 31_092.0, 0.21),
    (31_092.0, 62_430.0, 0.42),
    (62_430.0, 125_140.0, 0.45),
    (125_140.0, np.inf, 0.48),
]
REGIONS = ["London", "Scotland"]


def _slice_tax(bottom, top, bands):
    """Tax on the slice of income from ``bottom`` to ``top``, band by band."""
    return sum(
        rate * np.maximum(np.minimum(top, upper) - np.maximum(bottom, lower), 0.0)
        for lower, upper, rate in bands
    )


def _statutory_tax(non_savings, savings, dividends, region):
    """Income tax on taxable income, stacked in that order (s.16)."""
    second = non_savings + savings
    top = second + dividends
    # s.12B: judged at the UK limits, for a Scottish taxpayer too (s.12B(8)).
    allowance = np.where(top > 125_140, 0.0, np.where(top > 37_700, 500.0, 1_000.0))
    # s.12, then s.12A: no tax up to £5,000, then on the next £1,000 or £500.
    taxed_savings_from = np.minimum(np.maximum(non_savings, 5_000) + allowance, second)
    # s.13A: no tax on the first £500 of dividends.
    taxed_dividends_from = np.minimum(second + 500, top)
    return (
        _slice_tax(
            0.0, non_savings, SCOTTISH_BANDS if region == "Scotland" else UK_BANDS
        )
        + _slice_tax(taxed_savings_from, second, UK_BANDS)
        + _slice_tax(taxed_dividends_from, top, DIVIDEND_BANDS)
    )


def _allowance(total):
    """s.35, without its rounding up to a pound, which the engine leaves out."""
    return min(max(12_570 - max(total - 100_000, 0) / 2, 0), total)


def _every_split(non_savings, savings, dividends, *, non_savings_first, steps=41):
    """Taxable incomes for an even grid of splits, ends included."""
    allowance = _allowance(non_savings + savings + dividends)
    least = max(allowance - savings - dividends, 0.0)
    most = min(allowance, non_savings)
    off_non_savings, share = np.meshgrid(
        np.linspace(most if non_savings_first else least, most, steps),
        np.linspace(0.0, 1.0, steps),
    )
    rest = allowance - off_non_savings
    low = np.maximum(rest - dividends, 0.0)
    off_savings = low + share * (np.minimum(rest, savings) - low)
    return (
        non_savings - off_non_savings,
        savings - off_savings,
        dividends - (rest - off_savings),
    )


def _split(non_savings, savings, dividends, *, year=2025, region="London"):
    return split_allowance(
        np.atleast_1d(np.asarray(non_savings, dtype=float)),
        np.atleast_1d(np.asarray(savings, dtype=float)),
        np.atleast_1d(np.asarray(dividends, dtype=float)),
        year=year,
        scottish=region == "Scotland",
    )


def _tax(
    pension=0,
    savings=0,
    dividends=0,
    employment=0,
    year=2025,
    region="London",
    age=60,
):
    pension, savings, dividends, employment = np.broadcast_arrays(
        *(
            np.atleast_1d(np.asarray(income, dtype=float))
            for income in (pension, savings, dividends, employment)
        )
    )
    return calculate_uk_tax(
        UKYearInputs(
            age=age,
            year=year,
            state_pension=np.zeros(len(pension)),
            private_pension_income=pension,
            savings_interest=savings,
            dividend_income=dividends,
            employment_income=employment,
            region=region,
        )
    )


class TestWorkedExamples:
    """Tax by hand, 2025/26."""

    @pytest.mark.parametrize("region", REGIONS)
    def test_the_example_in_issue_45(self, region):
        # £15,570 in all, £3,000 taxable. The allowance covers the £3,210 of
        # dividends and the £9,360 of pension, and the £3,000 of interest is
        # inside the £5,000 starting rate for savings: no tax. The old order
        # left £3,000 of dividends taxable, £2,500 of them at 8.75%: £218.75.
        tax = _tax(9_360, 3_000, 3_210, region=region)
        assert tax.income_tax[0] == pytest.approx(0.0, abs=0.005)
        assert tax.net_income[0] == pytest.approx(15_570.0, abs=0.005)

    @pytest.mark.parametrize(
        ("incomes", "taxable", "income_tax"),
        [
            # £42,430 taxable: £37,700 of pension at 20%, £500 of dividends
            # free, £4,230 at 33.75%.
            ((50_000, 0, 5_000), (37_700, 0, 4_730), 8_967.625),
            # £38,200 taxable: £37,700 at 20%, £500 of dividends free.
            ((49_770, 0, 1_000), (37_700, 0, 500), 7_540.0),
            # £38,430 taxable: £37,700 at 20%, £500 of interest free (s.12B:
            # some income is above £37,700), £230 at 40%.
            ((50_000, 1_000, 0), (37_700, 730, 0), 7_632.0),
            # Taper: £110,000 leaves £7,570 of allowance and £102,430 taxable.
            # It comes off the pension whole: £37,700 at 20%, £62,730 at 40%,
            # £500 of dividends free, £1,500 at 33.75%.
            ((108_000, 0, 2_000), (100_430, 0, 2_000), 33_138.25),
            # No allowance left at £125,140 or more.
            ((130_000, 0, 500), (130_000, 0, 500), 44_703.0),
            # £43,000 taxable: £37,700 of pension at 20%, £500 of interest and
            # £500 of dividends free, £4,300 at 33.75%.
            ((49_570, 1_000, 5_000), (37_700, 500, 4_800), 8_991.25),
            # A tie. £38,200 taxable: £500 of interest and £500 of dividends are
            # free, and £37,200 is taxed at 20%. £37,200 of pension with £500 of
            # interest costs the same as £32,700 with £5,000, which takes more
            # off the pension.
            ((44_770, 5_000, 1_000), (32_700, 5_000, 500), 7_440.0),
            # £47,430 taxable. The first £500 of dividends is free (s.13A), not
            # the last: £37,200 at 8.75%, £9,730 at 33.75%.
            ((0, 0, 60_000), (0, 0, 47_430), 6_538.875),
            # £5,000 at the starting rate and £500 of allowance, because some
            # interest is above £37,700 (s.12B): £32,200 at 20%, £9,730 at 40%.
            ((0, 60_000, 0), (0, 47_430, 0), 10_332.0),
        ],
    )
    def test_england(self, incomes, taxable, income_tax):
        split = np.concatenate(_split(*incomes))
        assert split == pytest.approx(taxable, abs=0.005)
        assert _tax(*incomes).income_tax[0] == pytest.approx(income_tax, abs=0.006)

    def test_scotland_has_its_own_best_order(self):
        # £50,000 of pension and £1,500 of interest, £38,930 taxable. Pension
        # over £31,092 pays 42% in Scotland, more than the 40% interest pays, so
        # the allowance comes off the pension. In England pension pays 20% up
        # to £37,700, so £270 of the allowance moves to the interest.
        assert np.concatenate(
            _split(50_000, 1_500, 0, region="Scotland")
        ) == pytest.approx([37_430, 1_500, 0])
        assert np.concatenate(_split(50_000, 1_500, 0)) == pytest.approx(
            [37_700, 1_230, 0]
        )

    def test_a_scottish_order_that_moves(self):
        # £43,200 taxable. Pension first leaves £22,500, then interest to
        # £37,200, then £6,000 of dividends, of which the £500 above £37,700
        # that bears 33.75% costs more than £500 more pension at 21%. So £500 of
        # allowance moves to the dividends and saves £168.75 - £105 = £63.75.
        incomes = (35_070, 14_700, 6_000)
        split = np.concatenate(_split(*incomes, region="Scotland"))
        assert split == pytest.approx([23_000, 14_700, 5_500], abs=0.005)
        first, moved = (
            _statutory_tax(*taxable, "Scotland")
            for taxable in ((22_500, 14_700, 6_000), split)
        )
        # 537.13 + 2,418.80 + 1,591.59 on pension, 2,840 on interest, 1,856.25
        # on dividends.
        assert first == pytest.approx(9_243.77, abs=0.005)
        assert moved == pytest.approx(9_180.02, abs=0.005)

    def test_a_scottish_order_that_stops_at_a_scottish_band(self):
        # £43,200 taxable. Pension first leaves £30,900. £192 of allowance moves
        # to the dividends, because pension costs 21% and dividends 33.75%. It
        # stops at £31,092, where pension starts to cost 42%.
        incomes = (43_470, 6_300, 6_000)
        split = np.concatenate(_split(*incomes, region="Scotland"))
        assert split == pytest.approx([31_092, 6_300, 5_808], abs=0.005)
        # 537.13 + 2,418.80 + 3,395.91 on pension, 1,160 on interest, 1,791.45
        # on dividends.
        assert _tax(*incomes, region="Scotland").income_tax[0] == pytest.approx(
            9_303.29, abs=0.006
        )

    def test_a_tapered_allowance_is_not_rounded_up(self):
        # Scotland, £40,000 of pension and £75,139.98 of dividends: £5,000.01 of
        # allowance, all off the pension. £2,827 at 19%, £12,094 at 20%, £16,171
        # at 21%, £3,907.99 at 42%, then £500 of dividends free, £2,200.01 at
        # 8.75% and £72,439.97 at 33.75%. s.35(3) would make the allowance £5,001
        # and the tax 66p less: 99p at 42%, and 99p of dividends down 25 points.
        tax = _tax(40_000, 0, 75_139.98, region="Scotland").income_tax[0]
        assert tax == pytest.approx(32_634.19, abs=0.006)

    @pytest.mark.parametrize("age", [25, 45, 60])
    def test_national_insurance_still_covers_all_the_pay(self, age):
        # £49,770 of pay and £1,000 of dividends: £500 of the allowance goes on
        # the dividends, but NI is 8% of all the pay over £12,570. The engine
        # would cut the pay of anyone under 60 if it took the missing allowance
        # for a tax rise they respond to.
        tax = _tax(0, 0, 1_000, 49_770, age=age)
        assert tax.income_tax[0] == pytest.approx(7_540.0, abs=0.005)
        assert tax.employee_ni[0] == pytest.approx(2_976.0, abs=0.005)


class TestFrom2027:
    """s.25(3A), for 2027/28 and later years."""

    @pytest.mark.parametrize("year", [2027, 2029, 2060])
    @pytest.mark.parametrize("region", REGIONS)
    def test_non_savings_income_takes_the_allowance_first(self, year, region):
        # £49,770 of pension uses the whole allowance, though in 2026/27 and
        # before the best order in England leaves £37,700 of it taxable.
        allowance = _income_tax_parameters(min(year, LATEST_PARAMETER_YEAR))[
            "personal_allowance"
        ]
        split = np.concatenate(_split(49_770, 0, 1_000, year=year, region=region))
        assert split == pytest.approx([49_770 - allowance, 0, 1_000])

    def test_2026_27_still_takes_the_least_tax(self):
        assert np.concatenate(_split(49_770, 0, 1_000, year=2026)) == pytest.approx(
            [37_700, 0, 500]
        )

    def test_savings_against_dividends_stays_open(self):
        # The pension takes £9,360 of the allowance first, and the £3,210 left
        # goes on the dividends, because the interest is untaxed anyway.
        assert _tax(9_360, 3_000, 3_210, year=2027).income_tax[0] == pytest.approx(
            0.0, abs=0.005
        )


class TestLimitsOfLaterYears:
    """Tax by hand at the Act's limits after 2027/28. Finance Act 2026 s.10 holds
    the allowance at £12,570 and the basic rate limit at £37,700 through 2030/31,
    so ITA 2007 s.10(5A) holds the higher rate limit at £125,140, and tax_uk keeps
    the 2030/31 limits after that. Dividends bear 10.75%, 35.75% and 39.35% from
    2026/27 (Finance Act 2026 s.4). Interest bears the engine's rates, which are
    not the Act's from 2027/28 (Finance Act 2026 s.5)."""

    @pytest.mark.parametrize("year", [2028, 2029, 2030])
    def test_the_limits_used_here(self, year):
        params = _income_tax_parameters(year)
        assert params["personal_allowance"] == 12_570
        assert [band["threshold"] for band in params["uk_brackets"]] == [
            0,
            37_700,
            125_140,
        ]

    def test_dividends_in_2028_29(self):
        # £47,430 taxable, £500 free: £37,200 at 10.75% and £9,730 at 35.75%.
        tax = _tax(0, 0, 60_000, year=2028).income_tax[0]
        assert tax == pytest.approx(7_477.475, abs=0.006)

    @pytest.mark.parametrize("year", [2029, 2060])
    @pytest.mark.parametrize(
        ("incomes", "region", "income_tax"),
        [
            # £47,430 taxable, £500 free: £37,200 at 10.75%, £9,730 at 35.75%.
            ((0, 0, 60_000), "London", 7_477.475),
            # £47,430 taxable, £5,500 free: £32,200 at 20%, £9,730 at 40%.
            ((0, 60_000, 0), "London", 10_332.00),
            # No allowance. £500 free, £37,200 at 10.75%, £87,440 at 35.75%,
            # £24,860 at 39.35%.
            ((0, 0, 150_000), "London", 45_041.21),
            # No allowance of either kind. £5,000 free, £32,700 at 20%, £87,440
            # at 40%, £24,860 at 45%.
            ((0, 150_000, 0), "London", 52_703.00),
            # £47,430 of pension: £37,700 at 20%, £9,730 at 40%. £500 of
            # dividends free, £500 at 35.75%.
            ((60_000, 0, 1_000), "London", 11_610.75),
            # £27,430 of pension at 20%. £500 of dividends free, £9,770 at
            # 10.75%, £9,730 at 35.75%.
            ((40_000, 0, 20_000), "London", 10_014.75),
            # The same dividends, over £4,106 of pension at 19%, £13,441 at 20%
            # and £9,883 at 21%.
            ((40_000, 0, 20_000), "Scotland", 10_072.52),
            # £37,200 taxable, all below £37,700, so £6,000 of interest is free.
            # The allowance takes the other £4,000 and £8,570 of dividends,
            # which leaves £500 free and £30,700 at 10.75%.
            ((0, 10_000, 39_770), "London", 3_300.25),
        ],
    )
    def test_from_2029_30(self, incomes, region, income_tax, year):
        tax = _tax(*incomes, year=year, region=region).income_tax[0]
        assert tax == pytest.approx(income_tax, abs=0.006)


incomes = st.one_of(
    st.just(0.0),
    st.integers(0, 2_000_00).map(lambda pence: pence / 100),
    st.integers(0, 60_000_00).map(lambda pence: pence / 100),
    st.integers(0, 160_000_00).map(lambda pence: pence / 100),
)


class TestEverySplit:
    @settings(max_examples=400, deadline=None)
    @given(incomes, incomes, incomes, st.sampled_from(REGIONS), st.booleans())
    def test_no_split_gives_less_tax(self, pension, savings, dividends, region, fixed):
        """The split takes off exactly the allowance, from income that is
        there, and no other split the law allows bears less tax. None that bears
        the same takes more off the pension."""
        parts = (pension, savings, dividends)
        # The engine has the same allowance and UK limits for 2027/28, when the
        # order for non-savings income is fixed, so Scotland's bands don't matter.
        year = 2027 if fixed else 2025
        split = [part[0] for part in _split(*parts, year=year, region=region)]
        for income, taxable in zip(parts, split, strict=True):
            assert -1e-6 <= taxable <= income + 1e-6
        total = sum(parts)
        assert total - sum(split) == pytest.approx(_allowance(total), abs=1e-6)
        if year == 2027:
            taken = min(_allowance(total), pension)
            assert split[0] == pytest.approx(pension - taken, abs=1e-6)
        others = _every_split(*parts, non_savings_first=year == 2027)
        taxes = _statutory_tax(*others, region)
        tax = _statutory_tax(*split, region)
        assert tax <= np.min(taxes) + 1e-4
        assert np.all(others[0][taxes <= tax + 1e-7] >= split[0] - 1e-3)

    @pytest.mark.parametrize("region", REGIONS)
    def test_where_incomes_straddle_a_limit(self, region):
        """The same on 1,500 households near the limits, with a finer grid."""
        rng = np.random.default_rng(45)
        total = rng.choice([12_570, 17_570, 50_270, 55_000, 100_000, 125_140], 1_500)
        total = np.maximum(total + rng.normal(0, 2_500, 1_500), 100)
        shares = rng.dirichlet([0.6, 0.6, 0.6], 1_500).T
        households = np.round(total * shares, 2)
        splits = np.array(_split(*households, region=region))
        for household, split in zip(households.T, splits.T, strict=True):
            others = _every_split(*household, non_savings_first=False, steps=81)
            least = np.min(_statutory_tax(*others, region))
            assert _statutory_tax(*split, region) <= least + 1e-4
        # And the tax charged is the tax on that split, to the penny.
        pension, savings, dividends = households
        assert _tax(
            pension, savings, dividends, region=region
        ).income_tax == pytest.approx(_statutory_tax(*splits, region), abs=0.011)


class TestTaxRisesSmoothly:
    """The simulator sizes a SIPP draw on the footing that tax rises without
    jumps. With dividends but no interest the law has none, and in these cases
    £10 more pension costs at most 40% of it, or Scotland's 45%, half as much
    again where the allowance tapers. More dividends than these can cost more,
    because a pension pushes them into a higher band. (Interest does bring
    jumps: s.12B's allowance falls by £500 at each limit.)"""

    @pytest.mark.parametrize("year", [2025, 2026, 2027])
    @pytest.mark.parametrize("dividends", [0, 400, 1_000, 5_000, 30_000])
    @pytest.mark.parametrize(("region", "rate"), [("London", 0.4), ("Scotland", 0.45)])
    def test_no_jumps_as_a_pension_rises(self, region, rate, dividends, year):
        pension = np.arange(0.0, 160_000.0, 10.0)
        tax = _tax(pension, 0, dividends, year=year, region=region).income_tax
        rises = np.diff(tax)
        assert rises.min() >= -0.011
        assert rises.max() <= 10 * rate * 1.5 + 0.011


def _the_law(year):
    """The limits and dividend rates for a year as a change to the engine's own,
    from data/uk_tax_years.yaml's sources. The engine has 2025/26 right."""
    if year == 2025:
        return None

    def bands(rates, limits):
        return [
            {"rate": rate, "threshold": start}
            for rate, start in zip(rates, [0, *limits], strict=True)
        ]

    return Parameters(
        income_tax=IncomeTaxParams(
            personal_allowance=12_570,
            uk_brackets=bands([0.20, 0.40, 0.45], [37_700, 125_140]),
            scottish_brackets=bands(
                [0.19, 0.20, 0.21, 0.42, 0.45, 0.48],
                [4_106, 17_547, 31_092, 62_430, 125_140],
            ),
            dividend_basic_rate=0.1075,
            dividend_higher_rate=0.3575,
        ),
        national_insurance=NationalInsuranceParams(
            primary_threshold_annual=12_570, upper_earnings_limit_annual=50_270
        ),
        labour_supply=LabourSupplyParams(enabled=False),
    )


class TestTheEngineIsUnchangedOtherwise:
    @pytest.mark.parametrize("region", REGIONS)
    @pytest.mark.parametrize("year", [2025, 2027, 2029])
    @pytest.mark.parametrize("age", [40, 60])
    def test_one_kind_of_income_is_taxed_as_before(self, age, year, region):
        """With one kind of income there is one order, so taking the allowance
        off first must charge what the engine charges with its own allowance, at
        the same limits and rates. Savings and dividends stop at £50,270, where the engine
        leaves the Act."""
        amounts = [0, 8_000, 12_570, 13_100.55, 30_000, 60_000, 104_321, 119_000, 2e5]
        rows = np.kron(np.eye(4), np.array(amounts)[:, None])
        rows[:, 1:3] = np.minimum(rows[:, 1:3], 50_270)
        ours = _tax(*rows.T, year=year, region=region, age=age)
        ids = np.arange(len(rows))
        persons = _defaults_frame(PERSON_DEFAULTS, len(rows))
        persons.update(
            person_id=ids, benunit_id=ids, household_id=ids, age=age + 0 * ids
        )
        for column, values in zip(
            (
                "private_pension_income",
                "savings_interest",
                "dividend_income",
                "employment_income",
            ),
            rows.T,
            strict=True,
        ):
            persons[column] = values
        benunits = _defaults_frame(BENUNIT_DEFAULTS, len(rows))
        benunits.update(benunit_id=ids, household_id=ids, person_ids=ids.astype(str))
        households = _defaults_frame(HOUSEHOLD_DEFAULTS, len(rows))
        households.update(
            household_id=ids,
            benunit_ids=ids.astype(str),
            person_ids=ids.astype(str),
            region=np.full(len(rows), region),
        )
        engine = Simulation(
            year=year,
            persons=pd.DataFrame(persons),
            benunits=pd.DataFrame(benunits),
            households=pd.DataFrame(households),
        ).run_microdata(policy=_the_law(year))
        person = engine.persons.sort_values("person_id")
        # A penny either way: the engine rounds, and the halves can differ.
        assert ours.income_tax == pytest.approx(
            person["reform_income_tax"].to_numpy(), abs=0.011
        )
        assert np.array_equal(ours.employee_ni, person["reform_employee_ni"])
