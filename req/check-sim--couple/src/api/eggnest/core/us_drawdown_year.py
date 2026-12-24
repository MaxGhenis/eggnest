"""Core envelope for the one-year US drawdown calculator."""

from __future__ import annotations

from importlib.metadata import version as package_version
from typing import Any

from eggnest import __version__
from eggnest.drawdown_us import citations, coverage_notes, run_us_drawdown_year
from eggnest.models_us_drawdown import (
    JOINT_TABLE_AGE_GAP,
    MEDICARE_AGE,
    MEDICARE_PREMIUM_LAG_YEARS,
    USDrawdownPerson,
    USDrawdownYearInput,
    USDrawdownYearResult,
    minimum_cents,
    source_balance,
)
from eggnest.money import cents
from eggnest.us_year_engine import medicare_published_year, own_savings

from .schemas import (
    SCENARIO_SCHEMA_VERSION,
    EngineResult,
    EngineScenario,
    ModelSource,
    Reproducibility,
)

ENGINE_ID = "us_drawdown_year"
ENGINE_COUNTRY = "USA"
ENGINE_VERSION = "0.1.0"
OUTPUT_KEY = "us_drawdown_year_result"
# Colorado's Old Age Pension resource limits (9 CCR 2503-5 3.520.72 A.1-A.2).
# PolicyEngine-US's co_oap_eligible tests each person's own figure against
# the limit for their claim, the couple's when both spouses are aged, as every
# couple here is.
COLORADO_OAP_LIMITS = {"single": 2_000.0, "couple": 3_000.0}
# Supplements that go only to SSI recipients with no other income, which
# PolicyEngine-US tests against SSI's income sources: state -> (name, law,
# whether everyone or someone in the household must have no such income).
# South Dakota pools an eligible couple's income (sd_ssp_independent);
# Wyoming reads each person's own (wy_ssp_eligible).
SOLE_INCOME_SUPPLEMENTS = {
    "SD": ("South Dakota’s state supplement", "ARSD 67:12:14:03(2)", all),
    "WY": (
        "Wyoming’s state supplement",
        "Wyoming’s Eligibility Online Manual M1804",
        any,
    ),
}


# States with an income tax, by code, as a caveat names them. Alaska, Florida,
# Nevada, New Hampshire, South Dakota, Tennessee, Texas, Washington and Wyoming
# tax no pension or retirement withdrawal in 2026.
INCOME_TAX_STATES = {
    "AL": "Alabama",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "the District of Columbia",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WV": "West Virginia",
    "WI": "Wisconsin",
}
# The states whose law we have read on pensions, IRA withdrawals and workplace
# plan withdrawals, and where our result follows it or a caveat of the state's
# own says where it doesn't:
# - LA: La. R.S. 47:44.1; 2025 IT-540 instructions, code 06E.
# - NC: G.S. 105-153.5(b)(5), (5a); NCDOR's page on the Bailey decision.
# - NE: Neb. Rev. Stat. 77-2716(14), (15), (20).
# - NY: Tax Law 612(c)(3), (3-a); 20 NYCRR 112.3(c).
# Read in part, so still out: AL (its $6,000 exemption), AZ and KS (the federal
# Thrift Savings Plan), ID (whether military retired pay shares the cap), MA
# (IRA contributions already taxed), MD (one-off 401(k) withdrawals), MI
# (401(k) deferrals), MN (military retired pay, exempt unless the
# person claims the credit for past military service), MO (government-run
# workplace plans) and WI (everything but the age 67 exclusion).
CHECKED_PENSION_STATES = frozenset({"LA", "NC", "NE", "NY"})


# PolicyEngine-US's rules for these states add all tax-exempt interest to state
# income, so nothing entered there escapes state tax.
ADDS_TAX_EXEMPT_INTEREST = frozenset({"IL", "VT", "WI"})


def build_us_drawdown_year_scenario(
    inputs: USDrawdownYearInput | dict[str, Any],
    tags: dict[str, str] | None = None,
) -> EngineScenario:
    """Build a canonical core scenario from drawdown calculator inputs."""
    parsed = (
        inputs
        if isinstance(inputs, USDrawdownYearInput)
        else USDrawdownYearInput.model_validate(inputs)
    )
    return EngineScenario(
        schema_version=SCENARIO_SCHEMA_VERSION,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        inputs=parsed.model_dump(mode="json"),
        tags=tags or {},
    )


def run_us_drawdown_year_scenario(
    scenario_or_inputs: EngineScenario | USDrawdownYearInput | dict[str, Any],
) -> EngineResult:
    """Run the calculator and return the canonical result envelope."""
    scenario, inputs = _normalize_scenario(scenario_or_inputs)
    return build_us_drawdown_year_result(scenario, inputs, run_us_drawdown_year(inputs))


