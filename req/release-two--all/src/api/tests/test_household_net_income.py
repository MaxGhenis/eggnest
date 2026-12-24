"""Net-income identity for the household calculator.

PolicyEngine-US defines household net income as

    household_net_income = household_market_income
                           + household_benefits
                           + household_refundable_tax_credits
                           - household_tax_before_refundable_credits
                           - household_health_costs

where federal ``income_tax`` already nets out refundable credits and
``income_tax_before_refundable_credits`` already nets out the non-refundable
credits that were used. Eggnest reports Social Security inside
``total_income`` (the user enters it) and excludes health coverage, so its net
income must equal PolicyEngine's with health benefits and costs removed:

    net_income = market income + Social Security
                 + non-credit benefits other than Social Security and health
                 + refundable credits (federal and state, counted once)
                 - tax before refundable credits

Health coverage includes the premium tax credit (26 USC 36B), which pays
toward marketplace premiums. PolicyEngine-US 2.239.25 counts the credit a tax
unit uses (``premium_tax_credit_in_force``) among
``household_refundable_tax_credits``, so household_net_income holds it, and
the identity takes it out with the health benefits; policyengine-us 2.15.16
counted it as a health benefit (``assigned_aca_ptc``). The identity keeps
local refundable credits, which no household here gets (it has no county,
so PolicyEngine-US places it outside New York City and Montgomery County),
so a local credit Eggnest dropped would show as a gap.

These tests compare Eggnest against PolicyEngine-US aggregates computed in a
separate simulation, so any credit counted twice, or any tax or benefit that
Eggnest drops, shows up as a gap. A household that uses the premium tax
credit has it left out of net income.
"""

import copy

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from policyengine_us import Simulation

from eggnest.constants import STATE_FIPS
from eggnest.core.us_household_resources import (
    OUTPUT_KEY,
    run_us_household_resources,
)
from eggnest.household import (
    FLOAT32_RELATIVE_ROUNDING,
    HouseholdCalculator,
    _itemize,
    _primary_earner_index,
    _rounding,
    _same_filers,
    compare_earnings_grid,
)
from eggnest.models import (
    EarningsGridInput,
    HouseholdInput,
    HouseholdResult,
    PersonInput,
)

REFERENCE_VARIABLES = [
    "household_net_income",
    "household_market_income",
    "household_benefits",
    "household_health_benefits",
    "household_health_costs",
    "household_refundable_tax_credits",
    "premium_tax_credit_in_force",
    "household_refundable_local_tax_credits",
    "household_tax_before_refundable_credits",
    "household_refundable_state_tax_credits",
    "state_income_tax",
    "state_income_tax_before_refundable_credits",
    "social_security",
    "income_tax",
    "income_tax_before_refundable_credits",
    "income_tax_refundable_credits",
    "income_tax_capped_non_refundable_credits",
    "income_tax_unavailable_non_refundable_credits",
    "non_refundable_ctc",
    "eitc",
    "refundable_ctc",
]

# The past income that sets this year's Medicare premium.
PAST_INCOME = "medicare_irmaa_magi_two_years_prior"


def line_income(couple: bool) -> int:
    """Medicare's first income line for 2025 premiums."""
    return 212_000 if couple else 106_000


# Tolerance for float32 aggregation inside PolicyEngine.
DOLLAR = 1.0

# Keys the calculator uses for amounts it could not attribute to a program.
UNITEMIZED_KEYS = {
    "other_benefits",
    "other_computed_income",
    "other_federal_refundable_credits",
    "other_taxes",
}


# Wisconsin's retirement income exclusion: PolicyEngine-US's election and the
# usual path's parts, for the guards in TestStateElections.
WISCONSIN_VARIABLES = [
    "wi_retirement_income_exclusion_elected",
    "wi_income_tax_before_credits",
    "wi_non_refundable_credits",
    "wi_earned_income_credit",
    "wi_refundable_credits",
]


def _reference(situation: dict, year: int, extra=()) -> dict[str, float]:
    """PolicyEngine-US aggregates for a situation, from a fresh simulation."""
    sim = Simulation(situation=situation)
    return {
        variable: float(sim.calculate(variable, year).sum())
        for variable in [*REFERENCE_VARIABLES, *extra]
    }


def _expected_net_income(ref: dict[str, float]) -> float:
    """PolicyEngine household net income without health coverage, which
    here takes in the premium tax credit."""
    return (
        ref["household_net_income"]
        - ref["household_health_benefits"]
        + ref["household_health_costs"]
        - ref["premium_tax_credit_in_force"]
    )


def _refundable_credits(ref: dict[str, float]) -> float:
    """PolicyEngine's refundable credits without the premium tax credit,
    which Eggnest leaves out with health coverage."""
    return ref["household_refundable_tax_credits"] - ref["premium_tax_credit_in_force"]


