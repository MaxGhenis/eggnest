"""Pydantic models for the one-year US drawdown calculator."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .citations import Citation
from .constants import STATE_FIPS
from .models import MAX_ANNUAL_AMOUNT
from .money import Money, cents
from .rmd import RMD_START_AGE, calculate_rmd

USDrawdownSource = Literal["traditional", "roth", "taxable", "cash"]
USDrawdownFilingStatus = Literal["single", "married_filing_jointly"]
USDrawdownOwner = Literal["you", "spouse"]
# A traditional account: an IRA, or a workplace plan such as a 401(k) or 403(b).
USTraditionalAccount = Literal["ira", "workplace_plan"]
# Health coverage the calculator marks: Medicaid and the Medicare Savings
# Programs.
USCoverage = Literal["medicaid", "msp"]
# Figures a coverage note can also qualify.
USNotedFigure = Literal["snap", "money_to_spend"]
USDrawdownMarkerKind = Literal[
    "benefit_ends",
    "coverage_ends",
    "medicare_surcharge_step",
    "required_minimum_reached",
]

SUPPORTED_TAX_YEAR = 2026
MEDICARE_AGE = 65  # 42 USC 426(a)
OLDEST_AGE = 120
# Medicare's income-related premiums use income from the second calendar year
# before the premium year (42 USC 1395r(i)(4)(B)).
MEDICARE_PREMIUM_LAG_YEARS = 2
# The Joint and Last Survivor Table replaces the Uniform Lifetime Table when
# the sole beneficiary all year is a spouse more than 10 years younger
# (26 CFR 1.401(a)(9)-5(c)(2), -9; IRS Publication 590-B).
JOINT_TABLE_AGE_GAP = 10

# The most for a balance or the draw. MAX_ANNUAL_AMOUNT caps each kind of
# income, and the year's income in total with the draw: PolicyEngine's 32-bit
# floats are $4 or more apart above $33.5 million, which the bands took for
# changes of rate. The sweep reaches 125% of the draw, so PolicyEngine sees
# $31.25 million at most.
_MAX_DOLLARS = 100_000_000.0


def _dollars(description: str, most: float = _MAX_DOLLARS) -> float:
    """An amount of money, rounded to the cent as it comes in (money.py)."""
    return Field(default=0.0, ge=0.0, le=most, description=description)


def _income(description: str) -> float:
    """An amount that counts toward the year's income."""
    return _dollars(description, most=MAX_ANNUAL_AMOUNT)


