"""The one-year US drawdown calculator, run on a stand-in engine.

The stand-in applies simple piecewise-linear rules shaped like the real ones:
Social Security taxed in two tiers, two income tax brackets, an SSI-like
benefit that falls a dollar per dollar of income other than withdrawals from
the retirement accounts it counts as resources, a SNAP-like benefit with a
cliff, on request a benefit that falls in two small steps, and Medicare
surcharges that step up at income lines. Its kinks and cliffs sit where the
rules put them, so tests can check that the calculator finds them.
``test_drawdown_us_policyengine.py`` runs the real engine.

Invariants held for every input:

- Every amount of money comes in rounded to the cent, half a cent up, as the
  page's fields show it.
- Each band and the next $1,000 split into kept, tax and benefits that add
  to 1, however narrow the band. This holds by construction: kept is what
  tax and benefits leave of each dollar (drawdown_us._slice), so the check
  guards that construction and proves nothing about the rates.
- Each band's and the next $1,000's rates, times its width, give the change
  in money to spend, taxes, benefits and taxable Social Security between the
  sweep's rows at its ends, to within those rows' rounding to the cent: a
  cent for a figure rounded once at each end, 3 cents for taxes, the sum of
  three figures each rounded. This ties every band's rates to the sweep.
  Benefits move only near the stand-in's lines, so the strategy draws half
  its households from ones whose benefits change with the draw, across
  SNAP's cliff or on SSI as a taxable draw's gain lowers it
  (households_on_benefits), and two pinned households are one of each, so
  every profile checks the benefits share against the sweep. CI's profile
  runs those two and 20 drawn examples, 7 of which reach a band where
  benefits change at this writing: six distinct households, three across
  SNAP's cliff and three on SSI (none did at 9304ea1, verify4). A benefits
  share with its sign flipped fails it, pinned households or not.
- Money to spend equals income entered plus the draw, less taxes, plus
  benefits, at every point of the sweep.
- Bands tile the sweep, from nothing to its top, in order.
- The engine is asked for every draw at a whole cent, and the sweep's rows
  are the draws it was asked for, each once: no row shows a draw other than
  the one evaluated, and no two rows show one draw. Each band and the next
  $1,000 run between two rows and have width. The sweep's top, the draw plus
  $1,000, the 24ths of an interval and the draws where Medicare income
  reaches a line can each fall between cents; _evaluate rounds them first
  (the US twin of the UK's 93f5753). Tested on the stand-in with Medicare's
  five lines for one person born 1955 in Texas with no income but $0 or
  $24,000 of Social Security, drawing whole cents from a balance of whole
  cents in each source, up to the largest the inputs allow, and on a
  stand-in whose run needs a third evaluation. CI's profile runs four pinned
  households and 20 drawn ones; without the rounding, the four pinned and 6
  of the drawn (3 traditional, 2 Roth, 1 taxable, no cash) ask for a draw
  between cents at this writing, and each of these tests fails.
- Withdrawals, then a Roth conversion, count toward a required minimum, in
  whole cents, and the shortfall is what they leave. Its excise tax is 25%
  of the shortfall, except in the first year a minimum is due (age 73 in
  2026), when it is nothing.
- For any balance, withdrawals and conversion in cents, from age 73 to 120, a
  conversion is accepted exactly when the balance less it still covers the
  larger of the minimum and the other withdrawals, so whatever we accept
  leaves enough to take the minimum (round 2 A1). Wages, or a spouse more
  than 10 years younger, can lower what the law asks, but not this limit
  (round 3): the refusal says so instead.
- The chosen and no-draw outcomes are points of the sweep, and the account
  left is what the source holds for the draw, less the draw. For a
  traditional draw that is the owner's balance less their other traditional
  withdrawals and Roth conversion, which come out of the same accounts and
  together never exceed that balance (inputs where they do are refused). For
  a Roth draw it is the Roth balance plus the conversion. So a conversion
  moves money and loses none: what both accounts hold and the other
  withdrawals add up to the two starting balances (round 2 A7).
  The traditional remainder is worked in whole cents, so it is exactly the
  decimal remainder: for any balance, withdrawals and conversion in cents,
  withdrawals and a conversion up to the balance are accepted, a cent more
  is refused, a draw of all that is left is accepted (so is the figure the
  page clamps a larger draw to, and the float the page sent before) and a
  cent more is refused (indep-24 #5).
- Every marker lies inside the sweep.
- Each Medicare marker sits where Medicare income reaches its line and
  carries that line's step alone, so the steps add up to the surcharge at the
  top of the sweep (tested on a stand-in with Medicare's five lines).
- The year of Medicare's own figures is the last year every threshold and
  amount in PolicyEngine-US's IRMAA files holds, the all-zero first bracket
  left out and dates read as text (tested on a small file, two copies that
  stop a year early, one whose zero bracket stops in 2015 and one with a
  0000-01-01 key). Until it reaches the premium year, the Medicare caveat
  and the envelope's medicare_lines_and_amounts assumption call the lines
  and amounts PolicyEngine-US's projections; from then on both name
  Medicare's figures for the premium year.
- The same inputs give the same result.
- In each of the 50 states and DC, a household with a pension or a
  traditional withdrawal is told when nobody has checked its state's pension
  rules, unless the state has no income tax (round 2 A2).
- A California household with a traditional or Roth balance, and only such a
  California household, gets a coverage note on Medicaid and the Medicare
  Savings Program, and every household in a state past the federal Medicare
  Savings Program limits one on that program; each note's caveat is in the
  caveats once, and no such caveat appears without its note (indep-24 #1, #3;
  checked on 360 households, every mix of no balance, a cent and a real one
  in each account for one person or a couple, in three states with notes and
  one without).
- Each person's ssi_countable_resources is their own savings (own_savings):
  their traditional and Roth balances, plus the household's cash and
  investments for the first person, summed to exactly the decimal total of
  those cents (with, as an explicit example, four accounts that float
  addition put a fraction of a cent over $2,000; review-w W1).

Worked cases, not properties:

- Colorado's withdrawal caveat appears where PolicyEngine-US's Old Age
  Pension can pay someone with a retirement balance in the household: own
  savings at or under $2,000 alone or $3,000 in a couple, and not a cent
  over, four accounts that add to exactly the limit included. The couple
  caveat adds the deeming sentence only where the other spouse holds a
  retirement balance. Given a result, the withdrawal caveat also needs the
  state benefits that hold the pension to pay at the chosen draw or with no
  draw, or someone to have other traditional withdrawals (checked on
  stand-in results whose state benefits are set by hand; review-w F1).
- South Dakota's and Wyoming's no-other-income caveat appears with interest
  or dividends when, in South Dakota, nobody has Social Security, a pension
  or wages, and in Wyoming someone has none; given a result, only where SSI
  pays at the chosen draw or with none.

For the grid's test for intervals that may hold a jump (cliff_intervals), on
a continuous piecewise-linear series on an even grid, moving at most a dollar
per dollar, with kinks four or more intervals apart and away from the ends:

- Changes of rate alone are never flagged.
- A jump of $30 or more is flagged when no kink sits in its interval or the
  ones either side, and so are two side by side of $60 or more.

For a whole run, on a stand-in whose benefit is such a series in the draw
(the sweep steps $250 to $40,000 and $1,000 above), with kinks four or more
grid intervals apart:

- Changes of rate alone give no jump band. Each change of 5 cents a dollar
  or more lands on a band edge within $1 plus 25 cents divided by the change
  ($1.63 for 40 cents, $6 for 5 cents), and the band's line, run from the
  sweep's row at the band's start at the band's rate, misses the series at
  the change by under the change times $1, plus 25 cents: under $1 for a
  change of up to 75 cents a dollar. An edge goes to an evaluated draw up to
  $1 from where the lines on either side cross, which takes the line up to
  the change times $1 off the series, and a change too small for the bands
  to notice can tilt one of those lines, which moves the crossing; a change
  over 75 cents can leave the line more than $1 off ($1.48 at $1.87).
- A jump of $30 or more gets the one jump band, holding it and no wider than
  1/24 of its grid interval, wherever it sits; within 1/12 of an interval of
  a kink it must exceed $25 plus the kink's change of rate times 1/24 of the
  interval. A smaller one there may be missed or have its band put on the
  neighbouring 24th; no jump band lies further from a jump.
- Worked cases from the review: a kink keeps its own edge beside a jump or a
  change of coverage in its interval or the next, kinks a $50,000 grid can't
  separate get their own edges, and a cliff where a phase-out ends is found.
"""

from __future__ import annotations

import itertools
import sys
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from eggnest.citations import citations_for_keys
from eggnest.constants import STATE_FIPS
from eggnest.core.us_drawdown_year import (
    ENGINE_ID,
    INCOME_TAX_STATES,
    OUTPUT_KEY,
    build_us_drawdown_year_result,
    build_us_drawdown_year_scenario,
    caveats_for,
    extract_us_drawdown_year_result,
)
from eggnest.drawdown_us import (
    CALIFORNIA_RETIREMENT_CAVEAT,
    CALIFORNIA_SNAP_SENTENCE,
    MSP_LIMITS,
    NEXT_DRAW_STEP,
    _band_series,
    _Evaluated,
    cash_income,
    cliff_intervals,
    coverage_notes,
    msp_limits_caveat,
    run_us_drawdown_year,
    sweep_draws,
    taxable_draw,
)
from eggnest.models_us_drawdown import (
    USDrawdownPerson,
    USDrawdownYearInput,
    USMedicareSurcharge,
    USRequiredMinimum,
    source_balance,
)
from eggnest.money import cents
from eggnest.programs import list_programs
from eggnest.us_year_engine import (
    USYearArrays,
    build_situation,
    entered_market_income,
    latest_year_in_every_file,
    own_savings,
    rule_changes,
)

# Stand-in rules, single filer; a joint return doubles each line.
SS_FIRST_TIER = 25_000.0
SS_SECOND_TIER = 34_000.0
STANDARD_DEDUCTION = 18_000.0
BRACKET_TOP = 40_000.0
LOW_RATE = 0.10
HIGH_RATE = 0.22
STATE_RATE = 0.04
STATE_ALLOWANCE = 20_000.0
SSI_MAX = 11_928.0
SSI_DISREGARD = 240.0
SSI_RESOURCE_LIMIT = 2_000.0
SNAP_AMOUNT = 288.0
SNAP_LIMIT = 30_000.0
MEDICAID_LIMIT = 12_000.0
# Two steps smaller than the $287.50 a phase-out could take across a $250
# interval; with $24,000 of Social Security they sit in neighbouring
# intervals, at draws of $9,100 and $9,400.
FOOD_FIRST_STEP, FOOD_FIRST_LIMIT = 216.0, 33_100.0
FOOD_LAST_STEP, FOOD_LAST_LIMIT = 75.0, 33_400.0
MEDICARE_LINES = (109_001.0, 137_001.0)
PART_B_STEPS = (81.2 * 12, (202.9 - 81.2) * 12)
PART_D_STEPS = (14.5 * 12, (37.5 - 14.5) * 12)


class StandInEngine:
    """Piecewise-linear stand-ins for the taxes and benefits PolicyEngine-US runs."""

    name = "stand-in"

    def __init__(self, food_steps: bool = False) -> None:
        self.calls: list[np.ndarray] = []
        self.food_steps = food_steps

    def label(self) -> str:
        return "stand-in 1"

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        draws = np.asarray(draws, dtype=float)
        self.calls.append(draws)
        scale = 2.0 if inputs.spouse is not None else 1.0
        people = [person for _, person in inputs.people]
        social_security = sum(p.social_security for p in people)
        ordinary = (
            sum(
                p.pension_income
                + p.government_pension_income
                + p.earnings
                + p.other_traditional_withdrawals
                + p.roth_conversion
                for p in people
            )
            + inputs.taxable_interest
            + inputs.dividends
            + taxable_draw(inputs, draws)
        )
        provisional = ordinary + inputs.tax_exempt_interest + 0.5 * social_security
        taxable_ss = np.minimum(
            0.5 * np.maximum(provisional - scale * SS_FIRST_TIER, 0.0)
            + 0.35 * np.maximum(provisional - scale * SS_SECOND_TIER, 0.0),
            0.85 * social_security,
        )
        agi = ordinary + taxable_ss
        taxable_income = np.maximum(agi - scale * STANDARD_DEDUCTION, 0.0)
        federal = LOW_RATE * taxable_income + (HIGH_RATE - LOW_RATE) * np.maximum(
            taxable_income - scale * BRACKET_TOP, 0.0
        )
        state = STATE_RATE * np.maximum(agi - scale * STATE_ALLOWANCE, 0.0)

        unearned = ordinary + social_security
        if inputs.draw_source == "roth":
            unearned = unearned + draws
        # SSI counts retirement balances as resources, so withdrawals from
        # them are not its income; SNAP and Medicaid here count them.
        withdrawals = sum(p.other_traditional_withdrawals for p in people) + (
            draws if inputs.draw_source in ("traditional", "roth") else 0.0
        )
        ssi_unearned = unearned - withdrawals
        resources = (
            inputs.cash_savings
            + inputs.taxable_balance
            + sum(p.traditional_balance + p.roth_balance for p in people)
        )
        ssi = (
            np.maximum(
                SSI_MAX * scale - np.maximum(ssi_unearned - SSI_DISREGARD, 0.0), 0.0
            )
            if resources <= SSI_RESOURCE_LIMIT * scale
            else np.zeros(len(draws))
        )
        snap = np.where(unearned < SNAP_LIMIT * scale, SNAP_AMOUNT, 0.0)
        programs = {"ssi": ssi, "snap": snap}
        if self.food_steps:
            programs["food"] = np.where(
                unearned < FOOD_FIRST_LIMIT * scale, FOOD_FIRST_STEP, 0.0
            ) + np.where(unearned < FOOD_LAST_LIMIT * scale, FOOD_LAST_STEP, 0.0)
        benefits = sum(programs.values(), np.zeros(len(draws)))
        programs = {k: v for k, v in programs.items() if np.any(v > 0.005)}
        medicare_income = agi + inputs.tax_exempt_interest
        surcharge = np.zeros(len(draws))
        for line, part_b, part_d in zip(
            MEDICARE_LINES, PART_B_STEPS, PART_D_STEPS, strict=True
        ):
            surcharge += np.where(
                medicare_income >= line * scale, (part_b + part_d) * len(people), 0.0
            )
        return USYearArrays(
            federal_income_tax=federal,
            state_income_tax=state,
            other_taxes=np.zeros(len(draws)),
            benefits=benefits,
            programs=programs,
            taxable_social_security=taxable_ss,
            medicare_income=medicare_income,
            later_medicare_surcharge=surcharge,
            coverage={"medicaid": unearned < MEDICAID_LIMIT * scale},
            people_on_medicare=len(people),
            medicare_lines=[line * scale for line in MEDICARE_LINES],
            medicare_published_year=2026,
        )


def _inputs(**overrides) -> USDrawdownYearInput:
    values = {
        "state": "TX",
        "you": {
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": 600_000.0,
        },
        "draw_amount": 40_000.0,
    }
    values.update(overrides)
    return USDrawdownYearInput.model_validate(values)


def _run(inputs: USDrawdownYearInput):
    return run_us_drawdown_year(inputs, StandInEngine())


# Each sweep figure is rounded to the cent, so it sits within half a cent of
# the engine's figure the rates come from, and a change between two rows
# within a cent of the engine's. Taxes add three figures, each rounded. The
# float slack covers dividing a change by the width and multiplying back.
_HALF_CENT = 0.005
_FLOAT_SLACK = 1e-6


def _tax_of(row) -> float:
    return row.federal_income_tax + row.state_income_tax + row.other_taxes


def _assert_rates_match_the_sweep(result) -> None:
    """Each band's and the next $1,000's rates, times its width, give the
    change between the sweep's rows at its ends, to within those rows'
    rounding to the cent."""
    rows = {row.draw: row for row in result.sweep}
    slices = [*result.bands, *([result.next_1000] if result.next_1000 else [])]
    for piece in slices:
        low, high = rows[piece.draw_from], rows[piece.draw_to]
        width = piece.draw_to - piece.draw_from
        for rate, change, figures in (
            (piece.kept, high.money_to_spend - low.money_to_spend, 1),
            (piece.to_tax, _tax_of(high) - _tax_of(low), 3),
            (piece.to_benefits, low.benefits - high.benefits, 1),
            (
                piece.social_security_taxed,
                high.taxable_social_security - low.taxable_social_security,
                1,
            ),
        ):
            allowed = 2 * figures * _HALF_CENT + _FLOAT_SLACK
            assert abs(rate * width - change) <= allowed, (piece, rate, change)


def _assert_invariants(inputs: USDrawdownYearInput, result) -> None:
    sweep = result.sweep
    draws = [point.draw for point in sweep]
    assert draws == sorted(set(draws))
    assert draws[0] == 0.0
    assert draws[-1] <= source_balance(inputs) + 0.005
    cash = cash_income(inputs)
    programs = sweep[0].benefits_by_program.keys()
    for point in sweep:
        taxes = point.federal_income_tax + point.state_income_tax + point.other_taxes
        assert point.money_to_spend == pytest.approx(
            cash + point.draw - taxes + point.benefits, abs=0.02
        )
        # Every outcome lists the same programs, and they make up the benefits.
        assert point.benefits_by_program.keys() == programs
        assert sum(point.benefits_by_program.values()) == pytest.approx(
            point.benefits, abs=0.005 * (len(programs) + 1)
        )
    for minimum in result.required_minimums:
        draws_here = (
            inputs.draw_source == "traditional" and inputs.draw_owner == minimum.person
        )
        taken = Decimal(repr(minimum.other_withdrawals)) + (
            Decimal(repr(inputs.draw_amount)) if draws_here else 0
        )
        assert minimum.withdrawn == float(taken)
        outstanding = max(Decimal(repr(minimum.amount)) - taken, Decimal(0))
        converted = Decimal(repr(inputs.person(minimum.person).roth_conversion))
        assert minimum.roth_conversion == float(converted)
        assert minimum.conversion_as_minimum == float(min(converted, outstanding))
        assert minimum.shortfall == float(outstanding - min(converted, outstanding))
        # No excise tax attaches to a shortfall in the first year, when the
        # minimum can wait until April 1 of the next year.
        rate = 0.0 if minimum.first_year else minimum.excise_tax_rate
        assert minimum.excise_tax_on_shortfall == pytest.approx(
            rate * minimum.shortfall, abs=0.0051
        )
        assert minimum.first_year == (minimum.age == 73)
    if draws[-1] == 0.0:
        assert result.bands == [] and result.next_1000 is None
        return
    slices = [*result.bands, *([result.next_1000] if result.next_1000 else [])]
    for piece in slices:
        assert piece.kept + piece.to_tax + piece.to_benefits == pytest.approx(
            1.0, abs=1e-9
        )
        assert piece.draw_to > piece.draw_from
    _assert_rates_match_the_sweep(result)
    assert result.bands[0].draw_from == 0.0
    assert result.bands[-1].draw_to == pytest.approx(draws[-1], abs=0.005)
    for left, right in zip(result.bands, result.bands[1:], strict=False):
        assert left.draw_to == right.draw_from
    assert result.at_chosen_draw.draw == pytest.approx(inputs.draw_amount, abs=0.005)
    assert result.at_chosen_draw in sweep
    assert result.with_no_draw.draw == 0.0
    assert result.with_no_draw == sweep[0]
    assert result.money_to_spend == result.at_chosen_draw.money_to_spend
    assert result.account_left == pytest.approx(
        source_balance(inputs) - inputs.draw_amount, abs=0.005
    )
    if inputs.draw_source == "traditional":
        owner = inputs.person(inputs.draw_owner)
        # Exactly the decimal remainder, to the cent (indep-24 #5).
        left = (
            Decimal(repr(owner.traditional_balance))
            - Decimal(repr(owner.other_traditional_withdrawals))
            - Decimal(repr(owner.roth_conversion))
        )
        assert source_balance(inputs) == float(max(left, Decimal(0)))
    if inputs.draw_source == "roth":
        owner = inputs.person(inputs.draw_owner)
        assert source_balance(inputs) == float(
            Decimal(repr(owner.roth_balance)) + Decimal(repr(owner.roth_conversion))
        )
    for marker in result.markers:
        assert 0.0 <= marker.draw <= draws[-1] + 0.005


@st.composite
def people(draw):
    person = draw(
        st.fixed_dictionaries(
            {
                "birth_year": st.integers(1930, 1961),
                "social_security": st.floats(0, 60_000),
                "pension_income": st.floats(0, 40_000),
                "earnings": st.sampled_from([0.0, 15_000.0]),
                "roth_balance": st.floats(0, 500_000),
                "other_traditional_withdrawals": st.sampled_from([0.0, 5_000.0]),
                "other_withdrawals_account": st.sampled_from(["ira", "workplace_plan"]),
                "roth_conversion": st.sampled_from([0.0, 20_000.0]),
            }
        )
    )
    # Withdrawals and conversions come out of the traditional balance, so it
    # holds at least what they take, and $3,000 more after a conversion: the
    # minimum on $23,000 at 96, the oldest age drawn, is $2,738.
    taken = person["other_traditional_withdrawals"] + person["roth_conversion"]
    if person["roth_conversion"]:
        taken += 3_000.0
    person["traditional_balance"] = taken + draw(st.floats(0, 2_000_000))
    return person


def _person(**ranges):
    return st.fixed_dictionaries(
        {
            "birth_year": st.integers(1930, 1961),
            "other_withdrawals_account": st.sampled_from(["ira", "workplace_plan"]),
            **{field: st.floats(low, high) for field, (low, high) in ranges.items()},
        }
    )


