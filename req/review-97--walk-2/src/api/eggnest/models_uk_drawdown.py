"""Pydantic models for the one-year UK drawdown calculator."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from .models_uk import UKCitationRef
from .money import Money, to_the_cent
from .state_pension_age import anniversary

UKDrawdownSource = Literal["sipp", "isa", "gia", "cash"]
UKDrawdownPattern = Literal["regular", "one_off"]
UKDrawdownRegion = Literal["England", "Wales", "Northern Ireland"]
UKDrawdownPensionCreditStatus = Literal["calculated", "under_qualifying_age"]
UKDrawdownMarkerKind = Literal["pot_income_covered", "guarantee_credit_ends"]

# The normal minimum pension age, Finance Act 2004 s.279(1): 55 from 6 April
# 2010, 57 from 6 April 2028.
MINIMUM_PENSION_AGE = 55
LATER_MINIMUM_PENSION_AGE = 57
MINIMUM_PENSION_AGE_RISES = date(2028, 4, 6)
SUPPORTED_TAX_YEAR = 2026
FULL_NEW_STATE_PENSION_2026 = 12547.60  # £241.30 a week x 52
LUMP_SUM_ALLOWANCE = 268_275.0  # gov.uk/tax-on-your-private-pension/lump-sum-allowance
MAX_TAX_FREE_FRACTION = 0.25

_MAX_POUNDS = 100_000_000.0


def minimum_pension_age_on(day: date) -> int:
    """The normal minimum pension age in force on a day from 6 April 2010
    (Finance Act 2004 s.279(1))."""
    if day < MINIMUM_PENSION_AGE_RISES:
        return MINIMUM_PENSION_AGE
    return LATER_MINIMUM_PENSION_AGE


def minimum_pension_age_date(birth_date: date) -> date | None:
    """The day someone reaches the minimum pension age (Finance Act 2004 s.279):
    55, or 57 for anyone who turns 55 from 6 April 2028. None for births before
    6 April 1955, who turned 55 before 55 was the minimum age."""
    turns_55 = anniversary(birth_date, MINIMUM_PENSION_AGE)
    if turns_55 < date(2010, 4, 6):
        return None
    if turns_55 < MINIMUM_PENSION_AGE_RISES:
        return turns_55
    return anniversary(birth_date, LATER_MINIMUM_PENSION_AGE)


def pot_locked_all_year(inputs: UKDrawdownYearInput) -> bool:
    """Whether the pot drawn from can pay nothing in the tax year.

    Pension rule 1 and the lump sum rules bar a payment before the minimum
    pension age (Finance Act 2004 s.165, Sch 29 paras 1(1)(d) and 4A(1)(c),
    s.279), not a payment in the tax year someone reaches it, so a pot opens
    to anyone who turns 55 by 5 April of the tax year's end.
    """
    opens = minimum_pension_age_date(inputs.birth_date)
    return (
        inputs.draw_source == "sipp"
        and opens is not None
        and opens > date(inputs.tax_year + 1, 4, 5)
    )


class UKDrawdownYearInput(BaseModel):
    """One person, one tax year, one amount drawn from one pot."""

    birth_date: date = Field(
        description="Sets age, State Pension age and the Pension Credit qualifying age."
    )
    region: UKDrawdownRegion = Field(
        default="England",
        description=(
            "Where the person pays income tax. Scotland sets its own rates, and "
            "neither engine holds the 2026/27 Scottish bands."
        ),
    )
    tax_year: Literal[2026] = Field(
        default=SUPPORTED_TAX_YEAR,
        description="Calendar year the tax year starts in: 2026 means 2026/27.",
    )

    # Income for the tax year before any draw, £
    state_pension: Money = Field(
        default=FULL_NEW_STATE_PENSION_2026,
        ge=0.0,
        le=_MAX_POUNDS,
        description=(
            "State Pension for a full year at the 2026/27 rate (52 weekly "
            "payments), even for someone who reaches State Pension age during "
            "the tax year. Income tax and money to spend count only the share of "
            "the year from State Pension age; Pension Credit counts the weekly "
            "rate in each week from the qualifying age."
        ),
    )
    state_pension_deferred: bool = Field(
        default=False,
        description=(
            "True when the person defers (doesn't claim) their State Pension. "
            "It is then neither taxed nor spent, but Pension Credit still counts "
            "it from the qualifying age (SI 2002/1792 reg 18(1))."
        ),
    )
    other_pension_income: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description="Annual workplace, defined benefit or annuity pension income.",
    )
    employment_income: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description=(
            "Pay from a job in the tax year, before tax and National Insurance. "
            "For a job that ends during the year, enter only what it pays from "
            "6 April to the last day of work, not a full year's salary."
        ),
    )
    employment_ends: date | None = Field(
        default=None,
        description=(
            "The last day of work, for a job that ends between 6 April 2026 and "
            "5 April 2027. Leave it out for a job that carries on. The earnings "
            "are then spread by the day from 6 April to that day, which sets "
            "each week's National Insurance. Pension Credit counts each week's "
            "own days of pay, and none in a week that starts after that day (SI "
            "2002/1792 regs 17(1), 17ZA; Sch VI para 6). It changes nothing when "
            "employment_income is 0."
        ),
    )
    savings_interest: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description="Taxable interest outside ISAs.",
    )
    dividend_income: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description="Taxable dividends outside ISAs.",
    )

    # Balances at the start of the tax year, £
    sipp_balance: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description="Money purchase pension pot, SIPP or workplace.",
    )
    isa_balance: Money = Field(default=0.0, ge=0.0, le=_MAX_POUNDS)
    gia_balance: Money = Field(default=0.0, ge=0.0, le=_MAX_POUNDS)
    cash_savings: Money = Field(
        default=0.0,
        ge=0.0,
        le=_MAX_POUNDS,
        description="Cash and other capital outside an ISA.",
    )

    # The decision
    draw_source: UKDrawdownSource = "sipp"
    draw_amount: Money = Field(default=0.0, ge=0.0, le=_MAX_POUNDS)
    sipp_draw_pattern: UKDrawdownPattern = Field(
        default="regular",
        description=(
            "'regular' withdrawals count as income for Pension Credit; 'one_off' "
            "withdrawals count as capital (DWP DMG 85456-85457)."
        ),
    )
    sipp_tax_free_fraction: float = Field(
        default=MAX_TAX_FREE_FRACTION,
        ge=0.0,
        le=MAX_TAX_FREE_FRACTION,
        description=(
            "Share of each pot withdrawal paid tax free: 0.25 for uncrystallised "
            "funds, 0 when the tax-free cash has already been taken."
        ),
    )
    sipp_tax_free_cash_first: bool = Field(
        default=False,
        description=(
            "For a one-off pot draw: take the tax-free cash first, as a pension "
            "commencement lump sum of up to a quarter of the pot (and no more "
            "than the Lump Sum Allowance left), with any more drawn taxable "
            "(Finance Act 2004 s.166 and Sch 29 paras 1-3). Needs a tax-free "
            "fraction of 0.25."
        ),
    )
    lump_sum_allowance_remaining: Money = Field(
        default=LUMP_SUM_ALLOWANCE,
        ge=0.0,
        le=LUMP_SUM_ALLOWANCE,
        description="Tax-free cash still available under the Lump Sum Allowance.",
    )

    # The assumption behind notional income on an undrawn pot
    gilt_yield_percent: float = Field(
        default=5.25,
        ge=0.0,
        le=20.0,
        description=(
            "15-year gilt yield for the GAD annuity table. The default is the Bank "
            "of England 15-year nominal spot rate of 5.47% on 5 November 2026, "
            "rounded down to the next 0.25% as GAD's instructions require."
        ),
    )
    # The limits sit inside the Annotated, ahead of the rounding, so they hold
    # on the figure as sent (1000.004 is refused, not rounded to 1000.00) and
    # the schema states them as minimum and maximum; on the union they did
    # neither (verify4 P1).
    annuity_income_per_1000: (
        Annotated[float, Field(ge=0.0, le=1000.0), AfterValidator(to_the_cent)] | None
    ) = Field(
        default=None,
        description=(
            "Annual annuity income per £1,000 of pot, from a provider's figure. "
            "When absent, the GAD table sets it from age and gilt yield."
        ),
    )

    @model_validator(mode="after")
    def validate_draw(self) -> UKDrawdownYearInput:
        balance = {
            "sipp": self.sipp_balance,
            "isa": self.isa_balance,
            "gia": self.gia_balance,
            "cash": self.cash_savings,
        }[self.draw_source]
        if self.draw_amount > balance:
            raise ValueError(
                f"draw_amount (£{self.draw_amount:,.2f}) exceeds the "
                f"{self.draw_source} balance (£{balance:,.2f})"
            )
        tax_year_start = date(self.tax_year, 4, 6)
        had_birthday = (tax_year_start.month, tax_year_start.day) >= (
            self.birth_date.month,
            self.birth_date.day,
        )
        age = tax_year_start.year - self.birth_date.year - (not had_birthday)
        if not 18 <= age <= 120:
            raise ValueError("birth_date must give an age from 18 to 120")
        tax_year_end = date(self.tax_year + 1, 4, 5)
        if self.employment_ends is not None and not (
            tax_year_start <= self.employment_ends <= tax_year_end
        ):
            raise ValueError(
                "employment_ends must fall in the tax year, from "
                f"{tax_year_start} to {tax_year_end}"
            )
        if self.draw_amount > 0 and pot_locked_all_year(self):
            raise ValueError(
                "This person doesn't reach the usual minimum age for drawing a pension "
                f"pot by {tax_year_end.day} April {tax_year_end.year}, when the tax year ends"
            )
        if self.sipp_tax_free_cash_first and not (
            self.draw_source == "sipp"
            and self.sipp_draw_pattern == "one_off"
            and self.sipp_tax_free_fraction == MAX_TAX_FREE_FRACTION
        ):
            raise ValueError(
                "sipp_tax_free_cash_first needs a one-off draw from a pension pot "
                "with a tax-free fraction of 0.25"
            )
        return self


class UKDrawdownFigure(BaseModel):
    """An amount, the engine that computed it and the law behind it."""

    amount: float
    engine: str
    citations: list[UKCitationRef] = Field(default_factory=list)


class UKDrawdownOutcome(BaseModel):
    """The whole year's result at one draw amount, £."""

    draw: float
    taxable_draw: float
    income_tax: float
    employee_ni: float
    pension_credit: float
    money_to_spend: float = Field(
        description=(
            "All income and money drawn in the year, plus Pension Credit, less "
            "income tax and employee National Insurance."
        )
    )


