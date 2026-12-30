"""Tests for the experimental Axiom UK tax and benefits backend.

These need the Axiom rules engine and a rulespec-uk checkout
(EGGNEST_AXIOM_ENGINE_BIN / EGGNEST_RULESPEC_UK_ROOT). Locally they skip
when those are absent; CI installs the pinned engine and sets
EGGNEST_REQUIRE_AXIOM=1, which turns a missing engine into a failure
instead of a silent skip. Engine-free wiring tests live in
test_axiom_uk_wiring.py.
"""

import os
from datetime import date

import numpy as np
import pytest

from eggnest import axiom_uk
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

REQUIRED = os.environ.get("EGGNEST_REQUIRE_AXIOM") == "1"

pytestmark = pytest.mark.skipif(
    not REQUIRED and not axiom_uk.available(),
    reason="Axiom rules engine not configured",
)


def test_engine_is_available():
    """Fails (rather than skipping the module) when CI requires the engine
    but it is missing or incompatible."""
    assert axiom_uk.available()


def _inputs(**overrides) -> UKYearInputs:
    base = {
        "age": 60,
        "year": 2025,
        "state_pension": np.zeros(1),
        "private_pension_income": np.zeros(1),
        "savings_interest": np.zeros(1),
        "dividend_income": np.zeros(1),
        "employment_income": np.zeros(1),
    }
    base.update(overrides)
    return UKYearInputs(**base)


class TestStatutoryExactness:
    """Hand-computed ITA 2007 / SSCBA 1992 results, to the pound."""

    def test_basic_rate_pension_income(self):
        # 31,502 income - 12,570 PA = 18,932 at 20% = 3,786.40
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                age=70,
                state_pension=np.array([11_502.0]),
                private_pension_income=np.array([20_000.0]),
            )
        )
        assert result.total_tax[0] == pytest.approx(3_786.40, abs=0.01)

    def test_higher_rate_pension_income(self):
        # 71,502 - 12,570 = 58,932: 37,700@20% + 21,232@40% = 16,032.80
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                age=70,
                state_pension=np.array([11_502.0]),
                private_pension_income=np.array([60_000.0]),
            )
        )
        assert result.total_tax[0] == pytest.approx(16_032.80, abs=0.01)

    def test_personal_allowance_taper(self):
        # 110,000 income: PA = 12,570 - (110,000-100,000)/2 = 7,570.
        # Taxable 102,430: 37,700@20% + 64,730@40% = 33,432.
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, private_pension_income=np.array([110_000.0]))
        )
        assert result.total_tax[0] == pytest.approx(33_432.0, abs=0.01)

    def test_employment_income_with_ni_under_pension_age(self):
        # IT: (40,000-12,570)@20% = 5,486.
        # NI: (40,000/52 - 241.73)@8% * 52 = (769.23-241.73)*0.08*52 = 2,194.40
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=45, employment_income=np.array([40_000.0]))
        )
        assert result.total_tax[0] == pytest.approx(5_486.0 + 2_194.40, abs=0.5)

    def test_no_employee_ni_over_pension_age(self):
        # SSCBA 1992 s.6(3): no primary contributions over pensionable age.
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=70, employment_income=np.array([40_000.0]))
        )
        assert result.total_tax[0] == pytest.approx(5_486.0, abs=0.01)

    def test_dividends_stack_above_other_income(self):
        # 55,000 - PA = 42,430 taxable. The least tax (ITA 2007 s.25(2)) keeps
        # non-savings income up to the 37,700 basic rate limit, so 270 of the
        # allowance comes off dividends and the other 4,730 sit in the higher
        # band: 500 at the s.13A nil rate, then 4,230 @33.75%.
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                age=60,
                private_pension_income=np.array([50_000.0]),
                dividend_income=np.array([5_000.0]),
            )
        )
        expected_it = 37_700 * 0.20
        expected_div = 4_230 * 0.3375
        assert result.total_tax[0] == pytest.approx(
            expected_it + expected_div, abs=0.01
        )

    def test_dividend_only_income_with_pa_spill(self):
        # With no other income, all the allowance comes off dividends.
        # 20,000 dividends - 12,570 PA = 7,430 taxable: 500 at the s.13A nil
        # rate, then 6,930 at 8.75% = 606.375.
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, dividend_income=np.array([20_000.0]))
        )
        assert result.total_tax[0] == pytest.approx(606.38, abs=0.01)

    def test_savings_starting_rate_and_allowance(self):
        # ITA 2007 ss.12-12B (encoded in rulespec-uk): taxable savings 7,430
        # = 5,000 at the starting rate (0%) + 1,000 personal savings
        # allowance (0%) + 1,430 at 20% = 286.
        result = axiom_uk.calculate_uk_tax_axiom(
            _inputs(age=60, savings_interest=np.array([20_000.0]))
        )
        assert result.total_tax[0] == pytest.approx(286.0, abs=0.01)