def assert_net_income_identity(
    household: HouseholdInput, result: HouseholdResult, ref: dict[str, float]
) -> None:
    """Every invariant that ties Eggnest's rows to PolicyEngine-US."""
    social_security = sum(p.social_security for p in household.people)
    entered_income = sum(
        p.employment_income
        + p.self_employment_income
        + p.social_security
        + p.pension_income
        + p.investment_income
        + p.capital_gains
        for p in household.people
    )
    # Market income PolicyEngine adds on its own (the Alaska Permanent Fund
    # Dividend); Eggnest reports it as a benefit line.
    computed_income = ref["household_market_income"] - (
        entered_income - social_security
    )
    # PolicyEngine's non-credit benefits, less Social Security (in total_income)
    # and health coverage (excluded).
    non_credit_benefits = (
        ref["household_benefits"]
        - ref["social_security"]
        - ref["household_health_benefits"]
    )

    # 1. Net income equals PolicyEngine's household net income (health excluded).
    assert result.net_income == pytest.approx(_expected_net_income(ref), abs=DOLLAR)

    # 2. The identity, term by term.
    identity = (
        ref["household_market_income"]
        + social_security
        + non_credit_benefits
        + _refundable_credits(ref)
        - ref["household_tax_before_refundable_credits"]
    )
    assert result.net_income == pytest.approx(identity, abs=DOLLAR)

    # 3. The displayed rows reconcile exactly.
    assert result.net_income == pytest.approx(
        result.total_income - result.total_taxes + result.total_benefits, abs=1e-6
    )
    assert result.total_income == pytest.approx(entered_income, abs=1e-6)
    # Every dollar is attributed to a named PolicyEngine variable: no
    # unitemized remainder under current law.
    assert not UNITEMIZED_KEYS & set(result.benefits)
    assert not UNITEMIZED_KEYS & set(result.tax_breakdown)
    assert result.total_taxes == pytest.approx(
        result.federal_income_tax
        + result.state_income_tax
        + result.payroll_tax
        + result.other_taxes,
        abs=1e-6,
    )
    assert result.total_taxes == pytest.approx(
        sum(result.tax_breakdown.values()), abs=1e-6
    )
    assert result.total_benefits == pytest.approx(
        sum(result.benefits.values()), abs=1e-6
    )

    # 4. Taxes are measured before refundable credits ...
    assert result.federal_income_tax == pytest.approx(
        ref["income_tax_before_refundable_credits"], abs=DOLLAR
    )
    assert result.total_taxes == pytest.approx(
        ref["household_tax_before_refundable_credits"], abs=DOLLAR
    )
    # The state row is PolicyEngine-US's tax before refundable credits, which
    # applies any state election (Wisconsin's retirement income exclusion);
    # less the state refundable credits, it is PolicyEngine-US's
    # state_income_tax.
    assert result.state_income_tax == pytest.approx(
        ref["state_income_tax_before_refundable_credits"], abs=DOLLAR
    )
    assert result.state_income_tax - result.benefits.get(
        "household_refundable_state_tax_credits", 0.0
    ) == pytest.approx(ref["state_income_tax"], abs=DOLLAR)

    # 5. ... and refundable credits are counted once, inside benefits, all
    # but the premium tax credit, which no benefit line holds.
    assert result.refundable_tax_credits == pytest.approx(
        _refundable_credits(ref), abs=DOLLAR
    )
    assert not {"aca_ptc", "used_aca_ptc", "premium_tax_credit_in_force"} & set(
        result.benefits
    )
    assert result.total_benefits == pytest.approx(
        non_credit_benefits + computed_income + result.refundable_tax_credits,
        abs=DOLLAR,
    )
    # Federal tax net of the federal refundable credits is PolicyEngine's income_tax.
    assert result.federal_income_tax - ref[
        "income_tax_refundable_credits"
    ] == pytest.approx(ref["income_tax"], abs=DOLLAR)

    # 6. Non-refundable credits: the amount used is PolicyEngine's, and the
    # itemized credits, less the part that exceeds the tax they can offset,
    # add up to it.
    assert result.non_refundable_tax_credits == pytest.approx(
        ref["income_tax_capped_non_refundable_credits"], abs=DOLLAR
    )
    assert result.non_refundable_tax_credits == pytest.approx(
        sum(result.non_refundable_credit_breakdown.values()), abs=1e-6
    )
    assert result.non_refundable_credit_breakdown.get(
        "unavailable_non_refundable_credits", 0.0
    ) == pytest.approx(
        -ref["income_tax_unavailable_non_refundable_credits"], abs=DOLLAR
    )
    assert all(
        value > 0
        for key, value in result.non_refundable_credit_breakdown.items()
        if key != "unavailable_non_refundable_credits"
    )

    assert_citations_cover_result(result)


def assert_citations_cover_result(result: HouseholdResult) -> None:
    """Every itemized amount has a source, and the flat list has no duplicates."""
    flat_ids = [citation.id for citation in result.citations]
    assert len(flat_ids) == len(set(flat_ids))
    for key in result.benefits:
        assert result.output_citations[f"benefits.{key}"]
    for key in result.non_refundable_credit_breakdown:
        assert result.output_citations[f"non_refundable_credit_breakdown.{key}"]
    for field in (
        "federal_income_tax",
        "state_income_tax",
        "payroll_tax",
        "net_income",
    ):
        assert result.output_citations[field]


def _ohio_single_parent() -> tuple[HouseholdInput, dict]:
    """2026 Ohio single parent, $28,000 wages, children aged 4 and 8.

    The PolicyEngine situation is written out by hand rather than through
    ``HouseholdCalculator._build_situation`` so the check does not trust the
    code under test.
    """
    year = 2026
    household = HouseholdInput(
        state="OH",
        year=year,
        people=[
            PersonInput(age=30, employment_income=28_000, is_tax_unit_head=True),
            PersonInput(age=4),
            PersonInput(age=8),
        ],
    )
    members = ["parent", "child_4", "child_8"]
    situation = {
        "people": {
            "parent": {
                "age": {year: 30},
                "employment_income": {year: 28_000},
                "is_tax_unit_head": {year: True},
            },
            "child_4": {"age": {year: 4}, "is_tax_unit_dependent": {year: True}},
            "child_8": {"age": {year: 8}, "is_tax_unit_dependent": {year: True}},
        },
        "tax_units": {
            "tax_unit": {
                "members": members,
                "filing_status": {year: "HEAD_OF_HOUSEHOLD"},
            }
        },
        "families": {"family": {"members": members}},
        "spm_units": {"spm_unit": {"members": members}},
        "marital_units": {
            "parent": {"members": ["parent"]},
            "child_4": {"members": ["child_4"]},
            "child_8": {"members": ["child_8"]},
        },
        "households": {"household": {"members": members, "state_code": {year: "OH"}}},
    }
    return household, situation


