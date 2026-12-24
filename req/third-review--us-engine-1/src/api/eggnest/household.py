"""Household tax and benefits calculator using PolicyEngine-US.

The rows follow PolicyEngine-US ``household_net_income``:

    net_income = total_income - total_taxes + total_benefits

- ``total_income`` is the income the user entered, including Social Security.
- ``total_taxes`` follows ``household_tax_before_refundable_credits``: federal
  income tax after non-refundable credits, state income tax, payroll taxes and
  other taxes, all before refundable credits. PolicyEngine-US figures state
  elections, such as Wisconsin's retirement income exclusion, inside the
  state's tax before refundable credits.
- ``total_benefits`` is ``household_benefits`` without Social Security (already
  in ``total_income``) and health coverage (excluded), plus federal and state
  refundable tax credits, plus market income PolicyEngine computes that the
  user did not enter (the Alaska Permanent Fund Dividend).

The premium tax credit (26 USC 36B) pays toward marketplace premiums, so it
counts here as health coverage and net income leaves it out. PolicyEngine-US
2.239.25 counts the credit a household uses in ``household_net_income``
(``household_refundable_tax_credits`` adds ``premium_tax_credit_in_force``), so
for such a household net income is PolicyEngine-US's less that credit.

Refundable credits are counted once, as benefits. PolicyEngine's ``income_tax``
already subtracts them, so it does not feed a tax row, and the state row is the
tax before them.
Non-refundable credits are already inside ``federal_income_tax``; they are
itemized in ``non_refundable_credit_breakdown`` for reference only.
"""

from types import SimpleNamespace

from policyengine_us import Simulation
from pydantic import ValidationError

from eggnest.citations import (
    household_resource_citations,
    household_resource_output_citations,
)
from eggnest.constants import FILING_STATUS_PE_SITUATION, STATE_FIPS
from eggnest.deep_stack import deep_stack
from eggnest.earnings_grid import earnings_grid_values
from eggnest.models import (
    EarningsGridCliff,
    EarningsGridComparisonResult,
    EarningsGridInput,
    EarningsGridPoint,
    HouseholdInput,
    HouseholdResult,
    HouseholdValidationResult,
    LifeEventComparison,
    PersonInput,
)
from eggnest.money import cents

# household_benefits entries that are not added to total_benefits:
# Social Security is user input, already in total_income; health coverage is
# excluded from net income (PolicyEngine's default as well).
EXCLUDED_BENEFITS = frozenset({"social_security", "household_health_benefits"})

# The PersonInput amount behind each PolicyEngine-US income variable that
# _build_situation enters, by the name PolicyEngine's lists of sources use.
ENTERED_AMOUNTS = {
    "employment_income": "employment_income",
    "self_employment_income": "self_employment_income",
    "social_security_retirement": "social_security",
    "taxable_private_pension_income": "pension_income",
    "dividend_income": "investment_income",
    "capital_gains": "capital_gains",
}

# Extra wages, in dollars, used to measure the marginal tax rate.
MARGINAL_RATE_DELTA = 1_000

# The income two years earlier that sets this year's Medicare premium. Nobody
# enters it, so PolicyEngine-US works it out from this year's income. A raise this year can't change it, so whatever compares two
# incomes for one household holds it at the entered household's amount.
# Otherwise crossing a Medicare income line would raise the premium, which
# states such as Wisconsin and Missouri deduct, and cut state tax.
PAST_MEDICARE_INCOME = "medicare_irmaa_magi_two_years_prior"

# Amounts smaller than this are treated as zero.
CENT = 0.005

# Unitemized remainders smaller than this are float32 rounding inside
# PolicyEngine-US aggregates, not missing programs, and are dropped. The
# threshold grows with the size of the amounts involved (4 * 2**-24 relative,
# 2 to 4 float32 ulps).
ROUNDING = 1.0
FLOAT32_RELATIVE_ROUNDING = 4 * 2**-24


def _rounding(scale: float) -> float:
    return max(ROUNDING, FLOAT32_RELATIVE_ROUNDING * abs(scale))


def _sum(sim: Simulation, variable: str, year: int) -> float:
    """Calculate a PolicyEngine-US variable and sum it over the household."""
    return float(sim.calculate(variable, year).sum())