def _income_tax_rate_bands(amount, basic, higher, additional):
    """Tax on ``amount`` stacked from nothing at s.10's limits for 2026/27."""
    return (
        basic * np.minimum(amount, 37_700.0)
        + higher * np.clip(amount - 37_700.0, 0.0, 87_440.0)
        + additional * np.maximum(amount - 125_140.0, 0.0)
    )


def _taxable_total(total):
    """Income less the Personal Allowance, which falls £1 for every £2 over
    £100,000, rounded up to the pound (ITA 2007 s.35(2)-(3))."""
    over = np.maximum(np.round(total * 100) - 10_000_000, 0) // 200
    return total - np.minimum(np.maximum(12_570 - over, 0), total)


def _tax_by_hand(first, second, taxable, dividend_rates):
    """2026/27 income tax when non-savings income is taxable up to ``first``,
    savings up to ``second`` and dividends up to ``taxable`` (ITA 2007 ss.10,
    12, 12B, 13A and 16), written apart from the engine."""

    def main(amount):
        return _income_tax_rate_bands(amount, 0.20, 0.40, 0.45)

    def dividend(amount):
        return _income_tax_rate_bands(amount, *dividend_rates)

    allowance = np.where(
        taxable > 125_140, 0.0, np.where(taxable > 37_700, 500.0, 1_000.0)
    )
    untaxed_savings = np.minimum(np.maximum(first, 5_000.0) + allowance, second)
    untaxed_dividends = np.minimum(second + 500.0, taxable)
    return (
        main(first)
        + (main(second) - main(untaxed_savings))
        + (dividend(taxable) - dividend(untaxed_dividends))
    )


RATES_2026 = (0.1075, 0.3575, 0.3935)  # dividends, Finance Act 2026 s.4
RATES_2025 = (0.0875, 0.3375, 0.3935)


def _least_tax_by_hand(non_savings, savings, dividends, rates=RATES_2026, steps=9):
    """The least tax any split of the allowance gives, for each household.

    Between the lines where a term of _tax_by_hand changes slope, the tax is
    linear in ``first`` and ``second``, so its least lies where two of those
    lines, or the limits on what can be taxable, cross. This charges every such
    crossing, and an even grid of splits, which would show a line left out."""
    taxable = _taxable_total(non_savings + savings + dividends)
    allowance = np.where(
        taxable > 125_140, 0.0, np.where(taxable > 37_700, 500.0, 1_000.0)
    )
    zero = np.zeros_like(taxable)
    low = np.maximum(taxable - savings - dividends, 0.0)
    high = np.minimum(non_savings, taxable)
    firsts = [low, high, zero + 5_000.0]
    seconds = [taxable - dividends, taxable, taxable - 500.0, 5_000.0 + allowance]
    for limit in (37_700.0, 125_140.0):
        firsts += [zero + limit, limit - allowance]
        seconds += [zero + limit, zero + limit - 500.0]
    apart = [zero, savings, allowance]
    points = [(first, second) for first in firsts for second in seconds]
    points += [(first, first + gap) for first in firsts for gap in apart]
    points += [(second - gap, second) for second in seconds for gap in apart]
    for across in np.linspace(0.0, 1.0, steps):
        first = low + across * (high - low)
        least = np.maximum(first, taxable - dividends)
        most = np.minimum(first + savings, taxable)
        points += [
            (first, least + up * (most - least)) for up in np.linspace(0.0, 1.0, steps)
        ]
    best = zero + np.inf
    for first, second in points:
        allowed = (
            (first >= low - 1e-9)
            & (first <= high + 1e-9)
            & (second >= np.maximum(first, taxable - dividends) - 1e-9)
            & (second <= np.minimum(first + savings, taxable) + 1e-9)
        )
        tax = _tax_by_hand(first, second, taxable, rates)
        best = np.where(allowed, np.minimum(best, tax), best)
    return best