def _hand_built(
    year: int, state: str, filing_status: str, people: dict[str, dict]
) -> dict:
    """A PolicyEngine situation written without HouseholdCalculator.

    ``people`` maps a person id to PolicyEngine person variables for ``year``.
    Everyone is in one tax unit, family, SPM unit and household; dependents
    get their own marital unit.
    """
    members = list(people)
    dependents = [pid for pid, v in people.items() if v.get("is_tax_unit_dependent")]
    adults = [pid for pid in members if pid not in dependents]
    marital_units = {"adults": {"members": adults}}
    marital_units.update({pid: {"members": [pid]} for pid in dependents})
    return {
        "people": {
            pid: {name: {year: value} for name, value in variables.items()}
            for pid, variables in people.items()
        },
        "tax_units": {
            "tax_unit": {"members": members, "filing_status": {year: filing_status}}
        },
        "families": {"family": {"members": members}},
        "spm_units": {"spm_unit": {"members": members}},
        "marital_units": marital_units,
        "households": {"household": {"members": members, "state_code": {year: state}}},
    }


# Households whose PolicyEngine situation is written out by hand, so the
# input mapping (which Eggnest field becomes which PolicyEngine variable, the
# tax unit roles and the filing status) is checked independently of
# HouseholdCalculator._build_situation.
HAND_BUILT_CASES = {
    "CA single, $75k wages": (
        HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=35, employment_income=75_000, is_tax_unit_head=True)
            ],
        ),
        _hand_built(
            2025,
            "CA",
            "SINGLE",
            {
                "head": {
                    "age": 35,
                    "employment_income": 75_000,
                    "is_tax_unit_head": True,
                }
            },
        ),
    ),
    "NY retiree, $9k Social Security": (
        HouseholdInput(
            state="NY",
            year=2025,
            people=[PersonInput(age=70, social_security=9_000, is_tax_unit_head=True)],
        ),
        _hand_built(
            2025,
            "NY",
            "SINGLE",
            {
                "head": {
                    "age": 70,
                    "social_security_retirement": 9_000,
                    "is_tax_unit_head": True,
                }
            },
        ),
    ),
    "GA couple with every income type and a child": (
        HouseholdInput(
            state="GA",
            year=2025,
            people=[
                PersonInput(
                    age=45,
                    self_employment_income=40_000,
                    investment_income=5_000,
                    is_tax_unit_head=True,
                ),
                PersonInput(
                    age=66,
                    employment_income=12_000,
                    social_security=18_000,
                    pension_income=20_000,
                    capital_gains=10_000,
                    is_tax_unit_spouse=True,
                ),
                PersonInput(age=10),
            ],
        ),
        _hand_built(
            2025,
            "GA",
            "JOINT",
            {
                "head": {
                    "age": 45,
                    "self_employment_income": 40_000,
                    "dividend_income": 5_000,
                    "is_tax_unit_head": True,
                },
                "spouse": {
                    "age": 66,
                    "employment_income": 12_000,
                    "social_security_retirement": 18_000,
                    "taxable_private_pension_income": 20_000,
                    "long_term_capital_gains": 10_000,
                    "is_tax_unit_spouse": True,
                },
                "child": {"age": 10, "is_tax_unit_dependent": True},
            },
        ),
    ),
}


class TestHandBuiltSituations:
    """Net income matches PolicyEngine-US for situations Eggnest did not build."""

    @pytest.mark.parametrize("case", sorted(HAND_BUILT_CASES))
    def test_net_income_matches_hand_built_situation(self, case):
        household, situation = HAND_BUILT_CASES[case]
        ref = _reference(situation, household.year)

        result = HouseholdCalculator().calculate(household)

        assert_net_income_identity(household, result, ref)


def test_new_york_leaves_out_20_000_of_a_private_pension():
    """A $60,000 pension at 68, in 2026. New York takes off $20,000 and its
    $8,000 standard deduction. On the $32,000 left it charges 3.9% to $8,500,
    4.4% to $11,700, 5.15% to $13,900 and 5.4% above: $331.50 + $140.80 +
    $113.30 + $977.40. Without the exclusion the tax was $2,643."""
    result = HouseholdCalculator().calculate(
        HouseholdInput(
            state="NY", year=2026, people=[PersonInput(age=68, pension_income=60_000)]
        )
    )
    assert result.state_income_tax == pytest.approx(1_563, abs=0.5)