@st.composite
def households_on_benefits(draw, joint: bool) -> dict:
    """Households whose benefits on the stand-in change with the draw.

    Across SNAP's cliff: income under its line ($30,000 of unearned income,
    $60,000 for a couple) and $60,000 or more in each traditional and Roth
    account, so a traditional or Roth draw carries that income past the
    line within the sweep. On SSI: income under its $11,928 a year ($23,856
    for a couple) plus its $240 disregard, with Social Security of $240 or
    more, which uses up the disregard; $400 or less in each account, under
    its $2,000 limit on resources ($4,000 for a couple); and a taxable draw
    with a gain, which SSI counts as income, so it falls by the gain on each
    dollar drawn until it runs out."""
    if draw(st.booleans()):
        person = _person(
            social_security=(0, 20_000),
            pension_income=(0, 5_000),
            traditional_balance=(60_000, 200_000),
            roth_balance=(60_000, 200_000),
        )
        return {
            "you": draw(person),
            "spouse": draw(person) if joint else None,
            "taxable_interest": draw(st.floats(0, 1_000)),
            "dividends": draw(st.floats(0, 1_000)),
            "draw_source": draw(st.sampled_from(["traditional", "roth"])),
        }
    person = _person(
        social_security=(240, 10_000),
        pension_income=(0, 1_000),
        traditional_balance=(0, 400),
        roth_balance=(0, 400),
    )
    return {
        "you": draw(person),
        "spouse": draw(person) if joint else None,
        "taxable_interest": draw(st.floats(0, 500)),
        "dividends": draw(st.floats(0, 500)),
        "taxable_balance": draw(st.floats(100, 400)),
        "taxable_gain_share": draw(st.floats(0.1, 1)),
        "cash_savings": draw(st.floats(0, 400)),
        "draw_source": "taxable",
    }


@st.composite
def households(draw):
    joint = draw(st.booleans())
    values = {
        "state": draw(st.sampled_from(["TX", "CA", "NY", "WI", "DC"])),
        "filing_status": "married_filing_jointly" if joint else "single",
        "you": draw(people()),
        "spouse": draw(people()) if joint else None,
        "taxable_interest": draw(st.floats(0, 10_000)),
        "tax_exempt_interest": draw(st.floats(0, 10_000)),
        "dividends": draw(st.floats(0, 20_000)),
        "taxable_balance": draw(st.floats(0, 1_000_000)),
        "taxable_gain_share": draw(st.floats(0, 1)),
        "cash_savings": draw(st.floats(0, 100_000)),
        "draw_source": draw(
            st.sampled_from(["traditional", "roth", "taxable", "cash"])
        ),
        "draw_owner": draw(st.sampled_from(["you", "spouse"])) if joint else "you",
        "draw_account": draw(st.sampled_from(["ira", "workplace_plan"])),
    }
    # Few of these get any benefit on the stand-in, so half the households
    # are ones whose benefits change with the draw.
    if draw(st.booleans()):
        values = {
            **values,
            "tax_exempt_interest": 0.0,
            "taxable_balance": 0.0,
            "cash_savings": 0.0,
            **draw(households_on_benefits(joint)),
        }
    inputs = USDrawdownYearInput.model_validate({**values, "draw_amount": 0.0})
    share = draw(st.floats(0, 1))
    return USDrawdownYearInput.model_validate(
        # Whole cents, rounded down so the draw stays within the balance.
        {**values, "draw_amount": np.floor(share * source_balance(inputs) * 100) / 100}
    )


# SNAP's cliff, at a draw of $18,000, which the bands hold in a jump band.
_ON_SNAPS_CLIFF = {
    "you": {
        "birth_year": 1955,
        "social_security": 12_000.0,
        "traditional_balance": 100_000.0,
    },
    "draw_amount": 20_000.0,
}
# SSI falls by the half of each dollar drawn that is gain, all the way up.
_ON_SSI = {
    "you": {"birth_year": 1955, "social_security": 6_000.0},
    "taxable_balance": 400.0,
    "taxable_gain_share": 0.5,
    "draw_source": "taxable",
    "draw_amount": 200.0,
}


@example(_inputs(**_ON_SNAPS_CLIFF))
@example(_inputs(**_ON_SSI))
@given(households())
def test_invariants_hold_for_any_household(inputs):
    _assert_invariants(inputs, _run(inputs))


def test_the_rate_check_fails_a_band_with_a_sign_or_index_error():
    """P2-1: since kept became what tax and benefits leave of each dollar,
    a band's shares add to 1 whatever its rates, so that check can't fail.
    Rates read with the wrong sign, or from the wrong rows, still add to 1
    and passed; the check against the sweep's rows now fails them."""
    inputs = _inputs()
    result = _run(inputs)
    _assert_invariants(inputs, result)
    bands = result.bands
    k = next(
        k
        for k, band in enumerate(bands[:-1])
        if not band.jump and band.to_tax * (band.draw_to - band.draw_from) > 100.0
    )

    def with_band(band) -> object:
        changed = [*bands[:k], band, *bands[k + 1 :]]
        return result.model_copy(update={"bands": changed})

    band = bands[k]
    flipped = band.model_copy(
        update={"to_tax": -band.to_tax, "kept": 1.0 + band.to_tax - band.to_benefits}
    )
    after = bands[k + 1]
    shifted = band.model_copy(
        update={
            name: getattr(after, name)
            for name in ("kept", "to_tax", "to_benefits", "social_security_taxed")
        }
    )
    for wrong in (flipped, shifted):
        assert wrong.kept + wrong.to_tax + wrong.to_benefits == pytest.approx(1.0)
        with pytest.raises(AssertionError):
            _assert_invariants(inputs, with_band(wrong))


@given(households(), st.floats(0, 1))
def test_each_traditional_withdrawal_reaches_its_account_kind(inputs, share):
    """Every traditional dollar reaches PolicyEngine-US once, as an IRA
    distribution or a workplace plan (401(k)) distribution by the kind of
    account it comes from; nothing else does."""
    draw = round(share * source_balance(inputs), 2)
    situation = build_situation(inputs, np.array([draw]))
    year = str(inputs.tax_year)
    for who, person in inputs.people:
        values = situation["people"][f"{who}_0"]
        expected = {"ira": 0.0, "workplace_plan": 0.0}
        expected[
            person.other_withdrawals_account
        ] += person.other_traditional_withdrawals
        if inputs.draw_source == "traditional" and inputs.draw_owner == who:
            expected[inputs.draw_account] += draw
        assert values["taxable_ira_distributions"][year] == pytest.approx(
            expected["ira"]
        )
        assert values["taxable_401k_distributions"][year] == pytest.approx(
            expected["workplace_plan"]
        )


_HOUSEHOLD_INCOME = {
    "taxable_interest_income": "taxable_interest",
    "tax_exempt_interest_income": "tax_exempt_interest",
    "qualified_dividend_income": "dividends",
}


@given(households(), st.floats(0, 1))
def test_a_couple_splits_household_income_evenly(inputs, share):
    """Interest, dividends and the gain on investments sold belong to the
    couple, as from jointly held accounts: each spouse gets half, so each
    spouse's own state exclusions apply. A single filer gets all of it."""
    draw = round(share * source_balance(inputs), 2)
    situation = build_situation(inputs, np.array([draw]))
    year = str(inputs.tax_year)
    people = [situation["people"][f"{who}_0"] for who, _ in inputs.people]
    gain = draw * inputs.taxable_gain_share if inputs.draw_source == "taxable" else 0.0
    totals = {
        **{
            variable: getattr(inputs, field)
            for variable, field in _HOUSEHOLD_INCOME.items()
        },
        "long_term_capital_gains": gain,
    }
    for variable, total in totals.items():
        for person in people:
            assert person[variable][year] == pytest.approx(total / len(people))


def test_a_workplace_plan_draw_reaches_taxable_401k_distributions():
    inputs = _inputs(
        you={
            "birth_year": 1956,
            "social_security": 24_000.0,
            "traditional_balance": 300_000.0,
            "other_traditional_withdrawals": 5_000.0,
        },
        draw_account="workplace_plan",
        draw_amount=20_000.0,
    )
    (person,) = build_situation(inputs, np.array([20_000.0]))["people"].values()
    assert person["taxable_401k_distributions"]["2026"] == 20_000.0
    assert person["taxable_ira_distributions"]["2026"] == 5_000.0
    assert _inputs().draw_account == "ira"


@given(households())
def test_same_inputs_give_the_same_result(inputs):
    assert _run(inputs) == _run(inputs)


def test_two_engine_runs_per_request():
    engine = StandInEngine()
    run_us_drawdown_year(_inputs(), engine)
    assert len(engine.calls) == 2


def test_band_edges_land_on_the_kinks_of_piecewise_linear_rules():
    """Single, $24,000 Social Security, drawing d from a traditional IRA.

    Provisional income is d + $12,000, so Social Security starts to be taxed
    at d = $13,000, half a dollar per dollar, and the second tier starts at
    d = $22,000. AGI is 1.5d - 6,500 in the first tier, which passes the
    $18,000 deduction at d = $16,333.33 and the state's $20,000 allowance at
    d = $17,666.67. In the second tier AGI is 1.85d - 14,200: it reaches the
    $58,000 top of the 10% bracket at d = $39,027.03, and the taxable part of
    Social Security reaches its $20,400 cap at d = $40,705.88.
    """
    result = _run(_inputs(draw_amount=40_000.0))
    edges = {band.draw_from for band in result.bands}
    kinks = (13_000.0, 16_333.33, 17_666.67, 22_000.0, 39_027.03, 40_705.88)
    for kink in kinks:
        assert min(abs(edge - kink) for edge in edges) <= 0.02, kink


def test_bands_carry_the_rates_of_the_rules():
    result = _run(_inputs(draw_amount=40_000.0))
    bands = {round(b.draw_from): b for b in result.bands}
    # Inside the first tier, before any tax: all kept, half a dollar of
    # Social Security taxed per dollar.
    first_tier = bands[13_000]
    assert first_tier.kept == pytest.approx(1.0)
    assert first_tier.social_security_taxed == pytest.approx(0.5)
    # Second tier, 10% bracket, 4% state: (0.10 + 0.04) * 1.85 per dollar.
    second_tier = bands[22_000]
    assert second_tier.to_tax == pytest.approx(0.14 * 1.85, abs=1e-6)
    assert second_tier.social_security_taxed == pytest.approx(0.85)


def test_a_benefit_cliff_is_placed_to_a_few_dollars():
    """SNAP-like benefit ends once unearned income reaches $30,000.

    With $24,000 of Social Security and no other income, that's a draw of
    $6,000, inside the fine part of the grid ($250 steps), so the second run
    places it to $250 / 24.
    """
    inputs = _inputs(
        you={
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": 600_000.0,
        },
        draw_amount=10_000.0,
    )
    result = _run(inputs)
    ends = [
        m for m in result.markers if m.kind == "benefit_ends" and m.program == "snap"
    ]
    assert len(ends) == 1
    assert 6_000.0 <= ends[0].draw <= 6_000.0 + 250.0 / 24 + 0.01
    cliff = next(b for b in result.bands if b.draw_from < 6_000.0 <= b.draw_to)
    assert cliff.draw_to - cliff.draw_from <= 250.0 / 24 + 0.01
    assert cliff.to_benefits * (cliff.draw_to - cliff.draw_from) == pytest.approx(
        SNAP_AMOUNT, abs=0.01
    )


def test_small_neighbouring_steps_are_placed_to_a_few_dollars():
    engine = StandInEngine(food_steps=True)
    result = run_us_drawdown_year(_inputs(draw_amount=20_000.0), engine)
    for at, size in ((9_100.0, FOOD_FIRST_STEP), (9_400.0, FOOD_LAST_STEP)):
        band = next(b for b in result.bands if b.draw_from < at <= b.draw_to)
        width = band.draw_to - band.draw_from
        assert width <= 250.0 / 24 + 0.01
        assert band.to_benefits * width == pytest.approx(size, abs=0.01)
    (end,) = [m for m in result.markers if m.program == "food"]
    assert 9_400.0 <= end.draw <= 9_400.0 + 250.0 / 24 + 0.01
    assert len(engine.calls) == 2


def _series(draws: np.ndarray, values: np.ndarray) -> _Evaluated:
    """A sweep in which one benefit is the whole story."""
    zeros = np.zeros(len(draws))
    return _Evaluated(
        draws=draws,
        taxable_draw=zeros,
        federal_income_tax=zeros,
        state_income_tax=zeros,
        other_taxes=zeros,
        benefits=values,
        taxable_social_security=zeros,
        medicare_income=zeros,
        later_medicare_surcharge=zeros,
        money_to_spend=zeros,
        programs={"benefit": values},
    )


@st.composite
def piecewise_linear(draw):
    """A continuous series on an even grid moving between -1 and 1 per dollar,
    with kinks at least four intervals apart and three clean intervals at
    either end."""
    count = draw(st.integers(12, 60))
    width = draw(st.floats(20, 1_000))
    rate = draw(st.floats(-1, 1))
    kinks: dict[int, tuple[float, float]] = {}
    at = draw(st.integers(3, 7))
    while at <= count - 4:
        kinks[at] = (draw(st.floats(0.01, 0.99)), draw(st.floats(-1, 1)))
        at += draw(st.integers(4, 12))
    values = [draw(st.floats(0, 10_000))]
    for i in range(count):
        share, after = kinks.get(i, (1.0, rate))
        values.append(values[-1] + width * (share * rate + (1 - share) * after))
        rate = after
    return np.arange(count + 1) * width, np.array(values), set(kinks)


def _jump(size) -> st.SearchStrategy[float]:
    return st.tuples(st.floats(size, 5_000), st.sampled_from([-1.0, 1.0])).map(
        lambda pair: pair[0] * pair[1]
    )


@given(piecewise_linear())
def test_changes_of_rate_alone_are_never_taken_for_jumps(series):
    draws, values, _ = series
    assert cliff_intervals(_series(draws, values)) == []


@given(piecewise_linear(), st.data())
def test_a_jump_is_found_however_small_beside_the_interval(series, data):
    draws, values, kinks = series
    clean = [i for i in range(1, len(draws) - 2) if not kinks & {i - 1, i, i + 1}]
    assume(clean)
    at = data.draw(st.sampled_from(clean))
    jumped = values + np.where(np.arange(len(values)) > at, data.draw(_jump(30)), 0.0)
    assert (draws[at], draws[at + 1]) in cliff_intervals(_series(draws, jumped))


@given(piecewise_linear(), st.data())
def test_neighbouring_jumps_are_both_found(series, data):
    draws, values, kinks = series
    clean = [
        i for i in range(1, len(draws) - 3) if not kinks & {i - 1, i, i + 1, i + 2}
    ]
    assume(clean)
    at = data.draw(st.sampled_from(clean))
    index = np.arange(len(values))
    jumped = (
        values
        + np.where(index > at, data.draw(_jump(60)), 0.0)
        + np.where(index > at + 1, data.draw(_jump(60)), 0.0)
    )
    found = cliff_intervals(_series(draws, jumped))
    assert (draws[at], draws[at + 1]) in found
    assert (draws[at + 1], draws[at + 2]) in found


class FunctionEngine:
    """A stand-in whose federal tax, benefits and coverage are plain functions
    of the draw, so a test can put a kink and a jump wherever it likes."""

    name = "functions"

    def __init__(self, tax=None, programs=None, coverage=None) -> None:
        self.tax = tax or (lambda d: np.zeros(len(d)))
        self.programs = programs or {}
        self.coverage = coverage or {}
        self.calls: list[np.ndarray] = []

    def label(self) -> str:
        return "functions 1"

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        draws = np.asarray(draws, dtype=float)
        self.calls.append(draws)
        zeros = np.zeros(len(draws))
        programs = {name: f(draws) for name, f in self.programs.items()}
        return USYearArrays(
            federal_income_tax=self.tax(draws),
            state_income_tax=zeros,
            other_taxes=zeros,
            benefits=sum(programs.values(), zeros),
            programs=programs,
            taxable_social_security=zeros,
            medicare_income=draws,
            later_medicare_surcharge=zeros,
            coverage={name: f(draws) for name, f in self.coverage.items()},
            people_on_medicare=1,
            medicare_lines=[],
            medicare_published_year=2026,
        )


def _function_run(engine: FunctionEngine, balance=600_000.0, draw=40_000.0):
    """A traditional draw, so the sweep steps $250 to $40,000 and $1,000 above
    for a $600,000 balance (and $50,000 for $12m)."""
    inputs = _inputs(
        you={"birth_year": 1955, "traditional_balance": balance}, draw_amount=draw
    )
    result = run_us_drawdown_year(inputs, engine)
    _assert_invariants(inputs, result)
    return result


def _edge_near(result, draw: float) -> float:
    edges = [band.draw_from for band in result.bands] + [result.bands[-1].draw_to]
    return min(edges, key=lambda edge: abs(edge - draw))


def _band_at(result, draw: float):
    return next(b for b in result.bands if b.draw_from < draw <= b.draw_to)


@pytest.mark.parametrize(
    ("kink", "coverage_ends"),
    [(30_200.0, 30_100.0), (100_700.0, 100_200.0)],
)
def test_a_change_of_coverage_leaves_the_kink_in_its_interval_on_its_edge(
    kink, coverage_ends
):
    """us-jumps-1: tax of 20% from the kink; Medicaid ends earlier in the same
    grid interval ($250 wide, then $1,000). A change of coverage moves no
    money, so the kink keeps its edge."""
    engine = FunctionEngine(
        tax=lambda d: 0.2 * np.maximum(d - kink, 0.0),
        coverage={"medicaid": lambda d: d < coverage_ends},
    )
    result = _function_run(engine)
    assert _edge_near(result, kink) == pytest.approx(kink, abs=0.01)
    assert _band_at(result, kink).to_tax == pytest.approx(0.0, abs=1e-6)
    assert _band_at(result, kink + 1.0).to_tax == pytest.approx(0.2, abs=1e-6)
    assert not any(band.jump for band in result.bands)


def test_a_jump_leaves_a_kink_in_its_interval_on_its_edge():
    """us-jumps-1 with money: a benefit of $300 ends at a draw of $100,200 and
    tax of 20% starts at $100,700, both in the grid interval from $100,000 to
    $101,000. The jump gets a band of its own and the kink keeps its edge."""
    engine = FunctionEngine(
        tax=lambda d: 0.2 * np.maximum(d - 100_700.0, 0.0),
        programs={"snap": lambda d: np.where(d < 100_200.0, 300.0, 0.0)},
    )
    result = _function_run(engine)
    assert _edge_near(result, 100_700.0) == pytest.approx(100_700.0, abs=0.01)
    (jump,) = [band for band in result.bands if band.jump]
    assert jump.draw_from < 100_200.0 <= jump.draw_to
    assert jump.draw_to - jump.draw_from <= 1_000.0 / 24 + 0.01
    assert jump.to_benefits * (jump.draw_to - jump.draw_from) == pytest.approx(300.0)


@pytest.mark.parametrize(
    ("kink", "cliff"),
    [
        (30_000.0, 30_400.0),
        (60_000.0, 61_500.0),
        (60_300.0, 61_500.0),
        (61_500.0, 60_500.0),
    ],
)
def test_a_kink_beside_a_jump_keeps_its_own_edge(kink, cliff):
    """us-jumps-7: a benefit falls half a dollar per dollar until it ends at
    the kink, and tax jumps by $200 at the cliff, in the grid interval next to
    the kink's (or the kink's own). The band before the kink loses half of
    each dollar to benefits; the one after loses nothing."""
    engine = FunctionEngine(
        tax=lambda d: np.where(d >= cliff, 200.0, 0.0),
        programs={"snap": lambda d: 0.5 * np.maximum(kink - d, 0.0)},
    )
    result = _function_run(engine)
    assert _edge_near(result, kink) == pytest.approx(kink, abs=0.01)
    assert _band_at(result, kink).to_benefits == pytest.approx(0.5, abs=1e-6)
    after = _band_at(result, kink + 1.0)
    assert after.jump or after.to_benefits == pytest.approx(0.0, abs=1e-6)
    (jump,) = [band for band in result.bands if band.jump]
    assert jump.draw_from < cliff <= jump.draw_to
    assert jump.to_tax * (jump.draw_to - jump.draw_from) == pytest.approx(200.0)


def test_close_kinks_on_a_coarse_grid_get_their_own_edges():
    """us-jumps-8: drawing up to $10m of a $12m balance steps the grid
    $50,000. Federal-style rates of 22% to $149,500, 22.56% to $194,000, 32%
    to $249,000, 35% to $633,250 and 37% after: each change gets its edge,
    and each band its rate."""
    knots = [
        (0.0, 0.22),
        (149_500.0, 0.2256),
        (194_000.0, 0.32),
        (249_000.0, 0.35),
        (633_250.0, 0.37),
    ]

    def tax(d):
        total = np.zeros(len(d))
        for (start, rate), (stop, _) in zip(
            knots, [*knots[1:], (np.inf, 0.0)], strict=True
        ):
            total += rate * np.clip(d - start, 0.0, stop - start)
        return total

    result = _function_run(
        FunctionEngine(tax=tax), balance=12_000_000.0, draw=10_000_000.0
    )
    for start, rate in knots[1:]:
        assert _edge_near(result, start) == pytest.approx(start, abs=0.01)
        assert _band_at(result, start + 1.0).to_tax == pytest.approx(rate, abs=1e-6)


@pytest.mark.parametrize("cliff", [60_020.0, 60_500.0, 60_980.0])
@pytest.mark.parametrize("size", [50.0, 100.0])
def test_a_cliff_where_a_phase_out_ends_is_located(cliff, size):
    """us-jumps-2: a benefit of $700 falls 30 cents per dollar to `size`, then
    drops to nothing at the cliff, inside a $1,000 interval of the grid. From
    the grid alone that looks like a phase-out that runs to zero; the
    interval where the benefit reaches zero gets a closer look."""
    start = cliff - (700.0 - size) / 0.3
    engine = FunctionEngine(
        programs={
            "snap": lambda d: np.where(
                d < start, 700.0, np.where(d < cliff, 700.0 - 0.3 * (d - start), 0.0)
            )
        }
    )
    result = _function_run(engine)
    (jump,) = [band for band in result.bands if band.jump]
    width = jump.draw_to - jump.draw_from
    assert jump.draw_from < cliff <= jump.draw_to
    assert width <= 1_000.0 / 24 + 0.01
    assert jump.to_benefits * width == pytest.approx(
        size + 0.3 * (cliff - jump.draw_from), abs=0.01
    )
    (end,) = [m for m in result.markers if m.kind == "benefit_ends"]
    assert cliff <= end.draw <= cliff + 1_000.0 / 24 + 0.01
    # The phase-out's own band, its start rounded to the cent.
    assert _band_at(result, cliff - width - 1.0).to_benefits == pytest.approx(
        0.3, abs=1e-5
    )