def _random_households(seed: int, n: int):
    """Non-savings, savings and dividend income, most with a total near the
    allowance, the £37,700 limit, or the taper, where the order matters."""
    rng = np.random.default_rng(seed)

    def near(*places):
        middle, spread = np.array(places)[rng.integers(0, len(places), n)].T
        return np.round(np.maximum(middle + spread * rng.normal(size=n), 0.0), 2)

    smaller = [(0, 0), (500, 300), (1_000, 800), (6_000, 3_000), (20_000, 20_000)]
    savings, dividends = (near(*smaller, (60_000, 30_000)) for _ in range(2))
    totals = [(12_570, 3_000), (50_270, 800), (50_770, 1_500), (50_270, 8_000)]
    total = near(*totals, (100_000, 6_000), (112_000, 12_000), (80_000, 20_000))
    alone = near((9_360, 3_000), (30_000, 20_000))
    rest = np.round(np.maximum(total - savings - dividends, 0.0), 2)
    return np.where(rng.random(n) < 0.85, rest, alone), savings, dividends


class TestAllowanceOrder:
    """ITA 2007 s.25(2): the Personal Allowance comes off income in the order
    that gives the least income tax (s.25(3A), non-savings income first, starts
    in 2027/28). Round 2 U1: it always came off non-savings income, then
    savings, then dividends, which charged £645 too much at the worst found."""

    @staticmethod
    def tax(non_savings, savings, dividends, year=2026):
        return axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                age=67,
                year=year,
                private_pension_income=np.array(non_savings, dtype=float),
                savings_interest=np.array(savings, dtype=float),
                dividend_income=np.array(dividends, dtype=float),
                state_pension=np.zeros(len(non_savings)),
                employment_income=np.zeros(len(non_savings)),
            )
        )

    @pytest.mark.parametrize(
        ("incomes", "income_tax"),
        [
            # £3,000 taxable. The allowance covers all £3,210 of dividends and
            # £9,360 of the rest, leaving £3,000 of interest at the 0%
            # starting rate. Non-savings income first left £2,500 of dividends
            # at 10.75%: £268.75.
            ((9_360, 3_000, 3_210), 0.0),
            # £38,200 taxable: £37,700 of pension at 20%, £500 of dividends nil.
            ((49_770, 0, 1_000), 7_540.0),
            # £38,700 taxable: £37,700 at 20%, £500 nil, £500 at 35.75%.
            ((50_270, 0, 1_000), 7_718.75),
            # £38,430 taxable, £730 of it interest: £500 nil, £230 at 40%.
            ((50_000, 1_000, 0), 7_632.0),
            # £38,200 taxable: £37,700 at 20%, £500 of interest nil.
            ((49_270, 1_500, 0), 7_540.0),
        ],
    )
    def test_the_least_tax_by_hand(self, incomes, income_tax):
        tax = self.tax(*([income] for income in incomes)).income_tax[0]
        assert tax == pytest.approx(income_tax, abs=0.005)

    def test_the_largest_overcharge_found(self):
        # £31,834.51 taxable. £6,000 of interest is nil (the £5,000 starting
        # rate and the £1,000 allowance), £500 of dividends too, and £25,334.51
        # of dividends pays 10.75%: £2,723.46. The interest came first, so none
        # of it was taxable and £31,334.51 of dividends paid £3,368.46.
        tax = self.tax([0.0], [6_793.66], [37_610.85]).income_tax[0]
        assert tax == pytest.approx(2_723.46, abs=0.005)

    def test_where_ways_tie_non_savings_income_takes_the_allowance(self):
        # £12,000 of pension and £100,000 of interest leave £6,570 of
        # allowance. Any order gives the same tax, so the pension takes it all
        # and £5,430 of it pays 20%, which Pension Credit takes off it.
        tax = self.tax([12_000.0], [100_000.0], [0.0])
        assert tax.non_savings_income_tax[0] == pytest.approx(1_086.0, abs=0.005)

    def test_no_split_gives_less_tax(self):
        """The engine's tax equals the least by hand, over every split."""
        households = _random_households(25, 1_500)
        assert self.tax(*households).income_tax == pytest.approx(
            _least_tax_by_hand(*households), abs=0.005
        )

    @pytest.mark.parametrize("rates", [RATES_2026, RATES_2025])
    def test_the_four_ways_always_hold_the_least(self, rates):
        """The same without the engine, so on 100,000 households."""
        incomes = _random_households(3, 100_000)
        taxable = _taxable_total(sum(incomes))
        allowance = np.where(
            taxable > 125_140, 0.0, np.where(taxable > 37_700, 500.0, 1_000.0)
        )
        ways = axiom_uk.allowance_splits(
            *incomes,
            taxable,
            allowance,
            basic_rate_limit=37_700.0,
            starting_rate_limit=5_000.0,
            dividend_nil_rate=500.0,
            non_savings_first=False,
        )
        for income, *parts in zip(incomes, *ways, strict=True):
            assert all(
                np.all((part > -1e-6) & (part < income + 1e-6)) for part in parts
            )
        charged = [
            _tax_by_hand(first, first + second, taxable, rates)
            for first, second, _ in ways
        ]
        least = _least_tax_by_hand(*incomes, rates, steps=3)
        assert np.max(np.abs(np.min(charged, axis=0) - least)) < 1e-6
        # Each of the four is needed: without any one, some tax is too high.
        for left_out in range(4):
            others = np.min(np.delete(charged, left_out, axis=0), axis=0)
            assert np.max(others - least) > 1.0

    def test_from_2027_28_non_savings_income_goes_first(self):
        # s.25(3A). £49,770 of pension takes the whole allowance, so £37,200
        # pays 20% and £1,000 of dividends £500 nil and £500 at 35.75%:
        # £7,618.75, not £7,540. Savings against dividends stays open: of
        # £9,360, £3,000 and £3,210, the dividends still pay nothing.
        tax = self.tax([49_770.0, 9_360.0], [0.0, 3_000.0], [1_000.0, 3_210.0], 2027)
        assert tax.income_tax == pytest.approx([7_618.75, 0.0], abs=0.005)


