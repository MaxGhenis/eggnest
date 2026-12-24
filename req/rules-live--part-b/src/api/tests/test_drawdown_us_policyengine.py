"""The one-year US drawdown calculator on the real PolicyEngine-US engine.

- Federal tax and taxable Social Security match 2026 law worked by hand
  (Rev. Proc. 2025-32 amounts, 26 USC 86 and 151(d)(5)(C)).
- Medicare's income-related premiums step up where 2026 income crosses
  PolicyEngine-US's projected 2028 lines (42 USC 1395r(i)(5)), by its
  projected 2028 amounts, for one person and for both spouses of a couple.
- The latest year of CMS's figures PolicyEngine-US 2.239.25 holds is 2027,
  though its loaded parameters hold projected 2028 lines.
- Money to spend ties to PolicyEngine-US's own household_net_income, under
  the calculator's two rule changes: it is that figure plus the part of the
  draw that isn't income, in Wisconsin on the retirement income exclusion path
  too.
- A withdrawal from a retirement account SSI counts as a resource leaves SSI
  unchanged (20 CFR 416.1103(c)), while SNAP still counts it as income.
- Colorado's Old Age Pension, which reads its own income sources, counts a
  withdrawal, traditional or Roth, from the owner and, through deeming, from
  the other spouse, while SSI stays as it was; and it tests each spouse's own
  savings. Each case pins PolicyEngine-US's figures and the caveat that
  explains them. Given a result, the withdrawal caveat appears where the
  pension pays, or where other withdrawals can have ended it, and not where
  Social Security alone is over its grant standard.
- Iowa's, Virginia's and Ohio's care budgets pay a single living in the
  community nothing.
- South Dakota's and Wyoming's no-other-income supplements pay an SSI
  recipient with no interest and nobody with some, South Dakota for a couple
  only when neither spouse has other income.
- California's Medicare Savings Programs stop at $130,000 of savings for one
  person and $195,000 for a couple; past them the person pays the Part B
  premium, which SNAP counts as a medical expense, so SNAP rises, for savings
  in an IRA the state would leave out too.
- In each state with higher Medicare Savings Program limits than the federal
  ones, PolicyEngine-US still finds no program just past 135% of the poverty
  level, which is what the state's note says.
- One simulation of many households gives each household the result it gets
  in a simulation of its own.
- Each kind of draw reaches the programs the way ``us_year_engine`` says, and
  a workplace plan draw gets the state subtractions an IRA draw doesn't.
- New York taxes every workplace plan withdrawal in full and gives an IRA
  withdrawal its $20,000 exclusion, and the calculator's two rule changes take
  out the two income sources they name and no others.
- The two pension fields give the state tax the form's hints rest on in six
  states, and Louisiana's exemption covers IRA withdrawals as it does pensions.
- Another state's government pension, entered as an ordinary pension as the
  form asks, gets New York's private exclusion, not its full exemption.
- Benefit steps far smaller than a grid interval's width are placed to
  within 1/24 of the interval.
- Each outcome's benefits by program add up to its benefits.
- The federal figure cites the net investment income tax when the household
  pays it, and the state figure cites Wisconsin's retirement income exclusion
  where PolicyEngine-US elects it.
- For a Wisconsin couple whose election flips between draws of $8,000 and
  $10,000, the state figure is the lower of the usual tax and the exclusion
  path's tax on each side, the two cross in between, Wisconsin's refundable
  credits are $0, money to spend ties to household_net_income, and only the
  elected side cites the exclusion.
- The frontend's recorded runs match what PolicyEngine-US now produces.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from policyengine_us import Simulation

from eggnest.cli import main as cli
from eggnest.core.us_drawdown_year import (
    OUTPUT_KEY,
    build_us_drawdown_year_scenario,
    caveats_for,
)
from eggnest.drawdown_us import MSP_LIMITS, cash_income, run_us_drawdown_year
from eggnest.models_us_drawdown import USDrawdownYearInput
from eggnest.us_year_engine import (
    CENT,
    OTHER_TAX_PARTS,
    PolicyEngineUSYear,
    build_situation,
    medicare_published_year,
    reported_draw,
    simulation,
    tax_benefit_system,
)
from main import app

ENGINE = PolicyEngineUSYear()
DOLLAR = 1.0
# The fine part of the grid steps $250 and the second run cuts a jump's
# interval into 24.
LOCATED = 250.0 / 24 + 0.01
# PolicyEngine-US's projected 2028 monthly income-related amounts at the first
# two lines. Part B: CMS's 2027 $83.70 and $209.40 times the Medicare
# Trustees' projected standard premium in 2028 over 2027 ($224.50 / $209.50),
# to 10 cents. Part D: 42 USC 1395w-113(a)(7)(B), the base beneficiary premium
# times (35% - 25.5%) / 25.5% and (50% - 25.5%) / 25.5%, to 10 cents.
# PolicyEngine-US's 2028 base beneficiary premium, $43.81, is the Trustees'
# estimate, which equals the 2027 $41.33 CMS announced (as its calibration
# file records) raised by the 6% that 1395w-113(a)(8)(A)(v) allows at most.
PART_B_FIRST, PART_B_SECOND = 89.70, 224.40
PART_D_FIRST, PART_D_SECOND = 16.30, 42.10


def _single_texan(
    draw: float = 0.0, household: dict | None = None, **person
) -> USDrawdownYearInput:
    """67 at the end of 2026, $24,000 of Social Security, $500,000 in an IRA."""
    return USDrawdownYearInput.model_validate(
        {
            "state": "TX",
            "you": {
                "birth_year": 1959,
                "social_security": 24_000.0,
                "traditional_balance": 500_000.0,
                **person,
            },
            "draw_amount": draw,
            **(household or {}),
        }
    )


@pytest.mark.parametrize(
    ("draw", "taxable_social_security", "federal_income_tax"),
    [
        # Provisional income 52,000: taxable SS = min(20,400, 0.85 x 18,000 +
        # 4,500) = 19,800. AGI 59,800 less the 16,100 + 2,050 standard
        # deduction and the full 6,000 senior deduction leaves 35,650:
        # 1,240 + 12% x 23,250 = 4,030.
        (40_000.0, 19_800.0, 4_030.00),
        # All 20,400 taxable. AGI 80,400 cuts the senior deduction by 6% of
        # 5,400 to 5,676, leaving 56,574: 1,240 + 4,560 + 22% x 6,174.
        (60_000.0, 20_400.0, 7_158.28),
    ],
)
def test_federal_tax_matches_2026_law_worked_by_hand(
    draw, taxable_social_security, federal_income_tax
):
    arrays = ENGINE.evaluate(_single_texan(draw), np.array([draw]))
    assert arrays.taxable_social_security[0] == pytest.approx(
        taxable_social_security, abs=DOLLAR
    )
    assert arrays.federal_income_tax[0] == pytest.approx(federal_income_tax, abs=DOLLAR)
    assert arrays.state_income_tax[0] == 0.0  # Texas has no income tax.


def test_the_largest_income_has_no_false_bands():
    """Above $33.5 million PolicyEngine-US's floats are $4 or more apart, and a
    $35 million Texas pension came back with 1,875 bands of rounding. At the
    $25 million cap every dollar pays the 37% top rate and no more: a pension
    isn't wages or investment income, so neither Medicare's extra taxes nor a
    Texas income tax applies."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "TX",
            "you": {
                "birth_year": 1955,
                "pension_income": 24_900_000.0,
                "traditional_balance": 1_000_000.0,
            },
            "draw_amount": 100_000.0,
        }
    )
    result = run_us_drawdown_year(inputs)
    assert len(result.bands) == 1
    assert result.next_1000.to_tax == pytest.approx(0.37, abs=0.005)