def test_a_jump_where_a_phase_out_flattens_is_located():
    """us-words-2: a benefit falls a dollar per dollar to a draw of $2,625,
    the middle of the grid interval from $2,500 to $2,750, then runs flat; it
    also drops $30 there. The grid sees what a phase-out ending a little later
    would give; the interval holding the change of rate gets a closer look."""
    engine = FunctionEngine(
        programs={
            "ssi": lambda d: 10_000.0
            - np.minimum(d, 2_625.0)
            - np.where(d >= 2_625.0, 30.0, 0.0)
        }
    )
    result = _function_run(engine)
    (jump,) = [band for band in result.bands if band.jump]
    assert jump.draw_from < 2_625.0 <= jump.draw_to
    assert jump.draw_to - jump.draw_from <= 250.0 / 24 + 0.01


# The grid _function_run sweeps: $250 steps to $40,000, $1,000 steps to
# $250,000.
def _grid_step(draw: float) -> float:
    return 250.0 if draw <= 40_000.0 else 1_000.0


@st.composite
def kinked_benefit(draw):
    """A benefit continuous and piecewise linear in the draw, falling or
    rising at most a dollar per dollar, with changes of rate at least four
    grid intervals apart."""
    kinks: list[float] = []
    at = draw(st.floats(500.0, 3_000.0))
    while at < 240_000.0:
        kinks.append(round(at, 2))
        at += draw(st.floats(4.0, 40.0)) * _grid_step(at) + _grid_step(at)
    rates = [draw(st.floats(-1.0, 1.0)) for _ in range(len(kinks) + 1)]
    return kinks, rates


def _piecewise(kinks: list[float], rates: list[float]):
    edges = np.array([0.0, *kinks])
    widths = np.diff(np.array([*edges, np.inf]))

    def values(d):
        pieces = np.clip(np.asarray(d)[:, None] - edges, 0.0, widths)
        return 300_000.0 + pieces @ np.asarray(rates)

    return values


def _rate_change_near(kinks, rates, draw: float, reach: float) -> float:
    return max(
        (
            abs(after - before)
            for kink, before, after in zip(kinks, rates, rates[1:], strict=False)
            if abs(kink - draw) <= reach
        ),
        default=0.0,
    )


# How far, times the change, the lines either side of a change can cross
# from it: a change too small for the bands to notice tilts one of them.
# us-edge's targeted search found 0.147.
_CROSSING_STRAY = 0.25


def _assert_changes_land_on_edges(kinks, rates, result) -> None:
    """No jump band, and at each change of 5 cents a dollar or more a band
    edge within $1 plus 25 cents divided by the change, with the band's line
    missing the series there by under the change times $1, plus 25 cents.

    An edge goes to an evaluated draw up to $1 from where the lines on either
    side cross, and the lines cross within 25 cents divided by the change of
    it. The band's line runs from the sweep's row at the band's start at the
    band's rate, through the row at its end, so it misses the series at the
    change by about the change times the edge's distance from it."""
    assert not any(band.jump for band in result.bands)
    series = _piecewise(kinks, rates)
    rows = {row.draw: row for row in result.sweep}
    edges = np.array([band.draw_from for band in result.bands])
    for kink, before, after in zip(kinks, rates, rates[1:], strict=False):
        change = abs(after - before)
        if change < 0.05:
            continue
        assert np.min(np.abs(edges - kink)) <= 1.0 + _CROSSING_STRAY / change, kink
        truth = float(series(np.array([kink]))[0])
        for band in result.bands:
            if band.draw_from <= kink <= band.draw_to:
                start = rows[band.draw_from].benefits
                line = start - band.to_benefits * (kink - band.draw_from)
                assert abs(line - truth) < change + _CROSSING_STRAY, kink


def _line_miss(result, series, kink: float) -> float:
    """How far the line of the band holding ``kink`` misses ``series`` there."""
    band = next(b for b in result.bands if b.draw_from <= kink <= b.draw_to)
    start = next(row for row in result.sweep if row.draw == band.draw_from)
    line = start.benefits - band.to_benefits * (kink - band.draw_from)
    return abs(line - float(series(np.array([kink]))[0]))


def _with_edges(series, edges: list[float], tilt: float = 0.0):
    """The bands and sweep rows a run would give ``series`` with these edges,
    each band's rate the line between its ends, the first band's tilted."""
    values = series(np.array(edges))
    bands = [
        SimpleNamespace(
            draw_from=low,
            draw_to=high,
            jump=False,
            to_benefits=-(top - bottom) / (high - low) + (tilt if k == 0 else 0.0),
        )
        for k, (low, high, bottom, top) in enumerate(
            zip(edges, edges[1:], values, values[1:], strict=False)
        )
    ]
    rows = [
        SimpleNamespace(draw=edge, benefits=float(value))
        for edge, value in zip(edges, values, strict=True)
    ]
    return SimpleNamespace(bands=bands, sweep=rows)


def test_the_edge_check_fails_a_5_cent_change_15_dollars_from_its_edge():
    """P2-b: the bound was $1 plus $1 divided by the change, which let a
    5-cent change sit $21 from its edge. It is now $6, and the band's line
    then misses the series by 75 cents, past the 30 cents allowed."""
    kinks, rates = [10_000.0], [0.0, 0.05]
    series = _piecewise(kinks, rates)
    _assert_changes_land_on_edges(
        kinks, rates, _with_edges(series, [0.0, 10_000.0, 250_000.0])
    )
    with pytest.raises(AssertionError):
        _assert_changes_land_on_edges(
            kinks, rates, _with_edges(series, [0.0, 10_015.0, 250_000.0])
        )


def test_the_edge_check_fails_a_band_line_off_the_series():
    """P2-b: with the edge on a 50-cent change, a band rate a hundredth of a
    cent off over $10,000 leaves the line $1 off the series at the change,
    past the 75 cents allowed. The old check read edges alone."""
    kinks, rates = [10_000.0], [0.0, 0.5]
    series = _piecewise(kinks, rates)
    edges = [0.0, 10_000.0, 250_000.0]
    _assert_changes_land_on_edges(kinks, rates, _with_edges(series, edges))
    with pytest.raises(AssertionError):
        _assert_changes_land_on_edges(
            kinks, rates, _with_edges(series, edges, tilt=0.0001)
        )


@given(kinked_benefit())
def test_a_run_takes_no_change_of_rate_for_a_jump(rules):
    """Over the whole run, with its closer looks inside intervals, changes of
    rate alone give no jump band, and each change of 5 cents a dollar or more
    lands on an edge within $1 plus 25 cents divided by the change, where the
    band's line misses the series by under the change times $1, plus 25 cents.
    (A smaller one can stay within the $15 a benefit's line may stray before
    the bands notice it, and can tilt the line beside a larger one.)"""
    kinks, rates = rules
    result = _function_run(FunctionEngine(programs={"ssi": _piecewise(kinks, rates)}))
    _assert_changes_land_on_edges(kinks, rates, result)


@pytest.mark.parametrize(
    ("kinks", "rates", "kink", "edge", "miss"),
    [
        pytest.param(
            [6_062.5, 7_367.19, 11_367.19, 29_867.19, 40_117.19],
            [0.0, 0.40625, 0.00390625, 0.0, 1.0, 0.0],
            7_367.19,
            7_368.24,
            0.42,
            id="edge-moves-to-a-draw",
        ),
        pytest.param(
            [11_000.0, 16_500.0, 17_880.0, 20_360.0],
            [0.0, 0.10, 0.11, 0.20, 0.0],
            17_880.0,
            17_878.74,
            0.11,
            id="small-change-tilts-a-line",
        ),
        pytest.param(
            [138_500.0, 173_337.01, 178_337.01, 186_200.0],
            [0.0, 1.0, -0.8735, -0.8772, -0.0825],
            173_337.01,
            173_337.80,
            1.48,
            id="large-change-moves-to-a-draw",
        ),
    ],
)
def test_a_change_of_rate_lands_within_its_dollar_and_stray(
    kinks, rates, kink, edge, miss
):
    """us-edge, from test_a_run_takes_no_change_of_rate_for_a_jump under the
    thorough profile (seed 11), and api3 (a search of 1,000 examples, seed
    102). Each change lands on an evaluated draw within $1 of where the lines
    on either side cross, so the band's line misses the series by about the
    change times the edge's distance from it.

    - A benefit rises 40.6 cents a dollar from 6,062.50 to 7,367.19, then 0.4
      cents to 11,367.19, then not at all until it rises a dollar a dollar
      from 29,867.19 to 40,117.19. Between 7,367.19 and 29,867.19 the 0.4-cent
      change stays within the $15 a benefit's line may stray. The lines cross
      at 7,367.25, but the first run's edge at 7,368.24 was evaluated, within
      $1, so the edge goes there with no third run: $1.05 from the change,
      which the band's line misses by 42 cents.
    - A benefit rises 10 cents a dollar from 11,000, 11 cents from 16,500 and
      20 cents from 17,880. The 1-cent change stays within the $15 a benefit's
      line may stray, so the line before 17,880 runs from 11,000 at 10.2 cents
      and crosses the next at 17,878.74: $1.26 from the change, missed by 11
      cents.
    - A benefit rises a dollar a dollar from 138,500 to 173,337.01, then falls
      87.35 cents a dollar to 178,337.01, 87.72 cents to 186,200 and 8.25
      cents after. The 0.37-cent change stays within the $15, so the lines
      cross at 173,337.06, and the first run's edge at 173,337.80 was
      evaluated, within $1: 79 cents from a change of $1.87, which leaves the
      band's line $1.48 off the series. A flat $1 holds only for a change of
      up to 75 cents a dollar.
    """
    series = _piecewise(kinks, rates)
    result = _function_run(FunctionEngine(programs={"ssi": series}))
    _assert_changes_land_on_edges(kinks, rates, result)
    assert _edge_near(result, kink) == pytest.approx(edge, abs=0.005)
    assert edge in {row.draw for row in result.sweep}
    assert _line_miss(result, series, kink) == pytest.approx(miss, abs=0.005)


@given(kinked_benefit(), st.data(), st.floats(5.0, 2_000.0), st.booleans())
def test_a_run_locates_a_jump_wherever_it_sits(rules, data, size, falls):
    """A jump of $30 or more gets the one jump band, no wider than 1/24 of its
    grid interval, wherever it sits. Within 1/12 of an interval of a change of
    rate it needs to exceed $25 plus that change times 1/24 of the interval:
    a smaller one there moves its piece no further than a change of rate
    could, so it may be missed, or its band may go to the neighbouring 24th.
    No jump band ever lies further from a jump."""
    kinks, rates = rules
    if data.draw(st.booleans()):
        at = data.draw(st.floats(500.0, 240_000.0))
    else:  # Beside a change of rate, or on it.
        kink = data.draw(st.sampled_from(kinks))
        at = kink + data.draw(st.floats(-3.0, 3.0)) * _grid_step(kink) / 24
    at = round(at, 2)
    piece = _grid_step(at) / 24
    change = _rate_change_near(kinks, rates, at, 2 * piece)
    jump = -size if falls else size
    base = _piecewise(kinks, rates)
    engine = FunctionEngine(
        programs={"ssi": lambda d: base(d) + np.where(d >= at, jump, 0.0)}
    )
    result = _function_run(engine)
    located = [band for band in result.bands if band.jump]
    for band in located:
        assert band.draw_from - 2 * piece <= at <= band.draw_to + 2 * piece
    if size < 30.0 or size <= 25.0 + change * piece + 0.5:
        return
    (band,) = located
    width = band.draw_to - band.draw_from
    assert band.draw_from < at <= band.draw_to
    assert width <= piece + 0.01
    moved = -band.to_benefits * width
    assert abs(moved - jump) <= width + 0.01  # The jump plus at most $1 a dollar.


def test_ssi_keeps_paying_through_a_draw_from_a_counted_account():
    """$4,000 Social Security and $1,900 in a traditional IRA, under the
    $2,000 resource limit: SSI is 11,928 - (4,000 - 240) = $8,168. The IRA
    counts as a resource, so drawing it is a change of form, not income
    (20 CFR 416.1103(c)): SSI stays at $8,168 and the household keeps each
    dollar. A pension, which is income, still takes a dollar per dollar."""
    inputs = _inputs(
        you={
            "birth_year": 1950,
            "social_security": 4_000.0,
            "traditional_balance": 1_900.0,
        },
        draw_amount=1_000.0,
    )
    result = _run(inputs)
    assert result.with_no_draw.benefits_by_program["ssi"] == pytest.approx(8_168.0)
    assert result.at_chosen_draw.benefits_by_program["ssi"] == pytest.approx(8_168.0)
    assert result.next_1000.to_benefits == pytest.approx(0.0, abs=1e-9)
    assert result.next_1000.kept == pytest.approx(1.0)
    assert not [m for m in result.markers if m.program == "ssi"]
    pension = _run(
        inputs.model_copy(
            update={"you": inputs.you.model_copy(update={"pension_income": 1_000.0})}
        )
    )
    assert pension.with_no_draw.benefits_by_program["ssi"] == pytest.approx(7_168.0)


def test_medicare_steps_sit_where_income_crosses_each_line():
    """$24,000 Social Security, all of its taxable part ($20,400) taxed by
    then, so Medicare income is draw + 20,400 and crosses $109,001 at a draw
    of $88,601 and $137,001 at $116,601."""
    result = _run(_inputs(draw_amount=120_000.0))
    steps = [m for m in result.markers if m.kind == "medicare_surcharge_step"]
    assert [m.draw for m in steps] == pytest.approx([88_601.0, 116_601.0], abs=0.01)
    assert [m.amount for m in steps] == pytest.approx(
        [PART_B_STEPS[0] + PART_D_STEPS[0], PART_B_STEPS[1] + PART_D_STEPS[1]]
    )
    surcharge = result.medicare_surcharge
    assert surcharge.premium_year == 2028
    assert surcharge.published_year == 2026
    assert surcharge.at_chosen_draw == pytest.approx(sum(m.amount for m in steps))
    assert surcharge.with_no_draw == 0.0


# Medicare's five 2026 lines by filing status, and the Part B plus Part D
# amount a month above each, from CMS's full-coverage IRMAA tables.
CMS_LINES = (109_001.0, 137_001.0, 171_001.0, 205_001.0, 500_000.0)
CMS_JOINT_LINES = (218_001.0, 274_001.0, 342_001.0, 410_001.0, 750_000.0)
CMS_MONTHLY = (0.0, 95.7, 240.4, 385.0, 529.6, 578.0)


class FiveLineEngine(StandInEngine):
    """The stand-in with Medicare's five lines. Two of them, $34,000 of income
    apart, can fall in one $50,000 interval of the sweep, between steps at the
    lines on either side that make the surcharge rise much like a ramp."""

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        arrays = super().evaluate(inputs, draws)
        lines = CMS_JOINT_LINES if inputs.spouse is not None else CMS_LINES
        tier = np.searchsorted(lines, arrays.medicare_income, side="right")
        arrays.later_medicare_surcharge = (
            12.0 * np.array(CMS_MONTHLY)[tier] * arrays.people_on_medicare
        )
        arrays.medicare_lines = list(lines)
        return arrays


def _medicare_steps(result) -> list[tuple[float, float]]:
    return [
        (marker.draw, marker.amount)
        for marker in result.markers
        if marker.kind == "medicare_surcharge_step"
    ]


def test_two_medicare_lines_in_one_interval_keep_their_own_steps():
    """A $20,000 pension makes Medicare income the draw plus $20,000, so it
    crosses $171,001 at a draw of $151,001 and $205,001 at $185,001, both in
    the sweep's interval from $150,000 to $200,000. Each marker carries its
    own line's step, $1,735.20 a year, not the two together."""
    inputs = _inputs(
        you={
            "birth_year": 1950,
            "pension_income": 20_000.0,
            "traditional_balance": 12_000_000.0,
        },
        draw_amount=10_000_000.0,
    )
    result = run_us_drawdown_year(inputs, FiveLineEngine())
    expected = [12.0 * (high - low) for low, high in itertools.pairwise(CMS_MONTHLY)]
    steps = _medicare_steps(result)
    assert [draw for draw, _ in steps] == pytest.approx(
        [line - 20_000.0 for line in CMS_LINES], abs=0.01
    )
    assert [amount for _, amount in steps] == pytest.approx(expected)
    assert sum(amount for _, amount in steps) == pytest.approx(
        result.medicare_surcharge.at_chosen_draw
    )


@given(
    pension=st.floats(0.0, 60_000.0),
    social_security=st.sampled_from([0.0, 30_000.0, 60_000.0]),
    joint=st.booleans(),
    # With both incomes, the largest is within the $25 million a year can total.
    balance=st.sampled_from([1_000_000.0, 4_000_000.0, 12_000_000.0, 24_800_000.0]),
)
def test_each_medicare_marker_carries_its_own_lines_step(
    pension, social_security, joint, balance
):
    """However the lines fall in the sweep, each marker sits where Medicare
    income reaches its line and carries that line's step alone, so the steps
    add up to the surcharge at the top of the sweep."""
    person = {
        "birth_year": 1952,
        "social_security": social_security,
        "pension_income": pension,
        "traditional_balance": balance,
    }
    joint_fields = (
        {"filing_status": "married_filing_jointly", "spouse": {"birth_year": 1953}}
        if joint
        else {}
    )
    inputs = _inputs(you=person, draw_amount=balance, **joint_fields)
    engine = FiveLineEngine()
    result = run_us_drawdown_year(inputs, engine)
    people = 2 if joint else 1
    lines = CMS_JOINT_LINES if joint else CMS_LINES
    no_draw = result.with_no_draw.medicare_income
    top = result.sweep[-1].medicare_income
    crossed = [i for i, line in enumerate(lines) if no_draw < line <= top]
    steps = _medicare_steps(result)
    assert [amount for _, amount in steps] == pytest.approx(
        [12.0 * people * (CMS_MONTHLY[i + 1] - CMS_MONTHLY[i]) for i in crossed]
    )
    incomes = engine.evaluate(inputs, np.array([draw for draw, _ in steps]))
    assert incomes.medicare_income == pytest.approx(
        [lines[i] for i in crossed], abs=1.0
    )
    assert sum(amount for _, amount in steps) == pytest.approx(
        result.sweep[-1].later_medicare_surcharge
        - result.with_no_draw.later_medicare_surcharge
    )


def test_required_minimum_is_marked_and_a_shortfall_is_costed():
    # Age 75 in 2026: Uniform Lifetime Table divisor 24.6.
    inputs = _inputs(
        you={
            "birth_year": 1951,
            "social_security": 24_000.0,
            "traditional_balance": 246_000.0,
        },
        draw_amount=4_000.0,
    )
    result = _run(inputs)
    (minimum,) = result.required_minimums
    assert minimum.divisor == 24.6
    assert minimum.amount == pytest.approx(10_000.0)
    assert minimum.other_withdrawals == 0.0
    assert minimum.shortfall == pytest.approx(6_000.0)
    assert minimum.excise_tax_rate == 0.25
    assert minimum.excise_tax_on_shortfall == pytest.approx(1_500.0)
    marker = next(m for m in result.markers if m.kind == "required_minimum_reached")
    assert marker.draw == pytest.approx(10_000.0)
    assert marker.amount == pytest.approx(10_000.0)


def test_the_first_required_minimum_can_wait_until_april_1():
    """Born 1953, 73 at the end of 2026: 2026 is the first year a minimum is
    due, and it can wait until the required beginning date, April 1, 2027
    (26 USC 401(a)(9)(C)). No excise tax attaches to a 2026 shortfall; the
    tax for that minimum is measured in 2027 (26 CFR 54.4974-1(f)). Born 1952,
    74, the minimum is due by December 31, 2026."""
    first = _run(
        _inputs(
            you={
                "birth_year": 1953,
                "social_security": 24_000.0,
                "traditional_balance": 265_000.0,
            },
            draw_amount=0.0,
        )
    )
    (minimum,) = first.required_minimums
    assert minimum.first_year
    assert minimum.due_by.isoformat() == "2027-04-01"
    assert minimum.amount == pytest.approx(10_000.0)  # 265,000 / 26.5
    assert minimum.shortfall == pytest.approx(10_000.0)
    assert minimum.excise_tax_on_shortfall == 0.0
    later = _run(
        _inputs(
            you={
                "birth_year": 1952,
                "social_security": 24_000.0,
                "traditional_balance": 255_000.0,
            },
            draw_amount=0.0,
        )
    )
    (minimum,) = later.required_minimums
    assert not minimum.first_year
    assert minimum.due_by.isoformat() == "2026-12-31"
    assert minimum.excise_tax_on_shortfall == pytest.approx(2_500.0)


def test_other_withdrawals_count_toward_the_required_minimum():
    inputs = _inputs(
        you={
            "birth_year": 1951,
            "social_security": 24_000.0,
            "traditional_balance": 246_000.0,
            "other_traditional_withdrawals": 3_000.0,
        },
        draw_amount=4_000.0,
    )
    result = _run(inputs)
    (minimum,) = result.required_minimums
    assert minimum.other_withdrawals == pytest.approx(3_000.0)
    assert minimum.withdrawn == pytest.approx(7_000.0)
    marker = next(m for m in result.markers if m.kind == "required_minimum_reached")
    assert marker.draw == pytest.approx(7_000.0)


def _converting(conversion: float, **you) -> USDrawdownYearInput:
    """Born 1952, 74 in 2026: a $255,000 balance over 25.5 is a $10,000
    minimum."""
    person = {"birth_year": 1952, "traditional_balance": 255_000.0, **you}
    return _inputs(you={**person, "roth_conversion": conversion}, draw_amount=0.0)


@pytest.mark.parametrize(
    ("you", "conversion", "most", "minimum"),
    [
        ({}, 255_000.0, "245,000.00", "10,000.00"),
        ({}, 245_000.01, "245,000.00", "10,000.00"),
        # 73 in 2026: the first year's minimum can't be converted either.
        (
            {"birth_year": 1953, "traditional_balance": 265_000.0},
            265_000.0,
            "255,000.00",
            "10,000.00",
        ),
        # $255,010.20 / 25.5 is $10,000.40.
        ({"traditional_balance": 255_010.20}, 255_010.20, "245,009.80", "10,000.40"),
        # $4,000 withdrawn is less than the minimum, so the minimum still binds.
        (
            {"other_traditional_withdrawals": 4_000.0},
            250_000.0,
            "245,000.00",
            "10,000.00",
        ),
    ],
)
def test_a_conversion_that_leaves_less_than_the_minimum_is_refused(
    you, conversion, most, minimum
):
    """The first dollars out of a traditional IRA in a year are its required
    minimum, which can't be converted (26 CFR 1.408A-4 Q&A-6(a), (b)), so a
    household can't convert all but less than its minimum (round 2 A1). The
    page shows the message as it is."""
    with pytest.raises(ValidationError) as refused:
        _converting(conversion, **you)
    (error,) = refused.value.errors()
    assert error["msg"] == (
        f"Value error, Your Roth conversion (${conversion:,.2f}) leaves too little "
        "for your 2026 required minimum, which can’t go into a Roth IRA "
        f"(26 CFR 1.408A-4). We estimate the minimum at ${minimum}. Enter a "
        f"conversion of at most ${most}."
        + ("" if you.get("birth_year") == 1953 else PUT_OFF)
    )
    allowed = _converting(float(most.replace(",", "")), **you)
    assert allowed.you.roth_conversion == float(most.replace(",", ""))


