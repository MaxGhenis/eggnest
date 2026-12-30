"""One tax year of drawing on UK savings.

Answers a single question for a single person in a single tax year: if I take
this much from this pot, what does it cost me in income tax, National Insurance
and Pension Credit?

The tax and benefit rules run in the Axiom rules engine from rulespec-uk
encodings (``axiom_uk``). This module decides what each rule is given: which
money counts as income, which counts as capital, and when. Every such decision
follows a cited provision:

Income tax and money to spend count the State Pension paid in the tax year:
the yearly rate for the share of the year from State Pension age, and none
while it is deferred.

Pension Credit counts, each week (SPC Act 2002 ss.15-16; SI 2002/1792):
- State Pension at its weekly rate in each week from the qualifying age,
  claimed or deferred (reg 18(1)).
- Other pension income in full (s.16(1)(f)).
- Regular withdrawals from a pot in full, tax-free part included (DMG 85456,
  85476). One-off withdrawals count as capital instead (DMG 85457).
- For a pot past the qualifying age, the rate of annuity it could buy, less
  regular withdrawals already counted (reg 18(2)-(3); DMG 85460). Withdrawing
  less than that rate therefore doesn't raise Pension Credit.
- Earnings less the income tax they bear, then less £5 a week (£20 for some
  people, which isn't an input: Sch VI paras 1-4), and never
  below nothing (reg 17(10); Sch VI para 5(a); DMG 86038-86039, 86110). NI
  would come off too, but no week that Pension Credit covers starts before
  State Pension age, and earnings paid after it bear none (SSCBA 1992
  s.6(3)). They count until the last day of work. A job that ended before the
  first day someone qualifies counts for nothing (Sch VI para 6; DMG 86150),
  and one that ends later stops counting then (reg 17ZA).
- Less the income tax payable on the rest of that income (reg 17(10)).
- Plus income deemed from savings: £1 a week per £500 or part above £10,000
  (reg 15(6)). A pot is not capital (Sch V para 22), and actual interest and
  dividends are disregarded (Sch IV para 18).

Money drawn is taken to be spent evenly through the year, so savings fall week
by week and each of the 52 weeks is assessed separately. Weekly amounts aren't
rounded to whole pence, though a fraction of a penny counts in the claimant's
favour (reg 24A), so the credit here can be up to about £3.50 a year lower than
DWP pays.

The weeks run from 6 April, and one counts when it starts on or after the
qualifying date. That approximates DWP's timing rather than following it: DWP
pays from the first full benefit week, which turns on the claimant's payday
(SI 1987/1968 reg 16A), and sets the payday from the NI number for people
reaching pensionable age from 6 April 2010 (reg 26BA). With the tax year 52
weeks and a day long, DWP's count can be about a week more or less. Neither
the payday nor an earlier benefit is an input, so the caveats say so.

The bands of draw where each extra pound splits the same way come from the
helpers in ``drawdown_bands``. Income tax changes all at once where the
Personal Savings Allowance falls, from £1,000 to £500 once any income is
taxed at the higher rate and to nothing at the additional rate (ITA 2007
s.12B), so each such penny gets a band of its own with ``jump`` set. Through
the Personal Allowance taper the allowance rounds up to the pound (s.35(3)),
so tax rises 40p at a time; that band runs from the last penny before the
first step to the penny of the last.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, fields
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import axiom_uk, drawdown_bands
from .citations import Citation
from .drawdown_bands import band_breaks, crossing_point  # noqa: F401 (re-exported)
from .models_uk import UKCitationRef
from .models_uk_drawdown import (
    MAX_TAX_FREE_FRACTION,
    UKDrawdownAssumptions,
    UKDrawdownFigure,
    UKDrawdownMarker,
    UKDrawdownOutcome,
    UKDrawdownPensionCreditWorking,
    UKDrawdownSlice,
    UKDrawdownYearInput,
    UKDrawdownYearResult,
    minimum_pension_age_date,
    pot_locked_all_year,
)
from .state_pension_age import (
    pension_credit_qualifying_date,
    share_of_period_from,
    state_pension_age_date,
)
from .tax_uk import (
    AXIOM_UK_TAX_ENGINE,
    DAYS_IN_52_WEEKS,
    UKYearInputs,
    UKYearResults,
)

WEEKS_IN_YEAR = 52
# Births from here have the same State Pension age whatever their sex (Pensions
# Act 1995 Sch 4 Pt I para 1).
_ONE_STATE_PENSION_AGE_FROM = date(1953, 12, 6)
_EARNINGS_DISREGARD_WEEKLY = 5.0  # SI 2002/1792 Sch VI para 5(a)
_NEXT_DRAW_STEP = 1_000.0

# Sweep range. Taxable income past £125,140 pays the additional rate on every
# further pound and leaves no Personal Allowance (ITA 2007 ss.10(3A), (5A),
# 35(2)), so larger draws add no new tax band. With at most a quarter of each
# draw tax free, drawing £180,000 carries anyone past it; with the tax-free
# cash taken first, every pound beyond the cash is taxable, so £180,000 past
# the cash does.
_SWEEP_MIN_TOP = 180_000.0
_SWEEP_MAX_INTERVALS = 200
_SWEEP_STEPS = (50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 25_000, 50_000)
# Benefit rules bite at small draws, so every pot gets a fine grid there.
_SWEEP_FINE_TOP = 20_000.0
_SWEEP_FINE_STEP = 250.0

# How far a band's straight line may stray from the true figures, £ a year.
# Income tax is exactly piecewise linear, so its bands follow every kink.
# Pension Credit's deemed income moves in £1-a-week steps at each £500 of
# capital, which can shift a year's credit by up to £52 with no change in the
# underlying rate, so its bands ignore movements of that size.
_BAND_TAX_TOLERANCE = 1.0
_BAND_CREDIT_TOLERANCE = 60.0
_BAND_MIN_WIDTH = 1.0
# Adjacent bands whose rates differ by less than this are one band.
_SAME_RATE = 0.0005

# Income tax jumps inside an interval when it moves faster than £1.05 per
# pound of draw plus £5, or when a window of intervals moves £5 beyond what
# the rates on either side give (drawdown_bands.JumpRule). Income tax alone
# is tested: Pension Credit's deemed income moves it in £1 steps.
_JUMPS = drawdown_bands.JumpRule(rate=1.05, minimum=5.0)
# Each change in income tax is then placed to the penny in at most this many
# more runs (drawdown_bands.pin_changes). A straight line holds to within 5p,
# room for figures rounded to the penny, and a move of £1 or more in one
# penny is a jump. Rounding the tapered Personal Allowance up to a whole
# pound (ITA 2007 s.35(3)) moves tax 40p at a time, which stays in the rate.
# One more run evaluates any edge found in a band whose income tax still
# strays more than _BAND_TAX_TOLERANCE from straight.
_PIN_ROUNDS = 3
_PIN_TOLERANCE = 0.05
_STEP_MIN = 1.0
# Before those runs, where a located jump has a band beside it too short for
# pin_changes to judge, one more run cuts each piece from the jump to the
# change past that band into up to this many, none narrower than £5
# (drawdown_bands.crowded_jumps).
_CLOSER_PIECES = 24

_GAD_FACTORS_PATH = Path(__file__).parent / "data" / "gad_drawdown_factors.json"

_SPC_REGS = "https://www.legislation.gov.uk/uksi/2002/1792"
_DMG_CHAPTER_85 = (
    "https://assets.publishing.service.gov.uk/media/690b7db588a98da87e292365/"
    "dmg-ch-85.pdf"
)
_DMG_CHAPTER_86 = (
    "https://assets.publishing.service.gov.uk/media/698462dd468d351e1406b4a7/"
    "dmgch86.pdf"
)
_GAD_TABLES = "https://www.gov.uk/government/publications/drawdown-pension-tables"

# The UK simulator's Pension Credit screen cites these two as well.
NOTIONAL_INCOME_CITATION = Citation(
    id="SI 2002/1792 reg 18: notional income from an undrawn pot",
    url=f"{_SPC_REGS}/regulation/18",
)
GAD_CITATION = Citation(id="GAD drawdown pension tables", url=_GAD_TABLES)

# Provisions this module applies by hand before the engine runs, so the
# engine's own traces don't list them.
_PENSION_CREDIT_CITATIONS = (
    Citation(
        id="State Pension Credit Act 2002 s.16(1)(f): income from a personal pension",
        url="https://www.legislation.gov.uk/ukpga/2002/16/section/16",
    ),
    Citation(
        id="SI 2002/1792 reg 17(10): income counted after its tax and NI",
        url=f"{_SPC_REGS}/regulation/17",
    ),
    NOTIONAL_INCOME_CITATION,
    Citation(
        id="SI 2002/1792 Sch IV para 18: actual income from capital disregarded",
        url=f"{_SPC_REGS}/schedule/IV/paragraph/18",
    ),
    Citation(
        id="SI 2002/1792 Sch V para 22: a pension pot is not capital",
        url=f"{_SPC_REGS}/schedule/V/paragraph/22",
    ),
    Citation(
        id="SI 2002/1792 Sch VI para 5(a): £5 weekly earnings disregard",
        url=f"{_SPC_REGS}/schedule/VI/paragraph/5",
    ),
    Citation(
        id="SI 2002/1792 Sch VI para 6: earnings from a job that has ended",
        url=f"{_SPC_REGS}/schedule/VI/paragraph/6",
    ),
    Citation(
        id="DWP Decision Makers Guide 85456-85460, 85470, 85476",
        url=_DMG_CHAPTER_85,
    ),
    Citation(
        id=(
            "DWP Decision Makers Guide 86038-86039, 86110-86111: earnings "
            "net of their tax and NI, then the disregard"
        ),
        url=_DMG_CHAPTER_86,
    ),
    GAD_CITATION,
)

UKTaxCalculator = Callable[[UKYearInputs], UKYearResults]
PensionCreditEvaluator = Callable[..., dict]


class DrawdownEngineUnavailable(RuntimeError):
    """The rules engine this calculator depends on is not configured."""


@dataclass(frozen=True)
class DrawdownEngines:
    """The rules this calculator runs. Tests inject simple stand-ins."""

    tax: UKTaxCalculator
    pension_credit: PensionCreditEvaluator
    tax_citations: Callable[[int], list[Citation]]


def default_engines() -> DrawdownEngines:
    """The Axiom engine, which holds the 2026/27 rates this calculator needs."""
    if not axiom_uk.available():
        raise DrawdownEngineUnavailable(
            "This calculator needs the Axiom rules engine and a rulespec-uk "
            "checkout (EGGNEST_AXIOM_ENGINE_BIN, EGGNEST_RULESPEC_UK_ROOT)."
        )
    return DrawdownEngines(
        tax=axiom_uk.calculate_uk_tax_axiom,
        pension_credit=axiom_uk.pension_credit_screen,
        tax_citations=axiom_uk.tax_citations,
    )


@lru_cache(maxsize=1)
def _gad_factors() -> dict:
    return json.loads(_GAD_FACTORS_PATH.read_text())


def _yield_used(gilt_yield_percent: float) -> float:
    """GAD Step D: round down to the next 0.25%; the table stops at 8%."""
    return min(max(np.floor(gilt_yield_percent * 4.0) / 4.0, 0.0), 8.0)


def gad_annuity_income_per_1000(age: int, gilt_yield_percent: float) -> float:
    """Annual annuity income per £1,000 of pot from GAD Table 1."""
    table = _gad_factors()
    row = table["factors_by_age"][
        str(min(age, table["last_age_means_that_age_or_over"]))
    ]
    return float(
        row[table["gilt_yields_percent"].index(_yield_used(gilt_yield_percent))]
    )


def age_on(birth_date: date, on: date) -> int:
    """Age in complete years on a date."""
    had_birthday = (on.month, on.day) >= (birth_date.month, birth_date.day)
    return on.year - birth_date.year - (not had_birthday)


def _source_balance(inputs: UKDrawdownYearInput) -> float:
    return {
        "sipp": inputs.sipp_balance,
        "isa": inputs.isa_balance,
        "gia": inputs.gia_balance,
        "cash": inputs.cash_savings,
    }[inputs.draw_source]


def _is_regular_pot_draw(inputs: UKDrawdownYearInput) -> bool:
    return inputs.draw_source == "sipp" and inputs.sipp_draw_pattern == "regular"


def _is_one_off_pot_draw(inputs: UKDrawdownYearInput) -> bool:
    return inputs.draw_source == "sipp" and inputs.sipp_draw_pattern == "one_off"


def _tax_free_ends(inputs: UKDrawdownYearInput) -> float | None:
    """The draw at which the tax-free part stops growing, if the pot is drawn."""
    if inputs.draw_source != "sipp":
        return None
    if inputs.sipp_tax_free_cash_first:
        return min(
            inputs.sipp_balance * MAX_TAX_FREE_FRACTION,
            inputs.lump_sum_allowance_remaining,
        )
    if inputs.sipp_tax_free_fraction <= 0:
        return None
    return inputs.lump_sum_allowance_remaining / inputs.sipp_tax_free_fraction


def _sweep_draws(inputs: UKDrawdownYearInput) -> np.ndarray:
    """A grid of round draw amounts from nothing up to the useful top.

    The top reaches past the draw where the tax-free part stops growing, so the
    last band never stretches a tax-free rate over draws that pay full tax, and
    past the additional-rate threshold, so the last band's income tax rate holds
    to the balance. Pension Credit can still change past the top: a one-off draw
    of most of a large pot leaves little to buy an annuity, and credit returns.
    """
    if pot_locked_all_year(inputs):
        # The pot can pay nothing this tax year, so no other draw exists.
        return np.array([0.0])
    balance = _source_balance(inputs)
    tax_free_ends = _tax_free_ends(inputs)
    useful = max(_SWEEP_MIN_TOP, inputs.draw_amount * 1.25)
    if tax_free_ends is not None:
        useful = max(useful, tax_free_ends * 1.25)
    if inputs.sipp_tax_free_cash_first and tax_free_ends is not None:
        useful = max(useful, tax_free_ends + _SWEEP_MIN_TOP)
    top = min(balance, useful)
    step = next(
        (s for s in _SWEEP_STEPS if top / s <= _SWEEP_MAX_INTERVALS),
        _SWEEP_STEPS[-1],
    )
    coarse = np.arange(0.0, top + step, step, dtype=float)
    fine = np.arange(0.0, _SWEEP_FINE_TOP + _SWEEP_FINE_STEP, _SWEEP_FINE_STEP)
    # The £1 point gives the rate on the very first pounds, so a change of
    # rate inside the first interval can be placed.
    exact = [1.0, top] + ([tax_free_ends] if tax_free_ends is not None else [])
    grid = np.concatenate([coarse, fine, exact])
    return np.unique(grid[grid <= top])


@dataclass
class _Evaluated:
    """Each array holds one value per draw amount."""

    draws: np.ndarray
    taxable_draw: np.ndarray
    income_tax: np.ndarray
    employee_ni: np.ndarray
    pension_credit: np.ndarray
    money_to_spend: np.ndarray
    regular_pot_income: np.ndarray
    notional_pot_income: np.ndarray
    # Earnings Pension Credit counts in the first eligible week, and the tax a
    # year it takes off the rest of the income it counts (reg 17(10)).
    earnings_counted: np.ndarray
    tax_deducted: np.ndarray
    deemed_first_week: np.ndarray
    deemed_last_week: np.ndarray
    capital_first_week: np.ndarray
    capital_last_week: np.ndarray
    annual_annuity_income: np.ndarray
    weekly_minimum_guarantee: float | None
    pension_credit_citations: list[Citation]

    def index_of(self, draw: float) -> int:
        return int(np.argmin(np.abs(self.draws - draw)))

    def merged_with(self, other: _Evaluated) -> _Evaluated:
        """Both sets of draw amounts, in draw order, each draw once."""
        draws = np.concatenate([self.draws, other.draws])
        order = np.argsort(draws, kind="stable")
        _, first = np.unique(draws[order], return_index=True)
        keep = order[first]

        def pick(name: str) -> np.ndarray:
            return np.concatenate([getattr(self, name), getattr(other, name)])[keep]

        return _Evaluated(
            **{name: pick(name) for name in _PER_DRAW_FIELDS},
            weekly_minimum_guarantee=self.weekly_minimum_guarantee,
            pension_credit_citations=self.pension_credit_citations,
        )

    def take(self, keep: np.ndarray) -> _Evaluated:
        """The draws ``keep`` marks, in their order."""
        return _Evaluated(
            **{name: getattr(self, name)[keep] for name in _PER_DRAW_FIELDS},
            weekly_minimum_guarantee=self.weekly_minimum_guarantee,
            pension_credit_citations=self.pension_credit_citations,
        )

    @property
    def direct_tax(self) -> np.ndarray:
        return self.income_tax + self.employee_ni

    def outcome(self, index: int) -> UKDrawdownOutcome:
        return UKDrawdownOutcome(
            draw=_money(self.draws[index]),
            taxable_draw=_money(self.taxable_draw[index]),
            income_tax=_money(self.income_tax[index]),
            employee_ni=_money(self.employee_ni[index]),
            pension_credit=_money(self.pension_credit[index]),
            money_to_spend=_money(self.money_to_spend[index]),
        )


_PER_DRAW_FIELDS = (
    "draws",
    "taxable_draw",
    "income_tax",
    "employee_ni",
    "pension_credit",
    "money_to_spend",
    "regular_pot_income",
    "notional_pot_income",
    "earnings_counted",
    "tax_deducted",
    "deemed_first_week",
    "deemed_last_week",
    "capital_first_week",
    "capital_last_week",
    "annual_annuity_income",
)


def _money(value: float) -> float:
    # Adding 0.0 turns a rounded -0.0 into 0.0.
    return round(float(value), 2) + 0.0


def _non_savings_tax(tax: UKYearResults) -> np.ndarray:
    """Income tax on non-savings income, part of what reg 17(10) deducts."""
    if tax.non_savings_income_tax is None:
        raise DrawdownEngineUnavailable(
            "This calculator needs income tax on non-savings income, which "
            "Pension Credit takes off the income it counts."
        )
    return np.asarray(tax.non_savings_income_tax)


def _each_figure(
    tax: UKYearResults, change: Callable[[np.ndarray], np.ndarray]
) -> UKYearResults:
    """The results with ``change`` applied to each figure the engine gave."""
    given = {item.name: getattr(tax, item.name) for item in fields(tax)}
    return UKYearResults(
        **{
            name: None if figure is None else change(np.asarray(figure))
            for name, figure in given.items()
        }
    )


@dataclass
class _TaxSplit:
    """The year's tax at each draw, and the parts of it reg 17(10) takes off
    the income Pension Credit counts, each a year."""

    tax: UKYearResults
    # Income tax earnings add on top of the other income.
    on_earnings: np.ndarray
    # Income tax on the other non-savings income: the State Pension, other
    # pensions and the taxable part of a pot draw.
    on_other_income: np.ndarray


class _Calculation:
    """One person's year, ready to evaluate at any set of draw amounts."""

    def __init__(self, inputs: UKDrawdownYearInput, engines: DrawdownEngines):
        self.inputs = inputs
        self.engines = engines
        self.tax_year_start = date(inputs.tax_year, 4, 6)
        next_tax_year = date(inputs.tax_year + 1, 4, 6)
        self.age = age_on(inputs.birth_date, self.tax_year_start)
        self.qualifying_date = pension_credit_qualifying_date(inputs.birth_date)
        # Weeks start on 6 April and every 7 days after. In 2026/27 the last
        # starts on 29 March 2027, so a qualifying date from 30 March to
        # 5 April 2027 leaves no week counted although it falls in the year.
        self.eligible = np.array(
            [
                self.tax_year_start + timedelta(days=7 * week) >= self.qualifying_date
                for week in range(WEEKS_IN_YEAR)
            ]
        )
        # Earnings run evenly by the day from 6 April to the last day of work,
        # and each week's pay is its own days' (SI 2002/1792 reg 17(1)). The
        # last week can hold fewer than seven: the smaller final payment counts
        # whole, for a period as long as the ones before it (reg 17ZA(2)(a)).
        # So the weeks add up to the pay, and none after the last day counts,
        # nor any week where the job ended before the qualifying date (Sch VI
        # para 6). A job through the year pays a 52nd in each week.
        year_ends = next_tax_year - timedelta(days=1)
        last_day = inputs.employment_ends or year_ends
        # None through the year, which 364 days, a job to 4 April, is not.
        self.days_worked = (
            None if last_day == year_ends else (last_day - self.tax_year_start).days + 1
        )
        self.days_paid = (
            DAYS_IN_52_WEEKS if self.days_worked is None else self.days_worked
        )
        self.days_paid_by_week = np.clip(
            self.days_paid - 7 * np.arange(WEEKS_IN_YEAR), 0, 7
        )
        # Births from 6 December 1953 have one State Pension age for both
        # sexes; anyone born earlier passed both before 2026/27, so the
        # female schedule gives everyone's share of the year.
        self.state_pension_age = state_pension_age_date(inputs.birth_date, "female")
        # NI stops on earnings paid after State Pension age (SSCBA 1992 s.6(3)),
        # and State Pension is paid only from that age.
        self.share_over_spa = share_of_period_from(
            self.tax_year_start,
            next_tax_year,
            self.state_pension_age,
        )
        self.state_pension_paid = (
            0.0
            if inputs.state_pension_deferred
            else inputs.state_pension * self.share_over_spa
        )
        # Only Pension Credit uses the annuity rate, so only weeks past the
        # qualifying age need it. GAD Step B reads the table at the age when
        # notional income starts (reg 18(2)): the first eligible week.
        self.annuity_age: int | None = None
        self.annuity_income_per_1000: float | None = None
        if self.eligible.any():
            first_week = int(np.flatnonzero(self.eligible)[0])
            self.annuity_age = age_on(
                inputs.birth_date,
                self.tax_year_start + timedelta(days=7 * first_week),
            )
            self.annuity_income_per_1000 = (
                inputs.annuity_income_per_1000
                if inputs.annuity_income_per_1000 is not None
                else gad_annuity_income_per_1000(
                    self.annuity_age, inputs.gilt_yield_percent
                )
            )
        elif inputs.annuity_income_per_1000 is not None:
            self.annuity_income_per_1000 = inputs.annuity_income_per_1000

    def _tax(
        self, taxable_draw: np.ndarray, earnings: np.ndarray | None = None
    ) -> UKYearResults:
        n = len(taxable_draw)
        inputs = self.inputs
        tax = self.engines.tax(
            UKYearInputs(
                age=self.age,
                year=inputs.tax_year,
                state_pension=np.full(n, self.state_pension_paid),
                private_pension_income=inputs.other_pension_income + taxable_draw,
                savings_interest=np.full(n, inputs.savings_interest),
                dividend_income=np.full(n, inputs.dividend_income),
                employment_income=(
                    np.full(n, inputs.employment_income)
                    if earnings is None
                    else earnings
                ),
                birth_date=inputs.birth_date,
                share_of_year_over_spa=self.share_over_spa,
                days_worked=self.days_worked,
            )
        )
        # To a millionth of a pound, so amounts the law makes equal compare
        # equal whatever float noise the engine's figures carry.
        return _each_figure(tax, lambda figure: np.round(figure, 6))

    def _tax_split(self, taxable_draw: np.ndarray) -> _TaxSplit:
        """The year's tax at each taxable draw, split as reg 17(10) needs.

        Earnings carry the income tax they add, the engine's tax on
        non-savings income less the same with no earnings. Their NI falls on
        the weeks before State Pension age, none of which Pension Credit
        covers (SSCBA 1992 s.6(3)), so it comes off no counted week.
        The other income carries the engine's tax on non-savings income with
        no earnings. Those rows ride in the same engine run as the year's
        own, so earnings add no run.
        """
        n = len(taxable_draw)
        earnings = self.inputs.employment_income
        if earnings <= 0:
            tax = self._tax(taxable_draw)
            return _TaxSplit(tax, np.zeros(n), _non_savings_tax(tax))
        both = self._tax(
            np.concatenate([taxable_draw, taxable_draw]),
            np.concatenate([np.full(n, earnings), np.zeros(n)]),
        )
        tax = _each_figure(both, lambda figure: figure[:n])
        without_earnings = _non_savings_tax(both)[n:]
        return _TaxSplit(
            tax,
            _non_savings_tax(tax) - without_earnings,
            without_earnings,
        )

    def _taxable_part(self, draws: np.ndarray) -> np.ndarray:
        inputs = self.inputs
        if inputs.draw_source != "sipp":
            return np.zeros_like(draws)
        if inputs.sipp_tax_free_cash_first:
            # A pension commencement lump sum: up to a quarter of the pot tax
            # free, within the Lump Sum Allowance left; what is drawn beyond it
            # is taxable income (Finance Act 2004 Sch 29 paras 1-3, s.637S).
            cap = _tax_free_ends(inputs)
            tax_free = np.minimum(draws, cap if cap is not None else 0.0)
        else:
            tax_free = np.minimum(
                draws * inputs.sipp_tax_free_fraction,
                inputs.lump_sum_allowance_remaining,
            )
        return draws - tax_free

    def evaluate(self, draws: np.ndarray) -> _Evaluated:
        inputs = self.inputs
        draws = np.asarray(draws, dtype=float)
        n = len(draws)
        taxable = self._taxable_part(draws)
        regular = _is_regular_pot_draw(inputs)
        one_off = _is_one_off_pot_draw(inputs)

        # Reg 17(10) disregards the tax payable on income Pension
        # Credit counts: the State Pension, other pensions, regular
        # withdrawals and earnings, all of it non-savings income. Interest and
        # dividends aren't counted and sit on top of it (ITA 2007 s.16), but
        # they still taper the one Personal Allowance (s.35(2)). It comes off
        # in the order that gives the least tax (s.25(2)); where several give
        # the same tax, non-savings income first, as s.25(3A) will require from
        # 2027/28. So the tax is what the engine charges on non-savings income
        # in the full calculation.
        #
        # Earnings count net of the tax deducted from them, and then
        # less £5 a week (DMG 86038-86039, 86110; Sch VI para 5(a)), never
        # below nothing, so tax on earnings the disregard covers comes off no
        # other income. The law doesn't say which income a pound of
        # non-savings tax falls on. PAYE usually collects the State Pension's
        # tax through a job's or another pension's tax code (DWP's Pension
        # Credit technical guide), so here earnings carry the tax they add on
        # top of the other income (_tax_split) and the other income the rest.
        # That is what PAYE takes from the wage when the other income alone
        # pays no tax, as wherever credit is payable outside the allowance
        # taper. It departs from PAYE in two cases. Where the other income
        # alone pays tax, as under the taper, the job's K code collects the
        # State Pension's tax from the wage up to half of each payment (the
        # overriding limit, SI 2003/2682 regs 2, 23(5) and 28(5)), DWP deducts
        # what the employer deducts (DMG 86039), and so the wage carries more
        # than here. And a job taxed as a second source at the basic rate on
        # every pound carries 20% of all its pay.
        #
        # A one-off draw is capital, so the tax it adds comes off the capital
        # (DMG 85457) and counted income keeps its tax with no draw. Which of
        # the two carries tax the draw adds by tapering the allowance has no
        # statutory order; here the draw carries all of it.
        if one_off:
            tax = self._tax(taxable)
            no_draw = self._tax_split(np.zeros(1))
            on_earnings = np.full(n, float(no_draw.on_earnings[0]))
            tax_deducted = np.full(n, float(no_draw.on_other_income[0]))
        else:
            split = self._tax_split(taxable)
            tax = split.tax
            on_earnings = split.on_earnings
            tax_deducted = split.on_other_income
        direct_tax = tax.income_tax + tax.employee_ni

        pot_for_annuity = inputs.sipp_balance - (draws if one_off else np.zeros(n))
        annuity = np.maximum(pot_for_annuity, 0.0) * (
            (self.annuity_income_per_1000 or 0.0) / 1_000.0
        )
        regular_pot_income = draws if regular else np.zeros(n)
        notional = np.maximum(annuity - regular_pot_income, 0.0)
        # A row for each draw, a column for each week.
        earnings_counted = np.maximum(
            np.outer(
                (inputs.employment_income - on_earnings) / self.days_paid,
                self.days_paid_by_week,
            )
            - _EARNINGS_DISREGARD_WEEKLY,
            0.0,
        )
        other_counted = (
            inputs.state_pension
            + inputs.other_pension_income
            + regular_pot_income
            + notional
            - tax_deducted
        ) / WEEKS_IN_YEAR
        weekly_income = np.maximum(other_counted[:, None] + earnings_counted, 0.0)

        opening_capital = inputs.isa_balance + inputs.gia_balance + inputs.cash_savings
        spent = (np.arange(WEEKS_IN_YEAR) + 0.5) / WEEKS_IN_YEAR
        if inputs.draw_source != "sipp":
            capital = opening_capital - np.outer(draws, spent)
        elif one_off:
            tax_on_draw = direct_tax - float(
                no_draw.tax.income_tax[0] + no_draw.tax.employee_ni[0]
            )
            capital = opening_capital + np.outer(draws - tax_on_draw, 1.0 - spent)
        else:
            capital = np.full((n, WEEKS_IN_YEAR), opening_capital)
        capital = np.maximum(capital, 0.0)

        pension_credit, deemed, guarantee, citations = self._pension_credit(
            weekly_income, capital
        )
        money_to_spend = (
            self.state_pension_paid
            + inputs.other_pension_income
            + inputs.employment_income
            + inputs.savings_interest
            + inputs.dividend_income
            + draws
            + pension_credit
            - direct_tax
        )
        first, last = self._first_and_last_eligible_week()
        return _Evaluated(
            draws=draws,
            taxable_draw=taxable,
            income_tax=tax.income_tax,
            employee_ni=tax.employee_ni,
            pension_credit=pension_credit,
            money_to_spend=money_to_spend,
            regular_pot_income=regular_pot_income,
            notional_pot_income=notional,
            earnings_counted=earnings_counted[:, first],
            tax_deducted=tax_deducted,
            deemed_first_week=deemed[:, first],
            deemed_last_week=deemed[:, last],
            capital_first_week=capital[:, first],
            capital_last_week=capital[:, last],
            annual_annuity_income=annuity,
            weekly_minimum_guarantee=guarantee,
            pension_credit_citations=citations,
        )

    def _first_and_last_eligible_week(self) -> tuple[int, int]:
        weeks = np.flatnonzero(self.eligible)
        return (int(weeks[0]), int(weeks[-1])) if weeks.size else (0, 0)

    def _pension_credit(
        self, weekly_income: np.ndarray, capital: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, float | None, list[Citation]]:
        """Guarantee credit for the year: each eligible week assessed alone."""
        n, weeks = capital.shape
        if not self.eligible.any():
            return np.zeros(n), np.zeros((n, weeks)), None, []

        # Weeks and draw amounts often share an assessment; run each one once.
        rows, inverse = np.unique(
            np.round(np.column_stack([weekly_income.ravel(), capital.ravel()]), 6),
            axis=0,
            return_inverse=True,
        )
        screen = self.engines.pension_credit(
            year=self.inputs.tax_year, weekly_income=rows[:, 0], capital=rows[:, 1]
        )
        inverse = np.asarray(inverse).reshape(-1)
        weekly_credit = (
            np.asarray(screen["annual_amount"], dtype=float)[inverse] / WEEKS_IN_YEAR
        ).reshape(n, weeks)
        deemed = np.asarray(screen["weekly_deemed_income"], dtype=float)[
            inverse
        ].reshape(n, weeks)
        annual = (weekly_credit * self.eligible).sum(axis=1)
        return annual, deemed, screen["weekly_minimum_guarantee"], screen["citations"]