@pytest.mark.parametrize("pension", [10_000_000.0, 24_900_000.0])
def test_rounding_adds_no_bands_near_the_cap(pension):
    """PolicyEngine-US leaves a private pension out of Hawaii's income tax, so
    Hawaii's brackets change the rate at the same draws however large the
    pension is. Its floats are $2 apart at $24.9 million, which used to add 177
    bands to those 11, most of them $10 to $94 wide."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "HI",
            "you": {
                "birth_year": 1955,
                "pension_income": pension,
                "traditional_balance": 1_000_000.0,
            },
            "draw_amount": 100_000.0,
        }
    )
    bands = run_us_drawdown_year(inputs).bands
    assert len(bands) < 16
    assert min(band.draw_to - band.draw_from for band in bands) > 1_000


def _living_on_the_draw(state: str, draw: float) -> USDrawdownYearInput:
    return USDrawdownYearInput.model_validate(
        {
            "state": state,
            "you": {
                "birth_year": 1955,
                "social_security": 30_000.0,
                "traditional_balance": 100_000_000.0,
            },
            "draw_amount": draw,
        }
    )


def test_a_large_draw_keeps_the_rates_on_its_first_dollars():
    """With $30,000 of Social Security and no other income, half of each dollar
    past a $10,000 draw counts as taxable Social Security: that is where the
    draw plus half the benefits passes 26 USC 86(c)'s $25,000. Hawaii's tax
    starts a few hundred dollars later. The $7 million draw takes the sweep to
    where floats are $1 apart, but not at a $10,000 draw. Bands before $10,000
    may differ in what they cost in benefits (SNAP), not in tax."""
    bands = run_us_drawdown_year(_living_on_the_draw("HI", 7_000_000.0)).bands
    first = next(i for i, band in enumerate(bands) if band.social_security_taxed > 0.1)
    benefits_only, taxed = bands[first : first + 2]
    assert benefits_only.draw_from == pytest.approx(10_000.0, abs=1.0)
    for untaxed in bands[:first]:
        assert untaxed.social_security_taxed == pytest.approx(0.0, abs=0.001)
        assert untaxed.to_tax == 0.0
    assert benefits_only.draw_to < 11_000.0
    assert benefits_only.social_security_taxed == pytest.approx(0.5, abs=0.001)
    assert benefits_only.to_tax == 0.0
    assert taxed.to_tax > 0.01


@pytest.mark.parametrize(
    ("state", "draw"),
    [("HI", 7_000_000.0), ("MO", 19_900_000.0), ("VA", 19_900_000.0)],
)
def test_the_first_bands_are_the_same_whatever_the_draw(state, draw):
    """Every sweep holds the same draws up to $40,000. Missouri's and Virginia's
    brackets change the rate by about a cent a dollar there."""

    def first_bands(amount: float) -> list[float]:
        bands = run_us_drawdown_year(_living_on_the_draw(state, amount)).bands
        return [
            figure
            for band in bands
            if band.draw_to < 30_000.0
            for figure in (band.draw_to / 1_000.0, band.to_tax, band.to_benefits)
        ]

    small = first_bands(100_000.0)
    assert len(small) > 9
    assert first_bands(draw) == pytest.approx(small, abs=0.001)


def test_medicare_steps_follow_projected_2028_lines_and_amounts():
    """Once all $20,400 of taxable Social Security counts, Medicare income is
    the draw plus $20,400, so it reaches $115,001 at a draw of $94,601 and
    $144,001 at $123,601; a $135,000 draw puts it at $155,400, in the second
    tier.

    PolicyEngine-US 2.239.25 holds CMS's lines through 2027, so these are its
    projections: 42 USC 1395r(i)(3)(C)(i)(III)'s $85,000, $107,000, $133,500
    and $160,000, indexed under (i)(5): times average CPI-U for September 2026
    to August 2027 over September 2017 to August 2018 (336.238 / 249.280, with
    November 2026's figure, the last CPI-U month 2.239.25 holds, standing in
    for the nine months after it), rounded to the nearest $1,000, plus $1; and
    $500,000 times the same average over September 2025 to August 2026's
    (329.252), rounded to $511,000 (1395r(i)(5)(C)(ii)).

    These pins move when PolicyEngine-US adds a CPI-U month to the
    September 2026 to August 2027 window, or adds CMS's 2028 figures."""
    result = run_us_drawdown_year(_single_texan(135_000.0), ENGINE)
    steps = [m for m in result.markers if m.kind == "medicare_surcharge_step"]
    assert [m.draw for m in steps[:2]] == pytest.approx([94_601.0, 123_601.0], abs=0.01)
    assert [m.amount for m in steps[:2]] == pytest.approx(
        [
            12 * (PART_B_FIRST + PART_D_FIRST),
            12 * (PART_B_SECOND - PART_B_FIRST + PART_D_SECOND - PART_D_FIRST),
        ],
        abs=0.01,
    )
    surcharge = result.medicare_surcharge
    assert surcharge.premium_year == 2028
    assert surcharge.published_year == 2027
    assert surcharge.people_on_medicare == 1
    assert surcharge.lines == [115_001.0, 144_001.0, 180_001.0, 216_001.0, 511_000.0]
    assert surcharge.at_chosen_draw == pytest.approx(
        12 * (PART_B_SECOND + PART_D_SECOND), abs=0.01
    )