class USDrawdownPerson(BaseModel):
    """One adult's own income and retirement accounts for 2026."""

    birth_year: int = Field(
        ge=SUPPORTED_TAX_YEAR - OLDEST_AGE,
        le=SUPPORTED_TAX_YEAR - MEDICARE_AGE,
        description=(
            "Sets age at the end of 2026, which decides the extra standard "
            "deduction and senior deduction at 65, Medicare and required "
            "minimum distributions. Everyone must be 65 or older by then."
        ),
    )
    social_security: Money = _income(
        "Social Security benefits for 2026, before Medicare premiums come out."
    )
    pension_income: Money = _income(
        "Taxable pension and annuity income for 2026 that "
        "government_pension_income doesn't take: annuities, private pensions "
        "(defined benefit ones in Alabama aside), other states' government "
        "pensions, and the government pensions Idaho, Minnesota and Nebraska tax "
        "like private ones."
    )
    # PolicyEngine-US gives taxable_public_pension_income the relief each state
    # gives the pensions it favors (us_year_engine.build_situation), so this
    # field takes the pensions that state's law favors, and pension_income the
    # rest.
    government_pension_income: Money = _income(
        "Taxable pension income for 2026 from the federal government, or from the "
        "household's state and its local governments. A pension from another "
        "state's government goes in pension_income. Seven states differ. Alabama: "
        "any defined benefit pension, from a government or a private employer "
        "(Ala. Admin. Code 810-3-19-.04). Idaho: only a CSRS or older Foreign "
        "Service annuity, military retired pay, a pension from Idaho's "
        "firefighters' fund or a closed city police fund, or a retired Idaho city "
        "police officer's PERSI pension for work outside Social Security (Idaho "
        "Code 63-3022A(1); the Tax Commission says PERSI's Base Plan doesn't "
        "qualify). Massachusetts: also a pension from another state that has "
        "no income tax or doesn't tax Massachusetts's public pensions (Mass. "
        "Department of Revenue). Minnesota: only military retired pay (Minn. "
        "Stat. 290.0132 subd. 21, which exempts it in full unless the person "
        "claims Minnesota's credit for past military service, though we apply "
        "the public pension limit of subd. 34), or a pension from government work that didn't "
        "pay into Social Security or from another state that exempts Minnesota's "
        "pensions (subd. 34(c)). Missouri: any "
        "state's government pension (Mo. Rev. Stat. 143.124). Nebraska: only a "
        "federal CSRS annuity or military retired pay (Neb. Rev. Stat. "
        "77-2716(15), (20)). New York: also a pension from the District of "
        "Columbia or a US territory (N.Y. Tax Law 612(c)(3))."
    )
    earnings: Money = _income("Wages for 2026.")
    traditional_balance: Money = _dollars(
        "Traditional IRA and 401(k) balances on December 31, 2025, which also "
        "set the 2026 required minimum distribution. We leave the minimum out "
        "when the draw or other withdrawals come from a workplace plan."
    )
    roth_balance: Money = _dollars("Roth IRA balances at the start of 2026.")
    other_traditional_withdrawals: Money = _income(
        "Withdrawals from traditional IRAs and workplace plans in 2026 besides the "
        "draw being tested, such as a required minimum distribution already planned."
    )
    other_withdrawals_account: USTraditionalAccount = Field(
        default="ira",
        description=(
            "Where the other traditional withdrawals come from: an IRA, or a "
            "workplace plan such as a 401(k) or 403(b). Some states treat them "
            "differently: Maryland's and Rhode Island's retirement subtractions "
            "cover workplace plans but not IRAs."
        ),
    )
    roth_conversion: Money = _income(
        "Amount converted from traditional accounts to a Roth IRA in 2026. It "
        "is taxable income but not money to spend."
    )

    @property
    def age(self) -> int:
        """Age at the end of the tax year."""
        return SUPPORTED_TAX_YEAR - self.birth_year

    @property
    def withdraws_from_workplace_plan(self) -> bool:
        """Whether there are other withdrawals and they come from one."""
        return (
            self.other_traditional_withdrawals > 0
            and self.other_withdrawals_account == "workplace_plan"
        )