def test_a_spouses_conversion_is_refused_in_the_spouses_words():
    couple = {
        "filing_status": "married_filing_jointly",
        "you": {"birth_year": 1952},
        "draw_amount": 0.0,
    }
    spouse = {"birth_year": 1952, "traditional_balance": 255_000.0}
    with pytest.raises(ValidationError) as refused:
        _inputs(**couple, spouse={**spouse, "roth_conversion": 255_000.0})
    message = refused.value.errors()[0]["msg"]
    assert "Your spouse’s Roth conversion ($255,000.00) leaves too little" in message
    assert "for their 2026 required minimum, which can’t go into" in message
    assert "We estimate the minimum at $10,000.00." in message
    assert message.endswith(THEY_PUT_OFF)


def test_withdrawals_that_cover_the_minimum_leave_the_rest_to_convert():
    """And nobody under 73 owes a minimum."""
    covered = {"other_traditional_withdrawals": 10_000.0}
    assert _converting(245_000.0, **covered)
    with pytest.raises(ValidationError, match="more than your traditional balance"):
        _converting(245_000.01, **covered)
    assert _converting(255_000.0, birth_year=1959)


WAIT = (
    " If this money is in the plan at a job {0} still have, and {0} own 5% or less of "
    "the business, the plan may let {1} put "
    "off the minimum until {0} retire (26 USC 401(a)(9)(C)). We don’t count that, so "
    "{2} real limit may be higher."
)
YOUR_SPOUSE = (
    " If your spouse, who is more than 10 years younger, is your only beneficiary "
    "all year, your minimum may be smaller than we estimate (26 CFR "
    "1.401(a)(9)-5(c)(2)), so your real limit may be higher."
)
YOU = (
    " If you, who are more than 10 years younger, are their only beneficiary all "
    "year, their minimum may be smaller than we estimate (26 CFR "
    "1.401(a)(9)-5(c)(2)), so their real limit may be higher."
)
YOURS = WAIT.format("you", "you", "your")
THEIRS = WAIT.format("they", "them", "their")
# Born in 1952: 73 in 2025, so that year's minimum could wait until April 2026.
PUT_OFF = (
    " You turned 73 in 2025, so if you put off your 2025 minimum, that has to come "
    "out first too (26 CFR 1.402(c)-2(f)(1)), and your real limit may be lower."
)
THEY_PUT_OFF = (
    " They turned 73 in 2025, so if they put off their 2025 minimum, that has to "
    "come out first too (26 CFR 1.402(c)-2(f)(1)), and their real limit may be lower."
)


@pytest.mark.parametrize(
    ("you", "spouse", "why"),
    [
        ({"birth_year": 1952, "earnings": 1.0}, None, YOURS + PUT_OFF),
        ({"birth_year": 1950}, {"birth_year": 1961}, YOUR_SPOUSE),
        # 10 years exactly isn't more (26 CFR 1.401(a)(9)-5(c)(2)).
        ({"birth_year": 1950}, {"birth_year": 1960}, ""),
        (
            {"birth_year": 1950, "earnings": 1.0},
            {"birth_year": 1961},
            YOURS + YOUR_SPOUSE,
        ),
        # The converter's own wages and age gap count, not the other spouse's.
        ({"birth_year": 1952}, {"birth_year": 1952, "earnings": 1.0}, PUT_OFF),
        ({"birth_year": 1950}, {"birth_year": 1939}, ""),
    ],
)
@pytest.mark.parametrize("converter", ["you", "spouse"])
def test_wages_or_a_much_younger_spouse_change_the_message_not_the_limit(
    you, spouse, why, converter
):
    """Someone still working may be able to wait (26 USC 401(a)(9)(C)), and a
    spouse more than 10 years younger can mean larger divisors, but the inputs
    can't say what either owes. With $1 of wages we once let a whole $255,000 IRA
    convert, then said to withdraw the minimum from what was left of it
    (round 3)."""
    converting = {**you, "traditional_balance": 255_000.0, "roth_conversion": 255_000.0}
    if converter == "you":
        people = {"you": converting, "spouse": spouse}
    else:
        people = {"you": spouse or {"birth_year": 1952}, "spouse": converting}
        why = why.replace(YOURS, THEIRS).replace(YOUR_SPOUSE, YOU)
        why = why.replace(PUT_OFF, THEY_PUT_OFF)
    joint = people["spouse"] is not None
    values = {
        "filing_status": "married_filing_jointly" if joint else "single",
        "draw_source": "roth",
        "draw_owner": converter,
        "draw_amount": 0.0,
    }
    with pytest.raises(ValidationError) as refused:
        _inputs(**people, **values)
    message = refused.value.errors()[0]["msg"]
    limit = message.split("Enter a conversion of at most $")[1]
    most, sentence_end, rest = limit.partition(".")
    assert rest[2:] == "." + why
    most = float(f"{most}.{rest[:2]}".replace(",", ""))
    people[converter] = {**converting, "roth_conversion": most}
    result = _run(_inputs(**people, **values))
    (minimum,) = [m for m in result.required_minimums if m.person == converter]
    assert 255_000.0 - most == pytest.approx(minimum.amount, abs=0.001)


@pytest.mark.parametrize("account", ["ira", "workplace_plan"])
def test_the_account_kind_does_not_change_the_most_you_can_convert(account):
    """Each plan's minimum is its balance over the same divisor, and no
    minimum can be rolled over (26 CFR 1.402(c)-2(f)(1)), so the minimums add
    up to the whole balance's whatever holds it."""
    you = {"birth_year": 1952, "traditional_balance": 255_000.0}
    with pytest.raises(ValidationError, match=r"at most \$245,000.00"):
        _inputs(
            you={**you, "roth_conversion": 245_000.01},
            draw_account=account,
            draw_amount=0.0,
        )


@pytest.mark.parametrize(
    ("conversion", "as_minimum", "shortfall", "excise"),
    [
        (100_000.0, 10_000.0, 0.0, 0.0),
        (4_000.0, 4_000.0, 6_000.0, 1_500.0),
        (0.0, 0.0, 10_000.0, 2_500.0),
    ],
)
def test_a_conversion_before_the_minimum_counts_as_the_minimum(
    conversion, as_minimum, shortfall, excise
):
    """What goes into a Roth IRA before the minimum is met has been
    distributed as the minimum (26 CFR 1.408A-4 Q&A-6(c)), so it leaves no
    shortfall and no excise tax, which is 25% of what wasn't distributed (26
    USC 4974(a)). Withdrawals still leave it out (round 2 A1)."""
    (minimum,) = _run(_converting(conversion)).required_minimums
    assert minimum.amount == 10_000.0
    assert minimum.withdrawn == 0.0
    assert minimum.roth_conversion == conversion
    assert minimum.conversion_as_minimum == as_minimum
    assert minimum.shortfall == shortfall
    assert minimum.excise_tax_on_shortfall == excise


@pytest.mark.parametrize("account", ["ira", "workplace_plan"])
def test_a_conversion_after_73_says_to_take_the_minimum_first(account):
    """The rule holds for IRAs (26 CFR 1.408A-4 Q&A-6) and workplace plans
    (1.402(c)-2(f)(1)). Only withdrawals that fall short of a minimum we figure
    turn part of the conversion into the minimum; with a workplace plan we
    figure none."""

    def found(inputs) -> list[str]:
        return [c for c in caveats_for(inputs, _run(inputs)) if "1.408A-4" in c]

    you = {"birth_year": 1952, "traditional_balance": 255_000.0}
    converting = {**you, "roth_conversion": 100_000.0}
    short = _inputs(you=converting, draw_account=account, draw_amount=0.0)
    (caveat,) = found(short)
    assert "Take it before you convert" in caveat
    assert "1.402(c)-2(f)(1)" in caveat
    assert ("count that much of the conversion" in caveat) is (account == "ira")
    met = _inputs(you=converting, draw_account=account, draw_amount=10_000.0)
    (caveat,) = found(met)
    assert "count that much of the conversion" not in caveat
    assert not found(_inputs(you=you, draw_account=account, draw_amount=0.0))
    younger = {**converting, "birth_year": 1959}
    assert not found(_inputs(you=younger, draw_account=account, draw_amount=0.0))


def test_a_shortfall_of_cents_is_a_shortfall():
    """$255,010.20 / 25.5 is $10,000.40: withdrawing $10,000 leaves 40 cents
    and a 10-cent excise tax, and 40 cents more leaves nothing (round 2 A8)."""

    def minimum(draw: float):
        you = {"birth_year": 1952, "traditional_balance": 255_010.20}
        return _run(_inputs(you=you, draw_amount=draw)).required_minimums[0]

    assert minimum(10_000.0).amount == 10_000.40
    assert minimum(10_000.0).shortfall == 0.40
    assert minimum(10_000.0).excise_tax_on_shortfall == 0.10
    assert minimum(10_000.40).shortfall == 0.0
    assert minimum(10_000.40).excise_tax_on_shortfall == 0.0


# Divisors by age, from the Uniform Lifetime Table (26 CFR 1.401(a)(9)-9(c)),
# in tenths, so the property below can work in whole numbers.
_DIVISOR_TENTHS = {73: 265, 74: 255, 75: 246, 80: 202, 90: 122, 100: 64, 120: 20}


@given(
    age=st.sampled_from(sorted(_DIVISOR_TENTHS)),
    # With $20,000 of wages, within the $25 million income can total.
    balance=st.integers(0, 2_498_000_000),
    data=st.data(),
)
def test_whatever_conversion_we_accept_leaves_enough_for_the_minimum(
    age, balance, data
):
    """For any amounts in cents: a conversion is accepted exactly when the
    balance less it covers the larger of the minimum and the other withdrawals,
    and what is left to draw then covers the rest of the minimum. The minimum
    is worked here in whole numbers, half a cent up. The boundary, a cent past
    it and any other conversion are each tried."""
    tenths = _DIVISOR_TENTHS[age]
    minimum = (20 * balance + tenths) // (2 * tenths)
    other = data.draw(st.one_of(st.just(0), st.integers(0, balance)))
    # Neither wages nor a much younger spouse lifts the limit (round 3).
    earnings = data.draw(st.sampled_from([0.0, 0.01, 20_000.0]))
    spouse = data.draw(
        st.none()
        | st.builds(lambda born: {"birth_year": born}, st.integers(1906, 1961))
    )
    most = balance - max(minimum, other)
    conversion = data.draw(
        st.one_of(st.just(most), st.just(most + 1), st.integers(0, balance))
    )

    def household():
        return _inputs(
            you={
                "birth_year": 2026 - age,
                "traditional_balance": _from_cents(balance),
                "other_traditional_withdrawals": _from_cents(other),
                "roth_conversion": _from_cents(conversion),
                "earnings": earnings,
            },
            spouse=spouse,
            filing_status="married_filing_jointly" if spouse else "single",
            draw_amount=0.0,
        )

    if conversion > most:
        with pytest.raises(ValidationError):
            household()
        return
    inputs = household()
    assert other + cents(source_balance(inputs)) >= minimum


def test_no_required_minimum_before_73():
    result = _run(_inputs())  # 71 in 2026
    assert result.required_minimums == []
    assert not [m for m in result.markers if m.kind == "required_minimum_reached"]


def test_a_cash_draw_is_all_kept_and_changes_no_tax():
    inputs = _inputs(cash_savings=50_000.0, draw_source="cash", draw_amount=20_000.0)
    result = _run(inputs)
    assert result.at_chosen_draw.taxable_draw == 0.0
    assert [(b.kept, b.to_tax, b.to_benefits) for b in result.bands] == [
        (1.0, 0.0, 0.0)
    ]
    assert result.money_to_spend - result.with_no_draw.money_to_spend == pytest.approx(
        20_000.0
    )


def test_a_taxable_sale_counts_only_its_gain():
    inputs = _inputs(
        taxable_balance=200_000.0,
        taxable_gain_share=0.25,
        draw_source="taxable",
        draw_amount=40_000.0,
    )
    result = _run(inputs)
    assert result.at_chosen_draw.taxable_draw == pytest.approx(10_000.0)
    assert result.assumptions.taxable_gain_share_applied == 0.25


def test_coverage_end_is_marked():
    """Medicaid-like coverage ends once unearned income reaches $12,000."""
    inputs = _inputs(
        you={
            "birth_year": 1950,
            "social_security": 6_000.0,
            "traditional_balance": 50_000.0,
        },
        draw_amount=10_000.0,
    )
    result = _run(inputs)
    assert result.coverage_with_no_draw == {"medicaid": True}
    assert result.coverage_at_chosen_draw == {"medicaid": False}
    (marker,) = [m for m in result.markers if m.kind == "coverage_ends"]
    assert marker.program == "medicaid"
    assert 6_000.0 <= marker.draw <= 6_000.0 + 250.0 / 24 + 0.01


def test_other_withdrawals_and_conversions_come_out_of_the_traditional_balance():
    """$50,000 in traditional accounts, $20,000 of other withdrawals and a
    $20,000 Roth conversion leave $10,000 to draw: a $5,000 draw leaves
    $5,000, the sweep stops at $10,000 and a larger draw is refused."""
    person = {
        "birth_year": 1950,
        "social_security": 24_000.0,
        "traditional_balance": 50_000.0,
        "other_traditional_withdrawals": 20_000.0,
        "roth_conversion": 20_000.0,
        "roth_balance": 30_000.0,
    }
    inputs = _inputs(you=person, draw_amount=5_000.0)
    assert source_balance(inputs) == 10_000.0
    result = _run(inputs)
    assert result.account_left == 5_000.0
    assert result.sweep[-1].draw == 10_000.0
    with pytest.raises(ValidationError, match="exceeds"):
        _inputs(you=person, draw_amount=10_000.01)
    # A Roth draw leaves the traditional withdrawals aside and can take the
    # converted $20,000.
    roth = _inputs(you=person, draw_source="roth", draw_amount=0.0)
    assert source_balance(roth) == 50_000.0
    # Withdrawals that take the whole balance leave nothing to draw.
    spent = _inputs(you={**person, "roth_conversion": 30_000.0}, draw_amount=0.0)
    assert source_balance(spent) == 0.0


def test_a_conversion_joins_the_roth_balance():
    """round 2 A7: $50,000 in a Roth IRA, $10,000 converted into it and $5,000
    drawn leave $55,000 (26 USC 408A(d)(3), (4)). The sweep reaches the
    $60,000 it holds, and a draw a cent past that is refused."""
    you = {
        "birth_year": 1955,
        "traditional_balance": 40_000.0,
        "roth_balance": 50_000.0,
        "roth_conversion": 10_000.0,
    }
    result = _run(_inputs(you=you, draw_source="roth", draw_amount=5_000.0))
    assert result.account_left == 55_000.0
    assert result.sweep[-1].draw == 60_000.0
    with pytest.raises(ValidationError, match="with Roth conversions added"):
        _inputs(you=you, draw_source="roth", draw_amount=60_000.01)


def _from_cents(count: int) -> float:
    """The float an amount of whole cents arrives as: the double nearest its
    decimal, as JSON prints it and the page's parseAmount reads it."""
    return float(f"{count // 100}.{count % 100:02d}")


@pytest.mark.parametrize(
    ("balance", "other", "conversion", "left"),
    [
        pytest.param(1_000.30, 100.10, 0.0, 900.20, id="draw-all-that-is-left"),
        pytest.param(10_000.30, 10_000.10, 0.20, 0.0, id="take-the-whole-balance"),
    ],
)
def test_the_reviewers_cent_amounts_are_accepted(balance, other, conversion, left):
    """indep-24 #5: in floats 1,000.30 - 100.10 is 900.1999999999999, so a
    draw of the $900.20 left was refused, and 10,000.10 + 0.20 is
    10,000.300000000001, so withdrawals and a conversion taking exactly the
    $10,000.30 balance were refused as more than it."""
    you = {
        "birth_year": 1955,
        "traditional_balance": balance,
        "other_traditional_withdrawals": other,
        "roth_conversion": conversion,
    }
    inputs = _inputs(you=you, draw_amount=left)
    assert source_balance(inputs) == left
    assert inputs.draw_amount == left
    assert _run(inputs).account_left == 0.0
    with pytest.raises(ValidationError, match="exceeds"):
        _inputs(you=you, draw_amount=left + 0.01)


@st.composite
def _traditional_cents(draw):
    """A traditional balance, other withdrawals and a conversion in whole
    cents, up to the $25 million a year's income can total, the withdrawals
    and conversion within the balance and, half the time, taking all of it."""
    balance = draw(st.integers(0, 2_500_000_000))
    other = draw(st.integers(0, balance))
    conversion = draw(
        st.one_of(st.just(balance - other), st.integers(0, balance - other))
    )
    return balance, other, conversion


@given(_traditional_cents(), st.sampled_from(["you", "spouse"]))
@example((100_030, 10_010, 0), "you")
@example((1_000_030, 1_000_010, 20), "spouse")
@example((1_978_348, 1_039_002, 797_926), "you")
def test_whole_cent_amounts_fit_the_traditional_balance(figures, owner):
    """indep-24 #5, for any amounts in cents: a draw of all that is left is
    accepted, as is the figure the page clamps a larger draw to (the same
    whole cents, us-drawdown.ts sourceBalance) and the float subtraction the
    page sent before; a cent more is refused. Withdrawals and a conversion
    up to the balance are accepted, a cent more refused. The skeptic's
    random grid found 7,776 of 20,000 exact-remainder draws refused."""
    balance, other, conversion = figures
    left = balance - other - conversion

    def household(draw_amount: float, extra_conversion: int = 0):
        person = {
            "birth_year": 1955,
            "traditional_balance": _from_cents(balance),
            "other_traditional_withdrawals": _from_cents(other),
            "roth_conversion": _from_cents(conversion + extra_conversion),
        }
        joint = owner == "spouse"
        return _inputs(
            filing_status="married_filing_jointly" if joint else "single",
            you={"birth_year": 1955} if joint else person,
            spouse=person if joint else None,
            draw_owner=owner,
            draw_amount=draw_amount,
        )

    assert source_balance(household(0.0)) == _from_cents(left)
    floats = max(
        _from_cents(balance) - _from_cents(other) - _from_cents(conversion), 0.0
    )
    for draw_amount in (_from_cents(left), floats):
        inputs = household(draw_amount)
        assert inputs.draw_amount == _from_cents(left)
    with pytest.raises(ValidationError, match="exceeds"):
        household(_from_cents(left + 1))
    # A conversion a cent past what is left takes a cent more than the balance.
    with pytest.raises(ValidationError, match="more than"):
        household(0.0, extra_conversion=left + 1)


@given(_traditional_cents(), st.integers(0, 10_000_000_000))
@example((2_000, 0, 1_000), 1)
def test_a_conversion_moves_money_and_loses_none(figures, roth):
    """round 2 A7, for any amounts in cents: what each account holds for a draw
    and the other withdrawals add up to the two starting balances."""
    balance, other, conversion = figures

    def held(source: str) -> int:
        return cents(
            source_balance(
                _inputs(
                    you={
                        "birth_year": 1955,
                        "traditional_balance": _from_cents(balance),
                        "roth_balance": _from_cents(roth),
                        "other_traditional_withdrawals": _from_cents(other),
                        "roth_conversion": _from_cents(conversion),
                    },
                    draw_source=source,
                    draw_amount=0.0,
                )
            )
        )

    assert held("traditional") + held("roth") + other == balance + roth


@pytest.mark.parametrize(
    ("pension", "sale", "gain_share", "refused"),
    [
        (24_999_999.6, 13.5, 0.03, False),  # 0.405 prints as 0.40499999999999997
        (24_999_999.0, 2.01, 0.5, True),  # 1.005 rounds up to 1.01
        (24_999_999.0, 1.99, 0.5, False),  # 0.995 rounds up to 1.00
        (25_000_000.0, 0.02, 0.2, False),  # 0.004 rounds down to nothing
    ],
)
def test_the_page_and_the_api_round_a_gain_alike(pension, sale, gain_share, refused):
    """us-drawdown.test.ts has the same cases (HALF_CENT_GAINS)."""
    household = {
        "state": "TX",
        "you": {"birth_year": 1955, "pension_income": pension},
        "taxable_balance": 100.0,
        "taxable_gain_share": gain_share,
        "draw_source": "taxable",
        "draw_amount": sale,
    }
    if refused:
        with pytest.raises(ValidationError, match="cannot total more than"):
            USDrawdownYearInput.model_validate(household)
    else:
        USDrawdownYearInput.model_validate(household)


INCOME_FIELDS = (
    "social_security",
    "pension_income",
    "government_pension_income",
    "earnings",
    "other_traditional_withdrawals",
    "roth_conversion",
)


@given(
    income=st.lists(st.integers(0, 330_000_000), min_size=12, max_size=12),
    invested=st.lists(st.integers(0, 330_000_000), min_size=3, max_size=3),
    over=st.integers(-2, 2),
    source=st.sampled_from(["traditional", "roth", "taxable", "cash"]),
)
def test_income_with_the_draw_is_capped_at_25_million(income, invested, over, source):
    """PolicyEngine's 32-bit floats are too coarse above it. The draw makes up
    what is left of the $25 million, ``over`` cents more or less. A sale counts
    its gain, half here, so it can be twice as large; a cash draw counts nothing,
    so other income is all that is capped."""
    limit = 2_500_000_000
    other = sum(income) + sum(invested)
    counted = max(limit - other + over, 0)
    draw_cents = {"taxable": 2 * counted, "cash": 3_000_000_000}.get(source, counted)
    accepted = other + (0 if source == "cash" else counted) <= limit

    def person(amounts):
        return {
            "birth_year": 1960,
            # Room for a conversion past the required minimum, and for the draw.
            "traditional_balance": 100_000_000.0,
            "roth_balance": 100_000_000.0,
            **{
                field: _from_cents(value)
                for field, value in zip(INCOME_FIELDS, amounts, strict=True)
            },
        }

    household = {
        "filing_status": "married_filing_jointly",
        "you": person(income[:6]),
        "spouse": person(income[6:]),
        "taxable_interest": _from_cents(invested[0]),
        "tax_exempt_interest": _from_cents(invested[1]),
        "dividends": _from_cents(invested[2]),
        "taxable_balance": 100_000_000.0,
        "cash_savings": 100_000_000.0,
        "taxable_gain_share": 0.5,
        "draw_source": source,
        "draw_amount": _from_cents(draw_cents),
    }
    if accepted:
        inputs = _inputs(**household)
        # The sweep reaches past the draw, but not to where floats are $4 apart.
        top = sweep_draws(inputs)[-1:]
        assert entered_market_income(inputs, top)[0] < 2**25
    else:
        with pytest.raises(ValidationError, match=r"more than \$25,000,000"):
            _inputs(**household)


