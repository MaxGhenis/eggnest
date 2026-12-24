"""Tests for the core UK retirement engine envelope."""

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
    result = run_core_scenario(build_uk_retirement_scenario(small_uk_input()))

    rules = result.assumptions["account_rules"]
    assert rules["sipp_minimum_pension_age"] == 55
    assert rules["sipp_later_minimum_pension_age"] == 57
    assert rules["sipp_minimum_pension_age_rises"] == "2028-04-06"
    caveats = " ".join(result.caveats)
    assert "57 from 6 April 2028 (Finance Act 2004 s.279(1))" in caveats
    assert "protected pension ages" in caveats
    assert "draws enough at 55 to cover what the year at 56 will lack" in caveats


def _caveats(**changes) -> str:
    return " ".join(caveats_for(small_uk_input().model_copy(update=changes)))


def test_caveats_say_that_gilt_interest_goes_untaxed():
    """Interest is taxable (ITTOIA 2005 s.369), and the return data has only
    gilts' total return, so the simulator can't tax it. It matters only for
    gilts outside an ISA or a pension."""
    gilts = "Interest on gilts in the general investment account goes untaxed"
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
    assert "Pension Tax Allowance, is not yet law and is left out" in _caveats()
    assert "up to £94 a year" in _caveats()