class USDrawdownYearInput(BaseModel):
    """One household, one tax year, one amount drawn from one account."""

    tax_year: Literal[2026] = Field(default=SUPPORTED_TAX_YEAR)
    state: str = Field(
        description="Two-letter code of the state, or DC, the household lives in."
    )
    filing_status: USDrawdownFilingStatus = "single"
    you: USDrawdownPerson
    spouse: USDrawdownPerson | None = Field(
        default=None,
        description="Required when filing jointly, absent otherwise.",
    )

    # Optional household expenses. These affect eligibility and deductions,
    # but the money to spend figure is before paying household bills.
    monthly_rent: Money = _dollars("Monthly rent.")
    monthly_mortgage: Money = _dollars("Monthly principal and interest, no escrow.")
    property_tax: Money = _dollars("Yearly real estate taxes on your home.")
    home_insurance: Money = _dollars("Yearly homeowners insurance.")
    heating_or_cooling: bool = Field(
        default=False, description="Pay separately for heating or cooling."
    )
    monthly_medical: Money = _dollars(
        "Monthly out-of-pocket medical expenses beyond Medicare premiums."
    )

    # Household income for 2026 before any draw, $
    taxable_interest: Money = _income("Taxable interest.")
    tax_exempt_interest: Money = _income(
        "Tax-exempt interest, such as from municipal bonds. It adds to the income "
        "that decides how much Social Security is taxed and Medicare premiums."
    )
    dividends: Money = _income("Dividends, all treated as qualified dividends.")

    # Balances at the start of 2026, $
    taxable_balance: Money = _dollars(
        "Value of investments in taxable brokerage accounts."
    )
    taxable_gain_share: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description=(
            "Share of each dollar of investments sold that is gain, held more "
            "than a year. The rest returns what was paid."
        ),
    )
    cash_savings: Money = _dollars("Checking, savings and money market balances.")

    # The decision
    draw_source: USDrawdownSource = "traditional"
    draw_owner: USDrawdownOwner = Field(
        default="you",
        description="Whose IRA or 401(k) a traditional or Roth draw comes from.",
    )
    draw_account: USTraditionalAccount = Field(
        default="ira",
        description=(
            "For a traditional draw, the kind of account: an IRA, or a workplace "
            "plan such as a 401(k) or 403(b). Some states treat them differently: "
            "Maryland's and Rhode Island's retirement subtractions cover "
            "workplace plans but not IRAs."
        ),
    )
    draw_amount: Money = _dollars("Amount to take from the source in 2026.")

    @field_validator("state")
    @classmethod
    def known_state(cls, value: str) -> str:
        code = value.strip().upper()
        if code not in STATE_FIPS:
            raise ValueError(f"Unknown state code: {value}")
        return code

    @model_validator(mode="after")
    def validate_household(self) -> USDrawdownYearInput:
        joint = self.filing_status == "married_filing_jointly"
        if joint and self.spouse is None:
            raise ValueError("A joint return needs the spouse's details")
        if not joint and self.spouse is not None:
            raise ValueError("Only a joint return can include a spouse")
        if self.draw_owner == "spouse" and self.spouse is None:
            raise ValueError("A draw from the spouse's account needs a spouse")
        for who, person in self.people:
            # Withdrawals and conversions come out of the traditional balance;
            # past it, SSI would leave out of income money that no counted
            # resource stands behind. Added in whole cents, so withdrawals and
            # a conversion that take exactly the balance fit it (money.cents).
            taken = cents(person.other_traditional_withdrawals) + cents(
                person.roth_conversion
            )
            if taken > cents(person.traditional_balance):
                whose = "the spouse's" if who == "spouse" else "your"
                raise ValueError(
                    f"{whose.capitalize()} other traditional withdrawals and Roth "
                    f"conversion (${taken / 100:,.2f}) are more than {whose} "
                    f"traditional balance (${person.traditional_balance:,.2f})"
                )
            most = self._most_to_convert(who)
            if cents(person.roth_conversion) > most:
                whose, their = (
                    ("Your spouse’s", "their") if who == "spouse" else ("Your", "your")
                )
                raise ValueError(
                    f"{whose} Roth conversion (${person.roth_conversion:,.2f}) leaves "
                    f"too little for {their} {self.tax_year} required minimum, which "
                    "can’t go into a Roth IRA (26 CFR 1.408A-4). We estimate the "
                    f"minimum at ${minimum_cents(person) / 100:,.2f}. Enter a "
                    f"conversion of at most ${most / 100:,.2f}."
                    f"{self._why_the_limit_can_be_higher(who)}"
                    f"{self._why_the_limit_can_be_lower(who)}"
                )
        balance = source_balance(self)
        if cents(self.draw_amount) > cents(balance):
            after = {
                "traditional": (
                    " after other traditional withdrawals and Roth conversions"
                ),
                "roth": " with Roth conversions added",
            }.get(self.draw_source, "")
            raise ValueError(
                f"draw_amount (${self.draw_amount:,.2f}) exceeds the "
                f"{self.draw_source} balance{after} (${balance:,.2f})"
            )
        if self._income_cents() > cents(MAX_ANNUAL_AMOUNT):
            raise ValueError(
                "household income, with withdrawals, Roth conversions and the draw, "
                f"cannot total more than ${MAX_ANNUAL_AMOUNT:,} for the year"
            )
        return self

    def _income_cents(self) -> int:
        """The year's income as PolicyEngine-US counts it, in whole cents: all of
        a retirement account's draw, the gain on a sale, none of a cash draw."""
        counted_share = {"taxable": self.taxable_gain_share, "cash": 0.0}.get(
            self.draw_source, 1.0
        )
        amounts = [
            self.taxable_interest,
            self.tax_exempt_interest,
            self.dividends,
            self.draw_amount * counted_share,
        ]
        for _, person in self.people:
            amounts += [
                person.social_security,
                person.pension_income,
                person.government_pension_income,
                person.earnings,
                person.other_traditional_withdrawals,
                person.roth_conversion,
            ]
        return sum(cents(amount) for amount in amounts)

    def person(self, who: USDrawdownOwner) -> USDrawdownPerson:
        if who == "spouse":
            if self.spouse is None:
                raise ValueError("No spouse in this household")
            return self.spouse
        return self.you

    def _most_to_convert(self, who: USDrawdownOwner) -> int:
        """The most we let this person convert to a Roth IRA in the year, in
        whole cents: what the balance holds past our estimate of their minimum.

        The first dollars out of a traditional account are the year's required
        minimum until it is met, and a minimum can't be converted (26 CFR
        1.408A-4 Q&A-6; 1.402(c)-2(f)(1) for workplace plans). Minimums across
        accounts add up to the whole balance over the same divisor, so the kind
        of account doesn't matter. Two people can owe less than we estimate
        (_why_the_limit_can_be_higher). We hold them to the estimate too: the
        inputs can't say what they owe, and past it the page could tell them to
        withdraw money the conversion has already taken. So too for a workplace
        plan, where the results list no minimum: a conversion still can't
        include one.
        """
        person = self.person(who)
        return cents(person.traditional_balance) - max(
            minimum_cents(person), cents(person.other_traditional_withdrawals)
        )

    def _why_the_limit_can_be_lower(self, who: USDrawdownOwner) -> str:
        """A sentence for the refusal, where a minimum someone put off from the
        year they turned 73 has to come out before they convert."""
        last_year = self.tax_year - 1
        if self.person(who).age != RMD_START_AGE + 1:
            return ""
        they, theirs = ("they", "their") if who == "spouse" else ("you", "your")
        return (
            f" {they.capitalize()} turned 73 in {last_year}, so if {they} put off "
            f"{theirs} {last_year} minimum, that has to come out first too (26 CFR "
            f"1.402(c)-2(f)(1)), and {theirs} real limit may be lower."
        )

    def _why_the_limit_can_be_higher(self, who: USDrawdownOwner) -> str:
        """Sentences for the refusal, where the law may ask this person for a
        smaller minimum than we estimate: an employer's plan can let someone
        still working wait (26 USC 401(a)(9)(C)), and a spouse more than 10
        years younger can mean larger divisors (26 CFR 1.401(a)(9)-5(c)(2)).
        """
        person = self.person(who)
        other = self.you if who == "spouse" else self.spouse
        they, theirs = ("they", "their") if who == "spouse" else ("you", "your")
        why = ""
        if person.earnings > 0:
            why += (
                f" If this money is in the plan at a job {they} still have, and "
                f"{they} own 5% or less of the business, the plan may let "
                f"{'them' if who == 'spouse' else 'you'} put off the minimum "
                f"until {they} retire (26 USC 401(a)(9)(C)). We don’t count that, so "
                f"{theirs} real limit may be higher."
            )
        if (
            other is not None
            and other.birth_year - person.birth_year > JOINT_TABLE_AGE_GAP
        ):
            younger = (
                "you, who are more than 10 years younger, are"
                if who == "spouse"
                else "your spouse, who is more than 10 years younger, is"
            )
            why += (
                f" If {younger} {theirs} only beneficiary all year, {theirs} minimum "
                "may be smaller than we estimate (26 CFR 1.401(a)(9)-5(c)(2)), so "
                f"{theirs} real limit may be higher."
            )
        return why

    def uses_workplace_plan(self, who: USDrawdownOwner) -> bool:
        """Whether this person's draw, even one of $0, or their other withdrawals
        come from a workplace plan.

        One traditional balance can't say what each plan's minimum is then, so
        the calculator leaves that person's minimum out. It does so for a draw
        of $0 too, so a minimum doesn't show at $0 and vanish at $1.
        """
        return self.draws_from_workplace_plan(who) or (
            self.person(who).withdraws_from_workplace_plan
        )

    def draws_from_workplace_plan(self, who: USDrawdownOwner) -> bool:
        """Whether the draw being tested comes from this person's workplace plan."""
        return (
            self.draw_source == "traditional"
            and self.draw_owner == who
            and self.draw_account == "workplace_plan"
        )

    @property
    def people(self) -> list[tuple[USDrawdownOwner, USDrawdownPerson]]:
        members: list[tuple[USDrawdownOwner, USDrawdownPerson]] = [("you", self.you)]
        if self.spouse is not None:
            members.append(("spouse", self.spouse))
        return members