def _parameter_list(sim: Simulation, path: str, year: int) -> list[str]:
    """Read a list-valued PolicyEngine-US parameter, such as a program list."""
    node = sim.tax_benefit_system.parameters(f"{year}-01-01")
    for name in path.split("."):
        node = getattr(node, name)
    return list(node)


def _calworks_countable_income(
    people: list[PersonInput],
    earned: list[str],
    unearned: list[str],
    disregards: list[float],
) -> float:
    """A family's CalWORKs applicant income for a year, in dollars.

    ``earned`` and ``unearned`` name the PersonInput amounts that count, and
    ``disregards`` is what each month takes from each worker's earnings. The sum
    is in whole cents, so it is exact: earnings spread evenly over the year,
    less a disregard, are counted in twelfths of a cent until the end.
    """

    def entered(person: PersonInput, fields: list[str]) -> int:
        return sum(cents(getattr(person, field)) for field in fields)

    twelfths = sum(
        max(entered(person, earned) - 12 * cents(disregard), 0)
        for person in people
        for disregard in disregards
    )
    return (twelfths / 12 + sum(entered(p, unearned) for p in people)) / 100


def _set_calworks_countable_income(
    sim: Simulation, household: HouseholdInput, year: int
) -> None:
    """Give each California worker their own CalWORKs earnings disregard.

    The law takes $450 a month ($90 before July 2022) from each employed
    person's earnings (Cal. Welf. & Inst. Code 11450.12(a)(1)). PolicyEngine-US
    takes it once for the whole family if its earnings differ from the sum of
    its members' earnings. It compares the two exactly, though rounding to
    32-bit floats can set them a fraction of a cent apart, so some couples who
    both work lose the second disregard, and some of those their whole grant:
    in 2.239.25, at wages such as $18,333.33 and $17,000 (PolicyEngine-US issue
    12811).

    The income here comes from the amounts entered, not from PolicyEngine's
    rounded ones, whose sum can land a cent to either side of the limit. The
    limit is a whole number of dollars. PolicyEngine-US accepts income exactly
    at it, though the law asks for less than it.

    CalWORKs leaves out the income of someone who gets SSI or California's
    supplement to it (CDSS Manual of Policies and Procedures 44-133.21).

    Review this when PolicyEngine-US is updated, and drop it once issue 12811 is
    fixed. This sum leaves out sources that PolicyEngine computes itself, which
    are zero for these households in 2.239.25.
    """
    in_family = sim.calculate("ca_tanf_is_assistance_unit_member", year)
    path = "gov.states.ca.cdss.tanf.cash.income"

    def fields(kind: str) -> list[str]:
        sources = _parameter_list(sim, f"{path}.sources.{kind}", year)
        return [ENTERED_AMOUNTS[name] for name in sources if name in ENTERED_AMOUNTS]

    parameters = sim.tax_benefit_system.parameters
    countable = _calworks_countable_income(
        [p for p, counted in zip(household.people, in_family, strict=True) if counted],
        earned=fields("earned"),
        unearned=fields("db_unearned") + fields("other_unearned"),
        disregards=[
            float(
                parameters(
                    f"{year}-{month:02d}-01"
                ).gov.states.ca.cdss.tanf.cash.income.disregards.applicant.flat
            )
            for month in range(1, 13)
        ],
    )
    sim.set_input("ca_tanf_countable_income_applicant", year, [countable])


def _add_nonzero(values: dict[str, float], key: str, value: float) -> None:
    if abs(value) > CENT:
        values[key] = values.get(key, 0.0) + value


def _itemize(
    sim: Simulation,
    programs: list[str],
    total: float,
    year: int,
    remainder_key: str,
    scale: float = 0.0,
) -> dict[str, float]:
    """Itemize an aggregate by program; a material remainder gets its own key.

    The items sum to ``total`` within ``_rounding(scale)``, even if
    PolicyEngine-US adds a program this list does not name. ``scale`` is the
    size of the PolicyEngine amounts ``total`` was computed from.
    """
    items: dict[str, float] = {}
    for program in programs:
        _add_nonzero(items, program, _sum(sim, program, year))
    remainder = total - sum(items.values())
    if abs(remainder) >= _rounding(max(scale, abs(total))):
        items[remainder_key] = remainder
    return items