def test_band_tolerances_grow_only_where_floats_are_a_dollar_apart():
    """Each draw goes by the income at that draw, so the largest income of the
    sweep sets nothing for the draws below it. test_drawdown_us_policyengine.py
    shows what the tolerances do to PolicyEngine-US's own rounding."""
    sweep = [
        (0.0, 2.0, 1.0),
        (1_000_000.0, 2.0, 1.0),
        (2.0**23 - 0.5, 2.0, 1.0),  # the last float before they are $1 apart
        (2.0**23, 4.0, 2.0),
        (2.0**24, 8.0, 4.0),
        (31_250_000.0, 8.0, 4.0),  # the most the sweep reaches
    ]
    income, tax, other_income = (list(column) for column in zip(*sweep, strict=True))
    evaluated = _series(np.arange(float(len(sweep))), np.zeros(len(sweep)))
    evaluated.medicare_income = np.array(income)
    tolerances = [
        np.broadcast_to(tolerance, len(sweep)).tolist()
        for _, tolerance in _band_series(evaluated)
    ]
    assert tolerances == [tax, [15.0] * len(sweep), other_income, other_income]


def test_next_1000_stops_at_the_end_of_the_account():
    inputs = _inputs(
        you={
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": 40_500.0,
        },
        draw_amount=40_000.0,
    )
    result = _run(inputs)
    assert result.next_1000.draw_from == 40_000.0
    assert result.next_1000.draw_to == 40_500.0
    emptied = _run(inputs.model_copy(update={"draw_amount": 40_500.0}))
    assert emptied.next_1000 is None
    assert emptied.account_left == 0.0


@pytest.mark.parametrize(("balance", "draw"), [(0.3, 0.0), (0.7, 0.4)])
def test_a_draw_can_use_the_exact_remaining_balance_in_cents(balance, draw):
    inputs = _inputs(
        you={
            "birth_year": 1955,
            "traditional_balance": balance,
            "other_traditional_withdrawals": 0.1,
            "roth_conversion": 0.2,
        },
        draw_amount=draw,
    )
    assert source_balance(inputs) == draw
    assert _run(inputs).account_left == 0.0


def test_next_1000_includes_a_dollar_across_a_power_of_two():
    inputs = _inputs(draw_source="cash", cash_savings=1_024.07, draw_amount=1_023.07)
    assert _run(inputs).next_1000.draw_to == 1_024.07


class Float32Engine(StandInEngine):
    """The stand-in with its taxes rounded to float32, as PolicyEngine-US
    returns them."""

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        arrays = super().evaluate(inputs, draws)
        for name in ("federal_income_tax", "state_income_tax"):
            values = getattr(arrays, name)
            setattr(arrays, name, values.astype(np.float32).astype(float))
        return arrays


@pytest.mark.parametrize(
    ("draw", "slice_to"), [(40_499.99, None), (40_499.5, None), (40_499.0, 40_500.0)]
)
def test_next_1000_needs_a_dollar_left_to_give_a_rate(draw, slice_to):
    """Under $1 left in the account, rounding swamps the rate of what's left,
    as it does for a band, so there's no next step to report."""
    inputs = _inputs(
        you={
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": 40_500.0,
        },
        draw_amount=draw,
    )
    result = run_us_drawdown_year(inputs, Float32Engine())
    if slice_to is None:
        assert result.next_1000 is None
    else:
        assert result.next_1000.draw_to == slice_to


def test_next_1000_is_the_next_thousand():
    result = _run(_inputs(draw_amount=30_000.0))
    assert result.next_1000.draw_to - result.next_1000.draw_from == NEXT_DRAW_STEP


def test_sweep_reaches_past_the_draw():
    inputs = _inputs(draw_amount=400_000.0)
    grid = sweep_draws(inputs)
    assert grid[-1] == pytest.approx(500_000.0)
    assert len(grid) <= 400 + 200


def _assert_rows_are_the_cents_evaluated(inputs, result, engine) -> None:
    """Every draw the engine is asked for is a whole cent (the float nearest
    it, as an amount sent in whole cents arrives), and the sweep's rows are
    exactly those draws, each once: each row shows the draw the engine was
    asked for, and no two rows show one draw. Each band and the next $1,000
    run from one row to a later one."""
    asked = [float(draw) for call in engine.calls for draw in call]
    assert all(draw == _from_cents(round(draw * 100)) for draw in asked)
    rows = [row.draw for row in result.sweep]
    assert rows == sorted(set(asked))
    assert result.at_chosen_draw.draw == inputs.draw_amount
    assert result.with_no_draw.draw == 0.0
    assert rows[-1] <= source_balance(inputs)
    for piece in [*result.bands, *([result.next_1000] if result.next_1000 else [])]:
        assert piece.draw_from in rows and piece.draw_to in rows
        assert piece.draw_to > piece.draw_from


def _traditional(balance: float, draw: float) -> USDrawdownYearInput:
    return _inputs(
        you={
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": balance,
        },
        draw_amount=draw,
    )


def test_a_top_between_cents_is_asked_for_at_the_cent():
    """The sweep's top is 125% of a draw over $200,000, between cents unless
    the draw is a whole number of 4 cents: $250,000.0125 for $200,000.01, as
    a quarter of £1,000.01 was £250.0025 in the UK (93f5753). The engine is
    asked for $250,000.01 and the row shows it. When this was written the
    second run's points also shared a cent twice here, a band edge and a 24th
    of an interval ($16,333.33 and 16,333.333..., $17,666.67 and
    17,666.666...), and each pair gave one row."""
    inputs = _traditional(1_000_000.0, 200_000.01)
    assert sweep_draws(inputs)[-1] == 250_000.0125
    engine = StandInEngine()
    result = run_us_drawdown_year(inputs, engine)
    _assert_rows_are_the_cents_evaluated(inputs, result, engine)
    assert result.sweep[-1].draw == 250_000.01


def test_a_top_between_cents_rounds_onto_the_balance_and_no_further():
    """125% of $200,000.03 is $250,000.0375, which rounds up to the
    $250,000.04 the account holds."""
    inputs = _traditional(250_000.04, 200_000.03)
    assert sweep_draws(inputs)[-1] == 250_000.0375
    engine = StandInEngine()
    result = run_us_drawdown_year(inputs, engine)
    _assert_rows_are_the_cents_evaluated(inputs, result, engine)
    assert result.sweep[-1].draw == 250_000.04 == source_balance(inputs)


def test_the_next_draw_is_asked_for_at_the_cent():
    """$2,041.86 plus $1,000 is 3041.8599999999997 in floats. The engine is
    asked for $3,041.86, and the next $1,000 ends there."""
    inputs = _traditional(600_000.0, 2_041.86)
    assert inputs.draw_amount + NEXT_DRAW_STEP != 3_041.86
    engine = StandInEngine()
    result = run_us_drawdown_year(inputs, engine)
    _assert_rows_are_the_cents_evaluated(inputs, result, engine)
    assert result.next_1000.draw_to == 3_041.86


def test_a_third_run_adds_its_draw_to_the_rows_once():
    """us-jumps-7's kink at $60,300 beside a $200 jump at $61,500: the kink's
    edge lands $8.33 from the nearest draw the first two runs evaluated, more
    than $1, and gets a third run of its own. That draw is a whole cent
    already, as band edges are, so this pins that the rows are the draws of
    all three runs, each once; without _evaluate's rounding it fails on the
    second run's 24ths of an interval."""
    engine = FunctionEngine(
        tax=lambda d: np.where(d >= 61_500.0, 200.0, 0.0),
        programs={"snap": lambda d: 0.5 * np.maximum(60_300.0 - d, 0.0)},
    )
    inputs = _inputs(
        you={"birth_year": 1955, "traditional_balance": 600_000.0},
        draw_amount=40_000.0,
    )
    result = run_us_drawdown_year(inputs, engine)
    assert len(engine.calls) == 3
    assert list(engine.calls[2]) == [60_300.0]
    earlier = np.concatenate(engine.calls[:2])
    assert np.min(np.abs(earlier - 60_300.0)) > 1.0
    _assert_rows_are_the_cents_evaluated(inputs, result, engine)


@st.composite
def cent_draws(draw):
    """A draw of whole cents from a balance of whole cents, in each source:
    a balance up to $1,000, up to $500,000, or up to the $100 million the
    inputs allow, and a draw anywhere in it, up to $24.97 million, or over
    $200,000, where the sweep's top is 125% of the draw (the whole balance when
    it holds $200,000 or less).
    A taxable draw's gain share of 0.37 puts the draws where Medicare income
    reaches a line between cents."""
    balance = draw(
        st.one_of(
            st.integers(1, 100_000),
            st.integers(100_000, 50_000_000),
            st.integers(0, 10_000_000_000),
        )
    )
    # With $24,000 of Social Security, within the $25 million income can total.
    most = min(balance, 2_497_000_000)
    amount = draw(
        st.one_of(st.integers(0, most), st.integers(min(most, 20_000_001), most))
    )
    source = draw(st.sampled_from(["traditional", "roth", "taxable", "cash"]))
    you = {
        "birth_year": 1955,
        "social_security": draw(st.sampled_from([0.0, 24_000.0])),
    }
    money = _from_cents(balance)
    if source == "traditional":
        accounts = {"you": {**you, "traditional_balance": money}}
    elif source == "roth":
        accounts = {"you": {**you, "roth_balance": money}}
    elif source == "taxable":
        accounts = {
            "you": you,
            "taxable_balance": money,
            "taxable_gain_share": draw(st.sampled_from([0.37, 1.0])),
        }
    else:
        accounts = {"you": you, "cash_savings": money}
    return _inputs(**accounts, draw_source=source, draw_amount=_from_cents(amount))


@given(cent_draws())
@example(_traditional(1_000_000.0, 200_000.01))
@example(_traditional(250_000.04, 200_000.03))
@example(_traditional(600_000.0, 2_041.86))
@example(
    _inputs(
        you={"birth_year": 1955, "social_security": 24_000.0},
        taxable_balance=1_000_000.0,
        taxable_gain_share=0.37,
        draw_source="taxable",
        draw_amount=300_000.0,
    )
)
def test_every_draw_is_asked_for_at_a_whole_cent_and_shown_once(inputs):
    """The sweep's top, the draw plus $1,000, the 24ths of the second run and
    the draws where Medicare income reaches a line (on Medicare's five lines)
    can fall between cents; _evaluate rounds each to the cent before the
    engine sees it, so no row shows a draw other than the one evaluated and
    no two rows share a draw."""
    engine = FiveLineEngine()
    result = run_us_drawdown_year(inputs, engine)
    _assert_rows_are_the_cents_evaluated(inputs, result, engine)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"filing_status": "married_filing_jointly"}, "spouse"),
        (
            {"spouse": {"birth_year": 1955}},
            "Only a joint return",
        ),
        ({"draw_owner": "spouse"}, "spouse"),
        ({"draw_amount": 700_000.0}, "exceeds"),
        ({"state": "ZZ"}, "Unknown state"),
        ({"you": {"birth_year": 1962}}, "less than or equal"),
    ],
)
def test_inputs_are_checked(overrides, message):
    with pytest.raises(ValidationError, match=message):
        _inputs(**overrides)


def test_state_codes_are_normalized():
    assert _inputs(state=" ny ").state == "NY"


@pytest.mark.parametrize(
    ("typed", "kept"),
    [(0.125, 0.13), (1.005, 1.01), (2.675, 2.68), (0.0078125, 0.01), (0.004, 0.0)],
)
def test_amounts_round_to_the_cent_as_the_page_shows_them(typed, kept):
    """P2-a: every amount of money comes in rounded to the cent, half a cent
    up, on the decimal the number prints as, which is what the page's fields
    show (Intl.NumberFormat with two decimals gives 1.01 for 1.005)."""
    inputs = _inputs(
        you={
            "birth_year": 1955,
            "social_security": typed,
            "traditional_balance": typed,
        },
        cash_savings=typed,
        draw_source="cash",
        draw_amount=typed,
    )
    assert inputs.you.social_security == kept
    assert inputs.you.traditional_balance == kept
    assert inputs.cash_savings == kept
    assert inputs.draw_amount == kept


@pytest.mark.parametrize(
    ("you", "spouse"),
    [
        pytest.param({"birth_year": 1930, "traditional_balance": 0.125}, None, id="1"),
        pytest.param(
            {
                "birth_year": 1930,
                "social_security": 1_552.0,
                "pension_income": 31_980.0,
                "traditional_balance": 0.0078125,
            },
            {
                "birth_year": 1930,
                "pension_income": 31_963.0,
                "traditional_balance": 5_000.0,
                "other_traditional_withdrawals": 5_000.0,
            },
            id="2",
        ),
        pytest.param(
            {
                "birth_year": 1930,
                "social_security": 1_234.56,
                "pension_income": 39_999.99,
                "traditional_balance": 0.01,
            },
            {
                "birth_year": 1930,
                "pension_income": 39_999.99,
                "traditional_balance": 5_000.0,
                "other_traditional_withdrawals": 5_000.0,
            },
            id="3",
        ),
    ],
)
def test_an_account_under_a_cent_or_a_band_a_cent_wide_keeps_its_invariants(
    you, spouse
):
    """P2-a, from test_invariants_hold_for_any_household under the thorough
    profile (seed 7349). Before, (1) a balance of 12.5 cents left an account
    of 12 cents, and (2) a balance under a cent beside $65,495 of income gave
    a band from nothing to a cent whose shares added to 0.9999999987. (3) A
    whole cent beside $81,234.54 gave 0.9999999986: each share divided a
    difference of figures near $80,000 by a cent, so float noise of a
    hundred-billionth of a dollar showed. Balances now come in as 13 cents
    and 1 cent, and kept is what tax and benefits leave of each dollar, so
    the shares add to 1 however narrow the band."""
    inputs = _inputs(
        filing_status="married_filing_jointly" if spouse else "single",
        you=you,
        spouse=spouse,
        draw_amount=0.0,
    )
    result = _run(inputs)
    _assert_invariants(inputs, result)
    assert result.account_left == inputs.you.traditional_balance
    assert result.bands[-1].draw_to == inputs.you.traditional_balance


def test_envelope_round_trips_the_result():
    inputs = _inputs()
    result = _run(inputs)
    scenario = build_us_drawdown_year_scenario(inputs)
    assert scenario.engine == ENGINE_ID
    envelope = build_us_drawdown_year_result(scenario, inputs, result)
    assert extract_us_drawdown_year_result(envelope) == result
    assert OUTPUT_KEY in envelope.outputs
    assert envelope.citations
    assert envelope.caveats == caveats_for(inputs, result)


class ItemizingEngine(StandInEngine):
    """The stand-in plus a use tax of 0.1% of the draw, itemized as
    PolicyEngine-US itemizes other taxes."""

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        arrays = super().evaluate(inputs, draws)
        use_tax = 0.001 * np.asarray(draws, dtype=float)
        zeros = np.zeros(len(draws))
        arrays.other_taxes = use_tax
        arrays.other_tax_parts = {
            "payroll_tax": zeros,
            "state_use_tax": use_tax,
            "other_taxes": zeros,
        }
        return arrays


def _ids(citations) -> list[str]:
    return [citation.id for citation in citations]


def test_other_taxes_cite_the_taxes_the_household_pays():
    result = run_us_drawdown_year(_inputs(), ItemizingEngine())
    assert result.other_taxes.amount == pytest.approx(40.0)
    assert _ids(result.other_taxes.citations) == _ids(
        citations_for_keys(["state_use_tax"])
    )


def test_other_taxes_cite_nothing_when_the_household_pays_none():
    result = run_us_drawdown_year(_inputs(draw_amount=0.0), ItemizingEngine())
    assert result.other_taxes.amount == 0.0
    assert result.other_taxes.citations == []


def test_an_engine_that_does_not_itemize_cites_payroll_tax_and_the_total():
    assert _ids(_run(_inputs()).other_taxes.citations) == _ids(
        citations_for_keys(["payroll_tax", "other_taxes"])
    )


class FederalPartsEngine(StandInEngine):
    """The stand-in with federal income tax itemized as PolicyEngine-US adds it
    up: a 3.8% net investment income tax on draws above $100,000, and on
    request an alternative minimum tax of $500 at every draw."""

    def __init__(self, amt: bool = False) -> None:
        super().__init__()
        self.amt = amt

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        arrays = super().evaluate(inputs, draws)
        draws = np.asarray(draws, dtype=float)
        niit = 0.038 * np.maximum(draws - 100_000.0, 0.0)
        amt = np.full(len(draws), 500.0 if self.amt else 0.0)
        arrays.federal_income_tax = arrays.federal_income_tax + niit + amt
        arrays.federal_tax_parts = {
            "net_investment_income_tax": niit,
            "alternative_minimum_tax": amt,
        }
        return arrays


def _sources(citations) -> list[str]:
    return [citation.source for citation in citations]


@pytest.mark.parametrize(
    ("draw", "amt", "cited", "not_cited"),
    [
        (50_000.0, False, [], ["26 USC 1411", "26 USC 55"]),
        (150_000.0, False, ["26 USC 1411"], ["26 USC 55"]),
        (50_000.0, True, ["26 USC 55"], ["26 USC 1411"]),
    ],
)
def test_federal_tax_cites_the_net_investment_income_tax_and_amt_when_paid(
    draw, amt, cited, not_cited
):
    """Federal income tax holds the net investment income tax (26 USC 1411)
    and the alternative minimum tax (26 USC 55) as PolicyEngine-US adds them
    up; each is cited when paid at the chosen draw or with none."""
    inputs = _inputs(
        you={"birth_year": 1955, "traditional_balance": 600_000.0},
        draw_amount=draw,
    )
    result = run_us_drawdown_year(inputs, FederalPartsEngine(amt=amt))
    sources = _sources(result.federal_income_tax.citations)
    assert sources[:5] == [
        "PolicyEngine-US variable",
        "26 USC 1",
        "26 USC 63",
        "26 USC 86",
        "26 USC 151",
    ]
    for source in cited:
        assert source in sources
    for source in not_cited:
        assert source not in sources


class ElectionEngine(StandInEngine):
    """The stand-in, with PolicyEngine-US electing Wisconsin's retirement
    income exclusion above draws of $30,000
    (wi_retirement_income_exclusion_elected). It sets the flag in every state,
    so the test sees that only a Wisconsin household cites the exclusion."""

    def evaluate(self, inputs: USDrawdownYearInput, draws: np.ndarray) -> USYearArrays:
        arrays = super().evaluate(inputs, draws)
        arrays.state_tax_election = np.asarray(draws, dtype=float) > 30_000.0
        return arrays


_STATE_TAX_ID = "policyengine-us:variables/state_income_tax_before_refundable_credits"
_WISCONSIN_EXCLUSION_IDS = [
    "policyengine-us:variables/wi_retirement_income_exclusion_elected",
    "us-wi:statutes/71.05(6)(b)54m",
]


@pytest.mark.parametrize(
    ("state", "draw", "exclusion_cited"),
    [
        ("WI", 40_000.0, True),
        ("WI", 20_000.0, False),
        ("TX", 40_000.0, False),
    ],
)
def test_state_tax_cites_the_wisconsin_exclusion_where_elected(
    state, draw, exclusion_cited
):
    """The state figure is always PolicyEngine-US's tax before refundable
    credits. Where PolicyEngine-US elects Wisconsin's retirement income
    exclusion at the chosen draw, it also cites the election and Wis. Stat.
    71.05(6)(b)54m."""
    result = run_us_drawdown_year(
        _inputs(state=state, draw_amount=draw), ElectionEngine()
    )
    citations = result.state_income_tax.citations
    assert _ids(citations) == [_STATE_TAX_ID] + (
        _WISCONSIN_EXCLUSION_IDS if exclusion_cited else []
    )
    assert ("Wis. Stat. 71.05(6)(b)54m" in _sources(citations)) is exclusion_cited


def test_the_money_to_spend_definition_has_no_state_exception():
    """PolicyEngine-US figures Wisconsin's retirement income exclusion inside
    the state tax that household_net_income nets, so money to spend ties to it
    in every state."""
    inputs = _inputs()
    envelope = build_us_drawdown_year_result(
        build_us_drawdown_year_scenario(inputs), inputs, _run(inputs)
    )
    definition = envelope.assumptions["money_to_spend_definition"]
    assert definition.endswith("without health benefits or costs")
    assert "Wisconsin" not in definition


def test_caveats_follow_the_inputs():
    plain = caveats_for(_inputs(), _run(_inputs()))
    assert not [c for c in plain if "Roth" in c]
    # At 71 they owe no minimum, so only the note on gifts to charity names one.
    named = [c for c in plain if "required minimum" in c]
    assert len(named) == 1 and "straight to a charity" in named[0]
    older = _inputs(
        you={
            "birth_year": 1951,
            "social_security": 24_000.0,
            "traditional_balance": 246_000.0,
        },
        draw_amount=4_000.0,
    )
    caveats = caveats_for(older, _run(older))
    assert [c for c in caveats if "Uniform Lifetime Table" in c]
    assert [c for c in caveats if "excise tax" in c]
    roth = _inputs(
        you={"birth_year": 1955, "social_security": 24_000.0, "roth_balance": 50_000.0},
        draw_source="roth",
        draw_amount=10_000.0,
    )
    assert [c for c in caveats_for(roth, _run(roth)) if "408A" in c]