def minimum_cents(person: USDrawdownPerson) -> int:
    """This person's required minimum on their whole traditional balance, from
    the Uniform Lifetime Table, in whole cents. Zero before age 73."""
    return cents(calculate_rmd(person.traditional_balance, person.age))


def source_balance(inputs: USDrawdownYearInput) -> float:
    """What the chosen source holds for the draw: its balance at the start of
    the year, less, for a traditional draw, the owner's other traditional
    withdrawals and Roth conversion, which come out of the same accounts. A
    conversion joins the owner's Roth balance, and a Roth draw can take it
    (26 USC 408A(d)(3), (4)). Worked in whole cents, as the page works it out
    (us-drawdown.ts sourceBalance), so a draw of all that is left fits."""
    if inputs.draw_source == "taxable":
        return inputs.taxable_balance
    if inputs.draw_source == "cash":
        return inputs.cash_savings
    owner = inputs.spouse if inputs.draw_owner == "spouse" else inputs.you
    if owner is None:
        return 0.0
    if inputs.draw_source == "traditional":
        left = (
            cents(owner.traditional_balance)
            - cents(owner.other_traditional_withdrawals)
            - cents(owner.roth_conversion)
        )
        return max(left, 0) / 100
    return (cents(owner.roth_balance) + cents(owner.roth_conversion)) / 100