class TestDefaultEngineAllowanceOrder:
    """The two backends charge the same income tax. Each finds its split of the
    allowance its own way. In 2026/27 and later policyengine-uk-compiled's
    dividend rates are behind the Act's, so only 2025/26 has the same rates in
    both."""

    def test_the_two_backends_agree_to_the_penny(self):
        non_savings, savings, dividends = _random_households(45, 1_500)
        # Totals of an even number of pounds, so a tapered allowance is whole
        # pounds: policyengine-uk-compiled leaves out s.35(3)'s rounding up.
        non_savings += -(non_savings + savings + dividends) % 2
        incomes = (non_savings, savings, dividends)
        default = calculate_uk_tax(
            _inputs(
                age=67,
                state_pension=np.zeros(1_500),
                private_pension_income=non_savings,
                savings_interest=savings,
                dividend_income=dividends,
                employment_income=np.zeros(1_500),
            )
        )
        axiom = TestAllowanceOrder.tax(*incomes, year=2025)
        assert default.income_tax == pytest.approx(axiom.income_tax, abs=0.011)

    def test_the_rounding_of_a_tapered_allowance_is_worth_64p_here(self):
        # £8,000 of pension, £25,000 of interest and £82,139.98 of dividends leave
        # £5,000.01 of allowance, which s.35(3) makes £5,001. All of it comes off
        # the pension. Each £1 saves 20p there, moves £1 of interest under the
        # £5,500 that is free (20p), and £1 of dividends from 33.75% to 8.75%.
        inputs = _inputs(
            private_pension_income=np.array([8_000.0]),
            savings_interest=np.array([25_000.0]),
            dividend_income=np.array([82_139.98]),
        )
        # £2,999 at 20%, £22,499 at 20%, £9,201 at 8.75%, £72,438.98 at 33.75%.
        axiom = axiom_uk.calculate_uk_tax_axiom(inputs).income_tax[0]
        assert axiom == pytest.approx(30_352.84, abs=0.011)
        # £2,999.99, £22,499.99, £9,200.01 and £72,439.97 at the same rates.
        default = calculate_uk_tax(inputs).income_tax[0]
        assert default == pytest.approx(30_353.49, abs=0.011)

    def test_the_example_in_issue_45(self):
        inputs = _inputs(
            private_pension_income=np.array([9_360.0]),
            savings_interest=np.array([3_000.0]),
            dividend_income=np.array([3_210.0]),
        )
        assert axiom_uk.calculate_uk_tax_axiom(inputs).income_tax[0] == 0.0
        assert calculate_uk_tax(inputs).income_tax[0] == 0.0


