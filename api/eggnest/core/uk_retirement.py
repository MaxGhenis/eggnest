"""UK retirement calculation engine.

This module is the first strangler boundary: it exposes a stable core envelope
while delegating the current numerical implementation to ``simulation_uk``.
"""

from __future__ import annotations

from typing import Any

from eggnest import __version__
from eggnest.models_uk import UKSimulationInput, UKSimulationResult
from eggnest.models_uk_drawdown import (
    LATER_MINIMUM_PENSION_AGE,
    MINIMUM_PENSION_AGE,
    MINIMUM_PENSION_AGE_RISES,
)
from eggnest.simulation_uk import (
    LSA_CAP,
    TFC_FRACTION,
    UNMET_TOLERANCE,
    run_uk_simulation,
)
from eggnest.tax_uk import (
    AXIOM_UK_TAX_ENGINE,
    LATEST_PARAMETER_YEAR,
    POLICYENGINE_UK_TAX_ENGINE,
)

from .schemas import (
    SCENARIO_SCHEMA_VERSION,
    EngineResult,
    EngineScenario,
    ModelSource,
    Reproducibility,
    package_version,
)

ENGINE_ID = "uk_retirement"
ENGINE_COUNTRY = "GBR"
ENGINE_VERSION = "0.1.0"
OUTPUT_KEY = "uk_simulation_result"


def build_uk_retirement_scenario(
    inputs: UKSimulationInput | dict[str, Any],
    tags: dict[str, str] | None = None,
) -> EngineScenario:
    """Build a canonical core scenario from UK simulator inputs."""
    parsed = (
        inputs
        if isinstance(inputs, UKSimulationInput)
        else UKSimulationInput.model_validate(inputs)
    )
    return EngineScenario(
        schema_version=SCENARIO_SCHEMA_VERSION,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        inputs=parsed.model_dump(),
        tags=tags or {},
    )


def run_uk_retirement(
    scenario_or_inputs: EngineScenario | UKSimulationInput | dict[str, Any],
) -> EngineResult:
    """Run the UK retirement engine and return a canonical result envelope."""
    scenario, inputs = _normalize_scenario(scenario_or_inputs)
    result = run_uk_simulation(inputs)
    return build_uk_retirement_result(scenario, inputs, result)


def build_uk_retirement_result(
    scenario: EngineScenario,
    inputs: UKSimulationInput,
    result: UKSimulationResult,
) -> EngineResult:
    """Wrap a UK simulator result in the stable core result envelope."""
    citations = []
    if result.pension_credit is not None:
        from eggnest.citations import Citation

        citations = [
            Citation(id=ref.id, url=ref.url) for ref in result.pension_credit.citations
        ]
    tax_engine = result.metadata.get("tax_engine", POLICYENGINE_UK_TAX_ENGINE)
    axiom_tax = tax_engine == AXIOM_UK_TAX_ENGINE
    # The Axiom engine runs the tax, the Pension Credit screen, or both. A
    # screen that ends before the qualifying age calls no engine.
    axiom_screen = (
        result.pension_credit is not None and result.pension_credit.status == "screened"
    )
    axiom_versions = {}
    if axiom_tax or axiom_screen:
        from eggnest import axiom_uk

        axiom_versions = axiom_uk.versions()
    tax_engine_versions = (
        dict(axiom_versions)
        if axiom_tax
        else {
            POLICYENGINE_UK_TAX_ENGINE: package_version("policyengine-uk-compiled"),
            **axiom_versions,
        }
    )
    return EngineResult(
        scenario_schema_version=scenario.schema_version,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        assumptions=_assumptions(inputs, axiom_tax=axiom_tax),
        outputs={OUTPUT_KEY: result.model_dump()},
        citations=citations,
        sources=_sources(
            axiom_tax=axiom_tax,
            axiom_screen=axiom_screen,
            axiom_versions=axiom_versions,
        ),
        caveats=_caveats(inputs, axiom_tax=axiom_tax),
        reproducibility=Reproducibility(
            engine_version=ENGINE_VERSION,
            model_version=__version__,
            random_seed=inputs.random_seed,
            parameter_year=None if axiom_tax else LATEST_PARAMETER_YEAR,
            tax_engine_versions=tax_engine_versions,
        ),
    )