class TestCreditsCountedOnce:
    """Refundable credits must not reduce tax and also be added as benefits."""

    def test_ohio_single_parent_net_income_matches_policyengine(self):
        household, situation = _ohio_single_parent()
        ref = _reference(situation, household.year)
        # Guard: the example only tests something if credits are in play.
        assert ref["eitc"] > 0
        assert ref["refundable_ctc"] > 0

        result = HouseholdCalculator().calculate(household)

        assert_net_income_identity(household, result, ref)

    def test_ohio_single_parent_reports_each_credit_once(self):
        household, situation = _ohio_single_parent()
        ref = _reference(situation, household.year)

        result = HouseholdCalculator().calculate(household)

        # The EITC and refundable CTC each appear once, at PolicyEngine's value.
        assert result.benefits["eitc"] == pytest.approx(ref["eitc"], abs=DOLLAR)
        assert result.benefits["refundable_ctc"] == pytest.approx(
            ref["refundable_ctc"], abs=DOLLAR
        )
        # The federal tax row has not already subtracted them.
        assert result.federal_income_tax >= 0
        assert result.federal_income_tax == pytest.approx(
            ref["income_tax"] + ref["income_tax_refundable_credits"], abs=DOLLAR
        )

    def test_ohio_single_parent_cites_each_credit_under_its_key(self):
        household, situation = _ohio_single_parent()
        ref = _reference(situation, household.year)
        # Guard: the non-refundable part of the CTC is in play too.
        assert ref["non_refundable_ctc"] > 0

        result = HouseholdCalculator().calculate(household)

        def cited(field: str) -> set[str]:
            return {citation.id for citation in result.output_citations[field]}

        assert result.non_refundable_credit_breakdown[
            "non_refundable_ctc"
        ] == pytest.approx(ref["non_refundable_ctc"], abs=DOLLAR)
        assert "us:statutes/26/24" in cited("benefits.refundable_ctc")
        assert "us:statutes/26/24" in cited(
            "non_refundable_credit_breakdown.non_refundable_ctc"
        )
        # The non-refundable CTC lowers federal income tax, so that row cites it.
        assert "us:statutes/26/24" in cited("federal_income_tax")
        assert "us:statutes/26/32" in cited("benefits.eitc")
        # The old keys, which mixed the whole CTC into benefits, are gone.
        assert "child_tax_credit" not in result.benefits
        assert "benefits.child_tax_credit" not in result.output_citations


class TestPremiumTaxCredit:
    """The premium tax credit stays out of net income with health coverage."""

    def test_premium_tax_credit_is_left_out_of_net_income(self):
        """A 2026 Texas single aged 40 with $40,000 of wages, no employer
        coverage, Medicaid or Medicare, enrolls in marketplace coverage by
        PolicyEngine-US's default and uses the premium tax credit (26 USC
        36B). PolicyEngine-US 2.239.25 counts the credit used in
        household_net_income (premium_tax_credit_in_force); Eggnest leaves it
        out with health coverage, as its assumptions say, so its net income is
        PolicyEngine-US's less the credit. When the guard fails,
        pick a household that uses the credit."""
        household = HouseholdInput(
            state="TX",
            year=2026,
            people=[
                PersonInput(age=40, employment_income=40_000, is_tax_unit_head=True)
            ],
        )
        situation = _hand_built(
            2026,
            "TX",
            "SINGLE",
            {
                "head": {
                    "age": 40,
                    "employment_income": 40_000,
                    "is_tax_unit_head": True,
                }
            },
        )
        ref = _reference(situation, household.year)
        # Guard: the household uses the credit.
        assert ref["premium_tax_credit_in_force"] > DOLLAR

        result = HouseholdCalculator().calculate(household)

        assert_net_income_identity(household, result, ref)
        assert result.net_income == pytest.approx(
            ref["household_net_income"] - ref["premium_tax_credit_in_force"],
            abs=DOLLAR,
        )


class TestStateElections:
    """State tax follows the path PolicyEngine-US elects, which
    household_net_income nets."""

    def test_wisconsin_retirement_income_exclusion(self):
        year = 2026
        household = HouseholdInput(
            state="WI",
            year=year,
            people=[
                PersonInput(
                    age=70,
                    pension_income=44_000,
                    social_security=24_000,
                    is_tax_unit_head=True,
                )
            ],
        )
        calc = HouseholdCalculator()
        ref = _reference(calc._build_situation(household), year, WISCONSIN_VARIABLES)
        # Guard: PolicyEngine-US elects the exclusion, and the usual tax it
        # replaces is well above it.
        assert ref["wi_retirement_income_exclusion_elected"] == 1
        assert (
            ref["wi_income_tax_before_credits"] - ref["wi_non_refundable_credits"]
            > ref["state_income_tax_before_refundable_credits"] + 100
        )

        result = calc.calculate(household)

        assert result.state_income_tax - result.benefits.get(
            "household_refundable_state_tax_credits", 0.0
        ) == pytest.approx(ref["state_income_tax"], abs=DOLLAR)
        # By hand: the $24,000 exclusion and the 12 x $202.90 = $2,434.80 of
        # Medicare Part B premiums that Wisconsin subtracts (Wis. Stat.
        # 71.05(6)(b)38) leave $17,565.20 of the $44,000 pension. Less the
        # $13,960 single standard deduction (its phase-out starts at $20,120)
        # and the $700 and $250 exemptions, $2,655.20 at 3.5% is $92.93.
        # Without the premiums it would be $178.15.
        assert result.state_income_tax == pytest.approx(92.93, abs=DOLLAR)
        assert_net_income_identity(household, result, ref)

    def test_wisconsin_exclusion_bars_the_earned_income_credit(self):
        # Claiming the exclusion bars every credit listed under Wis. Stat.
        # 71.07 (71.05(6)(b)54m.d), the earned income credit (71.07(9e))
        # among them. PolicyEngine-US 2.239.25 elects it here ($0 tax) over the
        # usual path ($556.09 before a $17.54 earned income credit), so
        # neither the tax row nor the benefits show the $17.54.
        year = 2026
        household = HouseholdInput(
            state="WI",
            year=year,
            people=[
                PersonInput(
                    age=68,
                    employment_income=5_000,
                    pension_income=30_000,
                    social_security=20_000,
                    is_tax_unit_head=True,
                ),
                PersonInput(age=10),
            ],
        )
        calc = HouseholdCalculator()
        ref = _reference(calc._build_situation(household), year, WISCONSIN_VARIABLES)
        # Guard: PolicyEngine-US elects the exclusion over a usual path that
        # has an earned income credit, and the elected path counts none.
        assert ref["wi_retirement_income_exclusion_elected"] == 1
        assert ref["wi_earned_income_credit"] > 1
        assert ref["wi_refundable_credits"] == pytest.approx(0.0, abs=0.01)
        assert (
            ref["wi_income_tax_before_credits"] - ref["wi_non_refundable_credits"] > 100
        )

        result = calc.calculate(household)

        assert result.state_income_tax == pytest.approx(0.0, abs=0.01)
        assert "household_refundable_state_tax_credits" not in result.benefits
        assert_net_income_identity(household, result, ref)