def _primary_earner_index(household: HouseholdInput) -> int:
    """Index of the adult whose wages carry the marginal $1,000.

    The non-dependent with the most earnings, preferring the tax-unit head on
    ties, so a child or a non-earning adult listed first is not used.
    """
    candidates = [
        (i, person)
        for i, person in enumerate(household.people)
        if not person.is_tax_unit_dependent
    ]
    if not candidates:
        return 0
    return max(
        candidates,
        key=lambda item: (
            item[1].employment_income + item[1].self_employment_income,
            item[1].is_tax_unit_head,
        ),
    )[0]


def _with_extra_wages(household: HouseholdInput, amount: float) -> HouseholdInput:
    """Copy of the household with ``amount`` more wages for the primary earner."""
    index = _primary_earner_index(household)
    people = list(household.people)
    people[index] = people[index].model_copy(
        update={"employment_income": people[index].employment_income + amount}
    )
    return household.model_copy(update={"people": people})


def _same_filers(before: HouseholdInput, after: HouseholdInput) -> bool:
    """Whether two households are the same adults in the same year.

    Their income two years earlier is then the same, whatever they earn now,
    wherever they live, whoever is listed as the head and however many children
    they have. Ages may be a year apart, for a birthday in between.
    """

    def ages(household: HouseholdInput) -> list[int]:
        return sorted(
            person.age
            for person in household.people
            if not person.is_tax_unit_dependent
        )

    return (
        before.year == after.year
        and len(ages(before)) == len(ages(after))
        and all(abs(a - b) <= 1 for a, b in zip(ages(before), ages(after), strict=True))
    )