class TestPolicyEngineAgreement:
    """Both backends agree under pension age, with savings and dividends too."""

    @pytest.mark.parametrize(
        "employment,pension,savings,dividends",
        [
            (0.0, 20_000.0, 0.0, 0.0),
            (0.0, 60_000.0, 0.0, 0.0),
            (30_000.0, 0.0, 0.0, 0.0),
            (60_000.0, 0.0, 0.0, 0.0),
            # Savings allowances (ITA ss.12-12B) agree across engines.
            (0.0, 30_000.0, 2_000.0, 0.0),
            (0.0, 60_000.0, 2_000.0, 0.0),
            (0.0, 20_000.0, 20_000.0, 0.0),
            # The dividend nil rate, inside a band and across a band's edge.
            (0.0, 15_000.0, 0.0, 5_000.0),
            (0.0, 0.0, 0.0, 20_000.0),
            (0.0, 110_000.0, 0.0, 5_000.0),
            (0.0, 0.0, 0.0, 60_000.0),
            (0.0, 45_000.0, 2_000.0, 5_000.0),
            (0.0, 121_502.0, 2_000.0, 5_000.0),
        ],
    )
    def test_under_spa_agreement(self, employment, pension, savings, dividends):
        inputs = _inputs(
            age=60,
            employment_income=np.array([employment]),
            private_pension_income=np.array([pension]),
            savings_interest=np.array([savings]),
            dividend_income=np.array([dividends]),
        )
        axiom = axiom_uk.calculate_uk_tax_axiom(inputs).total_tax[0]
        pe = calculate_uk_tax(inputs).total_tax[0]
        assert axiom == pytest.approx(pe, abs=1.0)


