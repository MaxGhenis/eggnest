"""US retirement calculation engine.

This module exposes the stable core scenario/result envelope while delegating
the current numerical implementation to ``simulation.MonteCarloSimulator``.
"""

from __future__ import annotations

from typing import Any

from eggnest import __version__
from eggnest.holdings import holds_money, return_model_used
from eggnest.models import SimulationInput, SimulationResult
from eggnest.rmd import rmd_start_age
from eggnest.simulation import START_YEAR, MonteCarloSimulator
from eggnest.ss_timing import get_full_retirement_age

from .schemas import (
    SCENARIO_SCHEMA_VERSION,
    EngineResult,
    EngineScenario,
    ModelSource,
    Reproducibility,
    package_version,
)

ENGINE_ID = "us_retirement"
ENGINE_COUNTRY = "USA"
ENGINE_VERSION = "0.1.0"
OUTPUT_KEY = "us_simulation_result"


def build_us_retirement_scenario(
    inputs: SimulationInput | dict[str, Any],
    tags: dict[str, str] | None = None,
) -> EngineScenario:
    """Build a canonical core scenario from US simulator inputs."""
    parsed = (
        inputs if isinstance(inputs, SimulationInput) else SimulationInput(**inputs)
    )
    return EngineScenario(
        schema_version=SCENARIO_SCHEMA_VERSION,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        inputs=parsed.model_dump(),
        tags=tags or {},
    )


def run_us_retirement(
    scenario_or_inputs: EngineScenario | SimulationInput | dict[str, Any],
) -> EngineResult:
    """Run the US retirement engine and return a canonical result envelope."""
    scenario, inputs = _normalize_scenario(scenario_or_inputs)
    result = MonteCarloSimulator(inputs).run()
    return build_us_retirement_result(scenario, inputs, result)


def build_us_retirement_result(
    scenario: EngineScenario,
    inputs: SimulationInput,
    result: SimulationResult,
) -> EngineResult:
    """Wrap a US simulator result in the stable core result envelope."""
    return EngineResult(
        scenario_schema_version=scenario.schema_version,
        engine=ENGINE_ID,
        country=ENGINE_COUNTRY,
        assumptions=_assumptions(inputs),
        outputs={OUTPUT_KEY: result.model_dump()},
        sources=_sources(),
        caveats=_caveats(inputs),
        reproducibility=Reproducibility(
            engine_version=ENGINE_VERSION,
            model_version=__version__,
            random_seed=inputs.random_seed,
            parameter_year=START_YEAR,
            tax_engine_versions={
                "policyengine-us": package_version("policyengine-us"),
                "policyengine-core": package_version("policyengine-core"),
            },
        ),
    )


def extract_us_simulation_result(result: EngineResult) -> SimulationResult:
    """Extract the legacy US result payload from a core engine result."""
    return SimulationResult.model_validate(result.outputs[OUTPUT_KEY])


def _normalize_scenario(
    scenario_or_inputs: EngineScenario | SimulationInput | dict[str, Any],
) -> tuple[EngineScenario, SimulationInput]:
    if isinstance(scenario_or_inputs, EngineScenario):
        if scenario_or_inputs.engine != ENGINE_ID:
            raise ValueError(f"Unsupported US engine: {scenario_or_inputs.engine}")
        inputs = SimulationInput.model_validate(scenario_or_inputs.inputs)
        return scenario_or_inputs, inputs

    scenario = build_us_retirement_scenario(scenario_or_inputs)
    inputs = SimulationInput.model_validate(scenario.inputs)
    return scenario, inputs