def test_both_spouses_pay_the_surcharge():
    """$40,000 and $25,000 of Social Security (85% taxable at these
    incomes) and $20,000 of dividends: Medicare income is the draw plus
    $75,250, so it reaches the joint line of $230,001 at $154,751. That line
    is twice the projected single $115,000 (42 USC 1395r(i)(3)(C)(ii)), plus
    $1, so it moves with the single test's lines."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "FL",
            "filing_status": "married_filing_jointly",
            "you": {
                "birth_year": 1954,
                "social_security": 40_000.0,
                "traditional_balance": 2_000_000.0,
            },
            "spouse": {"birth_year": 1956, "social_security": 25_000.0},
            "dividends": 20_000.0,
            "draw_amount": 160_000.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([154_750.0, 154_751.0]))
    assert arrays.people_on_medicare == 2
    assert arrays.medicare_lines[0] == 230_001.0
    assert arrays.later_medicare_surcharge[1] - arrays.later_medicare_surcharge[
        0
    ] == pytest.approx(2 * 12 * (PART_B_FIRST + PART_D_FIRST), abs=0.01)


def test_medicare_published_year_is_the_last_cms_year_policyengine_us_holds():
    """PolicyEngine-US 2.239.25's IRMAA files end in 2027, whose lines and
    amounts CMS published on November 17, 2026, so the pin moves when
    PolicyEngine-US adds 2028's. Loaded, the parameters hold a projected 2028
    line all the same, which is why the published year comes from the files."""
    assert medicare_published_year() == 2027
    medicare = tax_benefit_system(2026).parameters.gov.hhs.medicare
    single = medicare.part_b.irmaa.single
    assert single("2028-01-01").thresholds[1] > single("2027-01-01").thresholds[1]


IDENTITY_CASES = {
    "texas_single_ira": _single_texan(40_000.0),
    "wisconsin_exclusion_roth": USDrawdownYearInput.model_validate(
        {
            "state": "WI",
            "you": {
                "birth_year": 1955,
                "social_security": 20_000.0,
                "pension_income": 30_000.0,
                "roth_balance": 100_000.0,
            },
            "draw_source": "roth",
            "draw_amount": 20_000.0,
        }
    ),
    "california_ssi": USDrawdownYearInput.model_validate(
        {
            "state": "CA",
            "you": {
                "birth_year": 1950,
                "social_security": 9_000.0,
                "traditional_balance": 1_500.0,
            },
            "cash_savings": 300.0,
            "draw_amount": 1_000.0,
        }
    ),
    "new_york_couple_sale": USDrawdownYearInput.model_validate(
        {
            "state": "NY",
            "filing_status": "married_filing_jointly",
            "you": {
                "birth_year": 1955,
                "social_security": 30_000.0,
                "traditional_balance": 400_000.0,
                "roth_conversion": 10_000.0,
            },
            "spouse": {
                "birth_year": 1958,
                "social_security": 15_000.0,
                "government_pension_income": 12_000.0,
            },
            "taxable_interest": 2_000.0,
            "tax_exempt_interest": 3_000.0,
            "dividends": 5_000.0,
            "taxable_balance": 200_000.0,
            "cash_savings": 20_000.0,
            "draw_source": "taxable",
            "draw_amount": 50_000.0,
        }
    ),
    "alaska_cash": USDrawdownYearInput.model_validate(
        {
            "state": "AK",
            "you": {"birth_year": 1952, "social_security": 18_000.0},
            "cash_savings": 30_000.0,
            "draw_source": "cash",
            "draw_amount": 10_000.0,
        }
    ),
}


@pytest.mark.parametrize("name", list(IDENTITY_CASES))
def test_money_to_spend_ties_to_household_net_income(name):
    inputs = IDENTITY_CASES[name]
    draws = np.array([0.0, 1_000.0, inputs.draw_amount])
    arrays = ENGINE.evaluate(inputs, draws)
    money = cash_income(inputs) + draws - arrays.taxes + arrays.benefits

    # The calculator's own PolicyEngine-US, SSI reform included.
    sim = simulation(inputs, draws)

    def household(variable: str) -> np.ndarray:
        return np.asarray(
            sim.calculate(variable, inputs.tax_year, map_to="household"), dtype=float
        )

    # PolicyEngine-US figures Wisconsin's retirement income exclusion inside
    # the state tax before refundable credits, which household_net_income
    # nets, so no state needs an adjustment. household_net_income nets health
    # benefits and costs only when PolicyEngine-US counts health coverage as
    # income; money to spend never does.
    expected = (
        household("household_net_income")
        + draws
        - reported_draw(inputs, draws)
        - household("household_health_benefits")
        + household("household_health_costs")
    )
    assert money == pytest.approx(expected, abs=DOLLAR)
    if inputs.state != "WI":
        assert arrays.state_tax_election is None
    if name == "wisconsin_exclusion_roth":
        # The case takes the exclusion at every draw, and the usual tax it
        # replaces ($474.99 on policyengine-us 2.239.25) is well above it.
        usual = household("wi_income_tax_before_credits") - household(
            "wi_non_refundable_credits"
        )
        assert (household("wi_retirement_income_exclusion_elected") > 0).all()
        assert arrays.state_tax_election.all()
        assert (usual > arrays.state_income_tax + 100).all()


@pytest.mark.parametrize("name", list(IDENTITY_CASES))
def test_benefits_by_program_add_up_to_benefits(name):
    result = run_us_drawdown_year(IDENTITY_CASES[name], ENGINE)
    for point in result.sweep:
        assert sum(point.benefits_by_program.values()) == pytest.approx(
            point.benefits, abs=DOLLAR
        )


@pytest.mark.parametrize("name", list(IDENTITY_CASES))
def test_other_tax_parts_add_up_to_other_taxes(name):
    inputs = IDENTITY_CASES[name]
    arrays = ENGINE.evaluate(inputs, np.array([0.0, inputs.draw_amount]))
    assert tuple(arrays.other_tax_parts) == OTHER_TAX_PARTS
    assert sum(arrays.other_tax_parts.values()) == pytest.approx(
        arrays.other_taxes, abs=DOLLAR
    )


def test_other_taxes_hold_north_carolina_use_tax_and_fica_on_wages():
    """The page's example person has no earnings and so pays no FICA. North
    Carolina's use tax, which PolicyEngine-US sets from adjusted gross income,
    makes up their other taxes and rises with an IRA draw. $20,000 of wages
    adds 7.65% FICA (26 USC 3101)."""
    retiree = USDrawdownYearInput.model_validate(
        {
            "state": "NC",
            "you": {
                "birth_year": 1952,
                "social_security": 24_000.0,
                "traditional_balance": 250_000.0,
            },
            "cash_savings": 15_000.0,
            "draw_amount": 30_000.0,
        }
    )
    arrays = ENGINE.evaluate(retiree, np.array([0.0, 30_000.0]))
    paid = {
        name
        for name, values in arrays.other_tax_parts.items()
        if np.any(np.abs(values) > CENT)
    }
    assert paid == {"state_use_tax"}
    use_tax = arrays.other_tax_parts["state_use_tax"]
    assert use_tax[1] > use_tax[0]

    worker = USDrawdownYearInput.model_validate(
        {
            **retiree.model_dump(),
            "you": {**retiree.you.model_dump(), "earnings": 20_000.0},
        }
    )
    wages = ENGINE.evaluate(worker, np.array([0.0]))
    assert wages.other_tax_parts["payroll_tax"][0] == pytest.approx(
        0.0765 * 20_000.0, abs=DOLLAR
    )


def test_federal_tax_parts_and_the_wisconsin_path_reach_the_citations():
    """A California couple selling $400,000 of investments that are all gain
    pays the 3.8% net investment income tax on the $220,600 of AGI above
    $250,000 (26 USC 1411), which federal income tax includes, so the federal
    figure cites it. PolicyEngine-US elects Wisconsin's retirement income
    exclusion for the Wisconsin household, so its state figure cites the
    election and Wis. Stat. 71.05(6)(b)54m."""
    couple = USDrawdownYearInput.model_validate(
        {
            "state": "CA",
            "filing_status": "married_filing_jointly",
            "you": {
                "birth_year": 1956,
                "social_security": 24_000.0,
                "earnings": 30_000.0,
                "traditional_balance": 300_000.0,
            },
            "spouse": {
                "birth_year": 1958,
                "social_security": 12_000.0,
                "pension_income": 8_000.0,
                "traditional_balance": 400_000.0,
            },
            "taxable_interest": 2_000.0,
            "taxable_balance": 900_000.0,
            "taxable_gain_share": 1.0,
            "draw_source": "taxable",
            "draw_amount": 400_000.0,
        }
    )
    arrays = ENGINE.evaluate(couple, np.array([0.0, 400_000.0]))
    niit = arrays.federal_tax_parts["net_investment_income_tax"]
    assert niit == pytest.approx([0.0, 0.038 * 220_600.0], abs=DOLLAR)
    assert arrays.federal_income_tax[1] > niit[1]
    result = run_us_drawdown_year(couple, ENGINE)
    sources = [c.source for c in result.federal_income_tax.citations]
    assert "26 USC 1411" in sources

    wisconsin = IDENTITY_CASES["wisconsin_exclusion_roth"]
    path = ENGINE.evaluate(wisconsin, np.array([0.0, wisconsin.draw_amount]))
    assert path.state_tax_election.all()
    state = run_us_drawdown_year(wisconsin, ENGINE).state_income_tax.citations
    assert [c.id for c in state] == [
        "policyengine-us:variables/state_income_tax_before_refundable_credits",
        "policyengine-us:variables/wi_retirement_income_exclusion_elected",
        "us-wi:statutes/71.05(6)(b)54m",
    ]


def _wisconsin_switch_couple(draw_amount: float) -> USDrawdownYearInput:
    """A Wisconsin couple whose election flips with the draw: you are 69 and
    draw from a traditional IRA, your spouse is 66, and each earns $30,000.
    Your draw is the income the exclusion subtracts, since you are at least
    67 (Wis. Stat. 71.05(6)(b)54m.b). On policyengine-us 2.239.25 the usual
    path has $480 of nonrefundable credits, which the exclusion path doesn't
    apply, so at small draws the usual path's tax is lower."""
    return USDrawdownYearInput.model_validate(
        {
            "state": "WI",
            "filing_status": "married_filing_jointly",
            "you": {
                "birth_year": 1957,
                "social_security": 20_000.0,
                "earnings": 30_000.0,
                "traditional_balance": 200_000.0,
            },
            "spouse": {
                "birth_year": 1960,
                "social_security": 15_000.0,
                "earnings": 30_000.0,
            },
            "draw_source": "traditional",
            "draw_owner": "you",
            "draw_amount": draw_amount,
        }
    )


def test_the_wisconsin_switch_takes_the_lower_path_on_each_side():
    """PolicyEngine-US elects the couple's exclusion at a draw of $10,000 but
    not at $8,000. On each side the state figure is the lower of the usual
    tax and the exclusion path's tax, and the two cross in between, so
    PolicyEngine-US switches paths where their taxes meet and the switch adds
    no jump. The couple has no Wisconsin refundable
    credits on either path, and money to spend ties to household_net_income
    with no adjustment."""
    inputs = _wisconsin_switch_couple(10_000.0)
    draws = np.array([8_000.0, 10_000.0])
    arrays = ENGINE.evaluate(inputs, draws)
    sim = simulation(inputs, draws)

    def household(variable: str) -> np.ndarray:
        return np.asarray(
            sim.calculate(variable, inputs.tax_year, map_to="household"), dtype=float
        )

    assert household("wi_retirement_income_exclusion_elected").tolist() == [0.0, 1.0]
    assert arrays.state_tax_election.tolist() == [False, True]
    usual = np.maximum(
        0.0,
        household("wi_income_tax_before_credits")
        - household("wi_non_refundable_credits"),
    )
    exclusion = household("wi_retirement_income_exclusion_tax")
    # On policyengine-us 2.239.25: the usual tax is $1,193.53 against the
    # exclusion path's $1,251.92 at $8,000, and $1,298.96 against $1,251.92
    # at $10,000.
    assert usual[0] < exclusion[0]
    assert exclusion[1] < usual[1]
    assert arrays.state_income_tax == pytest.approx(
        np.minimum(usual, exclusion), abs=CENT
    )
    assert household("household_refundable_state_tax_credits") == pytest.approx(
        [0.0, 0.0], abs=CENT
    )
    assert "household_refundable_state_tax_credits" not in arrays.programs
    money = cash_income(inputs) + draws - arrays.taxes + arrays.benefits
    expected = (
        household("household_net_income")
        + draws
        - reported_draw(inputs, draws)
        - household("household_health_benefits")
        + household("household_health_costs")
    )
    assert money == pytest.approx(expected, abs=DOLLAR)