def build_us_drawdown_year_result(
    scenario: EngineScenario,
    inputs: USDrawdownYearInput,
    result: USDrawdownYearResult,
) -> EngineResult:
    """Wrap a calculator result in the stable core result envelope."""
    versions = {
        "policyengine-us": package_version("policyengine-us"),
        "policyengine-core": package_version("policyengine-core"),
    }
    return EngineResult(
        scenario_schema_version=scenario.schema_version,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        assumptions=_assumptions(inputs, result),
        outputs={OUTPUT_KEY: result.model_dump(mode="json")},
        citations=citations(result),
        sources=_sources(versions),
        caveats=caveats_for(inputs, result),
        reproducibility=Reproducibility(
            engine_version=ENGINE_VERSION,
            model_version=__version__,
            parameter_year=inputs.tax_year,
            tax_engine_versions=versions,
        ),
    )


def extract_us_drawdown_year_result(result: EngineResult) -> USDrawdownYearResult:
    """Extract the calculator result from a core engine result."""
    return USDrawdownYearResult.model_validate(result.outputs[OUTPUT_KEY])


def _normalize_scenario(
    scenario_or_inputs: EngineScenario | USDrawdownYearInput | dict[str, Any],
) -> tuple[EngineScenario, USDrawdownYearInput]:
    if isinstance(scenario_or_inputs, EngineScenario):
        if scenario_or_inputs.engine != ENGINE_ID:
            raise ValueError(
                f"Unsupported US drawdown engine: {scenario_or_inputs.engine}"
            )
        inputs = USDrawdownYearInput.model_validate(scenario_or_inputs.inputs)
        return scenario_or_inputs, inputs
    scenario = build_us_drawdown_year_scenario(scenario_or_inputs)
    return scenario, USDrawdownYearInput.model_validate(scenario.inputs)


_DRAW_TREATMENT = {
    "traditional": (
        "taxable distribution of the owner from {account}; "
        "unearned income for SNAP; for SSI and the programs that use its income "
        "rules, Eggnest reads it as a resource changing form, not income "
        "(20 CFR 416.1103(c))"
    ),
    "roth": (
        "qualified Roth distribution of the owner (tax_exempt_ira_distributions): "
        "untaxed, but unearned income for SNAP; for SSI and the programs that "
        "use its income rules, Eggnest reads it as a resource changing form, "
        "not income (20 CFR 416.1103(c))"
    ),
    "taxable": (
        "sale of investments: the gain share is long-term capital gain, the rest "
        "returns basis"
    ),
    "cash": "spending cash savings, which is not income",
}


_TRADITIONAL_ACCOUNTS = {
    "ira": "an IRA (taxable_ira_distributions)",
    "workplace_plan": (
        "a workplace plan such as a 401(k) or 403(b) (taxable_401k_distributions)"
    ),
}


def _assumptions(
    inputs: USDrawdownYearInput, result: USDrawdownYearResult
) -> dict[str, Any]:
    return {
        "currency": "USD",
        "tax_year": inputs.tax_year,
        "state": inputs.state,
        "filing_status": inputs.filing_status,
        "household": (
            "a married couple filing jointly"
            if inputs.spouse is not None
            else "one person filing single"
        ),
        "tax_and_benefit_engine": "policyengine-us",
        "draw_treatment": _DRAW_TREATMENT[inputs.draw_source].format(
            account=_TRADITIONAL_ACCOUNTS[inputs.draw_account]
        ),
        "taxable_gain_share": result.assumptions.taxable_gain_share_applied,
        "money_to_spend_definition": (
            "the income the household enters plus the draw, less taxes before "
            "refundable credits, plus benefits and refundable credits; it equals "
            "PolicyEngine-US household_net_income plus the part of the draw that "
            "isn't income, without health benefits or costs"
        ),
        "savings_tested": (
            "balances on January 1, 2026, held all year; retirement accounts "
            "count toward ssi_countable_resources at their full balance (POMS "
            "SI 01120.210 A.3, B, D.2), and SNAP leaves them out"
        ),
        "policyengine_us_reform": (
            "retirement_distributions, interest_income and dividend_income "
            "taken out of SSI's unearned income sources "
            "(gov.ssa.ssi.income.sources.unearned): Eggnest reads a withdrawal "
            "from an account counted as a resource as a resource changing form, "
            "not income (20 CFR 416.1103(c), 416.1207(e); POMS SI 01110.600 "
            "B.4, SI 01120.250 B.2), and SSI excludes interest and dividends on "
            "countable resources (42 USC 1382a(b)(23); 20 CFR 416.1124(c)(22)); "
            "and taxable_401k_distributions taken out of the income New York's "
            "$20,000 pension exclusion covers "
            "(gov.states.ny.tax.income.agi.subtractions.pension_exclusion.sources), "
            "since it covers only periodic payments from an employer's plan (N.Y. "
            "Tax Law 612(c)(3-a); 20 NYCRR 112.3(c)(2)(i)(b)); it can also "
            "cover one-off payments from a self-employed person's own plan, "
            "unless special lump-sum averaging taxes them or the money went in "
            "after retirement (112.3(c)(2)(ii); Form IT-201-I), which the inputs "
            "don't tell apart, so those are taxed too"
        ),
        "household_income_owner": (
            "split evenly between the spouses on a joint return; the filer otherwise"
        ),
        "household_savings_owner": "the first person",
        "medicare_premium_year": inputs.tax_year + MEDICARE_PREMIUM_LAG_YEARS,
        "medicare_lines_and_amounts": _medicare_figures(result),
        "medicare_part_d": "we assume everyone on Medicare has Part D",
        "dividends": "qualified",
        "capital_gains": "long-term",
        "roth_withdrawals": "qualified distributions",
    }