class TestPensionCreditScreen:
    """SPC Act 2002 s.2 with SI 2002/1792 regs 6 and 15(6), via the engine."""

    def _screen(self, weekly_income, capital):
        return axiom_uk.pension_credit_screen(
            year=2026,
            weekly_income=np.array(weekly_income, dtype=float),
            capital=np.array(capital, dtype=float),
        )

    def test_guarantee_credit_tops_up_to_minimum(self):
        screen = self._screen([100.0], [0.0])
        weekly = screen["weekly_minimum_guarantee"]
        assert weekly == pytest.approx(238.0)  # reg 6, single claimant
        assert screen["annual_amount"][0] == pytest.approx(
            (weekly - 100.0) * 52, abs=0.01
        )

    def test_no_credit_above_minimum_guarantee(self):
        assert self._screen([300.0], [0.0])["annual_amount"][0] == 0.0

    def test_capital_is_deemed_to_yield_income(self):
        """reg 15(6): £1 a week for each £500, or part, above £10,000."""
        screen = self._screen([0.0] * 6, [0, 10_000, 10_000.01, 10_501, 25_000, 1e6])
        assert list(screen["weekly_deemed_income"]) == [0, 0, 1, 2, 30, 1_980]
        weekly = screen["weekly_minimum_guarantee"]
        expected = [max(weekly - tariff, 0) * 52 for tariff in [0, 0, 1, 2, 30, 1_980]]
        assert screen["annual_amount"] == pytest.approx(expected, abs=0.01)

    def test_large_savings_rule_out_credit(self):
        """A retiree on a small State Pension but with £200,000 in an ISA is
        deemed to have £380 a week, above the minimum guarantee."""
        screen = self._screen([150.0, 150.0], [0.0, 200_000.0])
        assert screen["annual_amount"][0] > 0
        assert screen["annual_amount"][1] == 0.0

    def test_citations_point_at_legislation(self):
        urls = {citation.url for citation in self._screen([0.0], [20_000])["citations"]}
        assert any("legislation.gov.uk/ukpga/2002/16" in url for url in urls)
        assert any(
            "legislation.gov.uk/uksi/2002/1792/regulation/6" in url for url in urls
        )
        assert any(
            "legislation.gov.uk/uksi/2002/1792/regulation/15" in url for url in urls
        )

    def test_simulation_screens_a_modest_retiree(self):
        from eggnest.models_uk import UKSimulationInput
        from eggnest.simulation_uk import run_uk_simulation

        result = run_uk_simulation(
            UKSimulationInput(
                current_age=67,
                max_age=75,
                isa_balance=5_000,
                sipp_balance=0,
                gia_balance=0,
                annual_spending=9_000,
                state_pension_annual=6_000,  # partial NI record
                # Prices that never fall, so the pension and the guarantee keep
                # their value in today's money.
                return_source="gaussian",
                inflation_rate=0.03,
                n_simulations=100,
                random_seed=11,
                include_mortality=False,
            ),
            today=date(2026, 12, 24),
        )
        screen = result.pension_credit
        assert screen is not None
        assert screen.status == "screened"
        assert screen.weekly_minimum_guarantee == pytest.approx(238.0)
        # £6,000 of State Pension is £115 a week, well under £238, and £5,000
        # of savings is under the £10,000 threshold: every year is indicated.
        assert screen.share_of_paths_indicated == 1.0
        assert all(share == 1.0 for share in screen.share_indicated_by_age)
        assert screen.ages == list(range(67, 76))
        assert screen.median_annual_amount_by_age[-1] == pytest.approx(
            (238.0 - 6_000 / 52) * 52, abs=1.0
        )
        assert any(
            citation.url.startswith("https://www.legislation.gov.uk")
            for citation in screen.citations
        )

    @pytest.mark.parametrize("today", [date(2026, 12, 24), date(2027, 1, 1)])
    def test_an_untouched_pot_can_rule_out_credit(self, today):
        """Issue #86's example. At 70 and a 5.25% gilt yield, GAD Table 1 gives £85
        per £1,000, so a £200,000 pot counts as £17,000 a year (SI 2002/1792 reg
        18(2)-(3)). With £10,000 of State Pension that is far over the guarantee of
        £12,376. The screen used to indicate credit on every path."""
        from eggnest.models_uk import UKSimulationInput
        from eggnest.simulation_uk import run_uk_simulation

        screen = run_uk_simulation(
            UKSimulationInput(
                current_age=70,
                max_age=71,
                isa_balance=20_000,
                sipp_balance=200_000,
                gia_balance=0,
                annual_spending=15_000,
                state_pension_annual=10_000,
                include_mortality=False,
                return_source="gaussian",
                expected_return=0,
                return_volatility=0,
                dividend_yield=0,
                inflation_rate=0,
                n_simulations=100,
            ),
            today=today,
        ).pension_credit
        assert screen.status == "screened"
        assert screen.ages == [70, 71]
        assert screen.share_of_paths_indicated == 0.0
        assert screen.median_annual_amount == 0.0
        assert any("reg 18" in citation.id for citation in screen.citations)
        assert any("GAD" in citation.id for citation in screen.citations)

    def test_simulation_reports_under_qualifying_age(self):
        from eggnest.models_uk import UKSimulationInput
        from eggnest.simulation_uk import run_uk_simulation

        result = run_uk_simulation(
            UKSimulationInput(
                current_age=40,
                max_age=60,
                isa_balance=0,
                sipp_balance=0,
                annual_spending=0,
                state_pension_annual=0,
                n_simulations=100,
                random_seed=1,
                include_mortality=False,
            )
        )
        screen = result.pension_credit
        assert screen is not None
        assert screen.status == "under_qualifying_age"
        assert (screen.qualifying_age_years, screen.qualifying_age_months) == (68, 0)
        assert screen.weekly_minimum_guarantee is None
        assert screen.ages == []


class TestEngineCitations:
    def test_citations_available_for_tax_rules(self):
        citations = axiom_uk.tax_citations(2025)
        urls = {citation.url for citation in citations}
        assert any("ukpga/2007/3/section/35" in url for url in urls)
        assert len(citations) >= 5