class HouseholdCalculator:
    """Calculate taxes and benefits for a household using PolicyEngine-US."""

    def _build_situation(
        self, household: HouseholdInput, past_medicare_income: float | None = None
    ) -> dict:
        """Build a PolicyEngine situation dictionary from HouseholdInput.

        ``past_medicare_income`` sets ``PAST_MEDICARE_INCOME``; without it,
        PolicyEngine-US works that out from this year's income.
        """
        year = household.year
        state_fips = STATE_FIPS.get(household.state, 6)  # Default to CA

        # Build people
        people = {}
        members = []
        tax_unit_members = []
        head_id = None
        spouse_id = None
        dependents = []

        for i, person in enumerate(household.people):
            person_id = f"person_{i}"
            members.append(person_id)
            tax_unit_members.append(person_id)

            # Track tax unit roles
            if person.is_tax_unit_head:
                head_id = person_id
            elif person.is_tax_unit_spouse:
                spouse_id = person_id
            elif person.is_tax_unit_dependent:
                dependents.append(person_id)

            # Build person data
            person_data = {
                "age": {year: person.age},
            }

            # Income sources
            if person.employment_income > 0:
                person_data["employment_income"] = {year: person.employment_income}
            if person.self_employment_income > 0:
                person_data["self_employment_income"] = {
                    year: person.self_employment_income
                }
            if person.social_security > 0:
                person_data["social_security_retirement"] = {
                    year: person.social_security
                }
            if person.pension_income > 0:
                # States that treat private and public pensions differently read
                # one or the other, such as New York for its $20,000 exclusion.
                # The form doesn't say who pays, so every pension is private, as
                # in the drawdown calculator and the simulator.
                person_data["taxable_private_pension_income"] = {
                    year: person.pension_income
                }
            if person.investment_income > 0:
                person_data["dividend_income"] = {year: person.investment_income}
            if person.capital_gains > 0:
                person_data["long_term_capital_gains"] = {year: person.capital_gains}

            # Tax unit roles
            if person.is_tax_unit_head:
                person_data["is_tax_unit_head"] = {year: True}
            if person.is_tax_unit_spouse:
                person_data["is_tax_unit_spouse"] = {year: True}
            if person.is_tax_unit_dependent:
                person_data["is_tax_unit_dependent"] = {year: True}

            people[person_id] = person_data

        # Build tax unit
        tax_unit = {
            "members": tax_unit_members,
            "filing_status": {
                year: FILING_STATUS_PE_SITUATION.get(household.filing_status, "SINGLE")
            },
        }

        if past_medicare_income is not None:
            tax_unit[PAST_MEDICARE_INCOME] = {year: past_medicare_income}

        # Build situation
        situation = {
            "people": people,
            "households": {
                "household": {
                    "members": members,
                    "state_fips": {year: state_fips},
                }
            },
            "tax_units": {
                "tax_unit": tax_unit,
            },
            "families": {
                "family": {
                    "members": members,
                }
            },
            "spm_units": {
                "spm_unit": {
                    "members": members,
                }
            },
            "marital_units": {},
        }

        # Build marital units
        if spouse_id and head_id:
            situation["marital_units"]["marital_unit"] = {
                "members": [head_id, spouse_id],
            }
        elif head_id:
            situation["marital_units"]["marital_unit"] = {
                "members": [head_id],
            }

        # Add individual marital units for dependents
        for i, dep_id in enumerate(dependents):
            situation["marital_units"][f"marital_unit_{i}"] = {
                "members": [dep_id],
            }

        return situation

    def calculate(self, household: HouseholdInput) -> HouseholdResult:
        """Calculate taxes, benefits and net income for a household.

        The marginal tax rate is the share of ``MARGINAL_RATE_DELTA`` more
        wages for the primary earner that does not reach net income, so it
        reflects taxes, refundable credit phase-outs and benefit reductions.
        The raise leaves ``PAST_MEDICARE_INCOME`` as it was.
        """
        return self._calculate_holding(household)[0]

    @deep_stack
    def _calculate_holding(
        self, household: HouseholdInput, past_medicare_income: float | None = None
    ) -> tuple[HouseholdResult, float]:
        """``calculate``, and the past Medicare income both its runs used."""
        sim = self._simulation(household, past_medicare_income)
        result = self._read_resources(sim, household)
        past = _sum(sim, PAST_MEDICARE_INCOME, household.year)
        raised = self._calculate_resources(
            _with_extra_wages(household, MARGINAL_RATE_DELTA), past
        )
        marginal_tax_rate = 1 - (raised.net_income - result.net_income) / (
            MARGINAL_RATE_DELTA
        )
        result = result.model_copy(
            update={
                "marginal_tax_rate": marginal_tax_rate,
                "citations": household_resource_citations(result),
                "output_citations": household_resource_output_citations(result),
            }
        )
        return result, past

    def _simulation(
        self, household: HouseholdInput, past_medicare_income: float | None = None
    ) -> Simulation:
        """A PolicyEngine-US simulation of the household."""
        sim = Simulation(
            situation=self._build_situation(household, past_medicare_income)
        )
        if household.state == "CA":
            _set_calworks_countable_income(sim, household, household.year)
        return sim

    @deep_stack
    def _calculate_resources(
        self, household: HouseholdInput, past_medicare_income: float | None = None
    ) -> HouseholdResult:
        """Taxes, benefits and net income, without the marginal tax rate."""
        return self._read_resources(
            self._simulation(household, past_medicare_income), household
        )

    def _read_resources(
        self, sim: Simulation, household: HouseholdInput
    ) -> HouseholdResult:
        """The household's result, read off its simulation."""
        year = household.year
        total_income = household.total_income

        # Taxes, all before refundable credits. PolicyEngine-US applies state
        # elections, such as Wisconsin's retirement income exclusion (from
        # 2025, ages 67 and over), inside the state tax before refundable
        # credits and the refundable credits, so state_income_tax is exactly
        # the one less the other and household_net_income nets the same
        # figures.
        federal_income_tax = _sum(sim, "income_tax_before_refundable_credits", year)
        state_income_tax = _sum(sim, "state_income_tax_before_refundable_credits", year)
        state_refundable_credits = _sum(
            sim, "household_refundable_state_tax_credits", year
        )
        employee_payroll_tax = _sum(sim, "employee_payroll_tax", year)
        state_payroll_tax = _sum(sim, "employee_state_payroll_tax", year)
        self_employment_tax = _sum(sim, "self_employment_tax", year)
        payroll_tax = employee_payroll_tax + self_employment_tax
        # State use tax and local taxes: the rest of
        # household_tax_before_refundable_credits.
        household_taxes = _sum(sim, "household_tax_before_refundable_credits", year)
        other_tax_items = _itemize(
            sim,
            [
                "state_use_tax",
                "local_income_tax_before_refundable_credits",
                "local_occupational_tax",
                # Zero under current law; a PolicyEngine-US reform can add it.
                "flat_tax",
            ],
            household_taxes - federal_income_tax - state_income_tax - payroll_tax,
            year,
            remainder_key="other_taxes",
            scale=household_taxes,
        )
        other_taxes = sum(other_tax_items.values())

        tax_breakdown = {
            "federal_income_tax": federal_income_tax,
            "state_income_tax": state_income_tax,
            "fica": employee_payroll_tax - state_payroll_tax,
            "state_payroll_tax": state_payroll_tax,
            "self_employment_tax": self_employment_tax,
            **other_tax_items,
        }
        total_taxes = sum(tax_breakdown.values())

        # Non-refundable credits are already subtracted in federal_income_tax.
        # Itemize the ones PolicyEngine counts; the part that exceeds the tax
        # they can offset is a negative remainder, so the items add up to the
        # credits actually used.
        non_refundable_credit_breakdown = _itemize(
            sim,
            _parameter_list(sim, "gov.irs.credits.non_refundable", year),
            _sum(sim, "income_tax_capped_non_refundable_credits", year),
            year,
            remainder_key="unavailable_non_refundable_credits",
            scale=_sum(sim, "income_tax_non_refundable_credits", year),
        )

        # Benefits: PolicyEngine's household benefits, less Social Security and
        # health coverage, plus refundable credits. Each item appears once.
        household_benefits = _sum(sim, "household_benefits", year)
        non_credit_benefits = (
            household_benefits
            - _sum(sim, "social_security", year)
            - _sum(sim, "household_health_benefits", year)
        )
        federal_refundable_credits = _sum(sim, "income_tax_refundable_credits", year)
        refundable_tax_credits = federal_refundable_credits + state_refundable_credits

        benefits = _itemize(
            sim,
            [
                program
                for program in _parameter_list(
                    sim, "gov.household.household_benefits", year
                )
                if program not in EXCLUDED_BENEFITS
            ],
            non_credit_benefits,
            year,
            remainder_key="other_benefits",
            scale=household_benefits,
        )
        # Market income PolicyEngine computes beyond what the user entered,
        # such as the Alaska Permanent Fund Dividend. PolicyEngine counts it as
        # market income; Eggnest shows it as its own line so total_income stays
        # what the user typed.
        entered_market_income = total_income - sum(
            p.social_security for p in household.people
        )
        market_income = _sum(sim, "household_market_income", year)
        benefits.update(
            _itemize(
                sim,
                ["ak_permanent_fund_dividend"],
                market_income - entered_market_income,
                year,
                remainder_key="other_computed_income",
                scale=market_income,
            )
        )
        benefits.update(
            _itemize(
                sim,
                _parameter_list(sim, "gov.irs.credits.refundable", year),
                federal_refundable_credits,
                year,
                remainder_key="other_federal_refundable_credits",
                scale=federal_refundable_credits,
            )
        )
        _add_nonzero(
            benefits, "household_refundable_state_tax_credits", state_refundable_credits
        )
        total_benefits = sum(benefits.values())

        net_income = total_income - total_taxes + total_benefits
        effective_tax_rate = total_taxes / total_income if total_income > 0 else 0

        return HouseholdResult(
            federal_income_tax=federal_income_tax,
            state_income_tax=state_income_tax,
            payroll_tax=payroll_tax,
            other_taxes=other_taxes,
            total_taxes=total_taxes,
            benefits=benefits,
            total_benefits=total_benefits,
            refundable_tax_credits=refundable_tax_credits,
            non_refundable_tax_credits=sum(non_refundable_credit_breakdown.values()),
            non_refundable_credit_breakdown=non_refundable_credit_breakdown,
            total_income=total_income,
            net_income=net_income,
            tax_breakdown=tax_breakdown,
            effective_tax_rate=effective_tax_rate,
        )

    def compare(
        self,
        before: HouseholdInput,
        after: HouseholdInput,
        event_name: str = "Life Event",
    ) -> LifeEventComparison:
        """Compare tax outcomes before and after a life event.

        An event this year, such as a raise, leaves ``PAST_MEDICARE_INCOME`` as
        it was. A marriage or a different year brings a different past income,
        so then each side gets its own.
        """
        before_result, past = self._calculate_holding(before)
        after_result, _ = self._calculate_holding(
            after, past if _same_filers(before, after) else None
        )

        tax_change = after_result.total_taxes - before_result.total_taxes
        benefit_change = after_result.total_benefits - before_result.total_benefits
        net_income_change = after_result.net_income - before_result.net_income

        return LifeEventComparison(
            event_name=event_name,
            before_result=before_result,
            after_result=after_result,
            tax_change=tax_change,
            benefit_change=benefit_change,
            net_income_change=net_income_change,
        )


