"""Core envelope for the one-year UK drawdown calculator."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from eggnest import __version__, axiom_uk
from eggnest.citations import Citation
from eggnest.drawdown_uk import WEEKS_IN_YEAR, _tax_free_ends, run_uk_drawdown_year
from eggnest.models_uk_drawdown import (
    LATER_MINIMUM_PENSION_AGE,
    MINIMUM_PENSION_AGE_RISES,
    UKDrawdownYearInput,
    UKDrawdownYearResult,
    minimum_pension_age_date,
    pot_locked_all_year,
)
from eggnest.state_pension_age import (
    anniversary,
    pension_credit_qualifying_date,
    state_pension_age_date,
)
from eggnest.tax_uk import AXIOM_UK_TAX_ENGINE

from .schemas import (
    SCENARIO_SCHEMA_VERSION,
    EngineResult,
    EngineScenario,
    ModelSource,
    Reproducibility,
)

ENGINE_ID = "uk_drawdown_year"
ENGINE_COUNTRY = "GBR"
ENGINE_VERSION = "0.1.0"
OUTPUT_KEY = "uk_drawdown_year_result"
SAVINGS_CREDIT_CUTOFF = date(2016, 4, 6)  # State Pension Credit Act 2002 s.3(1)


def _day(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def build_uk_drawdown_year_scenario(
    inputs: UKDrawdownYearInput | dict[str, Any],
    tags: dict[str, str] | None = None,
) -> EngineScenario:
    """Build a canonical core scenario from drawdown calculator inputs."""
    parsed = (
        inputs
        if isinstance(inputs, UKDrawdownYearInput)
        else UKDrawdownYearInput.model_validate(inputs)
    )
    return EngineScenario(
        schema_version=SCENARIO_SCHEMA_VERSION,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        inputs=parsed.model_dump(mode="json"),
        tags=tags or {},
    )


def run_uk_drawdown_year_scenario(
    scenario_or_inputs: EngineScenario | UKDrawdownYearInput | dict[str, Any],
) -> EngineResult:
    """Run the calculator and return the canonical result envelope."""
    scenario, inputs = _normalize_scenario(scenario_or_inputs)
    return build_uk_drawdown_year_result(scenario, inputs, run_uk_drawdown_year(inputs))


def build_uk_drawdown_year_result(
    scenario: EngineScenario,
    inputs: UKDrawdownYearInput,
    result: UKDrawdownYearResult,
) -> EngineResult:
    """Wrap a calculator result in the stable core result envelope."""
    versions = axiom_uk.versions()
    return EngineResult(
        scenario_schema_version=scenario.schema_version,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        assumptions=_assumptions(inputs, result),
        outputs={OUTPUT_KEY: result.model_dump(mode="json")},
        citations=_citations(result),
        sources=_sources(versions),
        caveats=caveats_for(inputs),
        reproducibility=Reproducibility(
            engine_version=ENGINE_VERSION,
            model_version=__version__,
            parameter_year=inputs.tax_year,
            tax_engine_versions=versions,
        ),
    )


def extract_uk_drawdown_year_result(result: EngineResult) -> UKDrawdownYearResult:
    """Extract the calculator result from a core engine result."""
    return UKDrawdownYearResult.model_validate(result.outputs[OUTPUT_KEY])


def _normalize_scenario(
    scenario_or_inputs: EngineScenario | UKDrawdownYearInput | dict[str, Any],
) -> tuple[EngineScenario, UKDrawdownYearInput]:
    if isinstance(scenario_or_inputs, EngineScenario):
        if scenario_or_inputs.engine != ENGINE_ID:
            raise ValueError(
                f"Unsupported UK drawdown engine: {scenario_or_inputs.engine}"
            )
        inputs = UKDrawdownYearInput.model_validate(scenario_or_inputs.inputs)
        return scenario_or_inputs, inputs
    scenario = build_uk_drawdown_year_scenario(scenario_or_inputs)
    return scenario, UKDrawdownYearInput.model_validate(scenario.inputs)


def _citations(result: UKDrawdownYearResult) -> list[Citation]:
    seen: dict[tuple[str, str], Citation] = {}
    for figure in (result.income_tax, result.employee_ni, result.pension_credit):
        for ref in figure.citations:
            seen.setdefault((ref.id, ref.url), Citation(id=ref.id, url=ref.url))
    return list(seen.values())


def _assumptions(
    inputs: UKDrawdownYearInput, result: UKDrawdownYearResult
) -> dict[str, Any]:
    return {
        "currency": "GBP",
        "tax_year": result.tax_year_label,
        "tax_engine": AXIOM_UK_TAX_ENGINE,
        "pension_credit_engine": AXIOM_UK_TAX_ENGINE,
        "household": "one person living alone",
        "weeks_assessed": 52,
        "money_drawn": "spent evenly through the tax year",
        "regular_pot_withdrawals": "income for Pension Credit (DMG 85456, 85476)",
        "one_off_pot_withdrawals": "capital for Pension Credit (DMG 85457)",
        "undrawn_pot": (
            "counted at the annuity rate the fund could buy (SI 2002/1792 reg "
            "18(2)-(3); DMG 85460), less regular withdrawals"
        ),
        "annuity_income_per_1000": (
            result.pension_credit_working.annuity_income_per_1000
        ),
        "annuity_rate_source": (
            "the caller's provider figure"
            if inputs.annuity_income_per_1000 is not None
            else "GAD drawdown pension tables, Table 1, effective 1 September 2025"
        ),
        "gilt_yield_percent_used": result.assumptions.gilt_yield_percent_used,
        "capital": (
            "ISA, GIA and cash balances at full value; the 10% deduction for "
            "sale expenses (reg 19) is not applied"
        ),
        "tax_free_fraction": result.assumptions.tax_free_fraction_applied,
    }


def _sources(versions: dict[str, str]) -> list[ModelSource]:
    return [
        ModelSource(
            name="Axiom rules engine",
            url="https://github.com/TheAxiomFoundation/axiom-rules-engine",
            version=versions.get("axiom-rules-engine"),
            notes=(
                "Computes income tax, employee National Insurance and guarantee "
                "credit from rulespec-uk encodings. Eggnest applies by hand the "
                "rules those encodings don't yet cover: which money counts as "
                "income or capital for Pension Credit, notional income from an "
                "undrawn pot, the £5 earnings disregard, the day a job ends, tax "
                "off counted income, the State Pension paid from State Pension "
                "age, tax-free cash and the minimum pension age. It also picks "
                "the order of the Personal Allowance that gives the least tax "
                "(ITA 2007 s.25(2))."
            ),
        ),
        ModelSource(
            name="rulespec-uk",
            url="https://github.com/TheAxiomFoundation/rulespec-uk",
            version=versions.get("rulespec-uk"),
            notes="Statute encodings the Axiom rules engine executes.",
        ),
        ModelSource(
            name="GAD drawdown pension tables",
            url="https://www.gov.uk/government/publications/drawdown-pension-tables",
            notes=(
                "Values an undrawn pot at the annuity income it could buy, as "
                "DWP guidance (DMG 85470) describes."
            ),
        ),
    ]


def caveats_for(inputs: UKDrawdownYearInput) -> list[str]:
    """What this result leaves out, specific to these inputs where it can be."""
    caveats = [
        "We give educational estimates, not financial, tax or legal advice or a benefits decision.",
        "We cover one person living alone and leave out Savings Credit. We also leave out the extra amounts Pension Credit adds for severe disability, caring and some housing costs, such as ground rent and service charges. If you’d get these extra amounts, a draw can cost you more Pension Credit than we show.",
        "We count only the income and savings this page asks for. If you have rent, self-employed profits or other taxable income, your tax can be higher than we show. If you give through Gift Aid or pay into a pension, it can be lower (ITA 2007 s.10(6)).",
        _local_help_caveat(inputs),
        "We don’t cover Scottish taxpayers, who pay the income tax rates the Scottish Parliament sets.",
        _pension_credit_timing_caveat(inputs),
        "We assume you spend the money you draw evenly through the year. DWP can treat someone as still holding money they spent or gave away to get or increase Pension Credit (SI 2002/1792 regs 18(6) and 21).",
        "We value an undrawn pot from the Government Actuary’s table, and DWP decision makers also weigh evidence from the pension provider (DMG 85470-85471). DWP decides whether withdrawals count as regular or one-off (DMG 85456-85457).",
        "We count all of a regular withdrawal as income, its tax-free part included, reading DMG 85456 and 85476 that way. DMG 85472 treats a lump sum of up to 25% taken when income starts as capital; if DWP treats your tax-free part that way, Pension Credit here may be too low.",
        "We take the tax payable on counted income off that income (SI 2002/1792 reg 17(10)) and take no tax off income DWP only assumes a pot produces.",
    ]
    caveats += _spread_income_caveats(inputs)
    caveats += _national_insurance_caveats(inputs)
    caveats += _earnings_disregard_caveats(inputs)
    caveats += _other_pension_caveats(inputs)
    caveats += _state_pension_caveats(inputs)
    if inputs.draw_source == "sipp":
        caveats += _minimum_pension_age_caveats(inputs)
        # With proportional tax-free cash every positive draw is partly taxable.
        cash_first = _tax_free_ends(inputs) if inputs.sipp_tax_free_cash_first else 0
        if inputs.draw_amount > (cash_first or 0) and not pot_locked_all_year(inputs):
            caveats.append(
                "Your provider may use an emergency tax code and take too much tax at first. "
                "You can claim the extra back from HMRC. After you take taxable money flexibly, "
                "you and your employer can usually pay a total of £10,000 a year into defined "
                "contribution pensions before you face a tax charge."
            )
    if inputs.draw_source == "gia" or inputs.gia_balance > 0:
        caveats.append(
            "We leave out Capital Gains Tax on selling investments outside ISAs."
        )
        caveats.append(
            "We count investments outside an ISA at full value. DWP takes 10% off shares for the cost of selling them (SI 2002/1792 reg 19; DMG 84763), though not off unit trusts (DMG 84772), so if you hold shares, Pension Credit here may be too low. It ignores what a life insurance policy would pay if you cashed it in, so leave that out."
        )
    # Women born before 6 April 1953 reached State Pension age before 6 April
    # 2016; men born before 6 April 1951 did. The page doesn't ask sex, so the
    # caveat shows for anyone born before the later date and names both.
    if state_pension_age_date(inputs.birth_date, "female") < SAVINGS_CREDIT_CUTOFF:
        caveats.append(
            "Women born before 6 April 1953 and men born before 6 April 1951 reached State Pension age before 6 April 2016 and can qualify for Savings Credit (State Pension Credit Act 2002 s.3). "
            "If you qualify, each extra pound of qualifying income between £208.07 and £238 a week can cost you about 40p of Pension Credit where we show £1. "
            "For income above £238 a week you can still lose 40p per pound where we show no loss, until your Savings Credit runs out."
        )
    if inputs.region == "Northern Ireland":
        caveats.append(
            "We apply Great Britain’s Pension Credit regulations; Northern Ireland has its own (SR 2003 No. 28)."
        )
    return caveats


def _spread_income_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """How we spread income that Pension Credit counts, where there is any."""
    if not (
        inputs.employment_income > 0
        or inputs.other_pension_income > 0
        or (
            inputs.draw_source == "sipp"
            and inputs.sipp_draw_pattern == "regular"
            and inputs.draw_amount > 0
        )
    ):
        return []
    if inputs.employment_income > 0 and inputs.employment_ends is not None:
        spread = f"We count your earnings as paid evenly from {_day(date(inputs.tax_year, 4, 6))} to {_day(inputs.employment_ends)}, and other pensions and regular pot withdrawals as paid evenly through the year. If one starts or stops on another date"
    else:
        spread = "We count your earnings, other pensions and regular pot withdrawals as paid evenly through the year. If one starts or stops during the year"
    caveats = [
        f"{spread}, Pension Credit here, and National Insurance on earnings, can be too low or too high."
    ]
    reached = state_pension_age_date(inputs.birth_date, "female")
    if inputs.employment_income > 0 and (
        date(inputs.tax_year, 4, 6) < reached < date(inputs.tax_year + 1, 4, 6)
    ):
        caveats.append(
            f"You pay no National Insurance on earnings you’re paid after you reach State Pension age, on {_day(reached)} (SSCBA 1992 s.6(3)). We don’t ask when you’re paid, so we charge it on your pay for the days before then. If some of that pay reaches you after you get there, your National Insurance can be lower than we show. If you’re paid before that day for work after it, it can be higher."
        )
    return caveats


def _counted_weeks(inputs: UKDrawdownYearInput) -> list[date]:
    """The first day of each week Pension Credit counts."""
    first_day = date(inputs.tax_year, 4, 6)
    qualifies = pension_credit_qualifying_date(inputs.birth_date)
    weeks = (first_day + timedelta(days=7 * week) for week in range(WEEKS_IN_YEAR))
    return [week for week in weeks if week >= qualifies]


def _national_insurance_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """Whose National Insurance differs from one employee's in one job, where
    any is due."""
    reached = state_pension_age_date(inputs.birth_date, "female")
    if inputs.employment_income <= 0 or reached <= date(inputs.tax_year, 4, 6):
        return []
    return [
        "We work out National Insurance as if one employer pays all your earnings. Each job has its own threshold (SSCBA 1992 s.6(5)), so with two or more jobs you can owe less than we show. If you’re self-employed, you pay different contributions, which we don’t work out."
    ]


def _other_pension_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """How Pension Credit counts income the page doesn't ask about, and pensions
    other than the State Pension, where it counts a week."""
    if not _counted_weeks(inputs):
        return []
    caveats = [
        "DWP also counts self-employed profits, rent from part of your home, most other benefits, foreign state pensions, maintenance (SI 2002/1792 reg 15) and property you own but don’t live in. We don’t ask about these, so if you have any, Pension Credit here can be too high.",
        "DWP also counts a workplace pension that pays a set income, such as a final salary pension, if you could draw it but have put it off (SI 2002/1792 reg 18(1D)). We don’t ask about one, so if you have one, Pension Credit here can be too high. We already count the pots you enter.",
    ]
    if inputs.other_pension_income > 0:
        caveats.append(
            "We count other pensions in full. DWP ignores the first £10 a week of a war disablement, war widow’s or war widower’s pension and all of a War Widow’s Supplementary Pension (DWP’s Pension Credit technical guide), so if you entered one, Pension Credit here may be too low."
        )
    # Indefinite periods went only to people 75 or over, and none was set from
    # 6 April 2016 (DWP's technical guide; SI 2002/1792 reg 10).
    if inputs.birth_date <= date(1941, 4, 6):
        caveats.append(
            "If DWP set you an indefinite assessed income period before 6 April 2016 and it still runs, DWP ignores any increase in your savings, and any in your private pensions beyond normal yearly rises, until it ends. A draw may then cost you no Pension Credit where we show a loss. The Pension Service can tell you whether you have one."
        )
    return caveats


def _earnings_disregard_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """Who gets a larger earnings disregard than the £5 we apply, where some
    week counts earnings.

    Sch VI paras 1 to 4 take £20 off for lone parents, a few part-time
    emergency jobs, carers, and people on the disability benefits para 4 lists.
    None of these is an input.
    """
    last_day = inputs.employment_ends or date(inputs.tax_year + 1, 4, 5)
    counted = any(week <= last_day for week in _counted_weeks(inputs))
    if inputs.employment_income <= 0 or not counted:
        return []
    return [
        "We take £5 a week off your earnings before Pension Credit counts them. DWP takes off £20 for some people, such as carers who qualify for the carer’s addition and people who get Attendance Allowance, Personal Independence Payment or Disability Living Allowance (SI 2002/1792 Sch VI paras 1 to 5), so for them Pension Credit here may be too low. It also takes off half of what you pay into a pension (reg 17A(4A)). We don’t ask about that, so if you pay in, Pension Credit here may be too low too."
    ]


def _pension_credit_timing_caveat(inputs: UKDrawdownYearInput) -> str:
    """Which weeks of Pension Credit we count, and how DWP's count can differ.

    The calculator counts the 52 weeks from 6 April that start on or after
    the qualifying date. DWP pays from the first full benefit week, which
    turns on the payday (SI 1987/1968 reg 16A(1), (4)); for people reaching
    pensionable age from 6 April 2010 the NI number sets the payday and DWP
    pays in arrears (reg 26BA). Neither the payday nor an earlier benefit
    (reg 16A(2)) is an input, so the caveat names the approximation.
    """
    starts = date(inputs.tax_year, 4, 6)
    ends = date(inputs.tax_year + 1, 4, 5)
    year = f"{inputs.tax_year}/{(inputs.tax_year + 1) % 100:02d}"
    return (
        f"We count Pension Credit in 52 weeks from {starts:%A} {_day(starts)}, starting with the first week that begins on or after the day you reach Pension Credit age. "
        "DWP pays from your first full benefit week, which turns on your payday, unless you move straight from Universal Credit, Income Support, income-based Jobseeker’s Allowance or income-related Employment and Support Allowance (SI 1987/1968 reg 16A). "
        "If your State Pension age falls on or after 6 April 2010, DWP pays in arrears, weekly, fortnightly or every four weeks, on a day your National Insurance number sets unless it arranges another (reg 26BA). "
        f"The tax year also has 52 weeks and a day, so the credit you get for {year} can be about a week’s worth more or less than we show, some of it can arrive after {_day(ends)}, and a claim that starts later pays less. "
        "We don’t round weekly amounts to whole pence, so the credit we show can also be up to about £3.50 a year lower than DWP pays (SI 2002/1792 reg 24A)."
    )


def _minimum_pension_age_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """When a pot opens to someone who turns 55 during the tax year or later.

    Finance Act 2004 s.279(1) sets the age at 55, and at 57 from 6 April 2028.
    So anyone who turns 55 from then waits until 57, and anyone aged 55 or 56 on
    that day has a gap in which they can't start drawing a pot. Schemes with a
    protected pension age (Sch 36 paras 21-23ZC) and ill health (s.165 pension
    rule 1) are not inputs, so the caveats name them.
    """
    opens = minimum_pension_age_date(inputs.birth_date)
    if opens is None or opens <= date(inputs.tax_year, 4, 6):
        return []
    rises = _day(MINIMUM_PENSION_AGE_RISES)
    if opens >= MINIMUM_PENSION_AGE_RISES:
        return [
            f"The minimum age for drawing a pension pot rises from 55 to 57 on {rises}, so you reach it on {_day(opens)} unless your scheme gives you a protected pension age (Finance Act 2004 s.279 and Sch 36 paras 21-23ZC). We show no draw from your pot this year, and leave out schemes that pay sooner because of ill health (s.165 pension rule 1). The minimum age stays 55 for armed forces, police and fire service pension schemes, including schemes set up only for their members’ additional voluntary contributions (Finance Act 2004 s.279(1), (4))."
        ]
    exceptions = (
        "unless your scheme gives you a protected pension age or you’re in ill health"
    )
    if pot_locked_all_year(inputs):
        caveat = f"You turn 55 on {_day(opens)}, after this tax year ends, and pension rules let a pot pay you a pension or lump sum only from then, {exceptions} (Finance Act 2004 s.165 pension rule 1, s.279, Sch 29 paras 1(1)(d) and 4A(1)(c), and Sch 36 paras 21-23ZC), so we show no draw from your pot this year."
    else:
        caveat = f"You turn 55 on {_day(opens)}, and pension rules let a pot pay you only from then, {exceptions} (Finance Act 2004 s.165 pension rule 1, s.279 and Sch 36 paras 21-23ZC), so take this draw on or after that day."
    turns_57 = anniversary(inputs.birth_date, LATER_MINIMUM_PENSION_AGE)
    return [
        f"{caveat} The minimum age rises to 57 on {rises}, so from then until you turn 57 on {_day(turns_57)} you can’t start drawing a pot without one of those exceptions. The minimum age stays 55 for armed forces, police and fire service pension schemes, including schemes set up only for their members’ additional voluntary contributions (Finance Act 2004 s.279(1), (4))."
    ]


def _local_help_caveat(inputs: UKDrawdownYearInput) -> str:
    """Help with rent and council tax or rates, which the result leaves out."""
    linked = (
        " Losing Guarantee Credit could also cost you help with NHS costs. "
        "If all your Pension Credit ends, you could lose Cold Weather Payments "
        "and a free TV licence if you’re 75 or over."
    )
    if not _counted_weeks(inputs):
        linked = ""
    elif inputs.region != "Northern Ireland":
        linked += " You could also lose the £150 Warm Home Discount if you no longer get Pension Credit on the qualifying date."
    if inputs.region == "Northern Ireland":
        local = "We leave out Housing Benefit and help with rates, which Northern Ireland runs under its own rules. Both are means-tested, so losing Guarantee Credit can cost more than this result shows."
    elif inputs.region == "Wales":
        local = "We leave out Housing Benefit and Council Tax Reduction. People on Guarantee Credit pass the income and capital tests for Housing Benefit automatically (SI 2006/214 reg 26), and Wales sets its own Council Tax Reduction rules, so losing Guarantee Credit can cost more than this result shows."
    else:
        local = "We leave out Housing Benefit and Council Tax Reduction. People on Guarantee Credit pass the income and capital tests for both automatically (SI 2006/214 reg 26; SI 2012/2885 Sch 1 para 13), so losing Guarantee Credit can cost more than this result shows."
    return local + linked


def _state_pension_caveats(inputs: UKDrawdownYearInput) -> list[str]:
    """When the State Pension starts, and what deferring it changes."""
    if inputs.state_pension <= 0:
        return []
    # Births from 6 December 1953 share one State Pension age; everyone born
    # earlier reached both before this tax year.
    reached = state_pension_age_date(inputs.birth_date, "female")
    starts = date(inputs.tax_year, 4, 6)
    ends = date(inputs.tax_year + 1, 4, 5)
    if reached > ends:
        return [
            f"You reach State Pension age on {_day(reached)}, after this tax year, so we count no State Pension."
        ]
    caveats = []
    if inputs.state_pension_deferred:
        deferred = "You haven't claimed your State Pension, so we leave it out of tax and money to spend. Pension Credit still counts it from State Pension age as if you had claimed it (SI 2002/1792 reg 18(1))."
        # Reg 18(1B) reaches only the State Pension of people who reached
        # State Pension age before 6 April 2016 (SPCA 2002 s.16(1)(a)-(c)).
        # The page doesn't ask sex, so the women's later date decides.
        if reached < SAVINGS_CREDIT_CUTOFF:
            deferred += " For an older State Pension (State Pension age before 6 April 2016) deferred 12 months or more, DWP counts the weekly pension you would get if you chose the lump sum for deferring, which leaves out the extra pension deferring earns (reg 18(1B); DMG 85445-85446), so enter that rate."
        # Men born from 6 April 1951 reached 65 from 6 April 2016, so they get
        # the new State Pension though the women's date is earlier.
        if (
            SAVINGS_CREDIT_CUTOFF <= state_pension_age_date(inputs.birth_date, "male")
            and reached < starts
        ):
            deferred += " For a new State Pension (State Pension age on or after 6 April 2016), DWP counts what you’d get if you claimed now, including any extra you’ve earned by waiting (reg 18(1)), so enter that rate."
        caveats.append(deferred)
    elif reached > starts:
        caveats.append(
            f"You reach State Pension age on {_day(reached)}. We count your State Pension from that day: a share of the yearly rate for tax and money to spend, and the weekly rate in each week Pension Credit covers."
        )
    else:
        caveats.append(
            "If you started your State Pension on or after 6 April 2010, HMRC taxes a full year of it as one week at the rate before April’s rise and 51 weeks at the new rate. We tax all 52 weeks at the rate you enter, so your tax can be a few pounds too high."
        )
    return caveats
