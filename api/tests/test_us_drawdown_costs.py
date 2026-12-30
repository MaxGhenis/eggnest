"""2026 drawdown regressions for the examples in #81–83."""

import numpy as np
import pytest

from eggnest.core.us_drawdown_year import caveats_for
from eggnest.models_us_drawdown import USDrawdownYearInput
from eggnest.us_year_engine import PolicyEngineUSYear, build_situation


def household(state="CA", **facts):
    return USDrawdownYearInput(
        state=state,
        you={
            "birth_year": 1958,
            "social_security": 12_000,
            "traditional_balance": 20_000,
        },
        cash_savings=500,
        draw_amount=3_000,
        **facts,
    )


def test_rent_snap():
    # #81, 7 CFR 273.9(d)(6). Net $0 without a draw. With a draw,
    # $1,041 - ($1,463 - $520.50) = $98.50 through September.
    result = PolicyEngineUSYear().evaluate(
        household(monthly_rent=800), np.array([0, 3000])
    )
    assert result.programs["snap"].tolist() == [
        9 * 298.0000 + 3 * 306.0000,
        9 * 268.0000 + 3 * 286.0000,
    ]


def test_food_box_is_eligibility_only():
    result = PolicyEngineUSYear().evaluate(household(), np.array([3000, 20000]))
    assert "commodity_supplemental_food_program" not in result.programs
    assert result.coverage["csfp"].tolist() == [True, False]
    assert result.benefits[0] == 390.0000


def test_annual_costs():
    inputs = household(
        monthly_mortgage=700,
        property_tax=2400,
        home_insurance=900,
        heating_or_cooling=True,
        monthly_medical=75,
    )
    situation = build_situation(inputs, np.array([0]))
    person = situation["people"]["you_0"]
    unit = situation["spm_units"]["spm_units_0"]
    assert person["real_estate_taxes"]["2026"] == 2400.0000
    assert person["other_medical_expenses"]["2026"] == 900.0000
    assert unit["mortgage_payments"]["2026"] == 8400.0000
    assert unit["homeowners_insurance"]["2026"] == 900.0000
    assert unit["has_heating_cooling_expense"]["2026"] is True
    home = situation["households"]["household_0"]
    assert home["tenure_type"]["2026"] == "OWNED_WITH_MORTGAGE"


@pytest.mark.parametrize("state", ["MS", "AL", "AR"])
def test_state_counts_exempt_interest(state):
    assert not any(
        "other states’ bonds. We don’t" in text
        for text in caveats_for(household(state, tax_exempt_interest=100))
    )


def test_state_and_cost_caveats():
    notes = " ".join(caveats_for(household("NJ")))
    assert "your own IRA contributions" in notes
    assert "lose more or less" in notes
    filled = " ".join(caveats_for(household(monthly_rent=800)))
    assert "your own IRA contributions" not in filled
    assert "lose more or less" not in filled