@pytest.mark.parametrize(("draw", "elected"), [(8_000.0, False), (10_000.0, True)])
def test_the_wisconsin_exclusion_is_cited_only_where_elected(draw, elected):
    """The couple's state figure cites the election and Wis. Stat.
    71.05(6)(b)54m at a chosen draw of $10,000, where PolicyEngine-US elects
    the exclusion, and not at $8,000, where it keeps the usual path."""
    result = run_us_drawdown_year(_wisconsin_switch_couple(draw), ENGINE)
    exclusion = [
        "policyengine-us:variables/wi_retirement_income_exclusion_elected",
        "us-wi:statutes/71.05(6)(b)54m",
    ]
    assert [c.id for c in result.state_income_tax.citations] == [
        "policyengine-us:variables/state_income_tax_before_refundable_credits"
    ] + (exclusion if elected else [])


def test_alaska_permanent_fund_dividend_counts_as_a_benefit():
    arrays = ENGINE.evaluate(IDENTITY_CASES["alaska_cash"], np.array([0.0]))
    assert arrays.programs["ak_permanent_fund_dividend"][0] > 0


def test_one_simulation_of_many_households_matches_each_alone():
    inputs = IDENTITY_CASES["new_york_couple_sale"]
    draws = np.array([0.0, 25_000.0, 50_000.0])
    together = ENGINE.evaluate(inputs, draws)
    for index, draw in enumerate(draws):
        alone = ENGINE.evaluate(inputs, np.array([draw]))
        for name in (
            "federal_income_tax",
            "state_income_tax",
            "other_taxes",
            "benefits",
            "taxable_social_security",
            "medicare_income",
            "later_medicare_surcharge",
        ):
            assert getattr(together, name)[index] == pytest.approx(
                getattr(alone, name)[0], abs=0.01
            ), (name, draw)


def test_a_roth_draw_changes_no_tax():
    """$40,000 of pension and $24,000 of Social Security give the same tax as
    the $40,000 IRA draw above: $4,030 on $19,800 of taxable Social Security.
    A $20,000 Roth draw on top changes neither, nor Medicare income."""
    inputs = _single_texan(
        20_000.0,
        {"draw_source": "roth"},
        pension_income=40_000.0,
        roth_balance=100_000.0,
    )
    arrays = ENGINE.evaluate(inputs, np.array([0.0, 20_000.0]))
    assert arrays.federal_income_tax == pytest.approx([4_030.0, 4_030.0], abs=DOLLAR)
    assert arrays.taxable_social_security == pytest.approx([19_800.0, 19_800.0])
    assert arrays.medicare_income[1] == pytest.approx(arrays.medicare_income[0])


def test_a_roth_draw_counts_as_income_for_snap():
    """SNAP counts retirement_distributions, taxable and tax-exempt, as
    unearned income. With $9,000 of Social Security SNAP pays at no draw and
    nothing after a $20,000 Roth draw."""
    inputs = _single_texan(
        20_000.0,
        {"draw_source": "roth"},
        social_security=9_000.0,
        traditional_balance=0.0,
        roth_balance=100_000.0,
    )
    arrays = ENGINE.evaluate(inputs, np.array([0.0, 20_000.0]))
    snap = arrays.programs["snap"]
    assert snap[0] > 0
    assert snap[1] == 0.0


@pytest.mark.parametrize("source", ["traditional", "roth"])
def test_a_withdrawal_from_a_counted_account_leaves_ssi_unchanged(source):
    """Texas, single, born 1950, $8,000 of Social Security and $1,500 in an
    IRA, which counts toward SSI's $2,000 resource limit. Drawing all $1,500
    turns one counted resource into another, which is not income (20 CFR
    416.1103(c); POMS SI 01110.600), so SSI stays at 12 x ($994 - ($666.67 -
    $20)) = $4,168 and the household keeps the whole draw. SNAP counts
    retirement withdrawals as unearned income and falls."""
    balance = "traditional_balance" if source == "traditional" else "roth_balance"
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "TX",
            "you": {"birth_year": 1950, "social_security": 8_000.0, balance: 1_500.0},
            "draw_source": source,
            "draw_amount": 1_500.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([0.0, 1_500.0]))
    ssi = arrays.programs["ssi"]
    assert ssi[0] == pytest.approx(4_168.0, abs=DOLLAR)
    assert ssi[1] == pytest.approx(ssi[0], abs=DOLLAR)
    snap = arrays.programs["snap"]
    assert snap[1] < snap[0] - 100
    money = (
        cash_income(inputs) + np.array([0.0, 1_500.0]) - arrays.taxes + arrays.benefits
    )
    assert money[1] - money[0] == pytest.approx(
        1_500.0 - (snap[0] - snap[1]), abs=DOLLAR
    )


def test_the_rule_changes_take_out_two_sources_and_nothing_else():
    """The reform takes retirement_distributions out of SSI's unearned income
    sources and taxable_401k_distributions out of the income New York's pension
    exclusion covers, and nothing else. PolicyEngine-US leaves interest and
    dividends out of SSI's list itself. SNAP keeps all three."""
    excluded = {"retirement_distributions"}
    already_out = {"interest_income", "dividend_income"}
    reformed = tax_benefit_system(2026).parameters
    ssi = reformed.gov.ssa.ssi.income.sources.unearned("2026-01-01")
    snap = reformed.gov.usda.snap.income.sources.unearned("2026-01-01")
    baseline = Simulation(situation=build_situation(_single_texan(), np.zeros(1)))
    before = baseline.tax_benefit_system.parameters.gov.ssa.ssi.income.sources
    assert excluded <= set(before.unearned("2026-01-01"))
    assert set(ssi) == set(before.unearned("2026-01-01")) - excluded
    assert not already_out & set(before.unearned("2026-01-01"))
    assert excluded | already_out <= set(snap)

    def new_york(parameters) -> set:
        subtractions = parameters.gov.states.ny.tax.income.agi.subtractions
        return set(subtractions.pension_exclusion.sources("2026-01-01"))

    covered = new_york(baseline.tax_benefit_system.parameters)
    assert new_york(reformed) == covered - {"taxable_401k_distributions"}
    assert "taxable_401k_distributions" in covered


@pytest.mark.parametrize(
    ("savings", "income"),
    [("cash_savings", "taxable_interest"), ("taxable_balance", "dividends")],
)
def test_ssi_leaves_out_interest_and_dividends_on_counted_savings(savings, income):
    """SSI excludes interest and dividends earned on countable resources (42
    USC 1382a(b)(23); 20 CFR 416.1124(c)(22)). Tennessee, single, born 1956,
    $7,200 of Social Security, $1,900 of cash earning $85.50 of interest, or
    $1,900 of investments paying $85.50 of dividends (which reach SSI through
    qualified_dividend_income, ordinary_dividend_income and dividend_income):
    SSI is 12 x ($994 - ($600 - $20)) = $4,968, as with neither. Counting
    them would give $4,882.50."""

    def ssi(amount: float) -> float:
        inputs = USDrawdownYearInput.model_validate(
            {
                "state": "TN",
                "you": {"birth_year": 1956, "social_security": 7_200.0},
                savings: 1_900.0,
                income: amount,
                "draw_source": "cash",
            }
        )
        return float(ENGINE.evaluate(inputs, np.array([0.0])).programs["ssi"][0])

    assert ssi(0.0) == pytest.approx(4_968.0, abs=DOLLAR)
    assert ssi(85.50) == pytest.approx(4_968.0, abs=DOLLAR)