class UKDrawdownSlice(BaseModel):
    """Where each extra pound of draw goes across a range of draw amounts.

    kept + to_tax + to_pension_credit == 1. Each can fall outside 0-1: drawing
    down savings can raise Pension Credit, so kept can exceed 1.
    """

    draw_from: float
    draw_to: float
    kept: float
    to_tax: float
    to_pension_credit: float
    jump: bool = Field(
        default=False,
        description=(
            "Whether this band is the one penny where income tax changes all "
            "at once, as when a draw takes income into the higher or "
            "additional rate and the Personal Savings Allowance falls (ITA 2007 "
            "s.12B). Its rates then hold the jump spread over that penny. "
            "False for next_1000."
        ),
    )


class UKDrawdownMarker(BaseModel):
    """A draw amount where the result changes character."""

    kind: UKDrawdownMarkerKind
    draw: float


class UKDrawdownPensionCreditWorking(BaseModel):
    """How the chosen draw enters the guarantee credit test, £ a week."""

    status: UKDrawdownPensionCreditStatus
    qualifying_date: date
    eligible_weeks: int
    weekly_minimum_guarantee: float | None = None
    annual_annuity_income: float = Field(
        description="What the pot could pay as an annuity, a year."
    )
    annuity_income_per_1000: float | None = Field(
        description=(
            "Annual annuity income per £1,000 of pot: the caller's figure, or "
            "GAD Table 1 at annuity_age. Null when no week is eligible, since "
            "only Pension Credit uses it."
        )
    )
    annuity_age: int | None = Field(
        description="Age at the first eligible week, which GAD Table 1 is read at."
    )
    state_pension: float = Field(
        description="State Pension counted in each eligible week: the yearly rate / 52."
    )
    other_pension_income: float
    earnings_counted: float = Field(
        description=(
            "Earnings counted in the first eligible week: less the income tax "
            "they add on top of the other income, then less £5 (SI "
            "2002/1792 reg 17(10), Sch VI para 5(a); DMG 86038-86039, 86110), "
            "never below nothing, so tax on earnings comes off no other income. "
            "DWP disregards £20 instead for some people (Sch VI paras 1-4), which "
            "the inputs don't say. "
            "With employment_ends, each week counts its own days of pay, so the "
            "last week worked can count less than this, and weeks that start "
            "after it count none (reg 17ZA; Sch VI para 6). "
            "No NI comes off, since none is due on earnings paid after State "
            "Pension age (SSCBA 1992 s.6(3))."
        )
    )
    regular_pot_income: float = Field(description="Regular withdrawals from the pot.")
    notional_pot_income: float = Field(
        description="Top-up to the annuity rate when withdrawals fall short of it."
    )
    tax_deducted: float = Field(
        description=(
            "Income tax payable on the other income counted: the tax on "
            "non-savings income with earnings left out (reg 17(10)). Earnings' "
            "own tax comes off earnings_counted instead."
        )
    )
    deemed_income_first_week: float = Field(
        description="Income deemed from savings in the first eligible week (reg 15(6))."
    )
    deemed_income_last_week: float
    capital_first_week: float
    capital_last_week: float