INCOME_FIELDS = {
    "employment_income",
    "self_employment_income",
    "social_security",
    "pension_income",
    "investment_income",
    "capital_gains",
}


def validate_household_payload(data: dict) -> HouseholdValidationResult:
    """Validate partial household intake and tell agents what to ask next."""
    missing_inputs: list[str] = []
    high_impact_questions: list[str] = []
    safe_defaults_used: dict[str, object] = {}
    errors: list[str] = []

    if "state" not in data:
        missing_inputs.append("state")
        high_impact_questions.append("What state does the household live in?")
    if "year" not in data:
        safe_defaults_used["year"] = HouseholdInput.model_fields["year"].default
    if "filing_status" not in data:
        safe_defaults_used["filing_status"] = HouseholdInput.model_fields[
            "filing_status"
        ].default

    people = data.get("people")
    if not isinstance(people, list) or not people:
        missing_inputs.append("people")
        high_impact_questions.append(
            "Who is in the household, and what are their ages?"
        )
    else:
        for index, person in enumerate(people):
            if not isinstance(person, dict):
                errors.append(f"people[{index}] must be an object")
                continue
            if "age" not in person:
                missing_inputs.append(f"people[{index}].age")
            if not any(field in person for field in INCOME_FIELDS):
                missing_inputs.append(f"people[{index}].income")
                high_impact_questions.append(
                    f"What annual income sources does person {index} have?"
                )

    if errors:
        return HouseholdValidationResult(
            status="invalid",
            missing_inputs=missing_inputs,
            high_impact_questions=_dedupe(high_impact_questions),
            safe_defaults_used=safe_defaults_used,
            errors=errors,
        )

    if missing_inputs:
        return HouseholdValidationResult(
            status="needs_input",
            missing_inputs=_dedupe(missing_inputs),
            high_impact_questions=_dedupe(high_impact_questions),
            safe_defaults_used=safe_defaults_used,
        )

    try:
        HouseholdInput.model_validate(data)
    except ValidationError as exc:
        return HouseholdValidationResult(
            status="invalid",
            safe_defaults_used=safe_defaults_used,
            errors=[
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            ],
        )

    return HouseholdValidationResult(
        status="ready",
        safe_defaults_used=safe_defaults_used,
    )