def _slice(evaluated: _Evaluated, low: int, high: int) -> UKDrawdownSlice:
    """Where the pounds between two draw amounts go.

    Money to spend moves by the draw, less tax, plus Pension Credit
    (_Calculation.evaluate), so kept is what tax and Pension Credit leave of
    each pound, as on the US page (drawdown_us._slice). Taken from money to
    spend instead, it would carry the float noise of figures near the
    household's income divided by the band's width: a few billionths across
    a band a penny wide."""
    width = float(evaluated.draws[high] - evaluated.draws[low])
    direct_tax = evaluated.direct_tax
    to_tax = float(direct_tax[high] - direct_tax[low]) / width
    to_pension_credit = (
        float(evaluated.pension_credit[low] - evaluated.pension_credit[high]) / width
    )
    return UKDrawdownSlice(
        draw_from=_money(evaluated.draws[low]),
        draw_to=_money(evaluated.draws[high]),
        kept=1.0 - to_tax - to_pension_credit,
        to_tax=to_tax,
        to_pension_credit=to_pension_credit,
    )


def _same_rates(left: UKDrawdownSlice, right: UKDrawdownSlice) -> bool:
    return all(
        abs(getattr(left, name) - getattr(right, name)) < _SAME_RATE
        for name in ("kept", "to_tax", "to_pension_credit")
    )


