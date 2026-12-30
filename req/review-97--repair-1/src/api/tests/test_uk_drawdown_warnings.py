"""Warnings for the selected draw, and weekly employee contributions."""

import os

import pytest

from eggnest.core import axiom_uk
from eggnest.core.uk_drawdown_year import run_uk_drawdown_year_scenario

REQUIRED = os.environ.get("EGGNEST_REQUIRE_AXIOM") == "1"

pytestmark = pytest.mark.skipif(
    not REQUIRED and not axiom_uk.available(),
    reason="Axiom rules engine not configured",
)


def scenario(**changes):
    inputs = {
        "birth_date": "1958-06-15",
        "state_pension": 9_360,
        "sipp_balance": 10_000,
        "draw_amount": 3_016,
    }
    return run_uk_drawdown_year_scenario(inputs | changes)


def warnings(**changes):
    return " ".join(scenario(**changes).caveats)


def test_savings_credit_changes_both_sides_of_the_guarantee():
    text = warnings(birth_date="1945-06-10", state_pension=10_920, draw_amount=1_400)
    assert "£208.07" in text and "above £238" in text and text.count("40p") >= 2
    assert "£208.07" not in warnings()


def test_linked_help_by_region():
    for region in ("England", "Wales", "Northern Ireland"):
        text = warnings(region=region)
        assert "NHS" in text and "Cold Weather Payments" in text
        assert "75" in text and "TV licence" in text
        assert ("£150 Warm Home Discount" in text) == (region != "Northern Ireland")


def test_only_a_taxable_pot_draw_triggers_both_warnings():
    for draw in (0, 2_500, 2_501):
        text = warnings(
            draw_amount=draw, sipp_draw_pattern="one_off", sipp_tax_free_cash_first=True
        )
        assert ("emergency" in text) == ("£10,000 a year" in text) == (draw > 2_500)
    assert "emergency" in warnings()
    assert "emergency" not in warnings(draw_source="isa", isa_balance=5_000)


def test_weekly_ni_above_upper_limit():
    # 52 × 8% × (967 - 242) + 2% × (60,000 - 52 × 967).
    result = scenario(birth_date="1965-03-01", employment_income=60_000, draw_amount=0)
    assert result.outputs["uk_drawdown_year_result"]["employee_ni"]["amount"] == 3210.32
