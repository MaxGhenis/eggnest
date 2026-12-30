"""PolicyEngine-US: one household's year at many draw amounts in one run.

The calculator asks what a household's year looks like at a few hundred draw
amounts. This module builds one PolicyEngine-US household per draw amount in a
single simulation, so a whole sweep costs about as much as one household.

It decides what each PolicyEngine-US input holds (``build_situation``):

- A traditional draw is the owner's ``taxable_ira_distributions`` from an IRA
  or ``taxable_401k_distributions`` from a workplace plan (401(k), 403(b)),
  by ``draw_account``. Each person's other traditional withdrawals go the same
  way by their ``other_withdrawals_account``. PolicyEngine-US treats 401(k) and
  403(b) withdrawals alike, and some states treat them unlike IRA ones.
- A Roth draw is the owner's ``tax_exempt_ira_distributions``: a qualified
  distribution, untaxed but counted by SNAP as unearned income.
- Selling taxable investments realizes ``long_term_capital_gains`` on the gain
  share of the sale. The rest returns basis, which no program counts as income.
- Spending cash savings is not income.
- Retirement accounts count toward ``ssi_countable_resources``, since their
  owners can withdraw a lump sum (POMS SI 01120.210 B, D.2), at their full
  balance: SSA counts what the owner could withdraw now less any penalty, with
  no deduction for income tax (SI 01120.210 A.3), and the calculator takes no
  plan surrender charge. That figure feeds the SSI resource test and the
  Medicaid and Medicare Savings Program tests that use SSI's method, which
  matches a state that follows SSI's rules for retirement accounts but not
  California's (drawdown_us.CALIFORNIA_RETIREMENT_CAVEAT). SNAP
  leaves retirement accounts out (``snap_assets`` reads only bank, stock and
  bond assets).
- Household-level income (interest, dividends and the gain on investments
  sold) is split evenly between a married couple, as from jointly held
  accounts, so each spouse's own state exclusions apply. Household savings
  (brokerage and cash balances) sit with the first person. Most programs that
  test savings add up the couple's or household's. Seven PolicyEngine-US
  programs read one spouse's own figure (``own_savings``), at least in some
  cases, and only Colorado's Old Age Pension (``co_oap_eligible``) can pay
  these households: it can pay a spouse whose own figure falls under the
  couple limit when the couple's together exceeds it. The other six, such as
  Maryland's Public Assistance to Adults (``md_paa_eligible``), pay only in a
  care setting or certified placement the calculator never sets
  (docs/us-drawdown-year.md names them). PolicyEngine-US also deems the
  other spouse's unearned income above the Old Age Pension's grant standard
  to the spouse it pays (``co_oap_deemed_income``), retirement withdrawals
  included.

Since SSI counts those balances as resources, the calculator reads a
withdrawal from them as a resource changing form, which is not income. The
rule is general (20 CFR 416.1103(c), 416.1207(e); POMS SI 01110.600 B.4);
POMS applies it in words to retirement money only for Trump Accounts, a kind
of traditional IRA (SI 01120.250 B.2), and for a deemed spouse's or parent's
pension withdrawals (SI 01330.120 C.2, SI 01330.220 C.2). SSI also leaves out
interest and dividends earned on countable resources (42 USC 1382a(b)(23);
20 CFR 416.1124(c)(22)), and the calculator counts all the household's
savings. PolicyEngine-US leaves those two out itself but counts retirement
withdrawals as SSI unearned income, so the calculator runs it with that source
taken out of SSI's unearned income sources. New York's exclusion of up to
$20,000 of pension income covers only periodic payments from an employer's plan
(N.Y. Tax Law 612(c)(3-a)), though one-off payments from a self-employed
person's own can qualify, and PolicyEngine-US gives it to any
``taxable_401k_distributions``, so the calculator takes that source out too and
taxes every workplace withdrawal as a one-off. Those are the two changes
Eggnest makes to PolicyEngine-US's rules (``rule_changes``). Everything
PolicyEngine-US builds on SSI's income follows the first, whether it
reads ``ssi_unearned_income`` itself or SSI's countable income or payment:
SSI, the Medicare Savings Programs, Medicaid's senior and disability and
medically needy groups, and the state supplements that read SSI's income or
payment. Programs whose own rules count interest and dividends, such as South
Dakota's and Wyoming's sole-income tests, read them apart
(``ssi_gross_unearned_income``) and still count them. Wisconsin's set amount
moves only when the reform changes whether SSI pays; Utah's set amount and
Nebraska's standard don't move with it. Colorado's Old Age Pension and Missouri's supplements
keep their own lists. Colorado's
(``gov.states.co.ssa.oap.income.sources.unearned``) leaves out interest and
dividends as SSI does but counts retirement withdrawals, so a
withdrawal leaves SSI as it was and can lower or end the pension. Colorado's
rules count pension and retirement payments as income (9 CCR 2503-5
3.520.785 B.2); until February 2026 they also said money moved from one's
own retirement account is income (3.510), and they no longer say how such a
withdrawal counts. The calculator keeps PolicyEngine-US's choice. SNAP's own
sources keep all three, and SNAP moves with any change in the SSI it counts.

The accounting follows ``eggnest.household``: taxes before refundable
credits (PolicyEngine-US figures Wisconsin's retirement income exclusion
inside the state tax), refundable credits counted once as benefits, and
Social Security and health coverage left out of benefits.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.metadata import distribution
from importlib.metadata import version as package_version

import numpy as np
import yaml

from .constants import STATE_FIPS
from .deep_stack import deep_stack
from .models_us_drawdown import (
    MEDICARE_PREMIUM_LAG_YEARS,
    USDrawdownPerson,
    USDrawdownYearInput,
)
from .money import cents

ENGINE = "policyengine-us"

# Amounts smaller than this are zero.
CENT = 0.005
# PolicyEngine-US computes in float32. A remainder smaller than 4 ulps of the
# amounts it came from, or $1, is rounding rather than a missing item.
FLOAT32_RELATIVE_ROUNDING = 4 * 2**-24
ROUNDING = 1.0

# household_benefits entries that are not money to spend here: Social Security
# is entered income, and health coverage is left out of net income.
EXCLUDED_BENEFITS = frozenset({"social_security", "household_health_benefits"})

# Eligibility whose end the calculator marks without counting its value:
# name -> (PolicyEngine-US variable, which is positive while covered).
COVERAGE_VARIABLES = {
    "medicaid": "is_medicaid_eligible",
    "msp": "msp",
    "csfp": "commodity_supplemental_food_program_eligible",
}

# What other taxes hold, as eggnest.household itemizes them: employee FICA
# (payroll_tax), state payroll and self-employment tax, then the rest of
# household_tax_before_refundable_credits by PolicyEngine-US variable, with
# anything left over as other_taxes.
_NAMED_REST = (
    "state_use_tax",
    "local_income_tax_before_refundable_credits",
    "local_occupational_tax",
    # Zero under current law; a PolicyEngine-US reform can add it.
    "flat_tax",
)
OTHER_TAX_PARTS = (
    "payroll_tax",
    "state_payroll_tax",
    "self_employment_tax",
    *_NAMED_REST,
    "other_taxes",
)
# Parts of income_tax_before_refundable_credits with law of their own, which
# the federal figure cites when the household pays them.
FEDERAL_TAX_PARTS = ("net_investment_income_tax", "alternative_minimum_tax")


# SSI's unearned income sources, and the one the calculator takes out of them:
# withdrawals from retirement accounts it counts as resources.
SSI_UNEARNED_SOURCES = "gov.ssa.ssi.income.sources.unearned"
SSI_EXCLUDED_SOURCES = ("retirement_distributions",)
# Interest and dividends on savings the calculator counts as resources (42 USC
# 1382a(b)(23); 20 CFR 416.1124(c)(22)). PolicyEngine-US leaves them out of
# SSI's list itself from 2.185.1, and rule_changes raises if they come back.
SSI_SOURCES_ALREADY_OUT = ("interest_income", "dividend_income")
# The income New York's exclusion covers. An IRA withdrawal counts "whether or
# not the payments are periodic", as a qualifying one from a self-employed
# person's own plan does, but one from an employer's plan only if it is periodic (N.Y. Tax Law
# 612(c)(3-a); 20 NYCRR 112.3(c)(2)(i)(b), (ii)). The calculator asks the
# household neither whose plan it is nor whether payments are periodic.
NEW_YORK_EXCLUSION_SOURCES = (
    "gov.states.ny.tax.income.agi.subtractions.pension_exclusion.sources"
)
# Every income source Eggnest takes out of a PolicyEngine-US list, by list.
REMOVED_SOURCES = {
    SSI_UNEARNED_SOURCES: SSI_EXCLUDED_SOURCES,
    NEW_YORK_EXCLUSION_SOURCES: ("taxable_401k_distributions",),
}


def engine_label() -> str:
    return f"{ENGINE} {package_version('policyengine-us')}"


# PolicyEngine-US's IRMAA files hold the income lines and amounts CMS
# published. PolicyEngine-US projects later years when it loads them
# (parameters/uprating_extensions.py, PolicyEngine-US PR #10103), and a loaded
# projection looks like a published value, so the year comes from the files.
IRMAA_FILES = tuple(
    f"policyengine_us/parameters/gov/hhs/medicare/{part}/irmaa/{status}.yaml"
    for part in ("part_b", "part_d")
    for status in ("single", "joint")
)


class _DatesAsText(yaml.SafeLoader):
    """A YAML loader that keeps dates as written, as PolicyEngine-core loads
    its parameter files (policyengine_core/parameters/config.py), so a
    0000-01-01 key loads instead of raising."""


_DatesAsText.add_constructor(
    "tag:yaml.org,2002:timestamp", lambda _loader, node: node.value
)


def latest_year_in_every_file(texts: Iterable[str]) -> int:
    """The last year for which every threshold and amount in these IRMAA files
    holds a value.

    A bracket whose threshold and amount are zero in every year, the first
    bracket of each file (no surcharge below the first line), holds none of
    Medicare's figures, and PolicyEngine-US has skipped years in it, so it
    doesn't count."""
    latest = []
    for text in texts:
        for bracket in yaml.load(text, Loader=_DatesAsText)["brackets"]:
            fields = [bracket[name] for name in ("threshold", "amount")]
            fields = [values.get("values", values) for values in fields]
            if all(value == 0 for values in fields for value in values.values()):
                continue
            for values in fields:
                latest.append(max(int(str(instant)[:4]) for instant in values))
    if not latest:
        raise ValueError("No IRMAA bracket holds a nonzero threshold or amount")
    return min(latest)