def _sources(versions: dict[str, str]) -> list[ModelSource]:
    return [
        ModelSource(
            name="PolicyEngine US",
            url="https://github.com/PolicyEngine/policyengine-us",
            version=versions["policyengine-us"],
            notes=(
                "Computes federal and state income taxes, SNAP, SSI and other "
                "benefits, Medicaid and Medicare Savings Program eligibility, and "
                "Medicare's income-related premiums."
            ),
        ),
        ModelSource(
            name="PolicyEngine Core",
            url="https://github.com/PolicyEngine/policyengine-core",
            version=versions["policyengine-core"],
            notes="The microsimulation framework PolicyEngine US runs on.",
        ),
        ModelSource(
            name="IRS Uniform Lifetime Table",
            url="https://www.irs.gov/publications/p590b",
            notes="Gives the divisors for the 2026 required minimum distributions (26 CFR 1.401(a)(9)-9).",
        ),
    ]


def _ssi_income_caveats(
    inputs: USDrawdownYearInput, has_retirement_balance: bool
) -> list[str]:
    """What we leave out of SSI's income that PolicyEngine-US counts, and why."""
    reasons = []
    left_out = []
    if has_retirement_balance:
        reasons.append(
            "SSI, and the Medicare Savings Programs and Medicaid for people 65 and older that follow SSI’s income rules, don’t count as income what you get for a resource: it is the resource in another form (20 CFR 416.1103(c)). We read a withdrawal from a retirement account the same way. SSA’s rules say so in words only for Trump Accounts, a kind of IRA, and for withdrawals by a spouse not on SSI whose income SSA counts toward yours (POMS SI 01120.250 B.2, SI 01330.120 C.2)."
        )
        left_out.append("withdrawals")
    if inputs.taxable_interest + inputs.tax_exempt_interest + inputs.dividends > 0:
        reasons.append(
            "SSI leaves out interest and dividends earned on savings it counts (42 USC 1382a(b)(23))."
        )
        left_out.append("interest and dividends")
    if not reasons:
        return []
    reasons.append(
        f"PolicyEngine-US counts {' and '.join(left_out)} as SSI income, so we change that when we run it."
    )
    return [" ".join(reasons)]


def _ssi_caveats(
    inputs: USDrawdownYearInput, result: USDrawdownYearResult | None = None
) -> list[str]:
    """Where SSI's rules, and those of the programs that follow them, may
    differ from what we count for these inputs, and for this result when
    there is one."""
    caveats = []
    people = inputs.people
    if any(person.traditional_balance > 0 for _, person in people):
        caveats.append(
            "If a workplace plan entitles you to an annuity or other regular payments, SSA requires you to apply for them and choose them over a lump sum. It may then leave the plan out of your resources and count the payments as income (POMS SI 01120.210 B, E.1; SI 00830.160 B.1). Taking a lump sum instead can make you ineligible for SSI for that month (POMS SI 00510.001 D.4). We don’t model that."
        )
    for who, person in people:
        if person.earnings <= 0 or person.traditional_balance <= 0:
            continue
        if who == "spouse":
            part = "your spouse’s traditional balance is in a plan at their current job that pays nothing until they leave"
        else:
            part = "your traditional balance is in a plan at your current job that pays nothing until you leave"
        caveats.append(
            f"If part of {part}, SSI doesn’t count that part as a resource (POMS SI 01120.210 C.1). We count the whole balance."
        )
    for who, person in people:
        if person.age != MEDICARE_AGE:
            continue
        whom = "your spouse" if who == "spouse" else "you"
        caveats.append(
            f"PolicyEngine-US treats {whom} as 65 for all of {inputs.tax_year}. SSI decides each month (20 CFR 416.420) and counts someone as aged only once they are 65 (20 CFR 416.202(a)(1)), and Medicare’s hospital insurance starts the same way (42 USC 426(a)), so the SSI, Medicaid and Medicare Savings Program results here can include months before that birthday."
        )
    savings = (
        inputs.cash_savings
        + inputs.taxable_balance
        + sum(person.traditional_balance + person.roth_balance for _, person in people)
    )
    investment_income = (
        inputs.taxable_interest + inputs.tax_exempt_interest + inputs.dividends
    )
    if investment_income > 0 and inputs.cash_savings + inputs.taxable_balance <= 0:
        caveats.append(
            "SSI leaves out interest and dividends only when they come from savings it counts (42 USC 1382a(b)(23)), and we leave out all you enter. You entered interest or dividends but no cash or investments, so enter the savings they come from, or SSI here may be too high."
        )
    if inputs.state == "CO":
        caveats.extend(_colorado_caveats(inputs, savings, result))
    if inputs.state in SOLE_INCOME_SUPPLEMENTS and investment_income > 0:
        name, law, who_must = SOLE_INCOME_SUPPLEMENTS[inputs.state]
        # Income from SSI's sources that the reform leaves in.
        without_income = [
            person.social_security
            + person.pension_income
            + person.government_pension_income
            + person.earnings
            <= 0
            for _, person in people
        ]
        if who_must(without_income) and (result is None or _pays(result, "ssi")):
            caveats.append(
                f"{name} goes only to SSI recipients with no other income ({law}). PolicyEngine-US tests that against SSI’s income sources, so when we take interest and dividends out of SSI income, the test leaves them out too, and the page can show the supplement though you have interest or dividends. The state may not pay it."
            )
    return caveats