def test_colorado_old_age_pension_tests_each_spouse_alone():
    """PolicyEngine-US's co_oap_eligible compares each spouse's own
    ssi_countable_resources with the couple limit, where Colorado adds up
    the couple's (9 CCR 2503-5 3.520.72 A). A Colorado couple born 1956,
    $6,000 of Social Security each and $5,800 of cash: Colorado would pay no
    Old Age Pension, but the cash sits with the first person, so the spouse's
    own figure is $0 and PolicyEngine-US pays the spouse $6,504. The page
    carries a caveat for it. When this fails, PolicyEngine-US has started
    adding up the couple's resources: drop the Colorado caveat
    (core.us_drawdown_year._colorado_caveats)."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "CO",
            "filing_status": "married_filing_jointly",
            "you": {"birth_year": 1956, "social_security": 6_000.0},
            "spouse": {"birth_year": 1956, "social_security": 6_000.0},
            "cash_savings": 5_800.0,
            "draw_source": "cash",
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([0.0]))
    assert arrays.programs["household_state_benefits"][0] == pytest.approx(
        6_504.0, abs=DOLLAR
    )
    assert [c for c in caveats_for(inputs) if "3.520.72 A" in c]


@pytest.mark.parametrize(
    ("source", "draws", "pension"),
    [
        ("traditional", [0.0, 400.0, 600.0], [2_268.0, 2_268.0, 0.0]),
        ("roth", [0.0, 600.0], [2_268.0, 0.0]),
    ],
)
def test_colorado_old_age_pension_counts_a_retirement_withdrawal(
    source, draws, pension
):
    """PolicyEngine-US's Old Age Pension reads its own income sources
    (gov.states.co.ssa.oap.income.sources.unearned), which hold
    retirement_distributions, Roth ones included, and which the SSI reform
    leaves alone. A Colorado single born 1956 with $6,000 of Social Security
    and $1,500 in an IRA or a Roth IRA: SSI is 12 x ($994 - ($500 - $20)) =
    $6,168 at every draw. The pension's grant is $1,032 less ($514 of SSI plus
    $480 of other countable income) = $38 a month, raised to the $189 floor
    (9 CCR 2503-5 3.530 C, 3.532 B), so $2,268. A $400 withdrawal adds $33.33
    a month and keeps the floor; $600 adds $50, which ends the grant. The
    withdrawal caveat says so. The figures are from the colorado checker's
    run of ENGINE.evaluate on these inputs, and hold on 2.239.25. When
    this fails with $2,268 at $600, PolicyEngine-US has stopped counting
    withdrawals for the pension: drop the withdrawal caveat and the docs'
    Colorado paragraph."""
    balance = "traditional_balance" if source == "traditional" else "roth_balance"
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "CO",
            "you": {"birth_year": 1956, "social_security": 6_000.0, balance: 1_500.0},
            "draw_source": source,
            "draw_amount": 0.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array(draws))
    assert list(arrays.programs["ssi"]) == pytest.approx(
        [6_168.0] * len(draws), abs=DOLLAR
    )
    assert list(arrays.programs["household_state_benefits"]) == pytest.approx(
        pension, abs=DOLLAR
    )
    assert [c for c in caveats_for(inputs) if "3.520.785 B.2" in c]
    # Given the result, too: the pension pays with no draw (review-w F1).
    result = run_us_drawdown_year(inputs, ENGINE)
    assert [c for c in caveats_for(inputs, result) if "3.520.785 B.2" in c]


@pytest.mark.parametrize(
    ("social_security", "other_withdrawals", "draws", "caveat"),
    [
        (24_000.0, 0.0, [0.0, 600.0], False),
        (6_000.0, 600.0, [0.0, 400.0], True),
    ],
)
def test_colorado_withdrawal_caveat_follows_the_pension_on_the_engine(
    social_security, other_withdrawals, draws, caveat
):
    """Given a result, the Colorado withdrawal caveat appears only where the
    Old Age Pension pays at the chosen draw or with no draw, or someone has
    other traditional withdrawals (review-w F1). A Colorado single born 1956
    with $1,500 in an IRA. With $24,000 of Social Security, the pension
    counts $2,000 - $20 = $1,980 a month, over its $1,032 grant standard
    (9 CCR 2503-5 3.530 A, 3.533 A.2), and SSI pays nothing ($1,980 is over
    $994 + $20), so household_state_benefits is $0 at every draw and no
    withdrawal can move it: the caveat shows on the inputs alone and not
    given the result. With $6,000 of Social Security and $600 of other IRA
    withdrawals, which reach PolicyEngine-US as taxable_ira_distributions as
    a draw does (us_year_engine._person_inputs), the pension sees the $600
    that ended it in the colorado checker's run of a $600 draw (PolicyEngine-US
    2.239.25 agrees; test_colorado_old_age_pension_counts_a_retirement_withdrawal),
    so it pays $0 at every draw while SSI stays $6,168, and the caveat stays:
    Colorado would count a one-time withdrawal in the month it arrives
    (3.520.781 G). The first case's figures are worked from PolicyEngine-US's
    co_oap source; the second's are inferred from that run. Not yet run."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "CO",
            "you": {
                "birth_year": 1956,
                "social_security": social_security,
                "traditional_balance": 1_500.0,
                "other_traditional_withdrawals": other_withdrawals,
            },
            "draw_amount": draws[-1],
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array(draws))
    assert list(arrays.programs.get("household_state_benefits", [0.0] * 2)) == (
        pytest.approx([0.0, 0.0], abs=DOLLAR)
    )
    ssi = 0.0 if social_security > 12 * (994 + 20) else 6_168.0
    assert list(arrays.programs.get("ssi", [0.0] * 2)) == pytest.approx(
        [ssi, ssi], abs=DOLLAR
    )
    withdrawal = "3.520.785 B.2"
    assert [c for c in caveats_for(inputs) if withdrawal in c]
    result = run_us_drawdown_year(inputs, ENGINE)
    assert bool([c for c in caveats_for(inputs, result) if withdrawal in c]) is caveat


def test_colorado_old_age_pension_counts_the_other_spouses_withdrawals():
    """A Colorado couple born 1956: you have $12,000 of Social Security and
    $200,000 in an IRA, your spouse $6,000 of Social Security and no savings.
    Colorado would pay neither of you, since the couple's savings exceed
    $3,000 (9 CCR 2503-5 3.520.72 A), but PolicyEngine-US tests your spouse's
    own $0 and pays them 12 x ($1,032 - ($500 - $10)) = $6,504 with no
    withdrawal. It deems your unearned income above the $1,032 grant
    standard to your spouse (3.534 B), withdrawals included: a $6,000
    withdrawal deems $468 a month and leaves a $74 grant, raised to the $189
    floor ($2,268); $12,000 deems $968, which ends it. The figures are from
    the colorado researcher's run of these inputs through Eggnest's
    simulation, and hold on 2.239.25. The couple caveat carries the
    deeming sentence. When this fails, PolicyEngine-US has changed how it
    tests or deems a spouse: revisit both Colorado caveats."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "CO",
            "filing_status": "married_filing_jointly",
            "you": {
                "birth_year": 1956,
                "social_security": 12_000.0,
                "traditional_balance": 200_000.0,
            },
            "spouse": {"birth_year": 1956, "social_security": 6_000.0},
            "draw_amount": 0.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([0.0, 6_000.0, 12_000.0]))
    assert list(arrays.programs["household_state_benefits"]) == pytest.approx(
        [6_504.0, 2_268.0, 0.0], abs=DOLLAR
    )
    assert [c for c in caveats_for(inputs) if "3.534 B" in c]


def _year(sim, variable: str) -> list[float]:
    """Each person's total for 2026."""
    return [float(value) for value in np.asarray(sim.calculate(variable, "2026"))]