@lru_cache(maxsize=1)
def medicare_published_year() -> int:
    """The latest year of CMS's income lines and amounts that PolicyEngine-US
    holds for every tier of Part B and Part D, single and joint."""
    files = distribution(ENGINE)
    return latest_year_in_every_file(
        files.locate_file(path).read_text() for path in IRMAA_FILES
    )


def rule_changes(tax_year: int) -> dict:
    """The PolicyEngine-US parameter reform the calculator runs: from
    ``tax_year`` on, two lists of income sources without ``REMOVED_SOURCES``.

    SSI's unearned income: the calculator counts every retirement, brokerage
    and cash balance as an SSI resource. It reads a withdrawal from one as the
    resource in another form, not income (20 CFR 416.1103(c), 416.1207(e); POMS
    SI 01110.600 B.4), as POMS says in words for Trump Account distributions
    (SI 01120.250 B.2) and a deemed spouse's pension withdrawals (SI 01330.120
    C.2). PolicyEngine-US already leaves out interest and dividends
    (``SSI_SOURCES_ALREADY_OUT``).

    New York's pension exclusion: ``NEW_YORK_EXCLUSION_SOURCES`` says why
    workplace plan withdrawals come out. No other state reads that list.
    """
    from policyengine_us.system import system

    instant = f"{tax_year}-01-01"
    reform = {}
    for path, removed in REMOVED_SOURCES.items():
        sources = list(system.parameters.get_child(path)(instant))
        missing = [source for source in removed if source not in sources]
        if missing:
            raise RuntimeError(
                f"PolicyEngine-US no longer lists {', '.join(missing)} among "
                f"{path}; review Eggnest's change to it"
            )
        reform[path] = {instant: [s for s in sources if s not in removed]}
        if path == SSI_UNEARNED_SOURCES:
            back = [source for source in SSI_SOURCES_ALREADY_OUT if source in sources]
            if back:
                raise RuntimeError(
                    f"PolicyEngine-US lists {', '.join(back)} among {path} again; "
                    "review Eggnest's change to it"
                )
    return reform