class _StubSimulation:
    """Just enough of a Simulation for _itemize: fixed variable values."""

    def __init__(self, values: dict[str, float]):
        self.values = values

    def calculate(self, variable: str, year: int) -> np.ndarray:
        return np.array([self.values[variable]])


class TestRounding:
    """Float32 rounding inside PolicyEngine never shows up as a line item."""

    def test_rounding_threshold_is_a_dollar_until_it_scales(self):
        assert _rounding(1e6) == 1.0
        assert _rounding(2e7) == pytest.approx(FLOAT32_RELATIVE_ROUNDING * 2e7)
        assert _rounding(2e7) > 1.0

    def test_itemize_keeps_material_remainders_and_drops_rounding(self):
        sim = _StubSimulation({"snap": 100.0})

        kept = _itemize(sim, ["snap"], 101.5, 2025, "other_benefits", scale=1e5)
        dropped = _itemize(sim, ["snap"], 101.5, 2025, "other_benefits", scale=2e7)

        assert kept == {"snap": 100.0, "other_benefits": pytest.approx(1.5)}
        assert dropped == {"snap": 100.0}

    def test_very_high_income_has_no_unitemized_lines(self):
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(
                    age=50,
                    employment_income=20_000_000.37,
                    capital_gains=1_234_567.89,
                    is_tax_unit_head=True,
                )
            ],
        )
        result = HouseholdCalculator().calculate(household)

        assert not UNITEMIZED_KEYS & set(result.benefits)
        assert not UNITEMIZED_KEYS & set(result.tax_breakdown)


class TestMarginalTaxRate:
    """The marginal rate is the share of an extra $1,000 of wages not kept."""

    def test_marginal_rate_goes_to_the_primary_earner(self):
        # A child listed first and a non-earning head must not carry the raise.
        calc = HouseholdCalculator()
        child = PersonInput(age=10)
        head = PersonInput(age=40, is_tax_unit_head=True)
        spouse = PersonInput(age=38, employment_income=60_000, is_tax_unit_spouse=True)
        household = HouseholdInput(state="NY", year=2025, people=[child, head, spouse])
        raised = household.model_copy(
            update={
                "people": [
                    child,
                    head,
                    spouse.model_copy(update={"employment_income": 61_000}),
                ]
            }
        )

        base = calc.calculate(household)

        assert base.marginal_tax_rate == pytest.approx(
            1 - (calc.calculate(raised).net_income - base.net_income) / 1_000,
            abs=1e-6,
        )

    def test_self_employed_marginal_rate_is_a_rate(self):
        # Self-employment tax used to enter the base but not the +$1,000 run,
        # which produced a marginal rate of about -1,237%.
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(
                    age=40, self_employment_income=90_000, is_tax_unit_head=True
                )
            ],
        )
        result = HouseholdCalculator().calculate(household)
        assert 0 < result.marginal_tax_rate < 1

    def test_marginal_rate_matches_net_income_change(self):
        calc = HouseholdCalculator()
        household, _ = _ohio_single_parent()
        raised = household.model_copy(
            update={
                "people": [
                    household.people[0].model_copy(
                        update={
                            "employment_income": household.people[0].employment_income
                            + 1_000
                        }
                    ),
                    *household.people[1:],
                ]
            }
        )
        base = calc.calculate(household)
        after_raise = calc.calculate(raised)
        assert base.marginal_tax_rate == pytest.approx(
            1 - (after_raise.net_income - base.net_income) / 1_000, abs=1e-6
        )

    def test_marginal_rate_matches_policyengine_net_income_change(self):
        # Compared against two fresh PolicyEngine simulations rather than the
        # PolicyEngine-US ``marginal_tax_rate`` variable: observed on
        # policyengine-us 2.15.16, that variable returned -4.70 for this
        # household because its branch found $7,475 of Ohio TANF that a fresh
        # simulation at the same $29,000 of wages did not. On 2.239.25 the two
        # agree, at 52.7%. Both sides leave out health coverage, the premium tax
        # credit among it, as Eggnest's net income does.
        household, situation = _ohio_single_parent()
        year = household.year
        raised = copy.deepcopy(situation)
        raised["people"]["parent"]["employment_income"] = {year: 29_000}
        pe_rate = (
            1
            - (
                _expected_net_income(_reference(raised, year))
                - _expected_net_income(_reference(situation, year))
            )
            / 1_000
        )

        result = HouseholdCalculator().calculate(household)

        assert result.marginal_tax_rate == pytest.approx(pe_rate, abs=2e-3)
        # The Ohio parent loses about half of a raise to phase-outs and tax.
        assert 0.3 < result.marginal_tax_rate < 0.8