@pytest.mark.parametrize(
    ("you_born", "spouse_born", "expected"),
    [
        # Your spouse, 76, owes the minimum; you, 65, owe none.
        (1961, 1950, ["If you, more than 10 years younger, are your spouse’s sole"]),
        (1950, 1961, ["If your spouse, more than 10 years younger, is your sole"]),
        # Both owe a minimum; only the older one has a spouse 11 years younger.
        (1952, 1941, ["If you, more than 10 years younger, are your spouse’s sole"]),
        (1951, 1961, []),
    ],
)
def test_the_joint_table_caveat_names_the_owner_with_a_younger_spouse(
    you_born, spouse_born, expected
):
    """The IRS Joint and Last Survivor Table serves an owner whose sole
    beneficiary is a spouse more than 10 years younger (26 CFR
    1.401(a)(9)-5(c)(2)), so the caveat names whoever owes that minimum."""
    inputs = _inputs(
        filing_status="married_filing_jointly",
        you={"birth_year": you_born, "traditional_balance": 300_000.0},
        spouse={"birth_year": spouse_born, "traditional_balance": 300_000.0},
        draw_amount=0.0,
    )
    caveats = caveats_for(inputs, _run(inputs))
    found = [c for c in caveats if "Joint and Last Survivor" in c]
    assert [
        c[: len(start)] for c, start in zip(found, expected, strict=False)
    ] == expected
    assert len(found) == len(expected)
    # The spouse has to be the sole beneficiary throughout the year
    # (1.401(a)(9)-5(c)(2)(ii)), which the inputs can't say (round 4).
    assert all("beneficiary all year" in c and "can be smaller" in c for c in found)


def test_rmd_caveats_follow_the_first_year_and_earnings():
    """A first-year shortfall owes no excise tax yet, so the excise caveat
    gives way to the April 1 deadline; earnings bring the still-working
    exception for a current employer's plan (26 USC 401(a)(9)(C))."""
    first = _inputs(
        you={
            "birth_year": 1953,
            "social_security": 24_000.0,
            "traditional_balance": 265_000.0,
        },
        draw_amount=0.0,
    )
    caveats = caveats_for(first, _run(first))
    assert not [c for c in caveats if "you owe an excise tax of 25%" in c]
    (wait,) = [c for c in caveats if "April 1, 2027" in c]
    assert "To convert" not in wait
    converting = first.model_copy(
        update={"you": first.you.model_copy(update={"roth_conversion": 4_000.0})}
    )
    (wait,) = [
        c for c in caveats_for(converting, _run(converting)) if "April 1, 2027" in c
    ]
    assert (
        "To convert to a Roth IRA in 2026, you need to take the minimum first" in wait
    )
    assert [c for c in caveats if "each 401(k) or other employer plan" in c]
    assert not [c for c in caveats if "still work" in c]
    working = first.model_copy(
        update={"you": first.you.model_copy(update={"earnings": 20_000.0})}
    )
    (still,) = [c for c in caveats_for(working, _run(working)) if "still work" in c]
    assert "401(a)(9)(C)" in still and "April 1" in still


def test_the_pension_fields_say_which_pensions_each_state_favors():
    """PolicyEngine-US gives taxable_public_pension_income a state's pension
    relief, so the field takes the pensions that state's law favors (indep-24
    #4, round 2 A2). Elsewhere, that is
    the federal government's and the state's own. The API can't know the state a
    caller has in mind, so the description gives every rule, in the page's
    order. Each clause is from the law it cites."""
    fields = USDrawdownPerson.model_fields
    government = fields["government_pension_income"].description
    assert government.startswith(
        "Taxable pension income for 2026 from the federal government, or from the "
        "household's state and its local governments. A pension from another "
        "state's government goes in pension_income."
    )
    rules = {
        "Alabama": ("any defined benefit pension", "private employer", "810-3-19-.04"),
        "Idaho": (
            "only a CSRS",
            "military retired pay",
            "retired Idaho city police officer's PERSI pension for work outside Social",
            "63-3022A(1)",
        ),
        "Massachusetts": ("no income tax", "doesn't tax Massachusetts's public"),
        "Minnesota": (
            "only military retired pay (Minn. Stat. 290.0132 subd. 21, which "
            "exempts it in full unless the person claims Minnesota's credit for "
            "past military service, though we apply the public pension limit of "
            "subd. 34)",
            "didn't pay into Social Security",
            "subd. 34(c)",
        ),
        "Missouri": ("any state's government pension", "143.124"),
        "Nebraska": ("only a federal CSRS annuity or military", "77-2716(15), (20)"),
        "New York": ("District of Columbia or a US territory", "612(c)(3)"),
    }
    starts = [government.index(f"{state}: ") for state in rules]
    assert starts == sorted(starts)
    clauses = [
        government[low:high] for low, high in itertools.zip_longest(starts, starts[1:])
    ]
    for clause, words in zip(clauses, rules.values(), strict=True):
        for word in words:
            assert word in clause, (word, clause)
    # FERS pays into Social Security, so three states tax it like any pension.
    assert "Idaho, Minnesota and Nebraska" in fields["pension_income"].description


def _unchecked(inputs) -> list[str]:
    return [c for c in caveats_for(inputs) if "haven’t checked how" in c]


@pytest.mark.parametrize("state", sorted(STATE_FIPS))
def test_a_state_whose_pension_rules_nobody_read_is_named(state):
    """Every state either has no income tax, is in the checked set with its law
    named, or gets the caveat when the household has a pension, a traditional
    withdrawal or a Roth conversion (round 2 A2 and S4). The nine without one are the states that
    tax no wage, pension or withdrawal income in 2026."""
    no_tax = {"AK", "FL", "NV", "NH", "SD", "TN", "TX", "WA", "WY"}
    checked = {"LA", "NC", "NE", "NY"}
    you = {"birth_year": 1955, "social_security": 24_000.0}
    saver = {**you, "traditional_balance": 100_000.0}
    cash = {"state": state, "draw_source": "cash", "draw_amount": 0.0}
    concerned = [
        _inputs(state=state, you=saver, draw_amount=0.0),
        _inputs(you={**saver, "other_traditional_withdrawals": 1.0}, **cash),
        _inputs(you={**you, "pension_income": 1.0}, **cash),
        _inputs(you={**you, "government_pension_income": 1.0}, **cash),
        _inputs(you={**saver, "roth_conversion": 1.0}, **cash),
    ]
    for inputs in concerned:
        caveats = _unchecked(inputs)
        if state in no_tax | checked:
            assert caveats == []
        else:
            name = INCOME_TAX_STATES[state]
            assert caveats == [
                "We haven’t checked how PolicyEngine-US taxes pensions, retirement "
                f"withdrawals and Roth conversions in {name} against the state’s own "
                "rules, so your state tax could differ."
            ]
    # No pension, traditional withdrawal or conversion: nothing to check.
    assert _unchecked(_inputs(you=saver, **cash)) == []
    assert _unchecked(_inputs(state=state, you=you, draw_amount=0.0)) == []


def test_north_carolina_and_louisiana_carry_their_own_caveats():
    """North Carolina exempts government retirees with five years of service at
    August 12, 1989, those who paid into its own 401(k) and 457 plans before
    then, and military retired pay after 20 years (G.S. 105-153.5(b)(5), (5a);
    NCDOR's Bailey page). Louisiana's $12,000 exemption at 65 counts IRA and
    401(k) withdrawals (La. R.S. 47:44.1(A); IT-540 code 06E), and
    PolicyEngine-US 2.145.6 gives it to pensions alone."""

    def found(text: str, **values) -> list[str]:
        return [c for c in caveats_for(_inputs(**values)) if text in c]

    you = {"birth_year": 1955, "traditional_balance": 100_000.0}
    for pension in ("pension_income", "government_pension_income"):
        (bailey,) = found("105-153.5(b)(5)", state="NC", you={**you, pension: 1.0})
        # Service counts as of the day; signing up had to come before it.
        assert "five years of service as of August 12, 1989" in bailey
        assert "457 plans if they signed up before that date" in bailey
        assert "105-153.5(b)(5a)" in bailey
        assert "Survivor Benefit Plan annuity" in bailey
        assert "railroad retirement benefits (105-153.5(b)(3))" in bailey
    assert found("105-153.5", state="NC", you=you, draw_account="workplace_plan")
    assert not found("105-153.5", state="NC", you=you)
    # A conversion from an exempt plan is exempt too (NCDOR's Bailey page).
    (moved,) = found("105-153.5", state="NC", you={**you, "roth_conversion": 1.0})
    assert "withdrawals and Roth conversions from the state’s own" in moved
    (exemption,) = found("47:44.1(A)", state="LA", you=you)
    assert "$12,000" in exemption and "Roth conversions" in exemption
    converting = {**you, "roth_conversion": 12_000.0}
    cash = {"draw_source": "cash", "draw_amount": 0.0}
    assert found("47:44.1(A)", state="LA", you=converting, **cash) == [exemption]
    pension_only = {"birth_year": 1955, "pension_income": 20_000.0}
    assert not found("47:44.1", state="LA", you=pension_only, draw_amount=0.0)


def test_minnesota_says_military_retired_pay_is_taxed_too_high():
    """Minnesota exempts it (Minn. Stat. 290.0132 subd. 21), and the field it
    goes in gets only the capped subtraction of subd. 34 (round 3)."""

    def found(state: str, **you) -> list[str]:
        inputs = _inputs(state=state, you={"birth_year": 1955, **you}, draw_amount=0.0)
        return [c for c in caveats_for(inputs) if "military" in c]

    (military,) = found("MN", government_pension_income=50_000.0)
    assert "subd. 21" in military and "lower than we show" in military
    # Subd. 21 limits the exemption to those who don't claim the credit.
    assert "unless you claim its credit for past military service" in military
    assert not found("MN", pension_income=50_000.0)
    assert not found("WI", government_pension_income=50_000.0)


@pytest.mark.parametrize(
    ("birth_year", "balance", "shown"),
    [
        (1952, 255_000.0, True),
        (1952, 0.0, False),
        (1953, 255_000.0, False),
        (1951, 255_000.0, False),
    ],
)
def test_someone_who_turned_73_last_year_hears_of_a_second_minimum(
    birth_year, balance, shown
):
    """2025's minimum could wait until April 1, 2026, and then falls due with
    2026's (26 CFR 54.4974-1(f)); neither can be converted (1.402(c)-2(f)(1))."""

    def found(**you) -> list[str]:
        person = {"birth_year": birth_year, "traditional_balance": balance, **you}
        inputs = _inputs(you=person, draw_amount=0.0)
        return [
            c for c in caveats_for(inputs, _run(inputs)) if "turned 73 in 2025" in c
        ]

    assert len(found()) == shown
    if shown:
        (plain,), (converting,) = found(), found(roth_conversion=1_000.0)
        assert "on top of the 2026 minimum (26 CFR 54.4974-1(f))" in plain
        assert "conversion limit" not in plain
        assert "your conversion limit can be lower than we allow" in converting
        spouse = _inputs(
            filing_status="married_filing_jointly",
            you={"birth_year": 1955},
            spouse={"birth_year": birth_year, "traditional_balance": balance},
            draw_amount=0.0,
        )
        theirs = [c for c in caveats_for(spouse, _run(spouse)) if "turned 73" in c]
        assert len(theirs) == 1 and theirs[0].startswith("Your spouse turned 73")


def test_money_that_leaves_a_traditional_account_untaxed_is_named():
    """We tax all of a withdrawal or conversion, though a return of
    contributions never deducted isn't income (26 USC 408(d)(1), (2)), and a gift
    straight from an IRA to a charity counts toward the minimum without being
    income (408(d)(8); 26 CFR 1.408-8(g)(1))."""

    def named(words: str, **values) -> bool:
        inputs = _inputs(**values)
        return any(words in c for c in caveats_for(inputs, _run(inputs)))

    cash = {"draw_source": "cash", "draw_amount": 0.0}
    saver = {"birth_year": 1955, "traditional_balance": 100_000.0}
    deducted, charity = "you didn’t deduct", "straight to a charity"
    assert named(deducted, you=saver)
    assert not named(deducted, you=saver, **cash)
    assert named(deducted, you={**saver, "roth_conversion": 1.0}, **cash)
    assert named(deducted, you={**saver, "other_traditional_withdrawals": 1.0}, **cash)
    # Someone born in 1956 can turn 70½ in 2026; someone born in 1957 can't.
    for born, shown in ((1950, True), (1954, True), (1956, True), (1957, False)):
        assert named(charity, you={**saver, "birth_year": born}) is shown
    assert not named(charity, you={"birth_year": 1950}, **cash)


def test_state_tax_on_interest_is_named_where_a_state_taxes_income():
    """Many states leave out US obligations' interest and tax other states'
    bonds (N.C. Gen. Stat. 105-153.5(b)(1), (c)(1); N.Y. Tax Law 612(b)(1),
    (c)(1)). The inputs don't say whose bonds they are."""

    def found(state: str, **interest) -> list[bool]:
        caveats = caveats_for(_inputs(state=state, **interest))
        words = ("US Treasury securities", "interest on other states’ bonds")
        return [any(word in c for c in caveats) for word in words]

    both = {"taxable_interest": 1.0, "tax_exempt_interest": 1.0}
    assert found("NC") == [False, False]
    assert found("NC", taxable_interest=1.0) == [True, False]
    assert found("NC", tax_exempt_interest=1.0) == [False, True]
    assert found("TX", **both) == [False, False]
    # PolicyEngine-US already adds all tax-exempt interest in Illinois.
    assert found("IL", **both) == [True, False]


@pytest.mark.parametrize(
    ("traditional", "cash", "shown"),
    [
        (2_400.0, 0.0, True),  # $1,920 at 80%
        (2_500.0, 0.0, True),  # $2,000 exactly, still within the limit
        (2_501.0, 0.0, False),
        (2_000.0, 0.0, False),  # within it at full balance
        (0.0, 2_400.0, False),  # cash counts in full
        (240.05, 1_807.96, True),  # $192.04 and $1,807.96: $2,000 to the cent
        (240.05, 1_807.97, False),
    ],
)
def test_colorado_counts_a_retirement_account_after_tax(traditional, cash, shown):
    """9 CCR 2503-5 3.520.73 B.1: the balance less the tax due, or less 20%."""
    you = {"birth_year": 1958, "traditional_balance": traditional}
    inputs = _inputs(state="CO", you=you, cash_savings=cash, draw_amount=0.0)
    assert any("3.520.73 B.1" in c for c in caveats_for(inputs)) is shown


@pytest.mark.parametrize(
    ("spouse_balance", "shown"),
    [
        (0.0, True),  # $2,800 of $3,500 counts, within a couple's $3,000
        (250.0, True),  # $3,000 of $3,750, exactly the limit
        (3_000.0, False),  # $5,200 of $6,500, though each has under $3,000
    ],
)
def test_colorado_adds_up_a_couples_accounts_after_tax(spouse_balance, shown):
    """9 CCR 2503-5 3.520.72 A counts both spouses' resources together."""
    inputs = _inputs(
        state="CO",
        filing_status="married_filing_jointly",
        you={"birth_year": 1958, "traditional_balance": 3_500.0},
        spouse={"birth_year": 1958, "traditional_balance": spouse_balance},
        draw_amount=0.0,
    )
    assert any("3.520.73 B.1" in c for c in caveats_for(inputs)) is shown


def test_new_yorks_caveats_follow_plans_and_annuities():
    """New York's $20,000 exclusion covers only periodic payments from an
    employer's plan, qualifying ones from a self-employed person's own, and no
    annuity bought outside a retirement plan (N.Y. Tax Law 612(c)(3-a); 20
    NYCRR 112.3(c)(2)(i)(b), (c), (ii)). Payments from the
    federal Thrift Savings Plan or a plan a New York government employer paid
    into are exempt, lump sums included (612(c)(3); 112.3(c)(1)(i);
    TSB-A-17(1)I). We tax every workplace withdrawal and give the exclusion to
    all of pension_income (round 2 A3)."""

    def found(inputs) -> list[str]:
        return [c for c in caveats_for(inputs, _run(inputs)) if "20 NYCRR" in c]

    you = {"birth_year": 1959, "traditional_balance": 100_000.0}
    plan = _inputs(state="NY", you=you, draw_account="workplace_plan")
    (periodic,) = found(plan)
    for words in (
        "up to $20,000 a year of regular payments",
        "the plan of someone who works for themselves, such as a Keogh",
        "unless special lump-sum averaging taxes them or the money went in after",
        "112.3(c)(2)(ii)",
        "Thrift Savings Plan",
        "TSB-A-17(1)I",
    ):
        assert words in periodic, words
    other = {**you, "other_traditional_withdrawals": 1_000.0}
    other = {**other, "other_withdrawals_account": "workplace_plan"}
    assert found(_inputs(state="NY", you=other)) == [periodic]
    pension = {**you, "pension_income": 10_000.0}
    (annuity,) = found(_inputs(state="NY", you=pension))
    assert "112.3(c)(2)(i)(c)" in annuity and "annuity you bought" in annuity
    # Form IT-201-I, line 29, and New York's page for retired people.
    assert "domestic relations order" in annuity and "railroad" in annuity
    # The exclusion covers a conversion from an IRA, not a one-off one from a
    # workplace plan (TSB-M-98(7)I; 112.3(c)(2)(i)(b)).
    converting = {**you, "roth_conversion": 50_000.0}
    cash = {"draw_source": "cash", "draw_amount": 0.0}
    (conversion,) = found(_inputs(state="NY", you=converting, **cash))
    assert "TSB-M-98(7)I" in conversion and "higher than we show" in conversion
    # A pension the state or the federal government pays is exempt anyway.
    government = {**you, "government_pension_income": 10_000.0}
    for person in (you, government):
        assert found(_inputs(state="NY", you=person)) == []
    assert found(_inputs(state="NJ", you=pension, draw_account="workplace_plan")) == []


def test_the_rule_changes_take_out_only_the_sources_we_name(monkeypatch):
    """Each list keeps every other source in order. A PolicyEngine-US release
    that no longer lists one of ours stops the calculator, so the change gets
    reviewed. The real lists are checked in
    test_drawdown_us_policyengine.py."""
    new_york = "gov.states.ny.tax.income.agi.subtractions.pension_exclusion.sources"
    ssi = "gov.ssa.ssi.income.sources.unearned"
    lists = {
        ssi: ["a", "retirement_distributions", "interest_income", "dividend_income"],
        new_york: ["b", "taxable_401k_distributions", "taxable_403b_distributions"],
    }
    parameters = SimpleNamespace(get_child=lambda path: lambda instant: lists[path])
    package = SimpleNamespace(system=SimpleNamespace(parameters=parameters))
    monkeypatch.setitem(sys.modules, "policyengine_us", package)
    monkeypatch.setitem(sys.modules, "policyengine_us.system", package)
    assert rule_changes(2026) == {
        ssi: {"2026-01-01": ["a"]},
        new_york: {"2026-01-01": ["b", "taxable_403b_distributions"]},
    }
    lists[new_york].remove("taxable_401k_distributions")
    with pytest.raises(RuntimeError, match="no longer lists taxable_401k"):
        rule_changes(2026)


def test_the_minimum_caveat_pools_iras_and_403bs_each_apart():
    """An IRA minimum can come from any traditional IRA the person owns, but
    not from a Roth IRA, one they inherited or a workplace plan (26 CFR
    1.408-8(e); round 2 A9). A 403(b) minimum can come from any of their own
    403(b)s (1.403(b)-6(e)(7)), and each other employer plan pays its own
    (1.401(a)(9)-1(a)(2)). A 403(b) is a workplace plan here, so the caveat
    can't say every workplace plan pays its own (indep-24 #8). The draw
    comes from an IRA: a workplace-plan draw leaves the minimum out."""
    older = _inputs(
        you={"birth_year": 1952, "traditional_balance": 100_000.0},
        draw_account="ira",
        draw_amount=5_000.0,
    )
    (pooling,) = [
        c for c in caveats_for(older, _run(older)) if "Uniform Lifetime Table" in c
    ]
    assert pooling == (
        "We figure required minimum distributions from the IRS Uniform Lifetime "
        "Table, as if each person’s whole traditional balance sat in their own "
        "traditional IRAs. You can take that minimum from any traditional IRA you "
        "own, but not from a Roth IRA, an inherited IRA or a workplace plan. A "
        "403(b)’s minimum can come from any of your own 403(b)s, and each 401(k) or "
        "other employer plan must pay out its own (26 CFR 1.408-8(e); "
        "1.403(b)-6(e)(7); 1.401(a)(9)-1(a)(2))."
    )
    assert "each workplace plan" not in pooling


def test_the_excise_caveat_says_what_the_lower_rate_takes():
    """round 2 A12: 26 USC 4974(e)(1) cuts the rate to 10% only for someone who
    takes the missed amount and files a return showing the tax within the
    correction window, which ends at the latest with the second tax year after
    the one the tax is imposed in ((e)(2)(C)): 2028 for a 2026 shortfall. The
    IRS can waive the tax for reasonable error ((d))."""
    you = {"birth_year": 1952, "traditional_balance": 255_000.0}
    inputs = _inputs(you=you, draw_amount=0.0)
    (excise,) = [
        c for c in caveats_for(inputs, _run(inputs)) if "excise tax of 25%" in c
    ]
    for words in (
        "drops to 10% if you",
        "take the missed amount from your traditional IRAs and file a return",
        "December 31, 2028",
        "notice of deficiency (26 USC 4974(e))",
        "4974(d)",
        "leave it out of your taxes and money to spend",
    ):
        assert words in excise, words
    field = USRequiredMinimum.model_fields["excise_tax_on_shortfall"].description
    assert "a return showing the tax is filed" in field
    for text in (excise, field):
        assert "in time" not in text