@lru_cache(maxsize=1)
def tax_benefit_system(tax_year: int):
    """PolicyEngine-US with ``rule_changes``, built once per process.

    Building a system takes several seconds, so every simulation shares this
    one, as PolicyEngine-US's household API shares its own.
    """
    from policyengine_us import CountryTaxBenefitSystem

    return CountryTaxBenefitSystem(reform=rule_changes(tax_year))


def simulation(inputs: USDrawdownYearInput, draws: np.ndarray):
    """The PolicyEngine-US simulation of one household per draw amount."""
    from policyengine_us import Simulation

    return Simulation(
        situation=build_situation(inputs, draws),
        tax_benefit_system=tax_benefit_system(inputs.tax_year),
    )


def _rounding(scale: np.ndarray) -> np.ndarray:
    return np.maximum(ROUNDING, FLOAT32_RELATIVE_ROUNDING * np.abs(scale))


def reported_draw(inputs: USDrawdownYearInput, draws: np.ndarray) -> np.ndarray:
    """The part of each draw PolicyEngine-US sees as market income."""
    if inputs.draw_source in ("traditional", "roth"):
        return np.asarray(draws, dtype=float)
    if inputs.draw_source == "taxable":
        return np.asarray(draws, dtype=float) * inputs.taxable_gain_share
    return np.zeros(len(draws))