def _state_tax_caveats(inputs: USDrawdownYearInput) -> list[str]:
    """Where the household's state may tax its pensions and withdrawals
    otherwise than we show."""
    caveats = []
    people = inputs.people
    has_pension = any(
        person.pension_income + person.government_pension_income > 0
        for _, person in people
    )
    withdraws = (
        inputs.draw_source == "traditional" and source_balance(inputs) > 0
    ) or any(person.other_traditional_withdrawals > 0 for _, person in people)
    from_plan = (
        inputs.draws_from_workplace_plan(inputs.draw_owner)
        and source_balance(inputs) > 0
    ) or any(person.withdraws_from_workplace_plan for _, person in people)
    # A conversion is taxed as a withdrawal from a traditional account.
    converts = any(person.roth_conversion > 0 for _, person in people)
    if (
        inputs.state in INCOME_TAX_STATES
        and inputs.state not in CHECKED_PENSION_STATES
        and (has_pension or withdraws or converts)
    ):
        caveats.append(
            f"We haven’t checked how PolicyEngine-US taxes pensions, retirement withdrawals and Roth conversions in {INCOME_TAX_STATES[inputs.state]} against the state’s own rules, so your state tax could differ."
        )
    if inputs.state == "LA" and (withdraws or converts):
        caveats.append(
            "Louisiana leaves out $12,000 of each person’s retirement income from age 65, rising with prices from 2026 (La. R.S. 47:44.1(A)), and its tax form counts IRA and workplace plan withdrawals and Roth conversions. PolicyEngine-US leaves it out of pensions only, so your state tax can be lower than we show."
        )
    if inputs.state == "NC" and (has_pension or from_plan or converts):
        caveats.append(
            "North Carolina doesn’t tax a pension from the federal government, the state or its local governments if the retiree had five years of service as of August 12, 1989, or withdrawals and Roth conversions from the state’s own 401(k) and 457 plans if they signed up before that date (N.C. Gen. Stat. 105-153.5(b)(5)). Nor does it tax military retired pay after 20 years of service or a medical retirement, a Survivor Benefit Plan annuity from someone who retired that way (105-153.5(b)(5a)), or railroad retirement benefits (105-153.5(b)(3)). We tax all of these, so your state tax can be lower than we show."
        )
    if inputs.state == "MN" and any(
        person.government_pension_income > 0 for _, person in people
    ):
        caveats.append(
            "Minnesota doesn’t tax military retired pay, unless you claim its credit for past military service (Minn. Stat. 290.0132 subd. 21). We give it only the state’s limited subtraction for public pensions (subd. 34), so if any of your government pensions are military, your state tax can be lower than we show."
        )
    if inputs.state == "NY":
        if from_plan:
            caveats.append(
                "We tax every withdrawal from a workplace plan in New York as a one-off. The state leaves out up to $20,000 a year of regular payments from a plan. From the plan of someone who works for themselves, such as a Keogh, it can leave out one-off payments too, unless special lump-sum averaging taxes them or the money went in after retirement (N.Y. Tax Law 612(c)(3-a); 20 NYCRR 112.3(c)(2)(ii); Form IT-201-I). So if your payments are regular, or your plan comes from working for yourself, your tax can be lower than we show. The state also leaves out payments for your government service, lump sums included, from the federal Thrift Savings Plan or a plan your New York government employer paid into (N.Y. Tax Law 612(c)(3); 20 NYCRR 112.3(c)(1)(i); TSB-A-17(1)I), and we tax those too."
            )
        if converts:
            caveats.append(
                "New York leaves out up to $20,000 a year of money converted from a traditional IRA (N.Y. Tax Law 612(c)(3-a); TSB-M-98(7)I), and we treat every Roth conversion as one. It taxes a one-off conversion from an employer’s plan in full (20 NYCRR 112.3(c)(2)(i)(b)), unless it leaves out everything that plan pays, so if yours comes from an employer’s plan, your tax can be higher than we show."
            )
        if any(person.pension_income > 0 for _, person in people):
            caveats.append(
                "New York’s $20,000 pension exclusion doesn’t cover an annuity you bought yourself outside a retirement plan (20 NYCRR 112.3(c)(2)(i)(c)), or a share of a former spouse’s private pension paid to you under a court’s domestic relations order (Form IT-201-I, line 29). We apply it to everything you enter as pensions and annuities, so if you have either, your tax can be higher than we show. The state doesn’t tax Tier 2 or supplemental railroad retirement benefits. We tax them as a private pension, so if you entered any, your tax can be lower than we show."
            )
    return caveats