class USDrawdownFigure(BaseModel):
    """An amount, the engine that computed it and the law behind it."""

    amount: float
    engine: str
    citations: list[Citation] = Field(default_factory=list)


class USDrawdownOutcome(BaseModel):
    """The whole year's result at one draw amount, $."""

    draw: float
    taxable_draw: float = Field(
        description=(
            "Part of the draw counted in adjusted gross income: all of a "
            "traditional draw, as if every contribution was deducted, the gain on "
            "investments sold, none of a Roth or cash draw."
        )
    )
    federal_income_tax: float = Field(
        description="Federal income tax before refundable credits."
    )
    state_income_tax: float
    other_taxes: float = Field(
        description="Payroll, local and other taxes before refundable credits."
    )
    benefits: float = Field(
        description=(
            "Cash and food benefits plus refundable tax credits, Social Security "
            "and health coverage aside."
        )
    )
    benefits_by_program: dict[str, float] = Field(
        description=(
            "The benefits above by program, keyed by PolicyEngine-US variable. "
            "Every outcome in a result lists the same programs: those that pay "
            "something at some draw."
        )
    )
    taxable_social_security: float
    medicare_income: float = Field(
        description=(
            "Adjusted gross income plus tax-exempt interest: the income that sets "
            "Medicare's income-related premiums two years later."
        )
    )
    later_medicare_surcharge: float = Field(
        description=(
            "Part B and Part D income-related premiums this year's income sets "
            "for the household two years later, at the premium year's lines and "
            "amounts: PolicyEngine-US's projections until it holds CMS's."
        )
    )
    money_to_spend: float = Field(
        description=(
            "All income and money drawn in the year, plus benefits and refundable "
            "credits, less taxes. Roth conversions add tax but no money."
        )
    )