def entered_market_income(inputs: USDrawdownYearInput, draws: np.ndarray) -> np.ndarray:
    """Market income the household entered, by PolicyEngine-US's definition."""
    base = sum(
        person.pension_income
        + person.government_pension_income
        + person.earnings
        + person.other_traditional_withdrawals
        for _, person in inputs.people
    )
    base += inputs.taxable_interest + inputs.tax_exempt_interest + inputs.dividends
    return base + reported_draw(inputs, draws)


def own_savings(
    inputs: USDrawdownYearInput, who: str, person: USDrawdownPerson
) -> float:
    """The savings PolicyEngine-US counts as this person's own
    (``ssi_countable_resources``): their traditional and Roth balances, and
    for the first person the household's cash and investments too.

    The sum goes through whole cents (``eggnest.money.cents``), so it is the
    exact decimal sum: four balances whose cents add to $2,000.00 come to
    2,000.0, not the 2000.0000000000002 float addition can give, and the
    Colorado caveats compare the figure PolicyEngine-US is sent."""
    amounts = [person.traditional_balance, person.roth_balance]
    if who == "you":
        amounts += [inputs.cash_savings, inputs.taxable_balance]
    return sum(cents(amount) for amount in amounts) / 100


def _person_inputs(
    inputs: USDrawdownYearInput,
    who: str,
    person: USDrawdownPerson,
    draw: float,
) -> dict:
    year = str(inputs.tax_year)
    later = str(inputs.tax_year + MEDICARE_PREMIUM_LAG_YEARS)
    owns_draw = inputs.draw_owner == who
    # Traditional withdrawals by kind of account.
    traditional = {"ira": 0.0, "workplace_plan": 0.0}
    traditional[
        person.other_withdrawals_account
    ] += person.other_traditional_withdrawals
    if owns_draw and inputs.draw_source == "traditional":
        traditional[inputs.draw_account] += draw
    roth = draw if owns_draw and inputs.draw_source == "roth" else 0.0
    role = "is_tax_unit_head" if who == "you" else "is_tax_unit_spouse"
    values: dict = {
        "age": {year: person.age, later: person.age + MEDICARE_PREMIUM_LAG_YEARS},
        role: {year: True, later: True},
        "social_security_retirement": {year: person.social_security},
        "taxable_private_pension_income": {year: person.pension_income},
        "taxable_public_pension_income": {year: person.government_pension_income},
        "employment_income": {year: person.earnings},
        "taxable_ira_distributions": {year: traditional["ira"]},
        "taxable_401k_distributions": {year: traditional["workplace_plan"]},
        "tax_exempt_ira_distributions": {year: roth},
        "taxable_roth_conversions": {year: person.roth_conversion},
        # #82: 7 CFR 247.10–11. Keep eligibility but remove the program
        # cost from household_benefits and household_net_income together.
        "takes_up_csfp_if_eligible": {year: False},
    }
    if inputs.state == "NE":
        # Nebraska subtracts a public pension only up to csrs_retirement_pay,
        # which adds no income of its own (ne_csrs_retirement_subtraction). The
        # form asks Nebraskans to enter only exempt pensions here: a CSRS
        # annuity or military retired pay (Neb. Rev. Stat. 77-2716(15), (20)).
        values["csrs_retirement_pay"] = {year: person.government_pension_income}
    # A couple's interest, dividends and sale gains, half each.
    share = 0.5 if inputs.spouse is not None else 1.0
    gain = draw * inputs.taxable_gain_share if inputs.draw_source == "taxable" else 0.0
    values.update(
        {
            "taxable_interest_income": {year: share * inputs.taxable_interest},
            "tax_exempt_interest_income": {year: share * inputs.tax_exempt_interest},
            "qualified_dividend_income": {year: share * inputs.dividends},
            "long_term_capital_gains": {year: share * gain},
        }
    )
    if who == "you":
        values.update(
            {
                "bank_account_assets": {year: inputs.cash_savings},
                "stock_assets": {year: inputs.taxable_balance},
                # One set of bills per household, including on joint returns.
                "rent": {year: inputs.monthly_rent * 12},
                "real_estate_taxes": {year: inputs.property_tax},
                "other_medical_expenses": {year: inputs.monthly_medical * 12},
            }
        )
    values["ssi_countable_resources"] = {year: own_savings(inputs, who, person)}
    return values