def extract_uk_simulation_result(result: EngineResult) -> UKSimulationResult:
    """Extract the legacy UK result payload from a core engine result."""
    return UKSimulationResult.model_validate(result.outputs[OUTPUT_KEY])


def _normalize_scenario(
    scenario_or_inputs: EngineScenario | UKSimulationInput | dict[str, Any],
) -> tuple[EngineScenario, UKSimulationInput]:
    if isinstance(scenario_or_inputs, EngineScenario):
        if scenario_or_inputs.engine != ENGINE_ID:
            raise ValueError(f"Unsupported UK engine: {scenario_or_inputs.engine}")
        inputs = UKSimulationInput.model_validate(scenario_or_inputs.inputs)
        return scenario_or_inputs, inputs

    scenario = build_uk_retirement_scenario(scenario_or_inputs)
    inputs = UKSimulationInput.model_validate(scenario.inputs)
    return scenario, inputs


def _assumptions(inputs: UKSimulationInput, *, axiom_tax: bool) -> dict[str, Any]:
    return {
        "currency": "GBP",
        "spending_mode": inputs.spending_mode,
        "return_source": inputs.return_source,
        "equity_weight": inputs.equity_weight,
        "earnings_model": inputs.earnings_model,
        "include_mortality": inputs.include_mortality,
        "tax_engine": AXIOM_UK_TAX_ENGINE if axiom_tax else POLICYENGINE_UK_TAX_ENGINE,
        "tax_parameter_year_policy": (
            "Each tax year uses the rulespec-uk parameter versions in effect "
            "at its start (the latest encoded version for later years), with "
            "the cited runtime values in eggnest/data/axiom_uk_parameters.yaml."
            if axiom_tax
            else "Each tax year from 2026/27 uses the cited income tax and "
            "National Insurance limits and dividend rates in "
            "eggnest/data/uk_tax_years.yaml. Limits rise with each path's prices "
            "after 2030/31. Other rates are PolicyEngine UK compiled's, and years after "
            f"{LATEST_PARAMETER_YEAR} use its {LATEST_PARAMETER_YEAR} ones."
        ),
        "account_rules": {
            "sipp_minimum_pension_age": MINIMUM_PENSION_AGE,
            "sipp_later_minimum_pension_age": LATER_MINIMUM_PENSION_AGE,
            "sipp_minimum_pension_age_rises": MINIMUM_PENSION_AGE_RISES.isoformat(),
            "ufpls_tax_free_fraction": TFC_FRACTION,
            "lump_sum_allowance_cap": LSA_CAP,
        },
        "success_definition": (
            "A path succeeds if no simulated year it is alive has more than "
            f"£{UNMET_TOLERANCE:.0f} of the spending target unmet."
        ),
        "timing": (
            "The first simulated year uses the inputs as entered, in today's "
            "money. Prices rise from the second year, and the State Pension with "
            "them."
        ),
        "returns": (
            "ISA and SIPP balances earn the total return; GIA dividends are "
            "paid out as taxable income and reinvested when not spent."
        ),
    }