def band_edges(draws: np.ndarray, tax: np.ndarray, credit: np.ndarray) -> np.ndarray:
    """Draw amounts where the rate on the next pound changes (drawdown_bands)."""
    return drawdown_bands.band_edges(
        draws,
        [(tax, _BAND_TAX_TOLERANCE), (credit, _BAND_CREDIT_TOLERANCE)],
        min_width=_BAND_MIN_WIDTH,
    )


def _markers(
    inputs: UKDrawdownYearInput, evaluated: _Evaluated
) -> list[UKDrawdownMarker]:
    markers: list[UKDrawdownMarker] = []
    credit = evaluated.pension_credit
    draws = evaluated.draws

    if _is_regular_pot_draw(inputs) and evaluated.weekly_minimum_guarantee is not None:
        covered = float(evaluated.annual_annuity_income[0])
        # With no credit at that draw, there's no credit to start losing.
        if (
            0.0 < covered <= float(draws[-1])
            and np.interp(covered, draws, credit) > 0.005
        ):
            markers.append(
                UKDrawdownMarker(kind="pot_income_covered", draw=_money(covered))
            )

    gone = np.flatnonzero((credit[:-1] > 0.005) & (credit[1:] <= 0.005))
    if gone.size:
        low = int(gone[0])
        slope = (
            (credit[low - 1] - credit[low]) / (draws[low] - draws[low - 1])
            if low > 0
            else 0.0
        )
        width = float(draws[low + 1] - draws[low])
        # Run the last rate down to zero; if no earlier rate exists, or the
        # credit fell faster than that, take the grid point.
        reach = float(credit[low]) / slope if slope > 1e-9 else width
        markers.append(
            UKDrawdownMarker(
                kind="guarantee_credit_ends",
                draw=_money(float(draws[low]) + min(reach, width)),
            )
        )
    return markers