def build_situation(inputs: USDrawdownYearInput, draws: np.ndarray) -> dict:
    """One PolicyEngine-US household per draw amount, in draw order."""
    year = str(inputs.tax_year)
    later = str(inputs.tax_year + MEDICARE_PREMIUM_LAG_YEARS)
    joint = inputs.filing_status == "married_filing_jointly"
    filing_status = "JOINT" if joint else "SINGLE"
    state_fips = STATE_FIPS[inputs.state]
    situation: dict = {
        "people": {},
        "households": {},
        "tax_units": {},
        "spm_units": {},
        "families": {},
        "marital_units": {},
    }
    for index, draw in enumerate(np.asarray(draws, dtype=float)):
        members = []
        for who, person in inputs.people:
            person_id = f"{who}_{index}"
            members.append(person_id)
            situation["people"][person_id] = _person_inputs(
                inputs, who, person, float(draw)
            )
        situation["households"][f"household_{index}"] = {
            "members": members,
            "state_fips": {year: state_fips, later: state_fips},
        }
        situation["tax_units"][f"tax_unit_{index}"] = {
            "members": members,
            "filing_status": {year: filing_status, later: filing_status},
            # This year's Medicare premium turns on income two years ago, which
            # the form doesn't ask for. PolicyEngine-US would use this year's,
            # draw included, so a larger draw would raise the premium that
            # states such as Wisconsin and Missouri deduct, and cut state tax.
            # Zero gives everyone the standard premium.
            "medicare_irmaa_magi_two_years_prior": {year: 0.0},
        }
        for group in ("spm_units", "families", "marital_units"):
            situation[group][f"{group}_{index}"] = {"members": list(members)}
        situation["spm_units"][f"spm_units_{index}"].update(
            {
                "mortgage_payments": {year: inputs.monthly_mortgage * 12},
                "homeowners_insurance": {year: inputs.home_insurance},
                "has_heating_cooling_expense": {year: inputs.heating_or_cooling},
            }
        )
        home = situation["households"][f"household_{index}"]
        if inputs.monthly_mortgage:
            home["tenure_type"] = {year: "OWNED_WITH_MORTGAGE"}
        elif inputs.monthly_rent:
            home["tenure_type"] = {year: "RENTED"}
        elif inputs.property_tax or inputs.home_insurance:
            home["tenure_type"] = {year: "OWNED_OUTRIGHT"}
    return situation