class UKDrawdownAssumptions(BaseModel):
    """The modeling choices behind this result."""

    tax_free_fraction_applied: float
    tax_free_cash_first: bool = False
    money_spent_evenly_through_year: bool = True
    gilt_yield_percent_used: float | None = Field(
        default=None,
        description="Yield read from the GAD table; null with a provider's figure.",
    )


class UKDrawdownYearResult(BaseModel):
    """What one year's draw costs in tax and Pension Credit."""

    tax_year_label: str
    draw_source: UKDrawdownSource
    sipp_draw_pattern: UKDrawdownPattern
    pot_left: float = Field(
        description="Balance of the source pot after the draw, before any growth."
    )
    state_pension_paid: float = Field(
        description=(
            "State Pension paid in the tax year: the yearly rate times the share "
            "of the year from State Pension age, or 0 when deferred."
        )
    )
    state_pension_age_date: date | None = Field(
        description=(
            "The day the person reaches State Pension age. Null for births before "
            "6 December 1953: theirs depends on sex, which we don't ask, and "
            "everyone born before then had reached it by 5 December 2018."
        )
    )
    minimum_pension_age_date: date | None = Field(
        description=(
            "The day the person reaches the minimum age for drawing a pension "
            "pot, unless the scheme gives them a protected one: 55, or 57 for "
            "births from 6 April 1973 (Finance Act 2004 s.279). It stays 55 for "
            "uniformed services schemes (s.279(1), (4)), which this date doesn't "
            "allow for. Null for births "
            "before 6 April 1955, who turned 55 before 55 was the minimum age."
        )
    )
    income_tax: UKDrawdownFigure
    employee_ni: UKDrawdownFigure
    pension_credit: UKDrawdownFigure
    money_to_spend: float
    at_chosen_draw: UKDrawdownOutcome
    with_no_draw: UKDrawdownOutcome
    next_1000: UKDrawdownSlice | None = Field(
        description=(
            "Where the next £1,000 of draw goes; a smaller step near the end of "
            "the pot; null once the pot is empty."
        )
    )
    pension_credit_working: UKDrawdownPensionCreditWorking
    sweep: list[UKDrawdownOutcome]
    bands: list[UKDrawdownSlice]
    markers: list[UKDrawdownMarker]
    assumptions: UKDrawdownAssumptions