def _state_interest_caveats(inputs: USDrawdownYearInput) -> list[str]:
    """Where a state taxes interest otherwise than the federal government does,
    which the inputs don't tell apart: many leave out interest on US
    obligations and add interest on other states' bonds, as North Carolina does
    (G.S. 105-153.5(b)(1), (c)(1))."""
    if inputs.state not in INCOME_TAX_STATES:
        return []
    caveats = []
    if inputs.taxable_interest > 0:
        caveats.append(
            "Many states don’t tax interest on US Treasury securities. We tax all the taxable interest you enter, so if some comes from Treasuries, your state tax can be lower than we show."
        )
    if inputs.tax_exempt_interest > 0 and inputs.state not in ADDS_TAX_EXEMPT_INTEREST:
        caveats.append(
            "Many states tax interest on other states’ bonds. We don’t, so if some of your tax-exempt interest comes from them, your state tax can be higher than we show."
        )
    return caveats


def _pays(result: USDrawdownYearResult, program: str) -> bool:
    """Whether ``program``, a key of benefits_by_program, pays at the chosen
    draw or with no draw."""
    return any(
        outcome.benefits_by_program.get(program, 0.0) > 0
        for outcome in (result.at_chosen_draw, result.with_no_draw)
    )


def _retirement_balance(person: USDrawdownPerson) -> float:
    return person.traditional_balance + person.roth_balance


def _withdrawals_can_move_the_pension(
    inputs: USDrawdownYearInput, result: USDrawdownYearResult | None
) -> bool:
    """Whether a withdrawal can move Colorado's Old Age Pension in this
    result: it pays at the chosen draw or with no draw, or someone has other
    traditional withdrawals, which every draw includes and which can have
    ended it in every row. In Colorado, household_state_benefits holds the
    pension (co_oap) and a supplement for people under 60
    (co_state_supplement), which nobody here is. Without a result, the inputs
    alone decide."""
    if result is None:
        return True
    if any(person.other_traditional_withdrawals > 0 for _, person in inputs.people):
        return True
    return _pays(result, "household_state_benefits")


def _colorado_caveats(
    inputs: USDrawdownYearInput,
    savings: float,
    result: USDrawdownYearResult | None = None,
) -> list[str]:
    """Where Colorado's Old Age Pension, as PolicyEngine-US runs it, can differ
    from Colorado's rules for these inputs, and for this result when there is
    one."""
    caveats = []
    people = inputs.people
    limit = COLORADO_OAP_LIMITS["couple" if inputs.spouse is not None else "single"]
    # Those whose own savings PolicyEngine-US finds within the limit.
    within = [
        who for who, person in people if own_savings(inputs, who, person) <= limit
    ]
    if inputs.spouse is not None and savings > 0:
        caveat = "Colorado adds up a couple’s savings for the Old Age Pension’s limit (9 CCR 2503-5 3.520.72 A), but PolicyEngine-US tests each spouse’s own savings against it. We put the cash and investments you share on you, so the page can show an Old Age Pension for one of you that Colorado wouldn’t pay."
        # PolicyEngine-US deems the other spouse's unearned income, retirement
        # withdrawals included, to the spouse it pays (co_oap_deemed_income).
        other = {"you": inputs.spouse, "spouse": inputs.you}
        if any(_retirement_balance(other[who]) > 0 for who in within):
            caveat += " PolicyEngine-US also counts the other spouse’s unearned income above $1,032 a month toward that pension (3.534 B), retirement-account withdrawals included, so it can fall as that spouse takes money from a retirement account."
        caveats.append(caveat)
    # PolicyEngine-US finds someone over the limit at full balance, though the
    # household's savings, which Colorado adds up, are within it at 80%. In
    # fifths of a cent, so a sum at exactly the limit is within it.
    after_tax = sum(
        5 * cents(own_savings(inputs, who, person)) - cents(person.traditional_balance)
        for who, person in people
    )
    if len(within) < len(people) and after_tax <= 5 * cents(limit):
        caveats.append(
            "Colorado counts a retirement account at its balance less the tax due, or at 80% of it if you don’t know the tax (9 CCR 2503-5 3.520.73 B.1). We count the full balance, which puts you over the Old Age Pension’s savings limit, so if your income is low enough, you may get a pension that we don’t show."
        )
    if (
        within
        and any(_retirement_balance(person) > 0 for _, person in people)
        and _withdrawals_can_move_the_pension(inputs, result)
    ):
        caveats.append(
            "PolicyEngine-US counts IRA, 401(k) and Roth withdrawals as income for Colorado’s Old Age Pension, and we keep that, though we don’t count them for SSI. Colorado counts pension and retirement payments as income (9 CCR 2503-5 3.520.785 B.2), and until February 2026 its rules said money moved from your own retirement account is income (3.510); the current rules don’t say how a withdrawal you choose counts. Colorado counts income in the month you receive it, though it averages over 12 months income it expects but whose amount varies (3.520.781 G, G.2.d), while we spread a withdrawal over the year, so a one-time withdrawal may lower the pension in fewer months than we show. A pension under $189 a month is raised to $189 (3.530 C, 3.532 B), so a small withdrawal can end a payment worth more than the withdrawal."
        )
    return caveats