@dataclass
class USYearArrays:
    """A household's year at each draw amount; each array has one value per draw.

    Taxes and benefits are household totals in dollars for the tax year.
    ``other_tax_parts`` splits ``other_taxes`` by the keys ``OTHER_TAX_PARTS``
    names; an engine that doesn't itemize them leaves it empty.
    ``federal_tax_parts`` holds the parts of federal income tax that
    ``FEDERAL_TAX_PARTS`` names. ``state_tax_election`` is true where
    PolicyEngine-US elects Wisconsin's retirement income exclusion
    (``wi_retirement_income_exclusion_elected``). ``state_income_tax`` already
    holds that path's tax, so the flag only adds citations. It is None for a
    household outside Wisconsin and from an engine that doesn't report it
    (such as a stand-in).
    """

    federal_income_tax: np.ndarray
    state_income_tax: np.ndarray
    other_taxes: np.ndarray
    benefits: np.ndarray
    programs: dict[str, np.ndarray]
    taxable_social_security: np.ndarray
    medicare_income: np.ndarray
    later_medicare_surcharge: np.ndarray
    coverage: dict[str, np.ndarray] = field(default_factory=dict)
    other_tax_parts: dict[str, np.ndarray] = field(default_factory=dict)
    federal_tax_parts: dict[str, np.ndarray] = field(default_factory=dict)
    state_tax_election: np.ndarray | None = None
    people_on_medicare: int = 0
    medicare_lines: list[float] = field(default_factory=list)
    medicare_published_year: int = 0
    snap_possible: bool = False
    itemizes_state_tax: bool = False
    mi_medicaid_asset_gap: bool = False

    @property
    def taxes(self) -> np.ndarray:
        return self.federal_income_tax + self.state_income_tax + self.other_taxes