@deep_stack
def compare_earnings_grid(
    grid_input: EarningsGridInput,
) -> EarningsGridComparisonResult:
    """Compare household resources across earned-income levels.

    Policy calculations remain delegated to PolicyEngine-US via
    ``HouseholdCalculator``. This function only orchestrates scenario copies and
    summarizes the resource curve for agents. Every row has the entered
    household's ``PAST_MEDICARE_INCOME``.
    """
    calc = HouseholdCalculator()
    past = _sum(
        calc._simulation(grid_input.base_input),
        PAST_MEDICARE_INCOME,
        grid_input.base_input.year,
    )
    incomes = earnings_grid_values(
        grid_input.income_min,
        grid_input.income_max,
        grid_input.step,
    )

    rows: list[EarningsGridPoint] = []
    results: list[HouseholdResult] = []
    previous_result: HouseholdResult | None = None
    previous_income: float | None = None
    cliffs: list[EarningsGridCliff] = []

    for income in incomes:
        household = _with_person_employment_income(
            grid_input.base_input,
            grid_input.person_index,
            income,
        )
        # Rows need net resources, not the per-row marginal tax rate, so skip
        # the extra +$1,000 simulation that calculate() runs.
        result = calc._calculate_resources(household, past)

        delta_net_income = None
        effective_marginal_rate = None
        if previous_result is not None and previous_income is not None:
            income_change = income - previous_income
            net_change = result.net_income - previous_result.net_income
            if income_change > 0:
                delta_net_income = net_change
                effective_marginal_rate = 1 - (net_change / income_change)
                if net_change < 0:
                    benefit_changes = _dict_delta(
                        result.benefits,
                        previous_result.benefits,
                    )
                    cliffs.append(
                        EarningsGridCliff(
                            from_income=previous_income,
                            to_income=income,
                            net_income_change=net_change,
                            tax_change=result.total_taxes - previous_result.total_taxes,
                            benefit_change=result.total_benefits
                            - previous_result.total_benefits,
                            effective_marginal_rate=effective_marginal_rate,
                            benefit_changes=benefit_changes,
                        )
                    )

        rows.append(
            EarningsGridPoint(
                employment_income=income,
                total_income=result.total_income,
                net_income=result.net_income,
                total_taxes=result.total_taxes,
                total_benefits=result.total_benefits,
                benefits=result.benefits,
                delta_net_income=delta_net_income,
                effective_marginal_rate=effective_marginal_rate,
            )
        )
        results.append(result)
        previous_result = result
        previous_income = income

    largest_cliff = min(cliffs, key=lambda cliff: cliff.net_income_change, default=None)

    # Cite every source any row relies on: each benefit, credit and tax that
    # is non-zero somewhere on the grid.
    citation_context = SimpleNamespace(
        benefits=_union_of_nonzero(result.benefits for result in results),
        tax_breakdown=_union_of_nonzero(result.tax_breakdown for result in results),
        non_refundable_credit_breakdown=_union_of_nonzero(
            result.non_refundable_credit_breakdown for result in results
        ),
    )

    return EarningsGridComparisonResult(
        person_index=grid_input.person_index,
        income_min=grid_input.income_min,
        income_max=grid_input.income_max,
        step=grid_input.step,
        rows=rows,
        cliffs=cliffs,
        largest_cliff=largest_cliff,
        comparison_summary=_earnings_grid_summary(rows, cliffs),
        citations=household_resource_citations(citation_context),
        output_citations=household_resource_output_citations(citation_context),
    )