def _sources(
    *, axiom_tax: bool, axiom_screen: bool, axiom_versions: dict[str, str]
) -> list[ModelSource]:
    tax_notes = (
        "Computes UK income tax (including dividend tax) and employee "
        "National Insurance for each person."
    )
    sources = []
    if not axiom_tax:
        sources.append(
            ModelSource(
                name="PolicyEngine UK compiled",
                url="https://github.com/PolicyEngine/policyengine-uk-compiled",
                version=package_version("policyengine-uk-compiled"),
                notes=(
                    f"{tax_notes} Eggnest supplies the limits and dividend rates "
                    "from 2026/27, sets the Personal Allowance, and charges "
                    "savings and dividends by the Income Tax Act 2007."
                ),
            )
        )
    if axiom_versions:
        uses = [tax_notes] if axiom_tax else []
        if axiom_screen:
            uses.append("Screens Pension Credit guarantee credit (pension_credit).")
        sources += [
            ModelSource(
                name="Axiom rules engine",
                url="https://github.com/TheAxiomFoundation/axiom-rules-engine",
                version=axiom_versions.get("axiom-rules-engine"),
                notes=" ".join(uses),
            ),
            ModelSource(
                name="rulespec-uk",
                url="https://github.com/TheAxiomFoundation/rulespec-uk",
                version=axiom_versions.get("rulespec-uk"),
                notes="Statute encodings the Axiom rules engine executes.",
            ),
        ]
    return sources + [
        ModelSource(
            name="Office for National Statistics national life tables, United Kingdom, 2023 to 2025",
            url=(
                "https://www.ons.gov.uk/peoplepopulationandcommunity/"
                "birthsdeathsandmarriages/lifeexpectancies/datasets/"
                "nationallifetablesunitedkingdomreferencetables"
            ),
            version="nltuk198020233.xlsx, 2023-2025",
            notes="Eggnest repeats the age-100 rate through 118 and sets the age-119 rate to 1.",
        ),
        ModelSource(
            name="JST Macrohistory Database",
            url="https://www.macrohistory.net/database/",
            notes=(
                "Historical UK equity, gilt, and CPI data used by the "
                "historical return samplers."
            ),
        ),
        ModelSource(
            name="UK pension tax wrapper rules",
            notes=(
                "Models ISA/GIA/SIPP account treatment, UFPLS 25% tax-free "
                "cash, Minimum Pension Age, and Lump Sum Allowance."
            ),
        ),
    ]