class PolicyEngineUSYear:
    """Evaluates a household's year with PolicyEngine-US."""

    name = ENGINE

    def label(self) -> str:
        return engine_label()

    @deep_stack
    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        draws = np.asarray(draws, dtype=float)
        sim = simulation(inputs, draws)
        year = inputs.tax_year
        later = year + MEDICARE_PREMIUM_LAG_YEARS

        def household(variable: str, period: int = year) -> np.ndarray:
            return np.asarray(
                sim.calculate(variable, period, map_to="household"), dtype=float
            )

        # Taxes, all before refundable credits. PolicyEngine-US applies each
        # state's elections inside its tax before refundable credits and its
        # refundable credits (state_income_tax is exactly the one less the
        # other), so Wisconsin's retirement income exclusion needs nothing here.
        federal = household("income_tax_before_refundable_credits")
        state = household("state_income_tax_before_refundable_credits")
        state_credits = household("household_refundable_state_tax_credits")
        # Where PolicyEngine-US elects Wisconsin's retirement income exclusion,
        # the state figure cites it (drawdown_us._state_tax_citations).
        election = (
            household("wi_retirement_income_exclusion_elected") > 0
            if inputs.state == "WI"
            else None
        )
        employee_payroll = household("employee_payroll_tax")
        state_payroll = household("employee_state_payroll_tax")
        self_employment = household("self_employment_tax")
        payroll = employee_payroll + self_employment
        household_tax = household("household_tax_before_refundable_credits")
        # State use tax and local taxes: the rest of the household's tax, by
        # PolicyEngine-US variable, and whatever remains beyond float32 rounding.
        named = {name: household(name) for name in _NAMED_REST}
        unnamed = (
            household_tax
            - federal
            - state
            - payroll
            - sum(named.values(), np.zeros(len(draws)))
        )
        unnamed = np.where(np.abs(unnamed) < _rounding(household_tax), 0.0, unnamed)
        other_tax_parts = {
            "payroll_tax": employee_payroll - state_payroll,
            "state_payroll_tax": state_payroll,
            "self_employment_tax": self_employment,
            **named,
            "other_taxes": unnamed,
        }

        # Benefits: household_benefits without Social Security and health
        # coverage, plus market income PolicyEngine computes that the household
        # didn't enter (the Alaska Permanent Fund Dividend), plus refundable
        # credits.
        parameters = sim.tax_benefit_system.parameters(f"{year}-01-01")
        all_benefits = household("household_benefits")
        non_credit = (
            all_benefits
            - household("social_security")
            - household("household_health_benefits")
        )
        programs: dict[str, np.ndarray] = {}
        for program in parameters.gov.household.household_benefits:
            if program in EXCLUDED_BENEFITS:
                continue
            values = household(program)
            if np.any(np.abs(values) > CENT):
                programs[program] = values
        other_benefits = non_credit - sum(programs.values(), np.zeros(len(draws)))
        if np.any(np.abs(other_benefits) >= _rounding(all_benefits)):
            programs["other_benefits"] = other_benefits

        market_income = household("household_market_income")
        computed_income = market_income - entered_market_income(inputs, draws)
        computed_income = np.where(
            np.abs(computed_income) < _rounding(market_income), 0.0, computed_income
        )
        permanent_fund = household("ak_permanent_fund_dividend")
        if np.any(permanent_fund > CENT):
            programs["ak_permanent_fund_dividend"] = permanent_fund
        other_computed = computed_income - permanent_fund
        if np.any(np.abs(other_computed) >= _rounding(market_income)):
            programs["other_computed_income"] = other_computed

        federal_credits = household("income_tax_refundable_credits")
        if np.any(np.abs(federal_credits) > CENT):
            programs["income_tax_refundable_credits"] = federal_credits
        if np.any(np.abs(state_credits) > CENT):
            programs["household_refundable_state_tax_credits"] = state_credits
        benefits = non_credit + computed_income + federal_credits + state_credits

        coverage = {
            name: household(variable) > CENT
            for name, variable in COVERAGE_VARIABLES.items()
        }

        # Medicare premiums two years on, set by this year's income.
        enrolled = np.asarray(sim.calculate("medicare_enrolled", later), dtype=float)
        part_b = np.asarray(
            sim.calculate("gross_medicare_part_b_premium_if_enrolled", later),
            dtype=float,
        ) - enrolled * np.asarray(
            sim.calculate("base_part_b_premium", later), dtype=float
        )
        surcharge = sim.map_result(part_b, "person", "household") + household(
            "income_adjusted_part_d_premium_surcharge", later
        )
        people_on_medicare = int(
            round(float(sim.map_result(enrolled, "person", "household")[0]))
        )

        # is_snap_eligible: seniors need no gross test. Expenses can change
        # net income, but cannot remedy a failed asset test outside categorical
        # eligibility. Check both SNAP fiscal years in the calendar year.
        snap_possible = any(
            np.any(sim.calculate(test, f"{year}-{month}"))
            for month in ("01", "10")
            for test in ("meets_snap_asset_test", "meets_snap_categorical_eligibility")
        )
        # PolicyEngine/policyengine-us#8453. Compare the engine's own tests
        # for the two asset standards only where income would qualify.
        mi_gap = inputs.state == "MI" and np.any(
            sim.calculate("is_optional_senior_or_disabled_income_eligible", year)
            & ~sim.calculate("is_optional_senior_or_disabled_asset_eligible", year)
            & sim.calculate("msp_asset_eligible", f"{year}-01")
        )
        return USYearArrays(
            snap_possible=snap_possible,
            mi_medicaid_asset_gap=bool(mi_gap),
            itemizes_state_tax=bool(
                np.any(
                    (household("tax_unit_itemizes") > 0)
                    & (state > CENT)
                    & (federal > CENT)
                    & (inputs.draw_source in ("traditional", "taxable"))
                    & (reported_draw(inputs, draws) > 0)
                )
            ),
            federal_income_tax=federal,
            state_income_tax=state,
            other_taxes=sum(other_tax_parts.values(), np.zeros(len(draws))),
            benefits=benefits,
            programs=programs,
            taxable_social_security=household("taxable_social_security"),
            medicare_income=household("medicare_irmaa_magi_two_years_prior", later),
            later_medicare_surcharge=np.asarray(surcharge, dtype=float),
            coverage=coverage,
            other_tax_parts=other_tax_parts,
            federal_tax_parts={name: household(name) for name in FEDERAL_TAX_PARTS},
            state_tax_election=election,
            people_on_medicare=people_on_medicare,
            medicare_lines=_medicare_lines(sim, inputs, later),
            medicare_published_year=medicare_published_year(),
        )


def _medicare_lines(sim, inputs: USDrawdownYearInput, premium_year: int) -> list[float]:
    """Where the income-related premium steps up in the premium year: CMS's
    lines when PolicyEngine-US holds them, otherwise its projections (42 USC
    1395r(i)(5)). Part D uses the Part B lines (42 USC 1395w-113(a)(7)(A),
    (B)(i)(I))."""
    status = "joint" if inputs.filing_status == "married_filing_jointly" else "single"
    scale = getattr(
        sim.tax_benefit_system.parameters.gov.hhs.medicare.part_b.irmaa, status
    )
    thresholds = scale(f"{premium_year}-01-01").thresholds
    return [float(line) for line in thresholds if line > 0]