@pytest.mark.parametrize(
    ("state", "program", "social_security", "interest", "ssi"),
    [
        ("IA", "ia_ssa", 12_000.0, 1_200.0, 168.0),
        ("VA", "va_ag", 18_000.0, 1_200.0, 0.0),
        ("OH", "oh_rss", 0.0, 0.0, 11_928.0),
    ],
)
def test_care_budgets_pay_nothing_in_the_community(
    state, program, social_security, interest, ssi
):
    """Iowa's State Supplementary Assistance, Virginia's Auxiliary Grant and
    Ohio's Residential State Supplement read ssi_unearned_income but pay only
    in a care setting or category the calculator doesn't set: ia_ssa_category
    defaults to REGULAR, and va_ag_certified and oh_rss_certified to false. A
    single born 1955 with $1,500 of cash: in Iowa $12,000 of Social Security
    and $1,200 of interest, so SSI is 12 x ($994 - ($1,000 - $20)) = $168; in
    Virginia $18,000 and $1,200, so no SSI; in Ohio neither, so SSI is 12 x
    $994 = $11,928. When this fails, PolicyEngine-US pays one of them to a
    household living in the community: check its income against the reform."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": state,
            "you": {"birth_year": 1955, "social_security": social_security},
            "taxable_interest": interest,
            "cash_savings": 1_500.0,
            "draw_source": "cash",
            "draw_amount": 0.0,
        }
    )
    sim = simulation(inputs, np.zeros(1))
    assert _year(sim, "ssi") == pytest.approx([ssi], abs=DOLLAR)
    assert _year(sim, program) == pytest.approx([0.0], abs=CENT)


@pytest.mark.parametrize(
    ("state", "program", "couple", "interest", "paid"),
    [
        ("SD", "sd_ssp", False, 0.0, [180.0]),
        ("SD", "sd_ssp", False, 600.0, [0.0]),
        ("WY", "wy_ssp", False, 0.0, [240.0]),
        ("WY", "wy_ssp", False, 600.0, [0.0]),
        ("SD", "sd_ssp", True, 0.0, [0.0, 0.0]),
        ("WY", "wy_ssp", True, 0.0, [0.0, 240.0]),
        ("WY", "wy_ssp", True, 600.0, [0.0, 0.0]),
    ],
)
def test_interest_ends_the_sole_income_supplements(
    state, program, couple, interest, paid
):
    """South Dakota's and Wyoming's supplements go only to SSI recipients with
    no other income (ARSD 67:12:14:03(2); Wyoming Eligibility Online Manual
    M1804). SSI leaves out interest, but both tests count it
    (ssi_gross_unearned_sources), so a single person on full SSI, 12 x $994 =
    $11,928, gets $15 or $20 a month without interest and nothing with $600 of
    it. In a couple where you have $6,000 of Social Security and your spouse
    nothing, SSI is ($17,892 - ($6,000 - $240)) / 2 = $6,066 each; South Dakota
    pools an eligible couple's income (sd_ssp_independent) and pays neither,
    while Wyoming reads each person's own (wy_ssp_eligible) and pays your
    spouse, until half the interest is theirs. Born 1955, $1,500 of cash."""
    values = {
        "state": state,
        "you": {"birth_year": 1955},
        "taxable_interest": interest,
        "cash_savings": 1_500.0,
        "draw_source": "cash",
        "draw_amount": 0.0,
    }
    if couple:
        values["filing_status"] = "married_filing_jointly"
        values["you"]["social_security"] = 6_000.0
        values["spouse"] = {"birth_year": 1955}
    sim = simulation(USDrawdownYearInput.model_validate(values), np.zeros(1))
    ssi = [6_066.0, 6_066.0] if couple else [11_928.0]
    assert _year(sim, "ssi") == pytest.approx(ssi, abs=DOLLAR)
    assert _year(sim, program) == pytest.approx(paid, abs=DOLLAR)


@pytest.mark.parametrize(
    ("state", "program", "paid"), [("SD", "sd_ssp", 180.0), ("WY", "wy_ssp", 240.0)]
)
def test_a_withdrawal_leaves_the_sole_income_supplements(state, program, paid):
    """The calculator reads a withdrawal from an account it counts as savings as
    the savings in another form, not income, so it doesn't stop them."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": state,
            "you": {"birth_year": 1955, "traditional_balance": 1_500.0},
            "draw_amount": 600.0,
        }
    )
    sim = simulation(inputs, np.array([0.0, 600.0]))
    assert _year(sim, "ssi") == pytest.approx([11_928.0] * 2, abs=DOLLAR)
    assert _year(sim, program) == pytest.approx([paid] * 2, abs=DOLLAR)


@pytest.mark.parametrize("state", ["MD", "RI"])
def test_a_workplace_plan_withdrawal_gets_the_state_retirement_subtraction(state):
    """Maryland's pension subtraction (Md. Code Tax-Gen. 10-209) and Rhode
    Island's retirement income subtraction (R.I. Gen. Laws 44-30-12(c)(9))
    cover 401(k) and 403(b) withdrawals but not IRA withdrawals, as
    PolicyEngine-US's source lists for them say. Single, born 1956, $24,000 of
    Social Security: $20,000 from an IRA raises state and local income tax,
    and the same from a workplace plan adds none, whether it is the draw or
    another withdrawal.

    The test reads state plus local income tax. Since a release after 2.15.16,
    PolicyEngine-US counts Maryland's county tax as local income tax, not state
    (its changelog moved "NYC and Maryland county taxes from state income tax
    aggregates into local income tax aggregates"). On 2.239.25 the IRA path's
    $536.50 of Maryland state tax goes entirely to the senior tax credit
    (Md. Code Tax-Gen. 10-754), so its state tax is nil and only the $396.80
    county tax shows the IRA withdrawal being taxed."""

    def state_tax(draw: float, draw_account: str, other: float, kind: str) -> float:
        inputs = USDrawdownYearInput.model_validate(
            {
                "state": state,
                "you": {
                    "birth_year": 1956,
                    "social_security": 24_000.0,
                    "traditional_balance": 300_000.0,
                    "other_traditional_withdrawals": other,
                    "other_withdrawals_account": kind,
                },
                "draw_account": draw_account,
                "draw_amount": draw,
            }
        )
        arrays = ENGINE.evaluate(inputs, np.array([draw]))
        local = arrays.other_tax_parts["local_income_tax_before_refundable_credits"]
        return float(arrays.state_income_tax[0] + local[0])

    assert state_tax(20_000.0, "ira", 0.0, "ira") > 100.0
    assert state_tax(20_000.0, "workplace_plan", 0.0, "ira") == pytest.approx(
        0.0, abs=CENT
    )
    assert state_tax(0.0, "ira", 20_000.0, "ira") > 100.0
    assert state_tax(0.0, "ira", 20_000.0, "workplace_plan") == pytest.approx(
        0.0, abs=CENT
    )