class TestStatePensionAgeInTax:
    """SSCBA 1992 s.6(3) through the Axiom backend: employee NI stops on
    earnings paid after State Pension age."""

    def _ni(self, **overrides):
        inputs = _inputs(year=2026, employment_income=np.array([30_000.0]), **overrides)
        return axiom_uk.calculate_uk_tax_axiom(inputs).employee_ni[0]

    def test_birth_date_decides_and_the_crossing_year_is_pro_rata(self):
        from datetime import date

        from eggnest.tax_uk import share_of_year_over_state_pension_age

        full = self._ni(age=40)
        assert full > 0
        # Born 6 Oct 1960: State Pension age 66y7m, reached 6 May 2027,
        # part-way through the year from the 66th birthday.
        birth = date(1960, 10, 6)
        crossing = _inputs(
            age=66,
            year=2026,
            employment_income=np.array([30_000.0]),
            birth_date=birth,
        )
        share = share_of_year_over_state_pension_age(crossing)
        assert 0 < share < 1
        assert self._ni(age=66, birth_date=birth) == pytest.approx(
            full * (1 - share), abs=0.01
        )
        # Without the birth date the tax-year assumption gives a different
        # (66y1m) State Pension age, so the supplied date must be used.
        assert self._ni(age=66) != pytest.approx(full * (1 - share), abs=1.0)
        assert self._ni(age=70, birth_date=date(1956, 1, 1)) == 0.0

    def test_both_backends_agree_across_state_pension_age(self):
        from datetime import date

        for age, birth in [(40, None), (66, date(1960, 10, 6)), (70, None)]:
            inputs = _inputs(
                age=age,
                year=2026,
                employment_income=np.array([30_000.0]),
                birth_date=birth,
            )
            assert axiom_uk.calculate_uk_tax_axiom(inputs).employee_ni[
                0
            ] == pytest.approx(calculate_uk_tax(inputs).employee_ni[0], abs=0.01)


def test_full_new_state_pension_alone_gets_no_guarantee_credit():
    """£241.30 a week (2026/27) is above the £238 minimum guarantee."""
    screen = axiom_uk.pension_credit_screen(
        year=2026,
        weekly_income=np.array([241.30, 221.20]),
        capital=np.zeros(2),
    )
    assert screen["annual_amount"][0] == 0.0
    assert screen["annual_amount"][1] == pytest.approx((238.0 - 221.20) * 52)


def test_axiom_tax_run_reports_its_engine(monkeypatch):
    """With EGGNEST_UK_TAX_ENGINE=axiom the envelope names the Axiom engine
    and the rulespec-uk revision, not PolicyEngine."""
    from eggnest.core.uk_retirement import run_uk_retirement
    from eggnest.models_uk import UKSimulationInput

    monkeypatch.setenv("EGGNEST_UK_TAX_ENGINE", "axiom")
    envelope = run_uk_retirement(
        UKSimulationInput(
            current_age=70,
            max_age=70,
            annual_spending=8_000,
            state_pension_annual=6_000,
            isa_balance=20_000,
            n_simulations=100,
            include_mortality=False,
        )
    )
    assert envelope.outputs["uk_simulation_result"]["metadata"]["tax_engine"] == (
        "axiom-rules-engine"
    )
    versions = envelope.reproducibility.tax_engine_versions
    assert versions["axiom-rules-engine"].startswith("0.2.")
    assert len(versions["rulespec-uk"]) == 40  # a git commit
    assert "policyengine-uk-compiled" not in versions
    # At 70 the screen runs too, so the engine is named for both uses.
    assert envelope.outputs["uk_simulation_result"]["pension_credit"]["status"] == (
        "screened"
    )
    axiom = next(s for s in envelope.sources if s.name == "Axiom rules engine")
    assert "income tax" in axiom.notes
    assert "Pension Credit" in axiom.notes


@pytest.mark.parametrize("growth", [None, np.array([1.5])])
def test_axiom_refuses_after_freeze(growth):
    with pytest.raises(ValueError, match="2030/31.*fixed"):
        axiom_uk.calculate_uk_tax_axiom(
            _inputs(
                year=2031, employment_income=np.array([120_000]), limit_growth=growth
            )
        )


def test_credit_cutoff():
    from eggnest.models_uk import UKSimulationInput
    from eggnest.simulation_uk import run_uk_simulation

    screen = run_uk_simulation(
        UKSimulationInput(
            current_age=70,
            max_age=70,
            annual_spending=0,
            state_pension_annual=0,
            sipp_balance=145_599.90,
            n_simulations=100,
            include_mortality=False,
        ),
        today=date(2026, 12, 24),
    ).pension_credit
    # £145,599.90 × 85/1000 = £12,375.9915. £12,375.99 / 52 rounds
    # down to £237.99. (£238 - £237.99) × 52 = £0.52.
    assert screen.share_of_paths_indicated == 1
    assert screen.median_annual_amount == 0.5200