def _medicare_figures(result: USDrawdownYearResult) -> str:
    surcharge = result.medicare_surcharge
    if surcharge.published_year < surcharge.premium_year:
        return (
            f"PolicyEngine-US's projections for {surcharge.premium_year}; the latest "
            f"CMS figures it holds are for {surcharge.published_year}"
        )
    return f"CMS's {surcharge.premium_year}"


def caveats_for(
    inputs: USDrawdownYearInput, result: USDrawdownYearResult | None = None
) -> list[str]:
    """What this result leaves out, specific to these inputs where it can be."""
    premium_year = inputs.tax_year + MEDICARE_PREMIUM_LAG_YEARS
    published = (
        result.medicare_surcharge.published_year
        if result
        else medicare_published_year()
    )
    medicare = (
        f"Social Security uses your {inputs.tax_year} income to set the extra you pay "
        f"for Medicare in {premium_year} (42 USC 1395r(i)(4)). If your income later falls "
        "significantly because your spouse dies, you marry or divorce, or you have "
        "another major life-changing event its rules list, you can ask it to use a "
        "more recent year (1395r(i)(4)(C))."
    )
    if published < premium_year:
        # The premium year's lines index CPI-U for the 12 months ending the
        # August before (1395r(i)(5)(A)). PolicyEngine-US averages the monthly
        # CPI-U figures its release holds, gives each later month the last of
        # them, and grows a window with none at CBO's projected rate
        # (parameters/uprating_extensions.py), so its lines count only the
        # figures it holds, whenever it last added one.
        medicare += (
            f" We apply PolicyEngine-US’s projections of Medicare’s {premium_year} "
            f"income lines and amounts. PolicyEngine-US holds Medicare’s figures "
            f"through {published}. The projected lines count only the inflation "
            "figures PolicyEngine-US holds, while the law counts inflation through "
            f"August {premium_year - 1} (42 USC 1395r(i)(5)). The amounts follow "
            "the Medicare Trustees’ projected premiums (42 USC 1395r(i)(3), "
            "1395w-113(a)(7)). Medicare’s own figures can differ."
        )
    else:
        medicare += f" We apply Medicare’s {premium_year} income lines and amounts."
    medicare += (
        " We assume everyone on Medicare has Part D drug coverage and so pays its "
        "income-related amount too."
    )
    people = [person for _, person in inputs.people]
    has_retirement_balance = any(_retirement_balance(person) > 0 for person in people)
    caveats = [
        "We give educational estimates, not financial, tax or legal advice or a benefits decision.",
        "We cover one person filing single or a married couple filing jointly, everyone 65 or older by the end of 2026.",
        "We don’t ask where in your state you live, so PolicyEngine-US places you in your state’s alphabetically first county and applies that county’s rules, including any local income tax.",
        "We count savings at their balances on January 1, 2026, for the whole year. So the savings tests for SSI, Medicaid and the Medicare Savings Programs treat what you withdraw as still in your accounts, while money to spend counts it as spent. SSI looks at your savings on the first of each month (20 CFR 416.1207(a)), so spending them down could qualify you in later months, which we don’t show.",
    ]
    if has_retirement_balance:
        caveats.append(
            "We count IRA and 401(k) balances as resources for SSI because you can withdraw them. SSA counts what you could withdraw now, less any penalty your plan charges for that, without taking off the income tax you would owe (POMS SI 01120.210 A.3, B, D.2). We count the whole balance. PolicyEngine-US tests the same figure against any Medicaid or Medicare Savings Program savings limit it applies, which matches a state that follows SSI’s rules for retirement accounts but not one with its own, such as California."
        )
    caveats.extend(_ssi_income_caveats(inputs, has_retirement_balance))
    if (
        inputs.draw_source in ("traditional", "roth") and has_retirement_balance
    ) or any(person.other_traditional_withdrawals > 0 for person in people):
        caveats.append(
            "For SNAP we count every IRA and 401(k) withdrawal as income and spread it over the year, as PolicyEngine-US does. State SNAP agencies count a nonrecurring lump sum as a resource rather than income (7 CFR 273.9(c)(8)), so a single large withdrawal may count as savings instead."
        )
    if any(person.social_security > 0 for person in people):
        caveat = (
            "We take Social Security as the amount you enter, before Medicare premiums"
        )
        if any(person.social_security > 0 and person.earnings > 0 for person in people):
            caveat += ", and don’t apply the retirement earnings test"
        caveats.append(f"{caveat}.")
    if result is None or any(
        [
            *result.coverage_at_chosen_draw.values(),
            *result.coverage_with_no_draw.values(),
        ]
    ):
        caveats.append(
            "We don’t count the value of Medicaid or the Medicare Savings Programs; we mark where you would lose them."
        )
    if result is None or any(
        outcome.later_medicare_surcharge > 0 for outcome in result.sweep
    ):
        caveats.append(medicare)
    if inputs.dividends > 0:
        caveats.append("We treat every dividend as qualified.")
    if (inputs.draw_source == "traditional" and has_retirement_balance) or any(
        person.other_traditional_withdrawals + person.roth_conversion > 0
        for person in people
    ):
        caveats.append(
            "We tax all of a traditional withdrawal or conversion. If you put in money you didn’t deduct, part of each comes out untaxed (26 USC 408(d)(1), (2)), so your tax and your income for Medicare can be lower than we show."
        )
    # Someone who turns 70 in the year can reach 70½ in it.
    if any(person.age >= 70 and person.traditional_balance > 0 for person in people):
        caveats.append(
            "We don’t handle money an IRA sends straight to a charity. Once the owner is 70½, and up to a yearly limit, it isn’t income (26 USC 408(d)(8)), and it counts toward any required minimum (26 CFR 1.408-8(g)(1)). If you leave it out of your withdrawals, the taxes we show leave it out correctly, but any balance we show left in the owner’s traditional accounts is too high by that amount. If a minimum is due, the shortfall and the excise tax we show can also be too high, or not owed at all. Count anything over the limit as a withdrawal."
        )
    caveats.extend(_state_tax_caveats(inputs))
    caveats.extend(_state_interest_caveats(inputs))
    caveats.extend(_ssi_caveats(inputs, result))
    notes = result.coverage_notes if result else coverage_notes(inputs)
    caveats.extend(note.caveat for note in notes)
    if inputs.draw_source == "roth":
        caveats.append(
            "We treat Roth withdrawals as tax-free qualified distributions, as the IRS does from the fifth tax year after the year of your first Roth contribution (26 USC 408A(d)(2))."
        )
    if inputs.draw_source == "taxable":
        caveats.append(
            "We treat the gain on investments you sell as long-term and apply the lower long-term capital gains rates to it."
        )
    minimums = result.required_minimums if result else []
    if any(
        person.roth_conversion > 0 and minimum_cents(person) > 0
        for _, person in inputs.people
    ):
        caveat = "The first money out of your traditional accounts each year counts as your required minimum, which can’t go into a Roth IRA (26 CFR 1.408A-4; 1.402(c)-2(f)(1) for a workplace plan). Take it before you convert."
        if any(minimum.conversion_as_minimum > 0 for minimum in minimums):
            caveat += " Where withdrawals fall short of the minimum, we count that much of the conversion as the minimum."
        caveats.append(caveat)
    for who, person in inputs.people:
        # Someone who reached their starting age last year could wait until April 1 of this one,
        # and then owes both years' minimums in it.
        if person.age != person.rmd_start_age + 1 or minimum_cents(person) <= 0:
            continue
        last_year = inputs.tax_year - 1
        if who == "spouse":
            caveat = f"Your spouse turned {person.rmd_start_age} in {last_year}. If they hadn’t taken their {last_year} minimum by the end of {last_year}, they owed it by April 1, {inputs.tax_year}, on top of the {inputs.tax_year} minimum (26 CFR 54.4974-1(f)). We leave it out, so they can owe more than we show, and any excise tax can be higher."
        else:
            caveat = f"You turned {person.rmd_start_age} in {last_year}. If you hadn’t taken your {last_year} minimum by the end of {last_year}, you owed it by April 1, {inputs.tax_year}, on top of the {inputs.tax_year} minimum (26 CFR 54.4974-1(f)). We leave it out, so you can owe more than we show, and any excise tax can be higher."
        if person.roth_conversion > 0:
            they, theirs = ("they", "their") if who == "spouse" else ("you", "your")
            caveat += f" Both minimums have to come out before {they} convert (26 CFR 1.402(c)-2(f)(1)), so {theirs} conversion limit can be lower than we allow."
        caveats.append(caveat)
    for who, person in inputs.people:
        if minimum_cents(person) <= 0 or not inputs.uses_workplace_plan(who):
            continue
        whose = "your" if who == "you" else "your spouse’s"
        chosen = " and ".join(
            name
            for name, from_plan in (
                ("draw", inputs.draws_from_workplace_plan(who)),
                ("other withdrawals", person.withdraws_from_workplace_plan),
            )
            if from_plan
        )
        caveats.append(
            f"You chose a workplace plan for {whose} {chosen}. Each workplace plan can owe its own required minimum, and one traditional balance can’t tell us what each owes, so we leave out {whose} minimum, any shortfall and the excise tax, whatever amount you draw."
        )
    estimated = {minimum.person for minimum in minimums}
    for who, person in inputs.people:
        if minimum_cents(person) <= 0 or person.earnings <= 0:
            continue
        if who not in estimated and not inputs.uses_workplace_plan(who):
            continue
        if who == "spouse":
            works = "your spouse still works for the employer whose plan holds part of their balance, and owns"
        else:
            works = "you still work for the employer whose plan holds part of your balance, and own"
        caveat = f"If {works} 5% or less of the business, and the plan allows a delay, that plan’s minimum can wait until April 1 of the year after retirement (26 USC 401(a)(9)(C)). IRAs get no such delay"
        if who in estimated:
            caveat += ", and we figure the minimum on the whole balance"
        caveats.append(f"{caveat}.")
    if minimums:
        caveats.append(
            "We figure required minimum distributions from the IRS Uniform Lifetime Table, as if each person’s whole traditional balance sat in their own traditional IRAs. You can take that minimum from any traditional IRA you own, but not from a Roth IRA, an inherited IRA or a workplace plan. A 403(b)’s minimum can come from any of your own 403(b)s, and each 401(k) or other employer plan must pay out its own (26 CFR 1.408-8(e); 1.403(b)-6(e)(7); 1.401(a)(9)-1(a)(2))."
        )
        first_years = [minimum for minimum in minimums if minimum.first_year]
        if first_years:
            caveat = f"In the first year you owe a minimum, the year you turn {first_years[0].age}, you can wait until April 1, {inputs.tax_year + 1}, to take it, and you then take your {inputs.tax_year + 1} minimum by the end of {inputs.tax_year + 1} as well (26 USC 401(a)(9)(C)). We count only what you take in {inputs.tax_year}."
            if any(minimum.roth_conversion > 0 for minimum in first_years):
                caveat += f" To convert to a Roth IRA in {inputs.tax_year}, you need to take the minimum first, with no wait (26 CFR 1.408A-4 Q&A-6)."
            caveats.append(caveat)
        if inputs.spouse is not None:
            # How much older each owner is than the other, in years at the end
            # of the tax year.
            older_by = {
                "you": inputs.spouse.birth_year - inputs.you.birth_year,
                "spouse": inputs.you.birth_year - inputs.spouse.birth_year,
            }
            for minimum in minimums:
                if older_by[minimum.person] <= JOINT_TABLE_AGE_GAP:
                    continue
                if minimum.person == "spouse":
                    who = "you, more than 10 years younger, are your spouse’s sole beneficiary all year, they generally use the IRS Joint and Last Survivor Table for their minimum instead"
                else:
                    who = "your spouse, more than 10 years younger, is your sole beneficiary all year, you generally use the IRS Joint and Last Survivor Table for your minimum instead"
                caveats.append(
                    f"If {who}. That minimum can be smaller than the one we show (26 CFR 1.401(a)(9)-5(c)(2))."
                )
    if any(minimum.shortfall > 0 and not minimum.first_year for minimum in minimums):
        caveats.append(
            # The correction window ends with the second tax year after the
            # one the tax is imposed in (26 USC 4974(e)(2)(C)).
            f"If you take less than your required minimum, you owe an excise tax of 25% of the shortfall (26 USC 4974(a)). The rate drops to 10% if you take the missed amount from your traditional IRAs and file a return showing the tax before the correction window closes: by December 31, {inputs.tax_year + 2}, or sooner if the IRS assesses the tax or mails you a notice of deficiency (26 USC 4974(e)). The IRS can waive the tax if you missed the minimum through reasonable error and are fixing it (26 USC 4974(d)). We leave it out of your taxes and money to spend."
        )
    return caveats