@pytest.mark.parametrize(
    ("account", "draw", "tax"),
    [
        ("workplace_plan", 50_000.0, 2_103.0),
        ("workplace_plan", 20_000.0, 442.75),
        ("ira", 50_000.0, 1_023.0),
    ],
)
def test_new_york_taxes_a_one_off_workplace_withdrawal_in_full(account, draw, tax):
    """New York's $20,000 exclusion covers any IRA withdrawal but only periodic
    payments from a workplace plan (N.Y. Tax Law 612(c)(3-a); 20 NYCRR
    112.3(c)(2)(i)(b), (ii)), so we tax every workplace withdrawal as a one-off
    (round 2 A3). Single, born 1959, $100,000 balance, no other income. By
    hand, $50,000 less the $8,000 standard deduction leaves $42,000, taxed
    $331.50 + $140.80 + $113.30 + 5.4% of $28,100 = $2,103.00. All three
    figures are from the round 2 skeptic's run of the same change, and hold on
    2.239.25."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "NY",
            "you": {"birth_year": 1959, "traditional_balance": 100_000.0},
            "draw_account": account,
            "draw_amount": draw,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([draw]))
    assert arrays.state_income_tax[0] == pytest.approx(tax, abs=0.05)


def test_another_states_government_pension_gets_new_yorks_private_exclusion():
    """New York exempts pensions from the federal government and from New
    York and its local governments, but gives another state's government
    pension only the $20,000 exclusion private pensions get (N.Y. Tax Law
    612(c)(3), (3-a)). PolicyEngine-US subtracts all of
    taxable_public_pension_income, so the form asks for another state's
    government pension under "Pensions and annuities" (indep-24 #4). Single,
    born 1959, $50,000 pension, $1,000 IRA, no draw: as an ordinary pension
    New York's tax is $1,023; as a government pension, none. A pin: it held
    before the form's hint changed, and the hint is what moved."""

    def new_york_tax(field: str) -> float:
        inputs = USDrawdownYearInput.model_validate(
            {
                "state": "NY",
                "you": {
                    "birth_year": 1959,
                    "traditional_balance": 1_000.0,
                    field: 50_000.0,
                },
                "draw_amount": 0.0,
            }
        )
        return float(ENGINE.evaluate(inputs, np.array([0.0])).state_income_tax[0])

    assert new_york_tax("pension_income") == pytest.approx(1_023.0, abs=DOLLAR)
    assert new_york_tax("government_pension_income") == pytest.approx(0.0, abs=CENT)


@pytest.mark.parametrize(
    ("state", "government", "other"),
    [
        ("ID", 10.00, 990.10),
        ("NE", 0.00, 1_302.18),
        ("MN", 1_008.47, 1_749.45),
        ("AL", 0.00, 0.00),
        ("MA", 0.00, 2_245.00),
        ("NC", 1_486.28, 1_486.28),
    ],
)
def test_the_pension_box_sets_the_state_tax(state, government, other):
    """The form's hint and the API's description send each state's favored
    pensions to government_pension_income because PolicyEngine-US taxes the two
    fields apart (round 2 A2). Single, born 1959, $50,000 pension, $1,000 IRA,
    no draw. Massachusetts's $2,245 is 5% of $50,000 less $5,100 of exemptions,
    by hand. PolicyEngine-US 2.239.25 exempts every pension in Alabama, as if
    each were a defined benefit plan. North Carolina taxes both boxes in full,
    which is why a caveat names the pensions it exempts. Nebraska's first
    figure is zero because the adapter sets csrs_retirement_pay
    (us_year_engine._person_inputs)."""
    for field, tax in (
        ("government_pension_income", government),
        ("pension_income", other),
    ):
        inputs = USDrawdownYearInput.model_validate(
            {
                "state": state,
                "you": {
                    "birth_year": 1959,
                    "traditional_balance": 1_000.0,
                    field: 50_000.0,
                },
                "draw_amount": 0.0,
            }
        )
        arrays = ENGINE.evaluate(inputs, np.array([0.0]))
        assert arrays.state_income_tax[0] == pytest.approx(tax, abs=0.05), field


@pytest.mark.parametrize("state", ["IA", "ID", "MO", "WI"])
def test_the_draw_leaves_this_years_medicare_premium_alone(state):
    """PolicyEngine-US deducts Medicare premiums in these states. This year's
    Part B premium turns on income two years ago (42 USC 1395r(i)(4)),
    so a 2026 draw can't raise it: it stays at the standard 12 x $202.90 =
    $2,434.80 across every Medicare line, and state tax never falls as the draw
    grows."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": state,
            "you": {
                "birth_year": 1959,
                "social_security": 24_000.0,
                "traditional_balance": 1_000_000.0,
            },
            "draw_amount": 0.0,
        }
    )
    draws = np.array([0.0, 60_000.0, *np.arange(80_000.0, 220_000.0, 1_000.0)])
    sim = simulation(inputs, draws)
    premium = _year(sim, "medicare_part_b_premium")
    assert premium == pytest.approx([2_434.80] * len(draws), abs=DOLLAR)
    tax = _year(sim, "state_income_tax_before_refundable_credits")
    assert np.all(np.diff(tax) >= -DOLLAR)


def test_louisianas_exemption_covers_ira_withdrawals_as_it_does_pensions():
    """Louisiana's exemption at 65 (La. R.S. 47:44.1(A)), $12,324 for 2026,
    counts IRA and workplace plan withdrawals on its form (2025 IT-540
    instructions, code 06E). Single, 67: $40,000 less $12,324 and the $12,838
    standard deduction leaves $14,838, taxed 3% = $445.14, whether it is a
    pension, a withdrawal or a Roth conversion."""

    def louisiana_tax(**values) -> float:
        inputs = USDrawdownYearInput.model_validate(
            {"state": "LA", "you": {"birth_year": 1959, **values}, "draw_amount": 0.0}
        )
        return float(ENGINE.evaluate(inputs, np.array([0.0])).state_income_tax[0])

    saver = {"traditional_balance": 100_000.0}
    withdrawal = {**saver, "other_traditional_withdrawals": 40_000.0}
    for values in (
        {"pension_income": 40_000.0},
        withdrawal,
        {**withdrawal, "other_withdrawals_account": "workplace_plan"},
        {**saver, "roth_conversion": 40_000.0},
    ):
        assert louisiana_tax(**values) == pytest.approx(445.14, abs=0.05), values


def test_a_couple_gets_both_spouses_georgia_retirement_exclusions():
    """Georgia excludes up to $65,000 of retirement income, which counts
    interest, dividends and capital gains, for each spouse 65 or older
    (ga_retirement_exclusion_person). A Georgia couple born 1956 and 1957,
    $20,000 of Social Security each, $10,000 of interest, $20,000 of
    dividends and a $200,000 sale half of which is gain: split evenly, their
    $130,000 of investment income fits both exclusions and leaves no Georgia
    tax; all on one spouse, it overflows one exclusion and costs $1,746.50."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "GA",
            "filing_status": "married_filing_jointly",
            "you": {"birth_year": 1956, "social_security": 20_000.0},
            "spouse": {"birth_year": 1957, "social_security": 20_000.0},
            "taxable_interest": 10_000.0,
            "dividends": 20_000.0,
            "taxable_balance": 400_000.0,
            "taxable_gain_share": 0.5,
            "draw_source": "taxable",
            "draw_amount": 200_000.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.array([200_000.0]))
    assert arrays.state_income_tax[0] == pytest.approx(0.0, abs=CENT)


def test_retirement_balances_count_for_ssi():
    """$9,000 of Social Security: with $1,500 in an IRA the person passes
    SSI's $2,000 resource test and gets 12 x ($994 - ($750 - $20)) = $3,168;
    with $3,000 they get nothing."""
    zero = np.array([0.0])
    small = ENGINE.evaluate(
        _single_texan(social_security=9_000.0, traditional_balance=1_500.0), zero
    )
    large = ENGINE.evaluate(
        _single_texan(social_security=9_000.0, traditional_balance=3_000.0), zero
    )
    assert small.programs["ssi"][0] == pytest.approx(3_168.0, abs=DOLLAR)
    assert "ssi" not in large.programs


def test_snap_leaves_retirement_accounts_out_of_its_asset_test():
    """$9,000 of Social Security. $300,000 in an IRA leaves SNAP where $30,000
    does, while $300,000 of cash ends it. Both IRA balances exceed the
    Medicare Savings Program's resource limit (msp_asset_eligible reads
    ssi_countable_resources), so the $2,434.80 Part B premium it would pay
    falls on the person and enters SNAP's excess medical deduction
    (snap_allowable_medical_expenses adds medicare_part_b_premium, net of
    msp_part_b_premium_coverage)."""
    zero = np.array([0.0])

    def snap(cash: float = 0.0, **person) -> float:
        inputs = _single_texan(
            0.0, {"cash_savings": cash}, social_security=9_000.0, **person
        )
        return float(ENGINE.evaluate(inputs, zero).programs.get("snap", [0.0])[0])

    modest = snap(traditional_balance=30_000.0)
    assert modest > 0
    assert snap(traditional_balance=300_000.0) == pytest.approx(modest)
    assert snap(cash=300_000.0, traditional_balance=30_000.0) == 0.0


# CMS's 2026 standard Part B premium, $202.90 a month, for the year.
PART_B_2026 = 12 * 202.90


def _californian(cash: float, couple: bool = False) -> USDrawdownYearInput:
    """California, born 1959, $12,000 of Social Security and cash savings,
    no draw; a couple adds a spouse born 1959 with $6,000 of Social Security.
    These are the households verify-r1/ca ran for indep-24 #2."""
    values = {
        "state": "CA",
        "you": {"birth_year": 1959, "social_security": 12_000.0},
        "cash_savings": cash,
        "draw_source": "cash",
        "draw_amount": 0.0,
    }
    if couple:
        values["filing_status"] = "married_filing_jointly"
        values["spouse"] = {"birth_year": 1959, "social_security": 6_000.0}
    return USDrawdownYearInput.model_validate(values)


@pytest.mark.parametrize(
    ("couple", "cash", "covered"),
    [
        (False, 200_000.0, False),
        (False, 120_000.0, True),
        (True, 190_000.0, True),
        (True, 200_000.0, False),
    ],
)
def test_californias_medicare_savings_program_asset_limit(couple, cash, covered):
    """From January 1, 2026, California's Medicare Savings Programs limit
    assets to $130,000 for an individual and $195,000 for a couple (DHCS
    ACWDL 25-27; Medi-Cal Eligibility Division Information Letter 26-03).
    PolicyEngine-US applies those limits from 2.79.6 (PolicyEngine-US PR
    #10360). Each person here meets QMB's income limit, so savings decide.
    Where a program pays, it pays the $202.90 monthly Part B premium; where
    none does, the person pays $2,434.80 for the year, and SNAP counts it as
    a medical expense (snap_allowable_medical_expenses).

    indep-24 #2: PolicyEngine-US 2.15.16 had no California limit from 2024
    on, so the two cases over the limit fail there. verify-r1/ca's log
    (probe_ca.log, probe_ca_msp_dollars.log) shows the single at $200,000
    with the program and no Part B premium; no logged run covers the couple
    at $200,000, but 2.15.16's applies.yaml turns California's test off from
    2024 with no later entry, so any savings pass. The two cases under the
    limit pass on both versions, and fail if PolicyEngine-US applies the
    federal $9,950 and $14,910 instead."""
    inputs = _californian(cash, couple)
    arrays = ENGINE.evaluate(inputs, np.zeros(1))
    assert arrays.coverage["msp"].tolist() == [covered]
    sim = simulation(inputs, np.zeros(1))
    paid = 0.0 if covered else PART_B_2026
    people = 2 if couple else 1
    assert _year(sim, "msp_part_b_premium_coverage") == pytest.approx(
        [PART_B_2026 - paid] * people, abs=CENT
    )
    assert _year(sim, "medicare_part_b_premium") == pytest.approx(
        [paid] * people, abs=CENT
    )
    assert _year(sim, "snap_allowable_medical_expenses") == pytest.approx(
        [paid] * people, abs=CENT
    )