def _assumptions(inputs: SimulationInput) -> dict[str, Any]:
    return_model = return_model_used(inputs)
    assumptions: dict[str, Any] = {
        "currency": "USD",
        "simulation_start_year": START_YEAR,
        "income_and_withdrawal_limits": _limits(inputs),
        "state": inputs.state,
        "filing_status": inputs.filing_status,
        "return_model": return_model,
        "stock_allocation": inputs.stock_allocation,
        "stock_index": inputs.stock_index,
        "bond_index": inputs.bond_index,
        "include_mortality": inputs.include_mortality,
        "inflation_rate": inputs.inflation_rate,
        "inflation_policy": (
            "The engine is nominal: spending and Social Security grow at "
            "inflation_rate; pension and annuity payments stay fixed in "
            "nominal dollars; tax brackets follow PolicyEngine-US by "
            "calendar year."
        ),
        "holdings_based": holds_money(inputs),
        "withdrawal_strategy": inputs.withdrawal_strategy,
        "mortality_policy": (
            "Income stops at each member's death; a surviving spouse "
            "receives the larger of the two Social Security benefits; "
            "estates freeze at their value at death and depletion only "
            "counts while the household is alive."
        ),
        "filing_policy": (
            "Someone with a spouse files jointly through the year of the first "
            "death, and the survivor files as single from the next year, the "
            "first without the dead person's income. Anyone else files as "
            "entered."
        ),
        "taxes_counted": (
            "Federal and state income tax after refundable credits, plus the "
            "payroll taxes employees pay on their own wages. Credits beyond the "
            "year's total are not paid out."
        ),
        "income_owner_policy": (
            "Wages, pensions and Social Security belong to each person. "
            "Withdrawals, dividends, gains and annuity payments count as the "
            "primary's while alive, then the survivor's."
        ),
        "tax_year_policy": (
            "Each simulated year is passed to PolicyEngine-US as a calendar year; "
            "availability and extrapolation are governed by the installed "
            "PolicyEngine-US package."
        ),
        "account_rules": {
            "traditional_accounts": (
                "Withdrawals for spending and RMDs are modeled as IRA or workplace plan "
                "distributions, by each account's balance; "
                f"{_rmd_age_rule(inputs)} "
                "dividends reinvest untaxed inside the account."
            ),
            "roth_accounts": (
                "Withdrawals are modeled as tax-free; dividends reinvest "
                "untaxed inside the account."
            ),
            "taxable_accounts": (
                "Withdrawals for spending are modeled as capital gains in full; "
                "dividends are distributed as taxable cash income, qualified "
                "from stock funds and ordinary from bond funds."
            ),
            "withdrawals_for_tax": (
                "The extra withdrawal that pays the year's tax, from any "
                "account, is not taxed."
            ),
            "unspent_portfolio_income": (
                "Taxable dividends and RMDs beyond spending are taxed and put "
                "back into the portfolio. With no cost basis tracked, they are "
                "taxed again when withdrawn for spending. Other income beyond spending pays "
                "tax before the portfolio does, and what is left is not saved."
            ),
        },
    }
    if return_model == "normal":
        assumptions["normal_return_model"] = {
            "expected_return": inputs.expected_return,
            "return_volatility": inputs.return_volatility,
            "dividend_yield": inputs.dividend_yield,
        }
    return assumptions


def _rmd_age_rule(inputs: SimulationInput) -> str:
    """When this household's required withdrawals start, and whose age counts."""

    def starts(who: str, age: int) -> str:
        birth_year = START_YEAR - age
        start_age = rmd_start_age(birth_year)
        # Earlier law set other ages, so don't say when anyone already started.
        when = "has already started" if age >= start_age else f"starts at {start_age}"
        return f"the {who} counts as born in {birth_year} and {when}"

    rule = (
        "RMDs start at 73 for people born from 1951 through 1959 and at 75 for "
        "people born in 1960 or later. Everyone born before 1951 has already "
        "started. Birth year is the start year minus the current age, so "
        f"{starts('primary', inputs.current_age)}"
    )
    if inputs.has_spouse and inputs.spouse:
        rule += f", and {starts('spouse', inputs.spouse.age)}"
    return (
        f"{rule}. RMDs follow the primary while alive, then the surviving "
        "spouse, because holdings have no owner;"
    )