class USDrawdownSlice(BaseModel):
    """Where each extra dollar of draw goes across a range of draw amounts.

    kept + to_tax + to_benefits == 1. Each can fall outside 0-1.
    """

    draw_from: float
    draw_to: float
    kept: float
    to_tax: float
    to_benefits: float
    social_security_taxed: float = Field(
        description="Extra Social Security made taxable by each dollar of draw."
    )
    jump: bool = Field(
        default=False,
        description=(
            "Whether this band is the narrow range where the calculator located "
            "a tax or benefit changing all at once. Its rates then hold the jump "
            "spread over the band's width. False for next_1000."
        ),
    )


class USDrawdownMarker(BaseModel):
    """A draw amount where the result changes character."""

    kind: USDrawdownMarkerKind
    draw: float
    program: str | None = Field(
        default=None,
        description=(
            "PolicyEngine-US variable of the benefit that ends, or medicaid or "
            "msp for health coverage, or csfp for food box eligibility."
        ),
    )
    amount: float | None = Field(
        default=None,
        description=(
            "Rise in the household's yearly Medicare surcharge at a step, or the "
            "required minimum distribution."
        ),
    )


class USRequiredMinimum(BaseModel):
    """One person's estimated 2026 IRA required minimum distribution."""

    person: USDrawdownOwner
    age: int
    balance: float
    divisor: float
    amount: float
    other_withdrawals: float = Field(
        description="Traditional withdrawals entered besides the draw."
    )
    withdrawn: float = Field(
        description="Traditional withdrawals at the chosen draw, conversions aside."
    )
    roth_conversion: float = Field(
        description="Amount entered as converted to a Roth IRA."
    )
    conversion_as_minimum: float = Field(
        description=(
            "Part of the conversion that counts as the minimum because "
            "withdrawals fall short of it: the first dollars out in the year are "
            "the minimum, and a minimum can't be converted (26 CFR 1.408A-4)."
        )
    )
    shortfall: float = Field(
        description=(
            "What the minimum exceeds withdrawals and conversion_as_minimum by."
        )
    )
    first_year: bool = Field(
        description=(
            "Whether 2026 is the first year this person owes a minimum (age 73). "
            "The first minimum can wait until April 1, 2027, the required "
            "beginning date (26 USC 401(a)(9)(C)), and the 2027 minimum is due "
            "in 2027 as well."
        )
    )
    due_by: date = Field(
        description="Last day to take the 2026 minimum without an excise tax."
    )
    excise_tax_rate: float = Field(
        description=(
            "Share of a shortfall due as excise tax once the minimum is past due "
            "(26 USC 4974(a))."
        )
    )
    excise_tax_on_shortfall: float = Field(
        description=(
            "25% of the shortfall (26 USC 4974(a)); 10% if the missed amount is "
            "taken and a return showing the tax is filed within the correction "
            "window (26 USC 4974(e)). "
            "Zero in the first year, when a 2026 shortfall can still be taken by "
            "April 1, 2027 (26 CFR 54.4974-1(f))."
        )
    )