def test_losing_californias_medicare_savings_program_raises_snap():
    """The single above pays the Part B premium at $200,000 of savings and
    not at $120,000, and SNAP's medical deduction makes SNAP larger at
    $200,000: $909 more in 2026 on 2.239.25 ($2,646 against $1,737)."""

    def snap(cash: float) -> float:
        arrays = ENGINE.evaluate(_californian(cash), np.zeros(1))
        return float(arrays.programs.get("snap", np.zeros(1))[0])

    assert snap(200_000.0) > snap(120_000.0)


@pytest.mark.parametrize(
    ("balance", "covered", "snap"),
    [(120_000.0, True, 1_737.0), (300_000.0, False, 2_646.0)],
)
def test_a_californian_ira_over_the_limit_moves_snap(balance, covered, snap):
    """Why California's note marks SNAP and money to spend (round 2 A4). A
    single Californian born 1952 withdraws $12,000 from an IRA and has nothing
    else. California leaves an IRA in payout out of savings (ACWDL 02-51), so
    the balance shouldn't matter, but PolicyEngine-US takes the Medicare
    Savings Program away at $300,000 and SNAP then deducts the Part B
    premium: $909 more. By hand, at $120,000 through September: $1,000 a month
    less the $209 standard deduction is $791, and the $663 utility allowance is
    $267.50 more than half of that. $523.50 is left, so $524, 30% of which
    rounds up to $158, and SNAP is $298 - $158 = $140. From October, with a $217
    deduction, a $686 allowance and a $306 maximum, it is $306 - $147 = $159.
    9 x $140 + 3 x $159 = $1,737. When the two agree, drop
    CALIFORNIA_SNAP_SENTENCE and the note's figures
    (drawdown_us.coverage_notes)."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": "CA",
            "you": {
                "birth_year": 1952,
                "traditional_balance": balance,
                "other_traditional_withdrawals": 12_000.0,
            },
            "draw_amount": 0.0,
        }
    )
    arrays = ENGINE.evaluate(inputs, np.zeros(1))
    assert arrays.coverage["msp"].tolist() == [covered]
    assert arrays.programs["snap"][0] == pytest.approx(snap, abs=DOLLAR)


@pytest.mark.parametrize("state", sorted(MSP_LIMITS))
def test_policyengine_us_stops_msp_at_the_federal_limit(state):
    """$22,000 of Social Security less the $240 disregard is $21,760, 136% of
    the 2026 poverty level for one person ($15,960): past the federal 135%,
    inside each of these states' own limits. PolicyEngine-US 2.239.25 finds no
    Medicare Savings Program in any of them (the round 2 skeptic's run). When
    this fails for a state, PolicyEngine-US has its limits: drop it from
    drawdown_us.MSP_LIMITS."""
    inputs = USDrawdownYearInput.model_validate(
        {
            "state": state,
            "you": {"birth_year": 1952, "social_security": 22_000.0},
            "draw_amount": 0.0,
        }
    )
    assert ENGINE.evaluate(inputs, np.zeros(1)).coverage["msp"].tolist() == [False]


def test_small_snap_steps_and_its_end_are_placed_to_a_few_dollars():
    """$9,000 of Social Security, $50,000 in an IRA and $500 of cash. SNAP
    pays its minimum, $24 a month through September and $25 from October
    ($291 for the year), then falls by $216 near a draw of $16,800 and by
    its last $75 near $17,300. A $250 grid interval can lose up to $287.50
    to a phase-out at a dollar per dollar, so neither step stands out by
    size alone."""
    inputs = _single_texan(
        30_000.0,
        {"cash_savings": 500.0},
        social_security=9_000.0,
        traditional_balance=50_000.0,
    )
    result = run_us_drawdown_year(inputs, ENGINE)
    assert result.with_no_draw.benefits_by_program["snap"] > 0
    steps = [
        round(band.to_benefits * (band.draw_to - band.draw_from))
        for band in result.bands
        if band.draw_to - band.draw_from <= LOCATED
    ]
    assert 216 in steps and 75 in steps
    (end,) = [m for m in result.markers if m.program == "snap"]
    around = ENGINE.evaluate(inputs, np.array([end.draw - LOCATED, end.draw]))
    assert around.programs["snap"][0] > 0
    assert around.programs["snap"][1] == 0.0


def test_api_runs_the_calculator():
    client = TestClient(app)
    scenario = build_us_drawdown_year_scenario(_single_texan(40_000.0))
    response = client.post("/core/simulate", json=scenario.model_dump(mode="json"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == "us_drawdown_year"
    result = body["outputs"][OUTPUT_KEY]
    assert result["federal_income_tax"]["amount"] == pytest.approx(4_030.0, abs=DOLLAR)
    assert result["at_chosen_draw"]["taxable_social_security"] == pytest.approx(
        19_800.0, abs=DOLLAR
    )
    assert body["caveats"]


def test_api_rejects_a_draw_beyond_the_balance():
    client = TestClient(app)
    scenario = build_us_drawdown_year_scenario(_single_texan(40_000.0)).model_dump(
        mode="json"
    )
    scenario["inputs"]["draw_amount"] = 600_000.0
    response = client.post("/core/simulate", json=scenario)
    assert response.status_code == 422


def test_cli_prints_the_input_schema():
    printed = CliRunner().invoke(cli, ["core", "schema", "us-drawdown-input"])
    assert printed.exit_code == 0, printed.output
    schema = json.loads(printed.output)
    assert {"state", "you", "draw_source", "draw_amount"} <= set(schema["properties"])


class TestFrontendFixture:
    """The frontend's tests read recorded runs, which must match the engine."""

    @staticmethod
    def recorder():
        path = Path(__file__).parents[1] / "scripts" / "record_us_drawdown_fixture.py"
        spec = importlib.util.spec_from_file_location("record_us_fixture", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_recorded_runs_match_the_engine(self):
        recorder = self.recorder()
        recorded = json.loads(recorder.FIXTURE.read_text())
        assert set(recorded) == set(recorder.SCENARIOS)
        for name, run in recorder.record().items():
            saved = recorded[name]
            assert saved["inputs"] == run["inputs"], name
            fresh = run["envelope"]["outputs"][OUTPUT_KEY]
            old = saved["envelope"]["outputs"][OUTPUT_KEY]
            # The whole result, as the page tests read all of it (uk-page-11's
            # point, which holds here too).
            for field in sorted(set(fresh) | set(old)):
                assert fresh.get(field) == old.get(field), f"{name}: {field}"
            for words in ("caveats", "assumptions"):
                assert run["envelope"][words] == saved["envelope"][words], name
            # PolicyEngine-US's answers between the sweep's rows, for the
            # page's differential test.
            assert run["probes"] == saved["probes"], f"{name}: probes"

    def test_a_probe_is_what_the_api_returns_at_its_draw(self):
        """A probe is the API's at_chosen_draw for a run at that draw: here the
        one inside the example's SNAP jump (us-page-2)."""
        recorder = self.recorder()
        saved = json.loads(recorder.FIXTURE.read_text())["example"]
        result = saved["envelope"]["outputs"][OUTPUT_KEY]
        jump = next(band for band in result["bands"] if band["jump"])
        probe = next(
            p
            for p in saved["probes"]
            if jump["draw_from"] < p["draw"] < jump["draw_to"]
        )
        fresh = run_us_drawdown_year(
            USDrawdownYearInput(**{**saved["inputs"], "draw_amount": probe["draw"]})
        )
        assert json.loads(fresh.at_chosen_draw.model_dump_json()) == probe
        # The page dims a draw between a jump's rows until the API answers; the
        # answer holds a row at that draw, so the page stops dimming.
        assert probe["draw"] in {row.draw for row in fresh.sweep}