def test_medicare_caveat_names_projections_until_policyengine_us_holds_the_year():
    """The stand-in, like PolicyEngine-US 2.145.6, holds Medicare's own figures
    through 2026, so the 2028 caveat calls its lines and amounts projections and
    says what they rest on. Once PolicyEngine-US holds the premium year's, the
    caveat names Medicare's. The envelope's medicare_lines_and_amounts
    assumption follows the same two branches (review-w W5)."""

    def lines_and_amounts(result) -> str:
        scenario = build_us_drawdown_year_scenario(inputs)
        envelope = build_us_drawdown_year_result(scenario, inputs, result)
        return envelope.assumptions["medicare_lines_and_amounts"]

    inputs = _inputs()
    result = _run(inputs)
    surcharge = result.medicare_surcharge
    assert surcharge.published_year < surcharge.premium_year
    assert lines_and_amounts(result) == (
        "PolicyEngine-US's projections for 2028; the latest CMS figures it holds "
        "are for 2026"
    )
    assert [c for c in caveats_for(inputs, result) if "1395r(i)(4)" in c] == [
        "Social Security uses your 2026 income to set the extra you pay for Medicare "
        "in 2028 (42 USC 1395r(i)(4)). If your income later falls significantly because "
        "your spouse dies, you marry or divorce, or you have another major "
        "life-changing event its rules list, you can ask it to use a more recent year (1395r(i)(4)(C)). We apply PolicyEngine-US’s projections of "
        "Medicare’s 2028 income lines and amounts. PolicyEngine-US holds Medicare’s "
        "figures through 2026. The projected lines count only the inflation figures "
        "PolicyEngine-US holds, while the law counts inflation through August 2027 "
        "(42 USC 1395r(i)(5)). The amounts follow the Medicare Trustees’ projected "
        "premiums (42 USC 1395r(i)(3), 1395w-113(a)(7)). Medicare’s own figures can "
        "differ. We assume everyone on Medicare has Part D drug coverage and so pays "
        "its income-related amount too."
    ]
    published = result.model_copy(
        update={
            "medicare_surcharge": surcharge.model_copy(
                update={"published_year": surcharge.premium_year}
            )
        }
    )
    assert [c for c in caveats_for(inputs, published) if "1395r(i)(4)" in c] == [
        "Social Security uses your 2026 income to set the extra you pay for Medicare "
        "in 2028 (42 USC 1395r(i)(4)). If your income later falls significantly because "
        "your spouse dies, you marry or divorce, or you have another major "
        "life-changing event its rules list, you can ask it to use a more recent year (1395r(i)(4)(C)). We apply Medicare’s 2028 income lines and "
        "amounts. We assume everyone on Medicare has Part D drug coverage and so pays "
        "its income-related amount too."
    ]
    assert lines_and_amounts(published) == "CMS's 2028"
    # A release that holds a later year still applies the premium year's.
    later = result.model_copy(
        update={
            "medicare_surcharge": surcharge.model_copy(
                update={"published_year": surcharge.premium_year + 1}
            )
        }
    )
    assert lines_and_amounts(later) == "CMS's 2028"


# What every Medicare projection sentence says of the inflation the
# projected lines count (review-w F5): true for any PolicyEngine-US release,
# whenever it last added a CPI-U month.
_PROJECTED_LINES = (
    "The projected lines count only the inflation figures PolicyEngine-US holds, "
    "while the law counts inflation through August 2027"
)


def test_every_medicare_projection_sentence_says_what_policyengine_us_holds():
    """The program catalog's caveat, the medicare_surcharge output and the
    published_year field say what PolicyEngine-US holds, not what Medicare
    has or hasn't set (review-w F2), and the caveat and field name the
    inflation the projected lines count in the same words (F5). The page
    says the same (app/src/lib/us-drawdown.test.ts)."""
    program = {p.id: p for p in list_programs()}["us_drawdown_year"]
    (medicare,) = [c for c in program.caveats if "Medicare’s 2028" in c]
    assert medicare == (
        "Applies PolicyEngine-US’s projections of Medicare’s 2028 income lines and "
        f"amounts until it holds Medicare’s own. {_PROJECTED_LINES}."
    )
    (surcharge,) = [o for o in program.outputs if o.name == "medicare_surcharge"]
    assert "until it holds Medicare's own" in surcharge.description
    field = USMedicareSurcharge.model_fields["published_year"].description
    assert "count only the inflation figures PolicyEngine-US holds" in field
    texts = [*program.caveats, surcharge.description, field]
    assert not [t for t in texts if "hasn" in t or "BLS" in t]


# Two brackets of an IRMAA file as PolicyEngine-US writes them: a field lists
# its values by date, or under ``values`` beside its uprating metadata.
_IRMAA_FILE = """
brackets:
  - threshold:
      2015-01-01: 0
      2026-01-01: 0
    amount:
      2015-01-01: 0
      2026-01-01: 0
  - threshold:
      2025-01-01: 106_001
      2026-01-01: 109_001
    amount:
      values:
        2025-01-01: 74.0
        2026-01-01: 81.2
      metadata:
        uprating:
          parameter: calibration.gov.hhs.cms.medicare_part_b_premium_per_enrollee
"""


def test_medicare_published_year_is_the_last_year_every_irmaa_file_holds():
    """PolicyEngine-US projects the IRMAA lines and amounts when it loads them,
    so a loaded value can't show whether Medicare published it; the files can.
    The published year is the last year every threshold and amount in every
    file holds, so a file or field that stops a year early sets it."""
    assert latest_year_in_every_file([_IRMAA_FILE, _IRMAA_FILE]) == 2026
    amount_ends_early = _IRMAA_FILE.replace("        2026-01-01: 81.2\n", "")
    assert latest_year_in_every_file([_IRMAA_FILE, amount_ends_early]) == 2025
    line_ends_early = _IRMAA_FILE.replace("      2026-01-01: 109_001\n", "")
    assert latest_year_in_every_file([line_ends_early, _IRMAA_FILE]) == 2025


def test_the_zero_bracket_and_undated_keys_leave_the_published_year_alone():
    """The first bracket of each IRMAA file, no surcharge below the first
    line, holds only zeros, and PolicyEngine-US's files have skipped years
    in it (part_b/irmaa/single.yaml goes from 2015 to 2024), so it carries
    no year of Medicare's figures; a stale one leaves the published year
    where the other brackets put it. Dates load as text, as
    PolicyEngine-core loads its parameter files
    (policyengine_core/parameters/config.py), so a 0000-01-01 key, which
    other PolicyEngine-US files use, reads as year 0 instead of raising
    (review-w W3)."""
    zero_bracket = """      2015-01-01: 0
      2026-01-01: 0
"""
    stale = _IRMAA_FILE.replace(zero_bracket, "      2015-01-01: 0\n")
    assert latest_year_in_every_file([stale, _IRMAA_FILE]) == 2026
    undated = _IRMAA_FILE.replace(zero_bracket, "      0000-01-01: 0\n")
    assert latest_year_in_every_file([undated, _IRMAA_FILE]) == 2026
    # A bracket with figures still sets the year, whatever its keys.
    figures_undated = _IRMAA_FILE.replace(
        "      2025-01-01: 106_001\n      2026-01-01: 109_001\n",
        "      0000-01-01: 106_001\n",
    )
    assert latest_year_in_every_file([figures_undated, _IRMAA_FILE]) == 0


@pytest.mark.parametrize("workplace_draw", [True, False])
def test_workplace_withdrawals_do_not_satisfy_a_pooled_minimum(workplace_draw):
    inputs = _inputs(
        filing_status="married_filing_jointly",
        you={
            "birth_year": 1952,
            "traditional_balance": 255_000,
            "other_traditional_withdrawals": 5_000,
            "other_withdrawals_account": "ira" if workplace_draw else "workplace_plan",
        },
        spouse={"birth_year": 1952, "traditional_balance": 255_000},
        draw_account="workplace_plan" if workplace_draw else "ira",
        draw_amount=5_000,
    )
    result = _run(inputs)
    assert [minimum.person for minimum in result.required_minimums] == ["spouse"]
    assert not any(m.kind == "required_minimum_reached" for m in result.markers)
    (omitted,) = [
        c for c in caveats_for(inputs, result) if "chose a workplace plan" in c
    ]
    chosen = "draw" if workplace_draw else "other withdrawals"
    assert omitted.startswith(f"You chose a workplace plan for your {chosen}. ")
    assert "we leave out your minimum" in omitted


@pytest.mark.parametrize("who", ["you", "spouse"])
def test_a_workplace_plan_leaves_the_minimum_out_even_for_no_draw(who):
    """round 2 A11: choosing a workplace plan leaves the minimum out at any
    draw, $0 included, so the caveat names the choice, not withdrawals that
    may not exist. It names the draw, the other withdrawals or both."""
    whose = "your" if who == "you" else "your spouse’s"

    def caveats(**person) -> list[str]:
        saver = {"birth_year": 1952, "traditional_balance": 255_000.0, **person}
        other = {"birth_year": 1960}
        inputs = _inputs(
            filing_status="married_filing_jointly",
            you=saver if who == "you" else other,
            spouse=other if who == "you" else saver,
            draw_owner=who,
            draw_account="workplace_plan",
            draw_amount=0.0,
        )
        result = _run(inputs)
        assert result.required_minimums == []
        found = caveats_for(inputs, result)
        assert not [c for c in found if "withdrawals come from" in c]
        return [c for c in found if "chose a workplace plan" in c]

    assert caveats() == [
        f"You chose a workplace plan for {whose} draw. Each workplace plan can owe "
        "its own required minimum, and one traditional balance can’t tell us what "
        f"each owes, so we leave out {whose} minimum, any shortfall and the excise "
        "tax, whatever amount you draw."
    ]
    (both,) = caveats(
        other_traditional_withdrawals=5_000.0,
        other_withdrawals_account="workplace_plan",
    )
    assert f"for {whose} draw and other withdrawals. " in both
    # An IRA's withdrawals beside a workplace-plan draw leave only the draw.
    (draw_only,) = caveats(other_traditional_withdrawals=5_000.0)
    assert f"for {whose} draw. " in draw_only
    # Nobody under 73 owes a minimum to leave out.
    assert caveats(birth_year=1959) == []


@pytest.mark.parametrize(
    "unused",
    [
        # The form keeps the kind of account after the draw moves elsewhere,
        # and after the other withdrawals are cleared.
        {"draw_source": "roth", "draw_account": "workplace_plan"},
        {"draw_source": "cash", "draw_account": "workplace_plan"},
        {"other_withdrawals_account": "workplace_plan"},
    ],
)
def test_a_workplace_plan_nobody_draws_from_leaves_the_minimum_in(unused):
    unused = dict(unused)
    other = {key: unused.pop(key) for key in list(unused) if key.startswith("other_")}
    you = {"birth_year": 1952, "traditional_balance": 255_000.0, **other}
    inputs = _inputs(you=you, draw_amount=0.0, **unused)
    result = _run(inputs)
    (minimum,) = result.required_minimums
    assert (minimum.amount, minimum.shortfall) == (10_000.0, 10_000.0)
    assert not [c for c in caveats_for(inputs, result) if "workplace plan for" in c]


@pytest.mark.parametrize("who", ["you", "spouse"])
@pytest.mark.parametrize("account", ["ira", "workplace_plan"])
def test_someone_still_working_is_told_their_plan_may_let_them_wait(who, account):
    """26 USC 401(a)(9)(C); 26 CFR 1.401(a)(9)-2(b). Someone drawing from the
    plan itself, whom the wait fits best, heard nothing of it (round 3)."""

    def waits(**person) -> list[str]:
        saver = {
            "birth_year": 1950,
            "traditional_balance": 255_000.0,
            "earnings": 40_000.0,
            **person,
        }
        other = {"birth_year": 1960, "earnings": 40_000.0}
        inputs = _inputs(
            filing_status="married_filing_jointly",
            you=saver if who == "you" else other,
            spouse=other if who == "you" else saver,
            draw_owner=who,
            draw_account=account,
            draw_amount=0.0,
        )
        return [c for c in caveats_for(inputs, _run(inputs)) if "allows a delay" in c]

    works = (
        "you still work for the employer whose plan holds part of your balance, and own"
        if who == "you"
        else "your spouse still works for the employer whose plan holds part of their "
        "balance, and owns"
    )
    whole = ", and we figure the minimum on the whole balance"
    assert waits() == [
        f"If {works} 5% or less of the business, and the plan allows a delay, that "
        "plan’s minimum can wait until April 1 of the year after retirement (26 USC "
        "401(a)(9)(C)). IRAs get no such delay"
        f"{whole if account == 'ira' else ''}."
    ]
    assert waits(earnings=0.0) == []
    assert waits(birth_year=1959) == []


@pytest.mark.parametrize("state", ["NY", "NC"])
def test_one_spouses_plan_beside_the_others_withdrawals_names_no_plan(state):
    """Your plan is empty and your spouse's withdrawals come from an IRA, so
    nobody withdraws from a plan (round 3)."""

    def named(balance: float) -> list[str]:
        inputs = _inputs(
            state=state,
            filing_status="married_filing_jointly",
            you={"birth_year": 1960, "traditional_balance": balance},
            spouse={
                "birth_year": 1960,
                "traditional_balance": 50_000.0,
                "other_traditional_withdrawals": 5_000.0,
            },
            draw_account="workplace_plan",
            draw_amount=0.0,
        )
        return [
            c
            for c in caveats_for(inputs)
            if "from a workplace plan in New York" in c or "401(k) and 457" in c
        ]

    assert named(0.0) == []
    assert len(named(50_000.0)) == 1


@pytest.mark.parametrize("who", ["you", "spouse"])
def test_withdrawals_beyond_the_traditional_balance_are_refused(who):
    """Other traditional withdrawals and a Roth conversion come out of the
    traditional balance, so together they can't exceed it. Otherwise SSI would
    leave out of income withdrawals that no counted resource stands behind."""
    person = {
        "birth_year": 1950,
        "social_security": 24_000.0,
        "traditional_balance": 50_000.0,
        "other_traditional_withdrawals": 30_000.0,
        "roth_conversion": 20_000.0,
    }
    plain = {"birth_year": 1950, "social_security": 24_000.0}
    couple = {"filing_status": "married_filing_jointly", "draw_amount": 0.0}
    couple = {**couple, "draw_owner": who}
    at_balance = (
        _inputs(you=person, spouse=plain, **couple)
        if who == "you"
        else _inputs(you=plain, spouse=person, **couple)
    )
    assert source_balance(at_balance) == 0.0
    over = {**person, "roth_conversion": 20_000.01}
    with pytest.raises(ValidationError, match="more than"):
        if who == "you":
            _inputs(you=over, spouse=plain, **couple)
        else:
            _inputs(you=plain, spouse=over, **couple)


def test_ssi_caveats_follow_the_inputs():
    """The SSI caveats appear where they apply: regular payments from a
    workplace plan for anyone with a traditional balance, the current-job plan
    for anyone who also works, turning 65 during the year, and the Colorado
    couple's Old Age Pension."""

    def found(text: str, inputs: USDrawdownYearInput) -> list[str]:
        return [c for c in caveats_for(inputs) if text in c]

    plain = _inputs()
    assert found("POMS SI 01120.210 B, E.1", plain)
    assert not found("SI 01120.210 C.1", plain)
    assert not found("as 65 for all of 2026", plain)
    assert not found("Old Age Pension", plain)

    no_traditional = _inputs(
        you={"birth_year": 1955, "social_security": 24_000.0, "roth_balance": 1.0},
        draw_source="roth",
        draw_amount=0.0,
    )
    assert not found("POMS SI 01120.210 B, E.1", no_traditional)

    working = _inputs(
        you={
            "birth_year": 1955,
            "social_security": 24_000.0,
            "traditional_balance": 600_000.0,
            "earnings": 20_000.0,
        }
    )
    (current_job,) = found("SI 01120.210 C.1", working)
    assert "your current job" in current_job

    spouse_works = _inputs(
        filing_status="married_filing_jointly",
        spouse={
            "birth_year": 1958,
            "traditional_balance": 10_000.0,
            "earnings": 20_000.0,
        },
    )
    (current_job,) = found("SI 01120.210 C.1", spouse_works)
    assert "your spouse’s traditional balance" in current_job

    turning_65 = _inputs(
        you={
            "birth_year": 1961,
            "social_security": 24_000.0,
            "traditional_balance": 600_000.0,
        }
    )
    (aged,) = found("as 65 for all of 2026", turning_65)
    assert aged.startswith("PolicyEngine-US treats you")

    colorado = _inputs(
        state="CO",
        filing_status="married_filing_jointly",
        spouse={"birth_year": 1956, "social_security": 6_000.0},
    )
    assert found("3.520.72 A", colorado)
    assert not found("3.520.72 A", _inputs(state="CO"))
    no_savings = _inputs(
        state="CO",
        filing_status="married_filing_jointly",
        you={"birth_year": 1956, "social_security": 6_000.0},
        spouse={"birth_year": 1956, "social_security": 6_000.0},
        draw_source="cash",
        draw_amount=0.0,
    )
    assert not found("3.520.72 A", no_savings)


def test_own_savings_is_what_each_person_brings_to_policyengine_us():
    """Each person's own savings are their traditional and Roth balances, and
    for the first person the household's cash and investments too."""
    inputs = _inputs(
        filing_status="married_filing_jointly",
        you={"birth_year": 1956, "traditional_balance": 1_000.0, "roth_balance": 2.0},
        spouse={"birth_year": 1956, "traditional_balance": 30.0, "roth_balance": 4.0},
        cash_savings=500.0,
        taxable_balance=60.0,
        draw_amount=0.0,
    )
    assert own_savings(inputs, "you", inputs.you) == 1_562.0
    assert own_savings(inputs, "spouse", inputs.spouse) == 34.0


@given(households())
def test_ssi_countable_resources_are_own_savings(inputs):
    """Each person's ssi_countable_resources is own_savings, the figure the
    Colorado caveats test, so the two can't drift apart."""
    situation = build_situation(inputs, np.zeros(1))
    for who, person in inputs.people:
        resources = situation["people"][f"{who}_0"]["ssi_countable_resources"]
        assert resources[str(inputs.tax_year)] == own_savings(inputs, who, person)


# Four accounts whose cents add to exactly $2,000.00. Added as floats in the
# order own_savings once took them, (165.43 + 186.79) + (1,139.91 + 507.87),
# they come to 2000.0000000000002, over Colorado's limit (review-w W1).
_AT_THE_LIMIT_IN_FOUR_ACCOUNTS = {
    "state": "CO",
    "you": {
        "birth_year": 1956,
        "social_security": 6_000.0,
        "traditional_balance": 165.43,
        "roth_balance": 186.79,
    },
    "cash_savings": 1_139.91,
    "taxable_balance": 507.87,
    "draw_amount": 0.0,
}


@example(_inputs(**_AT_THE_LIMIT_IN_FOUR_ACCOUNTS))
@given(households())
def test_own_savings_add_up_exactly(inputs):
    """Each person's own savings are the exact decimal sum of their accounts,
    as eggnest.money adds amounts in whole cents, so savings that add to
    exactly a limit equal it."""
    for who, person in inputs.people:
        amounts = [person.traditional_balance, person.roth_balance]
        if who == "you":
            amounts += [inputs.cash_savings, inputs.taxable_balance]
        exact = sum(Decimal(repr(amount)) for amount in amounts)
        assert own_savings(inputs, who, person) == float(exact)


def test_colorado_withdrawal_caveat_follows_the_old_age_pension_limits():
    """PolicyEngine-US counts retirement withdrawals, Roth ones included, as
    income for Colorado's Old Age Pension, which reads its own income sources
    and so isn't reached by the SSI reform. The withdrawal caveat (it cites
    9 CCR 2503-5 3.520.785 B.2) appears for a Colorado household where the
    pension can pay someone, as PolicyEngine-US tests it (co_oap_eligible):
    a person whose own savings are at or under the limit for their claim,
    $2,000 alone or $3,000 in a couple (3.520.72 A), with a traditional or
    Roth balance somewhere in the household. The couple caveat (3.520.72 A)
    adds that PolicyEngine-US deems the other spouse's withdrawals to that
    pension (3.534 B) only where the other spouse has a retirement balance:
    a cash draw sets no income, and nothing is deemed from the spouse who
    gets the pension."""

    def found(text: str, inputs: USDrawdownYearInput) -> list[str]:
        return [c for c in caveats_for(inputs) if text in c]

    def single(
        state: str = "CO",
        draw_source: str = "traditional",
        cash: float = 0.0,
        **accounts,
    ) -> USDrawdownYearInput:
        return _inputs(
            state=state,
            you={"birth_year": 1956, "social_security": 6_000.0, **accounts},
            cash_savings=cash,
            draw_source=draw_source,
            draw_amount=0.0,
        )

    withdrawal = "3.520.785 B.2"
    (caveat,) = found(withdrawal, single(traditional_balance=1_500.0))
    assert caveat.startswith("PolicyEngine-US counts IRA, 401(k) and Roth")
    # The 12-month average for income that varies is G.2.d (review-w F6).
    assert "varies (3.520.781 G, G.2.d)" in caveat
    assert found(withdrawal, single(draw_source="roth", roth_balance=1_500.0))
    # PolicyEngine-US pays at the limit and not a cent over it.
    assert found(withdrawal, single(traditional_balance=2_000.0))
    assert not found(withdrawal, single(traditional_balance=2_000.01))
    assert not found(withdrawal, single(traditional_balance=2_500.0))
    # The first person's own savings include the household's cash.
    assert found(withdrawal, single(traditional_balance=1_000.0, cash=1_000.0))
    assert not found(withdrawal, single(traditional_balance=1_000.0, cash=1_000.01))
    # Four accounts whose cents add to exactly the limit (review-w W1).
    four = _inputs(**_AT_THE_LIMIT_IN_FOUR_ACCOUNTS)
    assert own_savings(four, "you", four.you) == 2_000.0
    assert found(withdrawal, four)
    assert not found(withdrawal, _inputs(state="CO"))
    assert not found(withdrawal, single(state="TX", traditional_balance=1_500.0))
    assert not found(withdrawal, single(draw_source="cash", cash=1_500.0))

    def couple(you: dict, spouse: dict, **household) -> USDrawdownYearInput:
        return _inputs(
            state="CO",
            filing_status="married_filing_jointly",
            you={"birth_year": 1956, "social_security": 6_000.0, **you},
            spouse={"birth_year": 1956, "social_security": 6_000.0, **spouse},
            draw_amount=0.0,
            **household,
        )

    deeming = "3.534 B"
    you_hold_it = couple({"traditional_balance": 600_000.0}, {})
    assert found(withdrawal, you_hold_it)
    (a1,) = found("3.520.72 A", you_hold_it)
    assert deeming in a1
    # The spouse's own savings at the couple limit, and a cent over it.
    at_limit = couple({"traditional_balance": 600_000.0}, {"roth_balance": 3_000.0})
    assert found(withdrawal, at_limit)
    over = couple({"traditional_balance": 600_000.0}, {"roth_balance": 3_000.01})
    assert not found(withdrawal, over)
    assert not found(deeming, over)
    # Your four accounts add to exactly the couple limit, which float addition
    # put at 3000.0000000000005, and your spouse is a cent over it, so only
    # you are within it (review-w W1).
    four_in_a_couple = couple(
        {"traditional_balance": 112.79, "roth_balance": 259.01},
        {"roth_balance": 3_000.01},
        cash_savings=22.09,
        taxable_balance=2_606.11,
    )
    assert own_savings(four_in_a_couple, "you", four_in_a_couple.you) == 3_000.0
    assert found(withdrawal, four_in_a_couple)
    (a1,) = found("3.520.72 A", four_in_a_couple)
    assert deeming in a1
    # The A1 pin's household: cash only, so nothing to withdraw.
    cash_only = couple({}, {}, cash_savings=5_800.0, draw_source="cash")
    assert found("3.520.72 A", cash_only)
    assert not found(deeming, cash_only)
    assert not found(withdrawal, cash_only)
    # Only the spouse who can get the pension holds a retirement balance:
    # their own withdrawals lower it, and nothing is deemed from you.
    spouse_holds_it = couple(
        {}, {"traditional_balance": 1_000.0}, cash_savings=5_800.0, draw_source="cash"
    )
    assert found(withdrawal, spouse_holds_it)
    assert found("3.520.72 A", spouse_holds_it)
    assert not found(deeming, spouse_holds_it)