def _medicare_couple_or_single(
    state: str, wages: float, spouse: bool = False
) -> HouseholdInput:
    """A 70-year-old earner in 2025, alone or with a spouse aged 70."""
    people = [PersonInput(age=70, employment_income=wages, is_tax_unit_head=True)]
    if spouse:
        people.append(PersonInput(age=70, is_tax_unit_spouse=True))
    return HouseholdInput(state=state, year=2025, people=people)


class TestPastMedicareIncome:
    """A raise can't change the past income that sets the Medicare premium.

    PolicyEngine-US puts someone with $120,246 of wages in 2025 $439 under
    Medicare's first income line, and $1,000 more would put them over it. The
    premium would rise from $2,220 to $3,108 a year, which Wisconsin deducts.

    Wisconsin's 2025 amounts, as PolicyEngine-US holds them. Tax for a single
    filer is 3.5% to $14,680, 4.4% to $50,480 and 5.3% above, and for a couple
    3.5% to $19,580, 4.4% to $67,300 and 5.3% above. A single filer's standard
    deduction is $13,560 less 12% of income over $19,550, at the middle of a
    $500 band of income. A couple's is zero at these incomes. Each person aged
    65 or older has $950 of exemptions.

    Single, $120,246: income is 120,246 - 2,220 = 118,026, so the deduction is
    13,560 - 12% x (118,250 - 19,550) = 1,716. Tax on 118,026 - 1,716 - 950 =
    115,360 is 513.80 + 1,575.20 + 3,438.64 = 5,527.64. With $1,000 more, the
    deduction is 1,596, and tax on 116,480 is 513.80 + 1,575.20 + 3,498.00 =
    5,587.00.

    Couple, $240,900: tax on 240,900 - 4,440 - 1,900 = 234,560 is 685.30 +
    2,099.68 + 8,864.78 = 11,649.76. With $1,000 more it is 53.00 higher.
    """

    # Of $1,000 more wages, federal income tax takes 22%, on $1,060 because the
    # deduction for people 65 and older shrinks by 6% of the raise, and payroll
    # tax takes 7.65%. Wisconsin takes 5,587.00 - 5,527.64 = 59.36.
    SINGLE_RATE = 0.22 * 1.06 + 0.0765 + 0.05936

    # The couple's two federal deductions shrink by 6% each, and the earner is
    # past the Social Security wage base, so only Medicare's 1.45% applies.
    COUPLE_RATE = 0.22 * 1.12 + 0.0145 + 0.053

    def test_single_in_wisconsin(self):
        result = HouseholdCalculator().calculate(
            _medicare_couple_or_single("WI", 120_246)
        )
        assert result.state_income_tax == pytest.approx(5_527.64, abs=0.01)
        assert result.marginal_tax_rate == pytest.approx(self.SINGLE_RATE, abs=1e-4)
        assert round(result.marginal_tax_rate, 4) == 0.3691

    def test_couple_in_wisconsin(self):
        result = HouseholdCalculator().calculate(
            _medicare_couple_or_single("WI", 240_900, spouse=True)
        )
        assert result.state_income_tax == pytest.approx(11_649.76, abs=0.01)
        assert result.marginal_tax_rate == pytest.approx(self.COUPLE_RATE, abs=1e-4)

    def test_grid_has_one_rate_across_the_line(self):
        # Each $1,000 covers two $500 bands, so each step's tax is the same.
        grid = compare_earnings_grid(
            EarningsGridInput(
                base_input=_medicare_couple_or_single("WI", 120_246),
                income_min=119_246,
                income_max=122_246,
                step=1_000,
            )
        )
        rates = [row.effective_marginal_rate for row in grid.rows[1:]]
        assert rates == pytest.approx([self.SINGLE_RATE] * 3, abs=1e-4)

    def test_grid_holds_the_entered_households_past_income(self):
        # Entered at $130,000, the past income is over the line, so the premium
        # is $3,108 at every row. At $120,246 income is then 117,138, the
        # deduction 1,836 and taxable income 114,352, which is 1,008 less than
        # with the $2,220 premium: 53.42 less tax.
        def taxes(entered: float) -> float:
            grid = compare_earnings_grid(
                EarningsGridInput(
                    base_input=_medicare_couple_or_single("WI", entered),
                    income_min=120_246,
                    income_max=121_246,
                    step=1_000,
                )
            )
            return grid.rows[0].total_taxes

        assert taxes(120_246) - taxes(130_000) == pytest.approx(53.42, abs=0.02)

    def test_a_raise_as_a_life_event(self):
        comparison = HouseholdCalculator().compare(
            _medicare_couple_or_single("WI", 120_246),
            _medicare_couple_or_single("WI", 121_246),
            "Getting a raise",
        )
        after = comparison.after_result
        assert after.state_income_tax == pytest.approx(5_587.00, abs=0.01)
        assert comparison.net_income_change == pytest.approx(
            1_000 * (1 - self.SINGLE_RATE), abs=0.1
        )
        # The next $1,000 costs the same: the past income is still held.
        assert after.marginal_tax_rate == pytest.approx(self.SINGLE_RATE, abs=1e-4)

    def test_a_birthday_keeps_the_past_income(self):
        older = _medicare_couple_or_single("WI", 121_246)
        older.people[0] = older.people[0].model_copy(update={"age": 71})
        comparison = HouseholdCalculator().compare(
            _medicare_couple_or_single("WI", 120_246), older, "Birthday and raise"
        )
        # As for the raise alone. Estimated afresh, it would be 5,533.58.
        assert comparison.after_result.state_income_tax == pytest.approx(
            5_587.00, abs=0.01
        )

    def test_which_comparisons_share_a_past_income(self):
        single = _medicare_couple_or_single("WI", 120_246)
        couple = _medicare_couple_or_single("WI", 120_246, spouse=True)
        child = single.model_copy(
            update={"people": [PersonInput(age=10), *single.people]}
        )
        assert _same_filers(single, _medicare_couple_or_single("MO", 0))
        assert _same_filers(single, child)
        assert _same_filers(
            couple, couple.model_copy(update={"people": couple.people[::-1]})
        )

        def married(head_age: int, spouse_age: int) -> HouseholdInput:
            ages = zip(couple.people, (head_age, spouse_age), strict=True)
            people = [person.model_copy(update={"age": age}) for person, age in ages]
            return couple.model_copy(update={"people": people})

        # The spouse becomes the head.
        assert _same_filers(married(70, 60), married(60, 70))
        assert not _same_filers(married(70, 60), married(70, 70))

        def aged(age: int) -> HouseholdInput:
            person = single.people[0].model_copy(update={"age": age})
            return single.model_copy(update={"people": [person]})

        assert _same_filers(aged(70), aged(71))
        assert not _same_filers(aged(70), aged(72))
        assert not _same_filers(single, couple)
        assert not _same_filers(single, single.model_copy(update={"year": 2026}))