def _sources() -> list[ModelSource]:
    return [
        ModelSource(
            name="PolicyEngine US",
            url="https://github.com/PolicyEngine/policyengine-us",
            version=package_version("policyengine-us"),
            notes="Computes federal and state income tax and employee payroll taxes.",
        ),
        ModelSource(
            name="PolicyEngine Core",
            url="https://github.com/PolicyEngine/policyengine-core",
            version=package_version("policyengine-core"),
            notes="Microsimulation framework used by PolicyEngine US.",
        ),
        ModelSource(
            name="26 USC 401(a)(9)(C)(v)",
            url="https://www.law.cornell.edu/uscode/text/26/401",
            notes=(
                "Sets the age at which required minimum distributions start: "
                "73, or 75 for people who reach 74 after 2032."
            ),
        ),
        ModelSource(
            name="26 CFR 1.401(a)(9)-2(b)(2), final rule of July 19, 2024",
            url="https://www.federalregister.gov/d/2024-14542",
            notes=(
                "Applies the statute by birth year: 73 for 1951 through 1958, "
                "and 75 for 1960 or later."
            ),
        ),
        ModelSource(
            name="Proposed 26 CFR 1.401(a)(9)-2(b)(2)(v), July 19, 2024",
            url="https://www.federalregister.gov/d/2024-14543",
            notes=(
                "Gives 73 for people born in 1959, whom both clauses of the "
                "statute cover. Eggnest follows it, though it isn't final."
            ),
        ),
        ModelSource(
            name="Eggnest's embedded mortality assumptions (unknown source)",
            notes=(
                "Eggnest uses these rates to simulate survival for individuals "
                "and couples. Their source is unidentified (issue #35)."
            ),
        ),
        ModelSource(
            name="US market return datasets",
            notes=(
                "Historical S&P 500, US Treasury, VT, and BND price/dividend "
                "return series embedded in eggnest.returns."
            ),
        ),
    ]


def _limits(inputs: SimulationInput) -> list[str]:
    limits = []
    spouse = inputs.spouse if inputs.has_spouse else None
    age = inputs.current_age
    people = [(inputs, age)]
    if spouse:
        people.append((spouse, spouse.age))
        if inputs.social_security_monthly or spouse.social_security_monthly:
            # Current payments don't tell us either person's full benefit.
            low, high = sorted(p.social_security_monthly for p, _ in people)
            if low * 2 < high or any(
                p.social_security_basis == "paid" for p, _ in people
            ):
                limits.append(
                    "We don't add a spousal benefit for a lower earner. It can bring "
                    "their benefit up to half the other's at full retirement age."
                )
            if inputs.include_mortality:
                limits.append(
                    "A survivor gets the larger scheduled payment. We ignore age "
                    "rules and the 82.5% floor. We wait for the planned start and "
                    "may count credits for months after death."
                )
    for person, current in people:
        start = max(current, person.social_security_start_age)
        fra = get_full_retirement_age(START_YEAR - current)
        if (
            person.social_security_basis == "fra"
            and person.social_security_monthly
            and START_YEAR - current < 1941
            and person.social_security_start_age > fra
        ):
            limits.append("We overstate delayed credits for people born before 1941.")
        if (
            person.social_security_monthly
            and person.employment_income
            and start < person.retirement_age
            and start < fra
            and start - current < inputs.max_age - age
        ):
            limits.append(
                "We skip the earnings test. Work before full retirement age can "
                "reduce payments now and raise them later."
            )
            break
    first = max(age, rmd_start_age(START_YEAR - age))
    if first < inputs.max_age:
        plan = inputs.get_balance_by_account_type("traditional_401k")
        if (
            spouse
            and age - spouse.age > 10
            and (plan or inputs.get_balance_by_account_type("traditional_ira"))
        ):
            limits.append(
                "We use the uniform table. If your spouse is more than 10 years "
                "younger and your sole beneficiary all year, the minimum is lower."
            )
        if plan and inputs.employment_income and inputs.retirement_age > first:
            limits.append(
                "We take minimum withdrawals even if your current employer's "
                "401(k) lets you wait until retirement because you own 5% or less."
            )
    return limits


def _caveats(inputs: SimulationInput) -> list[str]:
    caveats = [
        "Educational calculator output only; not financial, tax, or legal advice.",
        "Federal and state income taxes and employee payroll taxes are modeled, but Medicare premiums, IRMAA, SNAP, SSI, and other benefits are not yet included in the US retirement simulator.",
        "Future tax years are limited by the installed PolicyEngine-US package behavior.",
    ]
    if inputs.include_mortality:
        caveats.append(
            "success_rate is mortality-adjusted: paths that avoid depletion before death or horizon count as successful."
        )
        caveats.append("Pensions are modeled without survivor continuation options.")
    if not holds_money(inputs):
        caveats.append(
            "Legacy single-portfolio mode treats withdrawals for spending as taxable capital gains; holdings mode is required for account-specific traditional, Roth, and taxable treatment."
        )
    return_model = return_model_used(inputs)
    if return_model != inputs.return_model:
        caveats.append(
            f"The {inputs.return_model} return model was requested, but a list of "
            f"holdings doesn't support it, so this ran the {return_model} model."
        )
    return caveats + _limits(inputs)