class USMedicareSurcharge(BaseModel):
    """How this year's income moves Medicare premiums two years later."""

    premium_year: int
    published_year: int = Field(
        description=(
            "Latest year of CMS's income lines and amounts that PolicyEngine-US "
            "holds, read from its parameter files. While it comes before "
            "premium_year, the calculator applies PolicyEngine-US's projections "
            "for the premium year: lines indexed to CPI-U under 42 USC "
            "1395r(i)(5), which count only the inflation figures PolicyEngine-US "
            "holds, while the law counts inflation through the August before "
            "the premium year, and amounts that follow the Medicare Trustees' "
            "projected premiums."
        )
    )
    people_on_medicare: int
    lines: list[float] = Field(
        description="Income lines where the surcharge steps up, for this filing status."
    )
    at_chosen_draw: float
    with_no_draw: float


class USCoverageNote(BaseModel):
    """A caveat on some of the household's health coverage results: its state
    decides them by rules PolicyEngine-US doesn't follow, so they can be wrong."""

    coverage: list[USCoverage] = Field(
        description="The coverage results the caveat qualifies: medicaid, msp."
    )
    figures: list[USNotedFigure] = Field(
        default_factory=list,
        description=(
            "The figures a wrong coverage result carries into: snap (in "
            "benefits_by_program) and money_to_spend."
        ),
    )
    caveat: str = Field(
        description="The caveat, word for word as the envelope's caveats give it."
    )


class USDrawdownAssumptions(BaseModel):
    """The modeling choices behind this result."""

    taxable_gain_share_applied: float | None
    savings_tested_on: str = "2026-01-01"
    retirement_accounts_count_for_ssi_tests: bool = True
    dividends_qualified: bool = True
    money_spent_evenly_through_year: bool = True


class USDrawdownYearResult(BaseModel):
    """What one year's draw costs in tax, benefits and later Medicare premiums."""

    tax_year: int
    state: str
    filing_status: USDrawdownFilingStatus
    draw_source: USDrawdownSource
    draw_owner: USDrawdownOwner
    account_left: float = Field(
        description=(
            "Balance of the source after the draw, before any growth. For a "
            "traditional draw, the owner's other traditional withdrawals and "
            "Roth conversion come out of it too. For a Roth draw, their "
            "conversion goes in."
        )
    )
    federal_income_tax: USDrawdownFigure
    state_income_tax: USDrawdownFigure
    other_taxes: USDrawdownFigure
    benefits: USDrawdownFigure
    snap_possible: bool = Field(
        default=False, description="SNAP pays or may pay after expense deductions."
    )
    itemizes_state_tax: bool = False
    mi_medicaid_asset_gap: bool = False
    coverage_at_chosen_draw: dict[str, bool] = Field(
        description=(
            "Eligibility for health coverage (medicaid, msp) and food boxes "
            "(csfp). Their value isn't counted in money to spend."
        )
    )
    coverage_with_no_draw: dict[str, bool]
    coverage_notes: list[USCoverageNote] = Field(
        default_factory=list,
        description=(
            "Caveats that qualify the coverage results for this household, each "
            "naming the results it qualifies, so a page can mark them without "
            "reading the caveats' text: California for anyone with a traditional "
            "or Roth balance, and the Medicare Savings Programs in the District "
            "of Columbia, Maine, Massachusetts, New York and Washington."
        ),
    )
    money_to_spend: float
    at_chosen_draw: USDrawdownOutcome
    with_no_draw: USDrawdownOutcome
    next_1000: USDrawdownSlice | None = Field(
        description=(
            "Where the next $1,000 of draw goes; a smaller step near the end of "
            "the account; null once less than $1 is left, too little to give a "
            "rate."
        )
    )
    medicare_surcharge: USMedicareSurcharge
    required_minimums: list[USRequiredMinimum] = Field(
        description=(
            "Each person's 2026 required minimum, figured as if their whole "
            "traditional balance sat in their own traditional IRAs. It leaves out "
            "anyone whose draw, even one of $0, or other withdrawals come from a "
            "workplace plan."
        )
    )
    sweep: list[USDrawdownOutcome]
    bands: list[USDrawdownSlice]
    markers: list[USDrawdownMarker]
    assumptions: USDrawdownAssumptions