# --- Property-based tests --------------------------------------------------
# Profiles are registered in conftest.py.

# The determinism and comparison properties each run four simulations per
# example, so they get a quarter of the example budget.
light = settings(max_examples=max(5, settings.default.max_examples // 4))


def _money(high: int) -> st.SearchStrategy[float]:
    """Mostly zero or low amounts, where benefits and credits phase in and out.

    Some amounts carry cents.
    """
    return st.one_of(
        st.just(0.0),
        st.integers(0, 40_000).map(float),
        st.integers(0, high).map(float),
        st.integers(0, high * 100).map(lambda cents: cents / 100),
    )


@st.composite
def _adult(draw, role: str) -> PersonInput:
    age = draw(st.integers(18, 90))
    return PersonInput(
        age=age,
        employment_income=draw(_money(250_000)),
        self_employment_income=draw(st.one_of(st.just(0.0), _money(100_000))),
        social_security=draw(_money(45_000)) if age >= 62 else 0.0,
        pension_income=draw(st.one_of(st.just(0.0), _money(60_000))),
        investment_income=draw(st.one_of(st.just(0.0), _money(50_000))),
        capital_gains=draw(st.one_of(st.just(0.0), _money(50_000))),
        **{role: True},
    )


@st.composite
def _child(draw) -> PersonInput:
    # Under 19 and not head or spouse, so PersonInput makes them a dependent.
    age = draw(st.integers(0, 18))
    wages = draw(st.one_of(st.just(0.0), _money(15_000))) if age >= 14 else 0.0
    return PersonInput(age=age, employment_income=wages)


@st.composite
def households(draw) -> HouseholdInput:
    people = [draw(_adult("is_tax_unit_head"))]
    married = draw(st.booleans())
    if married:
        people.append(draw(_adult("is_tax_unit_spouse")))
    children = draw(st.lists(_child(), max_size=3))
    people.extend(children)
    # Filing status: inferred, or an explicit one consistent with the household.
    # An explicit "single" with children is not offered: HouseholdInput treats
    # "single" as unset and infers head of household.
    if married:
        statuses = ["married_filing_jointly", "married_filing_separately"]
    elif children:
        statuses = ["head_of_household"]
    else:
        statuses = ["single"]
    filing_status = draw(st.one_of(st.none(), st.sampled_from(statuses)))
    return HouseholdInput(
        state=draw(st.sampled_from(sorted(STATE_FIPS))),
        year=draw(st.integers(2020, 2035)),
        people=draw(st.permutations(people)),
        **({"filing_status": filing_status} if filing_status else {}),
    )


class TestNetIncomeProperties:
    """For any household, Eggnest's rows reconcile with PolicyEngine-US."""

    # Pinned cases the random draws are not guaranteed to reach.
    @example(
        # Alaska: the Permanent Fund Dividend is market income PolicyEngine
        # adds on its own (the first counterexample Hypothesis found).
        household=HouseholdInput(
            state="AK", year=2024, people=[PersonInput(age=18, is_tax_unit_head=True)]
        )
    )
    @example(
        # California wages: state payroll tax (SDI) and state use tax.
        household=HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=35, employment_income=75_000, is_tax_unit_head=True)
            ],
        )
    )
    @example(
        # Low-income California parent: state refundable credits (CalEITC,
        # Young Child Tax Credit).
        household=HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=30, employment_income=12_000, is_tax_unit_head=True),
                PersonInput(age=3),
            ],
        )
    )
    @example(
        # Retiree living on Social Security: SSI and nutrition benefits.
        household=HouseholdInput(
            state="NY",
            year=2025,
            people=[PersonInput(age=70, social_security=9_000, is_tax_unit_head=True)],
        )
    )
    @example(
        # No income at all.
        household=HouseholdInput(
            state="TX", year=2026, people=[PersonInput(age=40, is_tax_unit_head=True)]
        )
    )
    @given(household=households())
    def test_net_income_equals_policyengine_net_income(self, household):
        calc = HouseholdCalculator()
        result = calc.calculate(household)
        ref = _reference(calc._build_situation(household), household.year)

        assert_net_income_identity(household, result, ref)

    @given(household=households())
    def test_taxes_and_benefit_rows_are_non_negative(self, household):
        result = HouseholdCalculator().calculate(household)

        assert result.federal_income_tax >= -DOLLAR
        assert result.state_income_tax >= -DOLLAR
        assert result.payroll_tax >= -DOLLAR
        assert result.refundable_tax_credits >= -DOLLAR
        assert all(value > 0 for value in result.benefits.values())

    @light
    @given(household=households())
    def test_calculation_is_deterministic(self, household):
        calc = HouseholdCalculator()
        assert calc.calculate(household) == calc.calculate(household)

    @light
    @given(before=households(), after=households())
    def test_comparison_changes_reconcile(self, before, after):
        comparison = HouseholdCalculator().compare(before, after)
        b, a = comparison.before_result, comparison.after_result

        assert comparison.net_income_change == pytest.approx(
            a.net_income - b.net_income, abs=1e-6
        )
        assert comparison.net_income_change == pytest.approx(
            (a.total_income - b.total_income)
            - comparison.tax_change
            + comparison.benefit_change,
            abs=1e-6,
        )