def _with_state_benefits(
    result, chosen: float, no_draw: float, program: str = "household_state_benefits"
):
    """``result`` with ``program`` set by hand at the chosen draw and with no
    draw; the stand-in pays no state benefits."""

    def paid(outcome, amount: float):
        programs = {**outcome.benefits_by_program, program: amount}
        return outcome.model_copy(update={"benefits_by_program": programs})

    return result.model_copy(
        update={
            "at_chosen_draw": paid(result.at_chosen_draw, chosen),
            "with_no_draw": paid(result.with_no_draw, no_draw),
        }
    )


def test_colorado_withdrawal_caveat_needs_the_pension_given_a_result():
    """Given a result, the Colorado withdrawal caveat (9 CCR 2503-5
    3.520.785 B.2) appears only where it can bear on that result: where
    PolicyEngine-US's state benefits, which in Colorado hold the Old Age
    Pension (co_oap), pay at the chosen draw or with no draw, or where
    someone in the household has other traditional withdrawals, which no
    draw leaves out and which can have ended the pension in every row.
    Without a result the inputs alone decide, as before. The stand-in pays
    no state benefits, so the cases where the pension pays set
    household_state_benefits on the stand-in's result by hand (review-w F1).
    """
    withdrawal = "3.520.785 B.2"

    def found(inputs: USDrawdownYearInput, result=None) -> list[str]:
        return [c for c in caveats_for(inputs, result) if withdrawal in c]

    def single(social_security: float, **person) -> USDrawdownYearInput:
        return _inputs(
            state="CO",
            you={
                "birth_year": 1956,
                "social_security": social_security,
                "traditional_balance": 1_500.0,
                **person,
            },
            draw_amount=600.0,
        )

    # $24,000 of Social Security is over the pension's $1,032 a month at every
    # draw, so given a result nothing a withdrawal does moves it.
    over = single(24_000.0)
    assert found(over)
    assert not found(over, _run(over))
    assert not found(over, _with_state_benefits(_run(over), 0.0, 0.0))
    # The pension pays with no draw, at the chosen draw, or both.
    paid = single(6_000.0)
    result = _run(paid)
    assert found(paid, _with_state_benefits(result, 0.0, 2_268.0))
    assert found(paid, _with_state_benefits(result, 2_268.0, 0.0))
    assert found(paid, _with_state_benefits(result, 2_268.0, 2_268.0))
    assert not found(paid, _with_state_benefits(result, 0.0, 0.0))
    # Other traditional withdrawals the pension counts in every row keep it,
    # whoever takes them.
    planned = single(6_000.0, other_traditional_withdrawals=600.0)
    assert found(planned, _with_state_benefits(_run(planned), 0.0, 0.0))
    couple = _inputs(
        state="CO",
        filing_status="married_filing_jointly",
        you={"birth_year": 1956, "social_security": 24_000.0},
        spouse={
            "birth_year": 1956,
            "traditional_balance": 1_500.0,
            "other_traditional_withdrawals": 600.0,
        },
        draw_source="cash",
        cash_savings=500.0,
        draw_amount=0.0,
    )
    assert found(couple, _with_state_benefits(_run(couple), 0.0, 0.0))
    no_plan = couple.model_copy(
        update={
            "spouse": couple.spouse.model_copy(
                update={"other_traditional_withdrawals": 0.0}
            )
        }
    )
    assert found(no_plan)
    assert not found(no_plan, _with_state_benefits(_run(no_plan), 0.0, 0.0))


def test_sole_income_supplement_caveat_depends_on_the_state():
    """South Dakota's and Wyoming's supplements go only to SSI recipients with
    no other income, and PolicyEngine-US tests that against SSI's income
    sources, which the reform strips of interest and dividends. The caveat
    appears for a household in either state with interest or dividends where
    PolicyEngine-US can pay the supplement: in South Dakota, which pools an
    eligible couple's income (sd_ssp_independent), when nobody has Social
    Security, a pension or wages; in Wyoming, which reads each person's own
    (wy_ssp_eligible), when someone has none. Given a result, it also needs
    SSI to pay at the chosen draw or with no draw: either one alone is enough
    (one case where the stand-in's SSI pays only with no draw, one where SSI
    is set by hand to pay only at the chosen draw)."""

    def found(inputs: USDrawdownYearInput, result=None) -> list[str]:
        return [c for c in caveats_for(inputs, result) if "no other income" in c]

    def household(state: str, you: dict | None = None, spouse=None, **values):
        values = {
            "state": state,
            "you": {"birth_year": 1955, **(you or {})},
            "taxable_interest": 600.0,
            "cash_savings": 1_500.0,
            "draw_source": "cash",
            "draw_amount": 0.0,
            **values,
        }
        if spouse is not None:
            values["filing_status"] = "married_filing_jointly"
            values["spouse"] = {"birth_year": 1955, **spouse}
        return _inputs(**values)

    (south_dakota,) = found(household("SD"))
    assert south_dakota.startswith("South Dakota’s state supplement")
    assert "ARSD 67:12:14:03(2)" in south_dakota
    assert "may not pay" in south_dakota
    (wyoming,) = found(household("WY"))
    assert wyoming.startswith("Wyoming’s state supplement")
    assert "M1804" in wyoming
    assert not found(household("TN"))
    # Interest or dividends of any kind, and nothing without them.
    no_interest = {"taxable_interest": 0.0}
    assert not found(household("SD", **no_interest))
    assert found(household("SD", **no_interest, dividends=50.0))
    assert found(household("WY", **no_interest, tax_exempt_interest=50.0))
    # Income from SSI's sources, which PolicyEngine-US still counts.
    for income in ("social_security", "pension_income", "government_pension_income"):
        assert not found(household("SD", you={income: 1_200.0}))
        assert not found(household("WY", you={income: 1_200.0}))
    assert not found(household("WY", you={"earnings": 1_200.0}))
    # A couple: South Dakota needs both without income, Wyoming one.
    one_earner = {"you": {"social_security": 6_000.0}, "spouse": {}}
    assert not found(household("SD", **one_earner))
    assert found(household("WY", **one_earner))
    assert found(household("SD", spouse={}))
    both = {"you": {"social_security": 6_000.0}, "spouse": {"pension_income": 1.0}}
    assert not found(household("WY", **both))
    # With a result, only where SSI pays: on the stand-in it does with $1,500
    # of cash and doesn't with $50,000, over its resource limit.
    paid = household("SD")
    assert found(paid, _run(paid))
    over_the_limit = household("SD", cash_savings=50_000.0)
    assert found(over_the_limit)
    assert not found(over_the_limit, _run(over_the_limit))
    # SSI pays only with no draw: $11,900 of interest leaves the stand-in's
    # SSI $268, and a $500 sale, all gain, ends it (review-w W4).
    no_draw_only = household(
        "SD",
        taxable_interest=11_900.0,
        cash_savings=500.0,
        taxable_balance=1_000.0,
        taxable_gain_share=1.0,
        draw_source="taxable",
        draw_amount=500.0,
    )
    result = _run(no_draw_only)
    assert result.with_no_draw.benefits_by_program["ssi"] == 268.0
    assert result.at_chosen_draw.benefits_by_program["ssi"] == 0.0
    assert found(no_draw_only, result)
    # SSI pays only at the chosen draw (set by hand), and at neither.
    assert found(paid, _with_state_benefits(_run(paid), 268.0, 0.0, "ssi"))
    assert not found(paid, _with_state_benefits(_run(paid), 0.0, 0.0, "ssi"))


def _has_retirement_savings(inputs: USDrawdownYearInput) -> bool:
    return any(
        person.traditional_balance > 0 or person.roth_balance > 0
        for _, person in inputs.people
    )


def coverage_households():
    """Every household in three states with coverage notes and one without,
    single or joint, each person holding nothing, a cent or a real balance in
    each kind of account: 360 in all."""
    balances = (0.0, 0.01, 50_000.0)
    holdings = [
        {"traditional_balance": t, "roth_balance": r}
        for t, r in itertools.product(balances, balances)
    ]
    for state in ("CA", "MA", "TX", "NY"):
        for you in holdings:
            for spouse in [None, *holdings]:
                values = {
                    "state": state,
                    "you": {"birth_year": 1955, "social_security": 12_000.0, **you},
                    "cash_savings": 5_000.0,
                    "draw_source": "cash",
                    "draw_amount": 0.0,
                }
                if spouse is not None:
                    values["filing_status"] = "married_filing_jointly"
                    values["spouse"] = {"birth_year": 1957, **spouse}
                yield USDrawdownYearInput.model_validate(values)


def test_coverage_notes_and_their_caveats_follow_one_rule():
    """California's Medi-Cal and Medicare Savings Programs leave retirement
    accounts in payout out of savings and count the payments as income (ACWDL
    02-51, questions 4 and 8 to 11; IL 26-03), so every California household
    with a traditional or Roth balance gets a note on both results. A state that pays
    the Medicare Savings Programs past the federal limits, such as
    Massachusetts (MGL c.118E s.25A; 130 CMR 519.010-519.011), gives every
    household one on that result. Each note's caveat is in the caveats once,
    and no caveat is there without its note. Before a run SNAP may pay, so
    California's note has the SNAP sentence. Checked on every household
    coverage_households lists."""
    california = CALIFORNIA_RETIREMENT_CAVEAT + CALIFORNIA_SNAP_SENTENCE
    every_caveat = {california, *map(msp_limits_caveat, MSP_LIMITS)}
    households = list(coverage_households())
    assert len(households) == 360
    for inputs in households:
        expected = []
        if inputs.state == "CA" and _has_retirement_savings(inputs):
            expected.append((["medicaid", "msp"], california))
        if inputs.state in ("MA", "NY"):
            expected.append((["msp"], msp_limits_caveat(inputs.state)))
        notes = coverage_notes(inputs)
        assert [(note.coverage, note.caveat) for note in notes] == expected, inputs
        caveats = caveats_for(inputs)
        for note in notes:
            assert caveats.count(note.caveat) == 1
        noted = {note.caveat for note in notes}
        for caveat in every_caveat:
            assert (caveat in caveats) == (caveat in noted)


@pytest.mark.parametrize(
    ("state", "you", "spouse", "noted"),
    [
        # The reviewer's case: $300,000 IRA, $12,000 of other withdrawals.
        (
            "CA",
            {
                "traditional_balance": 300_000.0,
                "other_traditional_withdrawals": 12_000.0,
            },
            None,
            ["medicaid", "msp"],
        ),
        # The skeptic's reverse case: $100,000 IRA, $15,000 withdrawals and
        # $12,000 of Social Security.
        (
            "CA",
            {
                "traditional_balance": 100_000.0,
                "other_traditional_withdrawals": 15_000.0,
                "social_security": 12_000.0,
            },
            None,
            ["medicaid", "msp"],
        ),
        ("CA", {"roth_balance": 20_000.0}, None, ["medicaid", "msp"]),
        ("CA", {}, {"traditional_balance": 10_000.0}, ["medicaid", "msp"]),
        ("CA", {}, None, None),
        ("CA", {}, {}, None),
        ("TX", {"traditional_balance": 300_000.0}, None, None),
        ("NV", {"roth_balance": 20_000.0}, {}, None),
    ],
)
def test_a_california_household_with_retirement_savings_gets_the_note(
    state, you, spouse, noted
):
    """The result carries the note the page marks Medi-Cal and the Medicare
    Savings Program with, and the caveats carry its text (indep-24 #1). A
    California household with no traditional or Roth balance, and a household
    elsewhere with one, get neither."""
    values = {
        "state": state,
        "you": {"birth_year": 1952, **you},
        "cash_savings": 1_000.0,
        "draw_source": "cash",
        "draw_amount": 0.0,
    }
    if spouse is not None:
        values["filing_status"] = "married_filing_jointly"
        values["spouse"] = {"birth_year": 1954, **spouse}
    inputs = USDrawdownYearInput.model_validate(values)
    result = _run(inputs)
    caveats = caveats_for(inputs, result)
    if noted is None:
        assert result.coverage_notes == []
        assert not [c for c in caveats if "Medi-Cal" in c]
        return
    # The stand-in's SNAP pays every one of these households.
    caveat = CALIFORNIA_RETIREMENT_CAVEAT + CALIFORNIA_SNAP_SENTENCE
    (note,) = result.coverage_notes
    assert note.coverage == noted
    assert note.caveat == caveat
    assert caveat in caveats
    envelope = build_us_drawdown_year_result(
        build_us_drawdown_year_scenario(inputs), inputs, result
    )
    assert envelope.outputs[OUTPUT_KEY]["coverage_notes"] == [
        {
            "coverage": ["medicaid", "msp"],
            "figures": ["snap", "money_to_spend"],
            "caveat": caveat,
        }
    ]


@pytest.mark.parametrize(
    ("social_security", "draw", "marked"),
    [
        # The stand-in pays SNAP under $30,000 of income: at both draws, with
        # no draw alone, and at neither.
        (12_000.0, 5_000.0, True),
        (12_000.0, 40_000.0, True),
        (36_000.0, 5_000.0, False),
    ],
)
def test_california_marks_snap_and_money_to_spend_only_where_snap_pays(
    social_security, draw, marked
):
    """round 2 A4: SNAP deducts the Part B premium only when no Medicare Savings
    Program pays it (7 CFR 273.9(d)(3)(v)), so a wrong answer on that program
    carries into SNAP and money to spend. The note names both, and its caveat
    says why, when SNAP pays at the chosen draw or with no draw."""
    inputs = _inputs(
        state="CA",
        you={
            "birth_year": 1955,
            "social_security": social_security,
            "traditional_balance": 100_000.0,
        },
        draw_amount=draw,
    )
    result = _run(inputs)
    (note,) = result.coverage_notes
    assert note.figures == (["snap", "money_to_spend"] if marked else [])
    assert ("SNAP and money to spend can be wrong too" in note.caveat) is marked
    assert note.caveat in caveats_for(inputs, result)


def test_the_california_caveat_names_both_directions_and_its_sources():
    """It must hold before and after the engine counts the balance for
    California's Medicare Savings Programs, so it says what Eggnest does and
    that the results can be wrong either way, and names no asset limit."""
    caveat = CALIFORNIA_RETIREMENT_CAVEAT
    for words in (
        "Medi-Cal",
        "Medicare Savings Programs",
        "required minimum distributions",
        "70½",
        "Roth IRA",
        "counts regular payments as income and a lump sum as savings",
        "ACWDL 02-51",
        "Information Letter 26-03",
        "wrong either way",
    ):
        assert words in caveat, words
    assert "$" not in caveat and "130,000" not in caveat


def test_the_general_caveat_no_longer_says_every_state_follows_ssi():
    """PolicyEngine-US's Medicaid and Medicare Savings Program savings tests
    read SSI's resource figure, which matches a state that follows SSI's
    rules for retirement accounts but not California's."""
    (general,) = [c for c in caveats_for(_inputs()) if "SI 01120.210 A.3, B, D.2" in c]
    assert "tests that use SSI’s resource figure" not in general
    assert "California" in general


@pytest.mark.parametrize(
    ("state", "words"),
    [
        ("MA", ("QMB up to 190%", "SLMB up to 210%", "QI up to 225%", "519.010")),
        ("NY", ("QMB up to 138%", "QI below 186%", "Department of Health")),
        ("ME", ("QMB up to 185%", "QI up to 250%", "3174-LLL")),
        ("DC", ("District of Columbia", "QMB up to 300%", "Health Care Finance")),
        ("WA", ("QMB up to 110%", "SLMB up to 120%", "QI up to 138%", "182-517-0100")),
    ],
)
def test_a_state_past_the_federal_msp_limits_gets_the_note(state, words):
    """Each state's own limits, from the law or agency page it names, against
    the federal 100%, 120% and 135% PolicyEngine-US applies (indep-24 #3,
    round 2). Massachusetts gets there by leaving out income equal to 90% of
    the poverty level (MGL c.118E s.25A(a)(1); 130 CMR 519.010(A)(2),
    519.011(A)(1)(b), (B)(1)(b)). The note marks no figure: the skeptic's runs
    found SNAP unmoved in all five."""
    inputs = _inputs(state=state)
    result = _run(inputs)
    (note,) = result.coverage_notes
    assert note.coverage == ["msp"] and note.figures == []
    assert note.caveat in caveats_for(inputs, result)
    for word in (*words, "100%, 120% and 135%"):
        assert word in note.caveat, word


def test_no_note_names_a_state_whose_msp_rules_nobody_read():
    """Connecticut, Indiana, Rhode Island and Vermont may pass the federal
    limits too, but their pages didn't load, so no note names them."""
    assert set(MSP_LIMITS) == {"DC", "MA", "ME", "NY", "WA"}
    for state in ("CT", "IN", "RI", "VT"):
        assert _run(_inputs(state=state)).coverage_notes == []


def test_ssi_wording_marks_the_conversion_reading_as_eggnest_s():
    """The page says the withdrawal reading is Eggnest's, cites the texts that
    say it in words, and values retirement funds by POMS SI 01120.210 A.3."""
    caveats = caveats_for(_inputs())
    (conversion,) = [c for c in caveats if "416.1103(c)" in c]
    assert "We read a withdrawal" in conversion
    assert "SI 01120.250 B.2" in conversion
    assert conversion.endswith(
        "PolicyEngine-US counts withdrawals as SSI income, so we change that when we "
        "run it."
    )
    assert [c for c in caveats if "SI 01120.210 A.3, B, D.2" in c]
    assert [c for c in caveats if "416.1207(a)" in c]


def test_a_caveat_shows_only_to_the_households_it_concerns():
    """The page lists every caveat, so each needs what it talks about: a
    retirement balance, a withdrawal, Social Security, wages beside it,
    interest or dividends, coverage to lose, a Medicare surcharge somewhere in
    the sweep, or a Roth draw."""

    def found(text: str, inputs, result=None) -> bool:
        return any(text in c for c in caveats_for(inputs, result))

    saver = {"birth_year": 1955, "social_security": 24_000.0}
    cash = {"draw_source": "cash", "draw_amount": 0.0}
    plain = _inputs(you=saver, **cash)
    traditional = _inputs(you={**saver, "traditional_balance": 1.0}, **cash)
    withdrawing = _inputs(
        you={
            **saver,
            "traditional_balance": 1.0,
            "other_traditional_withdrawals": 1.0,
        },
        **cash,
    )
    for text, without, with_it in (
        ("SI 01120.210 A.3, B, D.2", plain, traditional),
        ("416.1103(c)", plain, traditional),
        ("273.9(c)(8)", traditional, withdrawing),
        ("273.9(c)(8)", traditional, _inputs()),
        (
            "Social Security as the amount",
            _inputs(you={"birth_year": 1955}, **cash),
            plain,
        ),
        ("earnings test", plain, _inputs(you={**saver, "earnings": 1.0}, **cash)),
        ("earned on savings it counts", plain, _inputs(taxable_interest=1.0)),
        (
            "dividend as qualified",
            _inputs(taxable_interest=1.0),
            _inputs(dividends=1.0),
        ),
    ):
        assert not found(text, without), text
        assert found(text, with_it), text
    both = [
        c
        for c in caveats_for(_inputs(taxable_interest=1.0, cash_savings=100.0))
        if "1382a(b)(23)" in c
    ]
    assert len(both) == 1
    assert "PolicyEngine-US counts withdrawals and interest and dividends" in both[0]
    roth = _inputs(you={**saver, "roth_balance": 1.0}, **cash)
    assert not found("408A(d)(2)", roth)
    assert found(
        "408A(d)(2)",
        _inputs(
            you={**saver, "roth_balance": 1.0}, draw_source="roth", draw_amount=0.0
        ),
    )

    # The stand-in covers income under $12,000 and charges Medicare's extra
    # from $109,001, so $24,000 with nothing to draw meets neither.
    result = _run(plain)
    assert found("value of Medicaid", plain) and not found(
        "value of Medicaid", plain, result
    )
    assert found("1395r(i)(4)", plain) and not found("1395r(i)(4)", plain, result)
    assert found("1395r(i)(4)", _inputs(), _run(_inputs()))
    covered = _inputs(you={"birth_year": 1955, "social_security": 6_000.0}, **cash)
    assert found("value of Medicaid", covered, _run(covered))


def test_the_catalog_names_both_rule_changes_and_whose_reading_one_is():
    """round 2 A10: the program catalog said withdrawals aren't SSI income as
    if 20 CFR 416.1103(c) said so in words. It marks that as Eggnest's reading,
    says the change also leaves out interest and dividends (42 USC
    1382a(b)(23)), and names the New York change (A3)."""
    program = {p.id: p for p in list_programs()}["us_drawdown_year"]
    (changes,) = [c for c in program.caveats if "416.1103(c)" in c]
    for words in (
        "two changes",
        "Eggnest's reading",
        "interest and dividends",
        "1382a(b)(23)",
        "New York",
        "612(c)(3-a)",
    ):
        assert words in changes, words


def test_investment_income_with_no_savings_gets_a_caveat():
    """SSI leaves out interest and dividends only on savings it counts, so the
    page asks for the savings when someone enters such income without any."""

    def found(**overrides) -> bool:
        return any(
            "enter the savings they come from" in c
            for c in caveats_for(_inputs(**overrides))
        )

    assert found(taxable_interest=500.0)
    assert found(dividends=500.0)
    assert not found(taxable_interest=500.0, cash_savings=10_000.0)
    assert not found(dividends=500.0, taxable_balance=10_000.0)
    assert not found()