def _caveats(inputs: UKSimulationInput, *, axiom_tax: bool = False) -> list[str]:
    """What this result leaves out or assumes, for these inputs where it can be.
    The simulator page shows them as they are."""
    works = inputs.employment_income > 0 and inputs.current_age < inputs.retirement_age
    saves = works and inputs.savings_rate > 0
    has_pot = inputs.sipp_balance > 0 or (saves and inputs.sipp_contribution_share > 0)
    caveats = [
        "We give educational estimates, not financial, tax or legal advice.",
        "We cover one person, not couples, and leave out buying an annuity. We never add benefits, such as Pension Credit or Universal Credit, to what you can spend.",
        "The amounts you enter are in today’s money, and the first year uses them as they are. The State Pension then rises each year with that path’s prices, and never falls. The law makes it rise by at least the growth in average earnings (Social Security Administration Act 1992 s.150A). Government policy is the highest of earnings, prices and 2.5% up to April 2029. From April 2030 it is the highest of prices, 2.5% and what keeps the pension’s value against earnings where it was in April 2029. We have no figures for earnings, so your pension could rise faster than we show.",
        "We take today as your birthday to work out your State Pension age (Pensions Act 1995 Sch 4), and pay no State Pension before it. Claiming later adds one-ninth of 1% for each week you wait, once that comes to 1% (Pensions Act 2014 s.17; SI 2015/173 regs 10 and 12). That rule covers people who reached State Pension age from 6 April 2016. If you claimed before today, we take the amount you enter as what you’re paid.",
    ]
    if inputs.other_pension_income > 0:
        caveats.append(
            "We pay your other pensions for life from today, and raise them with prices each year. If your scheme caps its rises, yours will grow more slowly."
            if inputs.other_pension_rises
            else "We pay your other pensions for life from today, at the same amount in cash terms each year."
        )
    if works:
        caveats.append(
            "Your pay follows the earnings model you pick, in cash terms, and doesn’t rise with prices. National Insurance stops when you reach State Pension age."
        )
    if saves:
        caveats.append(
            "What you save comes out of your own pay. We add no tax relief on pension contributions, and nothing from your employer."
        )
        caveats.append(
            "We don’t cap what you pay in. Pension saving of more than £60,000 a year can bear a tax charge, as can more than £10,000 a year once you’ve drawn flexibly from a pot. You can put £20,000 a year into ISAs. Those are the 2026/27 limits."
        )
    if has_pot:
        caveats.append(
            f"We treat your pension pot as untouched. A quarter of each withdrawal is tax free, up to £{LSA_CAP:,.0f} in all (the Lump Sum Allowance). If you’ve already taken tax-free cash from it, more of each withdrawal is taxable, and you’d pay more tax than we show (Finance Act 2004 Sch 29 para 4A(1)(f))."
        )
    if has_pot and inputs.current_age < LATER_MINIMUM_PENSION_AGE:
        caveats.append(
            "You can’t draw your pension pot before the minimum pension age: 55, and 57 from 6 April 2028 (Finance Act 2004 s.279(1)). We take each year’s draw on your birthday, and today as your birthday. So if you turn 55 on or after 6 April 2028, you wait until 57. If you turn 55 before that day and 56 on or after it, you draw at 55, not at 56, and again from 57, because we treat each draw as a new lump sum (Sch 29 para 4A(1)(c)) and leave out drawdown started before the rise. The model then draws enough at 55 to cover what the year at 56 will lack, knowing that year’s prices, pay and returns, and holds it as cash without interest. Spending that a locked pot could have covered counts as unmet."
        )
        caveats.append(
            "We leave out protected pension ages (Finance Act 2004 Sch 36 paras 21-23ZC), ill health (s.165 pension rule 1), and armed forces, police and fire service schemes, where the minimum stays 55 (s.279(1), (4))."
        )
    historical = inputs.return_source.startswith("historical")
    if inputs.gia_balance > 0:
        caveats.append(
            "We leave out Capital Gains Tax on selling investments outside ISAs."
        )
        if historical and inputs.equity_weight < 1:
            caveats.append(
                "Interest on gilts in your general investment account goes untaxed. Our gilt returns don’t split interest from price changes, so we count all of the return as price growth. By law the interest is taxable savings income (Income Tax (Trading and Other Income) Act 2005 s.369). If yours is more than your savings allowance, you’d pay more tax than we show."
            )
    caveats.append(
        "Future tax years beyond the encoded rulespec-uk parameter versions use the latest encoded version, with every limit raised by each path’s prices after 2030/31."
        if axiom_tax
        else "Income tax limits follow the law to 2030/31. National Insurance limits follow the law for 2026/27 and the announced freeze to April 2031. After that the Personal Allowance and the basic rate limit rise with each path’s prices, as Income Tax Act 2007 ss.21 and 57 have them do, and so do the National Insurance limits, as announced. The £100,000 at which the allowance starts to go stays where it is."
    )
    if inputs.region == "Scotland":
        caveats.append(
            "This tax engine has no Scottish bands, so income tax here is what someone in England would pay."
            if axiom_tax
            else "Scottish income tax bands for 2027/28 are the ones the Scottish Government proposed on 3 December 2026, which the Scottish Parliament has not voted on. Nobody has set later years’ bands, so those years keep the same ones to 2030/31 and then raise them with prices."
        )
    caveats.append(
        "We leave out the income tax cut announced for people over State Pension age in 2027/28 to 2029/30, the Pension Tax Allowance, which isn’t law yet. In 2027/28 it would save up to £94 a year for someone with an income between £12,570 and £13,319."
    )
    caveats.append(
        "The Pension Credit check, when we show one, is a screen of up to 500 simulated paths for guarantee credit (State Pension Credit Act 2002 s.2; SI 2002/1792 regs 6, 15(6) and 18), not a benefits decision. It counts your State Pension from the qualifying age even if you put off claiming it (reg 18(1)). It counts a pension pot as the income of the annuity it could buy, less what you draw (reg 18(2)-(3); DWP’s Decision Makers’ Guide para 85460), at the Government Actuary’s Department rate for your age and a 15-year gilt yield of 5.25%. It values each year as if you claimed then, though DWP can keep an earlier value for a pot nobody has touched. It raises today’s minimum guarantee with prices, because the law uprates it as it does the State Pension (Social Security Administration Act 1992 s.150A(1)(d)), and gives the credit in today’s money. It leaves out savings credit and housing costs."
    )
    if inputs.include_mortality:
        caveats.append(
            "On each path, only the years you’re alive count towards whether your spending is covered."
        )
    if historical:
        caveats.append(
            "Our returns reuse UK market history from 1871 to 2020. The future can differ from all of it."
        )
    return caveats
