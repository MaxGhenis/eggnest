"""Tests for the core UK retirement engine envelope."""

import re

from fastapi.testclient import TestClient

from eggnest.core.router import run_core_scenario
from eggnest.core.uk_retirement import (
    OUTPUT_KEY,
    build_uk_retirement_scenario,
    extract_uk_simulation_result,
)
from eggnest.core.uk_retirement import (
    _caveats as caveats_for,
)
from eggnest.models_uk import UKSimulationInput
from main import app

client = TestClient(app)


def small_uk_input() -> UKSimulationInput:
    return UKSimulationInput(
        current_age=65,
        max_age=65,
        annual_spending=10_000,
        isa_balance=100_000,
        sipp_balance=0,
        gia_balance=0,
        state_pension_annual=0,
        state_pension_start_age=67,
        n_simulations=100,
        random_seed=123,
        include_mortality=False,
    )


def test_core_uk_retirement_returns_versioned_envelope():
    scenario = build_uk_retirement_scenario(
        small_uk_input(), tags={"fixture": "small-uk"}
    )

    result = run_core_scenario(scenario)
    legacy_result = extract_uk_simulation_result(result)

    assert result.schema_version == "eggnest.result.v1"
    assert result.scenario_schema_version == "eggnest.scenario.v1"
    assert result.engine == "uk_retirement"
    assert result.country == "GBR"
    assert OUTPUT_KEY in result.outputs
    assert result.reproducibility.random_seed == 123
    assert "policyengine-uk-compiled" in result.reproducibility.tax_engine_versions
    assert result.assumptions["currency"] == "GBP"
    assert any("not financial" in caveat for caveat in result.caveats)
    assert legacy_result.success_rate == legacy_result.strict_horizon_success_rate


def test_core_simulate_endpoint_returns_envelope():
    scenario = build_uk_retirement_scenario(small_uk_input())

    response = client.post("/core/simulate", json=scenario.model_dump())

    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "uk_retirement"
    assert data["country"] == "GBR"
    assert OUTPUT_KEY in data["outputs"]
    assert data["outputs"][OUTPUT_KEY]["metadata"]["n_simulations"] == 100


def test_core_uk_retirement_states_both_minimum_pension_ages():
    """Finance Act 2004 s.279(1): 55, then 57 from 6 April 2028."""
    with_a_pot = small_uk_input().model_copy(
        update={"current_age": 54, "max_age": 57, "sipp_balance": 50_000}
    )
    result = run_core_scenario(build_uk_retirement_scenario(with_a_pot))

    rules = result.assumptions["account_rules"]
    assert rules["sipp_minimum_pension_age"] == 55
    assert rules["sipp_later_minimum_pension_age"] == 57
    assert rules["sipp_minimum_pension_age_rises"] == "2028-04-06"
    caveats = " ".join(result.caveats)
    assert "57 from 6 April 2028 (Finance Act 2004 s.279(1))" in caveats
    assert "protected pension ages" in caveats
    assert "draws enough at 55 to cover what the year at 56 will lack" in caveats
    # Both ages have passed for someone of 65, and without a pot neither matters.
    assert "minimum pension age" not in _caveats(sipp_balance=50_000)
    assert "minimum pension age" not in _caveats(current_age=54)


def _caveats(**changes) -> str:
    return " ".join(caveats_for(small_uk_input().model_copy(update=changes)))


def test_caveats_say_that_gilt_interest_goes_untaxed():
    """Interest is taxable (ITTOIA 2005 s.369), and the return data has only
    gilts' total return, so the simulator can't tax it. It matters only for
    gilts outside an ISA or a pension."""
    gilts = "Interest on gilts in your general investment account goes untaxed"
    assert gilts in _caveats(gia_balance=50_000, equity_weight=0.6)
    assert gilts not in _caveats(gia_balance=0, equity_weight=0.6)
    assert gilts not in _caveats(gia_balance=50_000, equity_weight=1.0)
    # A Gaussian return has no gilts: its income is all dividends.
    assert gilts not in _caveats(gia_balance=50_000, return_source="gaussian")


def test_caveats_say_the_scottish_bands_are_a_proposal():
    proposal = "the ones the Scottish Government proposed on 3 December 2026"
    assert proposal in _caveats(region="Scotland")
    assert proposal not in _caveats(region="Wales")


def test_caveats_say_that_the_pensioners_allowance_is_left_out():
    """Announced for 2027/28 to 2029/30 and not yet law: 20% of the £467 between
    £12,570 and the £13,037 full new State Pension is £93.40, rounded up to £94."""
    assert "the Pension Tax Allowance, which isn’t law yet" in _caveats()
    assert "up to £94 a year" in _caveats()


def test_caveats_name_what_the_form_does_not_ask():
    """The three things issue #85 says are missing, each only where it matters."""
    taken = "If you’ve already taken tax-free cash from it"
    assert taken in _caveats(sipp_balance=50_000)
    assert taken not in _caveats()

    working = {"current_age": 50, "employment_income": 40_000, "retirement_age": 65}
    for text in (
        "We add no tax relief on pension contributions, and nothing from your employer",
        "Pension saving of more than £60,000 a year can bear a tax charge",
        "You can put £20,000 a year into ISAs",
    ):
        assert text in _caveats(**working)
        assert text not in _caveats(**working | {"savings_rate": 0})
        assert text not in _caveats(**working | {"current_age": 65})

    assert "Capital Gains Tax" in _caveats(gia_balance=1)
    assert "Capital Gains Tax" not in _caveats()
    assert "raise them with prices" in _caveats(other_pension_income=5_000)
    assert "the same amount in cash terms" in _caveats(
        other_pension_income=5_000, other_pension_rises=False
    )


def test_caveats_are_fit_for_a_visitor():
    """The page shows them as they are, so none may use a name from the code."""
    everything = small_uk_input().model_copy(
        update={
            "current_age": 50,
            "employment_income": 40_000,
            "sipp_balance": 1,
            "gia_balance": 1,
            "other_pension_income": 1,
            "region": "Scotland",
            "include_mortality": True,
        }
    )
    for axiom_tax in (False, True):
        caveats = caveats_for(everything, axiom_tax=axiom_tax)
        assert len(caveats) == len(set(caveats)) >= 15
        for caveat in caveats:
            assert not re.search(r"\w_\w", caveat), caveat
            assert caveat.endswith("."), caveat


def test_simulate_uk_includes_core_caveats():
    inputs = small_uk_input()
    response = client.post("/simulate-uk", json=inputs.model_dump())
    assert response.status_code == 200
    assert response.json()["caveats"] == caveats_for(inputs)


def test_contribution_caveats_follow_savings_split():
    worker = {"current_age": 50, "employment_income": 40_000, "isa_balance": 0}
    isa = _caveats(**worker, sipp_contribution_share=0, sipp_balance=50_000)
    assert "into ISAs" in isa
    assert "tax relief on pension contributions" not in isa
    assert "Pension saving" not in isa
    assert "untouched" in isa

    pension = _caveats(**worker, sipp_contribution_share=1)
    assert "into ISAs" not in pension
    assert "Pension saving" in pension
    assert "tax relief on pension contributions" in pension

    both = _caveats(**worker, sipp_contribution_share=0.5)
    assert "into ISAs" in both
    assert "Pension saving" in both