def _with_person_employment_income(
    household: HouseholdInput,
    person_index: int,
    employment_income: float,
) -> HouseholdInput:
    people = [person.model_copy() for person in household.people]
    people[person_index] = people[person_index].model_copy(
        update={"employment_income": employment_income}
    )
    return household.model_copy(update={"people": people})


def _union_of_nonzero(dicts) -> dict[str, float]:
    """Largest absolute value of each key that is non-zero in any dict."""
    union: dict[str, float] = {}
    for values in dicts:
        for key, value in values.items():
            if value != 0:
                union[key] = max(union.get(key, 0.0), abs(value))
    return union


def _dict_delta(
    current: dict[str, float],
    previous: dict[str, float],
) -> dict[str, float]:
    keys = set(current) | set(previous)
    return {
        key: current.get(key, 0.0) - previous.get(key, 0.0)
        for key in sorted(keys)
        if current.get(key, 0.0) != previous.get(key, 0.0)
    }


def _earnings_grid_summary(
    rows: list[EarningsGridPoint],
    cliffs: list[EarningsGridCliff],
) -> str:
    if not rows:
        return "No earnings grid rows were evaluated."
    best = max(rows, key=lambda row: row.net_income)
    if cliffs:
        largest = min(cliffs, key=lambda cliff: cliff.net_income_change)
        return (
            f"Evaluated {len(rows)} earnings levels. Net resources are highest at "
            f"${best.employment_income:,.0f} of annual earnings. The largest modeled "
            f"cliff is ${largest.net_income_change:,.0f} between "
            f"${largest.from_income:,.0f} and ${largest.to_income:,.0f}."
        )
    return (
        f"Evaluated {len(rows)} earnings levels. Net resources are highest at "
        f"${best.employment_income:,.0f} of annual earnings; no negative net-resource "
        "steps appear on this grid."
    )


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