def _band_series(evaluated: _Evaluated) -> drawdown_bands.Series:
    return [
        (evaluated.direct_tax, _BAND_TAX_TOLERANCE),
        (evaluated.pension_credit, _BAND_CREDIT_TOLERANCE),
    ]


def _band_edges_of(evaluated: _Evaluated) -> np.ndarray:
    return band_edges(evaluated.draws, evaluated.direct_tax, evaluated.pension_credit)


def _new_draws(evaluated: _Evaluated, points: np.ndarray) -> np.ndarray:
    """Points to the penny that ``evaluated`` doesn't hold yet."""
    points = np.unique(np.round(np.asarray(points, dtype=float), 2))
    return points[~np.isin(points, np.round(evaluated.draws, 2))]


def _place_bands(
    calculation: _Calculation, first: _Evaluated
) -> tuple[_Evaluated, list[float], list[tuple[float, float]]]:
    """The year at every draw the bands rest on, the band edges, and the
    pennies where income tax jumps.

    A second run cuts into 24 pieces each grid interval that may hold a jump
    in income tax, that holds a change of rate or lies next to one, or where
    Pension Credit reaches zero, and evaluates where the first run placed each
    change of rate (drawdown_bands.refined_intervals). A grid of round draws
    can step in time with the taper's 40p steps, which only those pieces
    show. Edges then come from all those
    points, with each jump the pieces show cut out. Where a jump has a band
    beside it with too few draws for pin_changes to judge its line, one more
    run cuts the pieces from the jump to the change past that band finer and
    locates the jumps there again (drawdown_bands.crowded_jumps): a change of
    rate a 24th or two from a jump, as where the Personal Savings
    Allowance's £500 slice crosses a rate band (ITA 2007 s.12B), leaves pieces
    between them that pass for jumps. Up to three more runs place each change
    in income tax to the penny (drawdown_bands.pin_changes); the first also
    evaluates every edge no run has. One more runs only where a band's income
    tax, at every draw run so far, strays more than _BAND_TAX_TOLERANCE from
    straight, to evaluate the edges found in it. So the year is evaluated
    seven times at most, the grid included. Each evaluation is one run of
    the tax engine, or two for a one-off pot draw, which needs the year with
    no draw too; the rows with earnings left out, which Pension Credit's
    split of the tax needs, ride in the same run (_Calculation._tax_split).
    """
    refined = drawdown_bands.refined_intervals(
        first.draws,
        _band_series(first),
        [first.direct_tax],
        _JUMPS,
        reaching_zero=[first.pension_credit],
        beside=1,
    )
    points = _new_draws(
        first,
        np.concatenate(
            [
                _band_edges_of(first),
                drawdown_bands.subdivide(refined, _JUMPS.subdivisions),
            ]
        ),
    )
    merged = first.merged_with(calculation.evaluate(points)) if points.size else first
    tax = merged.direct_tax
    jumps = sorted(
        jump
        for low, high in drawdown_bands.stretches(refined)
        for jump in drawdown_bands.locate_jumps(merged.draws, [tax], low, high, _JUMPS)
    )
    edges = drawdown_bands.edges_between_jumps(
        merged.draws, _band_series(merged), jumps, _BAND_MIN_WIDTH
    )
    crowded = drawdown_bands.crowded_jumps(merged.draws, edges, jumps)
    points = _new_draws(
        merged,
        drawdown_bands.closer_look(
            merged.draws, crowded, _JUMPS.neighbour_min_width, _CLOSER_PIECES
        ),
    )
    if points.size:
        merged = merged.merged_with(calculation.evaluate(points))
        tax = merged.direct_tax
        jumps = drawdown_bands.relocated_jumps(
            merged.draws, [tax], jumps, crowded, _JUMPS
        )
        edges = drawdown_bands.edges_between_jumps(
            merged.draws, _band_series(merged), jumps, _BAND_MIN_WIDTH
        )

    runs: list[_Evaluated] = []

    def evaluate(draws: np.ndarray) -> np.ndarray:
        run = calculation.evaluate(draws)
        runs.append(run)
        return run.direct_tax

    edges, jumps, rests_on = drawdown_bands.pin_changes(
        merged.draws,
        tax,
        edges,
        jumps,
        evaluate,
        tolerance=_PIN_TOLERANCE,
        step_min=_STEP_MIN,
        min_width=_BAND_MIN_WIDTH,
        rounds=_PIN_ROUNDS,
        also=_new_draws(merged, edges),
        others_moving=[merged.pension_credit],
        straight_within=_BAND_TAX_TOLERANCE,
    )
    wanted = np.round(rests_on, 2)
    for run in runs:
        keep = np.isin(np.round(run.draws, 2), wanted)
        if keep.any():
            merged = merged.merged_with(run.take(keep))
    return merged, edges, jumps