class TestAgentSurfacesAgree:
    """The earnings grid and the core envelope report what calculate() reports."""

    @light
    @example(
        # 3096.14 + 1000 is 4096.139999999999 in floating point, which the
        # grid used to turn into a second $4,096.14 row.
        household=HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=40, employment_income=3096.14, is_tax_unit_head=True)
            ],
        )
    )
    @given(household=households())
    def test_earnings_grid_step_matches_marginal_tax_rate(self, household):
        # A two-row grid from the primary earner's wages to $1,000 more
        # measures the same change in net income as the marginal tax rate.
        earner = _primary_earner_index(household)
        wages = household.people[earner].employment_income
        grid = compare_earnings_grid(
            EarningsGridInput(
                base_input=household,
                person_index=earner,
                income_min=wages,
                income_max=wages + 1_000,
                step=1_000,
            )
        )
        result = HouseholdCalculator().calculate(household)

        base_row, raised_row = grid.rows
        assert base_row.net_income == pytest.approx(result.net_income, abs=1e-6)
        assert base_row.total_taxes == pytest.approx(result.total_taxes, abs=1e-6)
        assert base_row.total_benefits == pytest.approx(result.total_benefits, abs=1e-6)
        assert base_row.benefits == pytest.approx(result.benefits, abs=1e-6)
        assert raised_row.effective_marginal_rate == pytest.approx(
            result.marginal_tax_rate, abs=1e-6
        )
        for row in grid.rows:
            assert row.net_income == pytest.approx(
                row.total_income - row.total_taxes + row.total_benefits, abs=1e-6
            )
        for key in {key for row in grid.rows for key in row.benefits}:
            assert grid.output_citations[f"benefits.{key}"]
        grid_ids = {citation.id for citation in grid.citations}
        if result.tax_breakdown["self_employment_tax"] > 0:
            assert "us:statutes/26/1401" in grid_ids
        # The grid cites the non-refundable credits its rows net out.
        assert {
            citation.id
            for key in result.non_refundable_credit_breakdown
            for citation in result.output_citations[
                f"non_refundable_credit_breakdown.{key}"
            ]
        } <= grid_ids

    @light
    @example(state="WI", spouse=False, below=500)
    @example(state="WI", spouse=True, below=1)
    @example(state="MO", spouse=False, below=500)
    @example(state="NJ", spouse=True, below=500)
    @example(state="ID", spouse=False, below=999)
    @example(state="IA", spouse=False, below=500)
    @given(
        state=st.sampled_from(["WI", "MO", "NJ", "ID", "IA"]),
        spouse=st.booleans(),
        below=st.integers(1, 999),
    )
    def test_marginal_rate_and_grid_agree_across_a_medicare_line(
        self, state, spouse, below
    ):
        # In 2025 the first line is $106,000 of 2023 income, or $212,000 for a
        # couple. PolicyEngine-US's 105,561.08 for wages of 120,246 puts those
        # at about $120,746 and $241,492 of 2025 wages, so $1,000 more from
        # just below them crosses the line.
        line = 241_492 if spouse else 120_746
        wages = line - below
        household = _medicare_couple_or_single(state, wages, spouse)
        situation = HouseholdCalculator()._build_situation(household)
        entered = _reference(situation, 2025, [PAST_INCOME])
        assert entered[PAST_INCOME] < line_income(spouse)
        raised_situation = copy.deepcopy(situation)
        raised_situation["people"]["person_0"]["employment_income"] = {
            2025: wages + 1_000
        }
        unheld = Simulation(situation=copy.deepcopy(raised_situation))
        assert unheld.calculate(PAST_INCOME, 2025)[0] > line_income(spouse)
        raised_situation["tax_units"]["tax_unit"][PAST_INCOME] = {
            2025: entered[PAST_INCOME]
        }
        raised = _reference(raised_situation, 2025)
        expected = (
            1 - (_expected_net_income(raised) - _expected_net_income(entered)) / 1_000
        )

        result = HouseholdCalculator().calculate(household)
        grid = compare_earnings_grid(
            EarningsGridInput(
                base_input=household,
                income_min=wages,
                income_max=wages + 1_000,
                step=1_000,
            )
        )

        assert result.marginal_tax_rate == pytest.approx(expected, abs=1e-3)
        assert grid.rows[1].effective_marginal_rate == pytest.approx(
            result.marginal_tax_rate, abs=1e-6
        )
        # No state here taxes $1,000 more wages at less than 3%.
        state_tax = "state_income_tax_before_refundable_credits"
        assert raised[state_tax] - entered[state_tax] > 30

    @light
    @given(household=households())
    def test_core_envelope_carries_the_calculator_result(self, household):
        result = HouseholdCalculator().calculate(household)
        envelope = run_us_household_resources(household)

        assert envelope.outputs[OUTPUT_KEY] == result.model_dump()
        assert envelope.citations == result.citations
