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
    caveats = [
        "Educational calculator output only; not financial, tax, or legal advice.",
        "Single-person UK simulator; couples, annuities, and means-tested benefits are not yet modeled.",
        (
            "Future tax years beyond the encoded rulespec-uk parameter versions use the latest encoded version, with every limit raised by each path's prices after 2030/31."
            if axiom_tax
            else "Income tax limits follow the law to 2030/31. National Insurance limits follow the law for 2026/27 and the announced freeze to April 2031. After that the Personal Allowance and the basic rate limit rise with each path's prices, as Income Tax Act 2007 ss.21 and 57 have them do, and so do the National Insurance limits, as announced. The £100,000 at which the allowance starts to go stays where it is."
        ),
        "Net income is income less income tax and employee National Insurance; benefits such as Pension Credit and Universal Credit are not added.",
        "The amounts you enter are in today's money, and the first year uses them as they are. The State Pension then rises each year with that path's prices, and never falls. The law makes it rise by at least the growth in average earnings (Social Security Administration Act 1992 s.150A), and government policy is the highest of earnings, prices and 2.5% to April 2029, and a rule tied to earnings over several years after that. The simulator has no earnings series, so it can understate the pension.",
        "Nobody gets the State Pension before their State Pension age. Claiming it later adds one-ninth of 1% for each week of the wait, once that comes to 1% (Pensions Act 2014 s.17; SI 2015/173 regs 10 and 12). Those rules cover people who reached State Pension age from 6 April 2016. A pension claimed before today is taken to be the amount entered.",
        "Earnings follow the chosen earnings model in cash terms, and do not rise with prices.",
        "GIA sales are modeled without Capital Gains Tax, and pension contributions without tax relief.",
        "The income tax cut announced for people over State Pension age in 2027/28 to 2029/30, the Pension Tax Allowance, is not yet law and is left out. In 2027/28 it would save up to £94 a year for someone with an income between £12,570 and £13,319.",
        "State Pension age follows Pensions Act 1995 Sch 4 for a birth date one current_age before the run date; employee National Insurance stops on earnings after it.",
        "SIPP money cannot be drawn before the minimum pension age: 55, and 57 from 6 April 2028 (Finance Act 2004 s.279(1)). Each year's draw leaves on the birthday that starts it, taking the birthday to be the run date, so anyone who turns 55 from 6 April 2028 waits until 57, and anyone who turns 55 before that day and 56 from it draws at 55, not at 56, and again from 57, because each draw is modeled as a new lump sum (Sch 29 para 4A(1)(c)); drawdown started before the rise is not modeled. That person draws enough at 55 to cover what the year at 56 will lack, knowing that year's prices, pay and returns, and holds it as cash without interest. Spending the locked SIPP could have covered counts as unmet (sipp_locked_shortfall_rate).",
        "The minimum pension age here leaves out protected pension ages (Finance Act 2004 Sch 36 paras 21-23ZC), ill health (s.165 pension rule 1), and armed forces, police and fire service schemes, where it stays 55 (s.279(1), (4)).",
    ]
    caveats.append(
        "pension_credit, when present, is a guarantee credit screen (State Pension Credit Act 2002 s.2; SI 2002/1792 regs 6 and 15(6)) of up to 500 simulated paths, not a benefits decision. It counts the State Pension from the qualifying age even when its claim is deferred (reg 18(1)). It raises today's minimum guarantee with each path's prices, because the law uprates it as it does the State Pension (Social Security Administration Act 1992 s.150A(1)(d)), and gives the credit in today's money. A pension pot counts as the income of the annuity it could buy, less what is drawn from it (reg 18(2)-(3); DWP's Decision Makers' Guide para 85460), at the Government Actuary's Department rate for the person's age and a 15-year gilt yield of 5.25%. Each year is valued as if the claim were made then, though DWP can keep an earlier value for a pot nobody has touched. It omits savings credit and housing costs, and is never added to spendable income."
    )
    if inputs.region == "Scotland":
        caveats.append(
            "This tax engine has no Scottish bands, so income tax here is what someone in England would pay."
            if axiom_tax
            else "Scottish income tax bands for 2027/28 are the ones the Scottish Government proposed on 3 December 2026, which the Scottish Parliament has not voted on. Nobody has set later years' bands, so those years keep the same ones to 2030/31 and then raise them with prices."
        )
    if (
        inputs.return_source.startswith("historical")
        and inputs.gia_balance > 0
        and inputs.equity_weight < 1
    ):
        caveats.append(
            "Interest on gilts in the general investment account goes untaxed. The gilt returns here do not split interest from price changes, so all of the return counts as price growth. By law the interest is taxable savings income (Income Tax (Trading and Other Income) Act 2005 s.369), so someone whose gilts pay more than their savings allowance would owe more tax than shown."
        )
    if inputs.include_mortality:
        caveats.append(
            "success_rate is mortality-adjusted: a path succeeds if spending is met in every simulated year the person is alive."
        )
    if inputs.return_source.startswith("historical"):
        caveats.append(
            "Historical return paths use available UK historical market data and do not forecast structural regime changes."
        )
    return caveats