def _refs(citations: list[Citation]) -> list[UKCitationRef]:
    return [UKCitationRef(id=item.id, url=item.url) for item in citations]


def run_uk_drawdown_year(
    inputs: UKDrawdownYearInput, engines: DrawdownEngines | None = None
) -> UKDrawdownYearResult:
    """Cost out one year's draw and a sweep of others, up to the balance or the
    top _sweep_draws sets."""
    engines = engines or default_engines()
    calculation = _Calculation(inputs, engines)
    balance = _source_balance(inputs)
    next_draw = (
        inputs.draw_amount
        if pot_locked_all_year(inputs)
        else min(inputs.draw_amount + _NEXT_DRAW_STEP, balance)
    )

    # Draws are money: the year is evaluated at each draw rounded to the
    # penny, the draw its row shows. The end of the tax-free part and the
    # sweep's top can fall between pennies (a quarter of £1,000.01 is
    # £250.0025), and beside a grid draw at that penny two rows would show
    # one draw, with figures that a step between them can split.
    grid = np.unique(
        [
            _money(draw)
            for draw in (*_sweep_draws(inputs), 0.0, inputs.draw_amount, next_draw)
        ]
    )
    evaluated, edges, jumps = _place_bands(calculation, calculation.evaluate(grid))
    pieces = drawdown_bands.band_pieces(
        evaluated.draws,
        edges,
        jumps,
        lambda left, right: _same_rates(
            _slice(evaluated, *left), _slice(evaluated, *right)
        ),
    )

    chosen = evaluated.index_of(inputs.draw_amount)
    upcoming = evaluated.index_of(next_draw)
    no_draw = evaluated.index_of(0.0)
    tax_citations = _refs(engines.tax_citations(inputs.tax_year))
    has_credit_weeks = bool(calculation.eligible.any())
    credit_citations = _refs(
        evaluated.pension_credit_citations + list(_PENSION_CREDIT_CITATIONS)
    )
    return UKDrawdownYearResult(
        tax_year_label=f"{inputs.tax_year}/{(inputs.tax_year + 1) % 100:02d}",
        draw_source=inputs.draw_source,
        sipp_draw_pattern=inputs.sipp_draw_pattern,
        pot_left=_money(balance - inputs.draw_amount),
        state_pension_paid=_money(calculation.state_pension_paid),
        state_pension_age_date=(
            calculation.state_pension_age
            if inputs.birth_date >= _ONE_STATE_PENSION_AGE_FROM
            else None
        ),
        minimum_pension_age_date=minimum_pension_age_date(inputs.birth_date),
        income_tax=UKDrawdownFigure(
            amount=_money(evaluated.income_tax[chosen]),
            engine=AXIOM_UK_TAX_ENGINE,
            citations=tax_citations,
        ),
        employee_ni=UKDrawdownFigure(
            amount=_money(evaluated.employee_ni[chosen]),
            engine=AXIOM_UK_TAX_ENGINE,
            citations=tax_citations,
        ),
        pension_credit=UKDrawdownFigure(
            amount=_money(evaluated.pension_credit[chosen]),
            engine=AXIOM_UK_TAX_ENGINE,
            citations=credit_citations,
        ),
        money_to_spend=_money(evaluated.money_to_spend[chosen]),
        at_chosen_draw=evaluated.outcome(chosen),
        with_no_draw=evaluated.outcome(no_draw),
        next_1000=_slice(evaluated, chosen, upcoming) if upcoming != chosen else None,
        pension_credit_working=UKDrawdownPensionCreditWorking(
            status="calculated" if has_credit_weeks else "under_qualifying_age",
            qualifying_date=calculation.qualifying_date,
            eligible_weeks=int(calculation.eligible.sum()),
            weekly_minimum_guarantee=evaluated.weekly_minimum_guarantee,
            annual_annuity_income=_money(evaluated.annual_annuity_income[chosen]),
            annuity_income_per_1000=calculation.annuity_income_per_1000,
            annuity_age=calculation.annuity_age,
            state_pension=_money(inputs.state_pension / WEEKS_IN_YEAR),
            other_pension_income=_money(inputs.other_pension_income / WEEKS_IN_YEAR),
            earnings_counted=_money(evaluated.earnings_counted[chosen]),
            regular_pot_income=_money(
                evaluated.regular_pot_income[chosen] / WEEKS_IN_YEAR
            ),
            notional_pot_income=_money(
                evaluated.notional_pot_income[chosen] / WEEKS_IN_YEAR
            ),
            tax_deducted=_money(evaluated.tax_deducted[chosen] / WEEKS_IN_YEAR),
            deemed_income_first_week=_money(evaluated.deemed_first_week[chosen]),
            deemed_income_last_week=_money(evaluated.deemed_last_week[chosen]),
            capital_first_week=_money(evaluated.capital_first_week[chosen]),
            capital_last_week=_money(evaluated.capital_last_week[chosen]),
        ),
        sweep=[evaluated.outcome(i) for i in range(len(evaluated.draws))],
        bands=[
            _slice(evaluated, low, high).model_copy(update={"jump": jump})
            for low, high, jump in pieces
        ],
        markers=_markers(inputs, evaluated),
        assumptions=UKDrawdownAssumptions(
            tax_free_fraction_applied=(
                inputs.sipp_tax_free_fraction if inputs.draw_source == "sipp" else 0.0
            ),
            tax_free_cash_first=inputs.sipp_tax_free_cash_first,
            gilt_yield_percent_used=(
                None
                if inputs.annuity_income_per_1000 is not None
                else _yield_used(inputs.gilt_yield_percent)
            ),
        ),
    )
