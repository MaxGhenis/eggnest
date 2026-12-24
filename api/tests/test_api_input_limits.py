"""What the retirement simulation endpoints refuse, and how.

- The UK endpoints answer 422 with a reason for input the model refuses, and
  the stream does so before it starts. They used to answer 500.
- NaN, infinity, amounts past a trillion or under a cent, and return
  assumptions out of range are a 422 on every simulation endpoint, with a body
  that is valid JSON. They used to be a 500, or a bare NaN in the stream.
- Every amount the models accept is finite, and zero or at least a cent.
- The largest amounts at the highest returns stay within the 32-bit floats
  PolicyEngine works in, for the longest run the inputs allow.
- A simulation saved before these limits, and outside them, is left out of its
  owner's list and the rest still come back.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from eggnest.comparisons import SS_TIMING_COMPARISON
from eggnest.models import SimulationInput, SSTimingInput
from eggnest.models_uk import UKSimulationInput
from eggnest.money import MAX_SIMULATED_AMOUNT, SimulatedAmount
from eggnest.simulation import MonteCarloSimulator
from main import app, require_user

client = TestClient(app, raise_server_exceptions=False)

UK = {
    "current_age": 70,
    "max_age": 71,
    "annual_spending": 20_000,
    "isa_balance": 100_000,
    "n_simulations": 100,
}
US = {
    "current_age": 70,
    "max_age": 71,
    "annual_spending": 40_000,
    "initial_capital": 500_000,
    "n_simulations": 100,
    "state": "TX",
}
HOLDINGS = {
    **{key: value for key, value in US.items() if key != "initial_capital"},
    "holdings": [{"account_type": "roth_ira", "fund": "vt", "balance": 500_000}],
}


def _not_json(constant: str):
    raise AssertionError(f"{constant} is not JSON")


def _post(path: str, body: dict):
    # json.dumps writes NaN and Infinity, which Python's parser reads back.
    return client.post(
        path, content=json.dumps(body), headers={"content-type": "application/json"}
    )


def _assert_refused(response, field: str) -> None:
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/json"
    detail = json.loads(response.text, parse_constant=_not_json)["detail"]
    assert any(field in error["loc"] and error["msg"] for error in detail)


@pytest.mark.parametrize("path", ["/simulate-uk", "/simulate-uk/stream"])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("isa_balance", -1),
        ("current_age", None),
        ("region", "Atlantis"),
        ("random_seed", -1),
        ("sipp_balance", math.inf),
        ("annual_spending", math.nan),
        ("inflation_rate", math.nan),
        ("gia_balance", 1e39),
        ("isa_balance", 1e-310),
    ],
)
def test_uk_endpoints_refuse_bad_input_before_they_start(path, field, value):
    _assert_refused(_post(path, {**UK, field: value}), field)


@pytest.mark.parametrize("path", ["/simulate-uk", "/simulate-uk/stream"])
def test_uk_endpoints_say_a_required_age_is_missing(path):
    body = {key: value for key, value in UK.items() if key != "current_age"}
    _assert_refused(_post(path, body), "current_age")


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/simulate", US),
        ("/simulate/stream", US),
        ("/simulate-uk", UK),
        ("/simulate-uk/stream", UK),
    ],
)
@pytest.mark.parametrize("text", ["\ud800", "\u00a340,000"])
def test_text_in_place_of_a_number_is_echoed_as_json(path, body, text):
    # Half of a surrogate pair used to be a plain-text 500: UTF-8 has no form
    # for it, though JSON can escape it.
    response = _post(path, {**body, "annual_spending": text})
    _assert_refused(response, "annual_spending")
    assert response.json()["detail"][0]["input"] == text


IN_STATE = {**US, "state": "\ud800"}
SURROGATE_ELSEWHERE = [
    # The reason would quote the text, and Pydantic fails on that.
    ("/simulate", IN_STATE, "body"),
    ("/simulate/stream", IN_STATE, "body"),
    ("/simulate/jobs", IN_STATE, "body"),
    ("/compare-states", {"base_input": US, "compare_states": ["\ud800"]}, "body"),
    (
        "/calculate-household",
        {"state": "\ud800", "people": [{"age": 40}]},
        "body",
    ),
    # The core endpoints check their inputs themselves.
    *(
        (path, {"engine": engine, "country": country, "inputs": inputs}, field)
        for path in ("/core/simulate", "/core/jobs")
        for engine, country, inputs, field in (
            (
                "us_retirement",
                "US",
                {**US, "annual_spending": "\ud800"},
                "annual_spending",
            ),
            (
                "uk_retirement",
                "UK",
                {**UK, "annual_spending": "\ud800"},
                "annual_spending",
            ),
            (
                "us_drawdown_year",
                "US",
                {
                    "state": "TX",
                    "you": {"birth_year": 1955},
                    "draw_amount": "\ud800",
                },
                "draw_amount",
            ),
            ("us_retirement", "US", IN_STATE, "body"),
        )
    ),
]


@pytest.mark.parametrize(("path", "body", "field"), SURROGATE_ELSEWHERE)
def test_text_that_is_not_unicode_is_refused_wherever_it_is(path, body, field):
    # These used to be plain-text 500s.
    _assert_refused(_post(path, body), field)


def test_a_body_of_undeclared_bytes_is_refused_as_json():
    response = client.post(
        "/simulate", content=b"\xff", headers={"content-type": "text/plain"}
    )
    _assert_refused(response, "body")


BAD_US = [
    ("initial_capital", math.inf),
    ("initial_capital", 1e39),
    ("initial_capital", 1e-310),
    ("annual_spending", math.nan),
    ("annual_spending", 1e-310),
    ("pension_annual", 1e39),
    ("employment_income", math.inf),
    ("home_value", math.inf),
    ("inflation_rate", math.nan),
    ("stock_allocation", math.nan),
    ("expected_return", math.nan),
    ("expected_return", math.inf),
    ("expected_return", 10),
    ("return_volatility", -0.1),
    ("return_volatility", math.nan),
]


@pytest.mark.parametrize("path", ["/simulate", "/simulate/stream", "/simulate/jobs"])
@pytest.mark.parametrize(("field", "value"), BAD_US)
def test_us_simulation_refuses_numbers_it_cannot_work_with(path, field, value):
    body = {**US, "return_model": "normal", field: value}
    _assert_refused(_post(path, body), field)


@pytest.mark.parametrize("path", ["/simulate", "/simulate/stream"])
@pytest.mark.parametrize("balance", [math.inf, math.nan, 1e39, 1e-310])
def test_us_simulation_refuses_a_holding_it_cannot_work_with(path, balance):
    holding = {**HOLDINGS["holdings"][0], "balance": balance}
    _assert_refused(_post(path, {**HOLDINGS, "holdings": [holding]}), "balance")


@pytest.mark.parametrize(
    ("path", "input_field", "base", "rest"),
    [
        ("/compare-annuity", "simulation_input", US, {"annuity_monthly_payment": 1e3}),
        ("/compare-states", "base_input", US, {"compare_states": ["CA"]}),
        (
            "/compare-ss-timing",
            "base_input",
            US,
            {"birth_year": 1960, "pia_monthly": 2_000},
        ),
        ("/compare-allocations", "base_input", US, {}),
        ("/compare-withdrawal-strategies", "base_input", HOLDINGS, {}),
        ("/compare-historical-cohorts", "base_input", US, {"start_years": [1990]}),
    ],
)
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("annual_spending", math.inf),
        ("annual_spending", 1e-310),
        ("pension_annual", 1e39),
        ("expected_return", math.nan),
        ("return_volatility", -0.1),
    ],
)
def test_comparisons_refuse_the_same(path, input_field, base, rest, field, value):
    body = {input_field: {**base, field: value}, **rest}
    _assert_refused(_post(path, body), field)


@pytest.mark.parametrize("path", ["/compare-ss-timing", "/compare-ss-timing/jobs"])
@pytest.mark.parametrize("benefit", [0, 0.005, 0.01, 10_001, math.nan])
def test_a_refused_benefit_at_full_retirement_age_is_named(path, benefit):
    """One cent at full retirement age is less than a cent at 62."""
    body = {"base_input": US, "birth_year": 1960, "pia_monthly": benefit}
    _assert_refused(_post(path, body), "pia_monthly")


# Every full retirement age there is, from 65 to 67.
@pytest.mark.parametrize("birth_year", [1900, *range(1937, 1961), 2010])
@pytest.mark.parametrize("benefit", [0.02, 10_000])
def test_an_accepted_benefit_can_be_claimed_at_every_age(birth_year, benefit):
    comparison = SSTimingInput(
        base_input=US, birth_year=birth_year, pia_monthly=benefit
    )
    for age, params in SS_TIMING_COMPARISON.options(comparison):
        # As a submission does, before any worker starts.
        claimed = SimulationInput.model_validate(params.model_dump())
        assert claimed.social_security_start_age == age
        assert claimed.social_security_monthly >= 0.01


@pytest.mark.parametrize("payment", [math.inf, math.nan, 1e39, 1e-310, 0])
def test_an_annuity_payment_must_be_a_usable_amount(payment):
    body = {"simulation_input": US, "annuity_monthly_payment": payment}
    _assert_refused(_post("/compare-annuity", body), "annuity_monthly_payment")


@given(st.floats() | st.floats(0, 1) | st.floats(0, 2 * MAX_SIMULATED_AMOUNT))
def test_an_accepted_amount_is_zero_or_from_a_cent_to_a_trillion(value):
    usable = value == 0 or 0.01 <= value <= MAX_SIMULATED_AMOUNT
    if usable:
        assert TypeAdapter(SimulatedAmount).validate_python(value) == value
    else:
        with pytest.raises(ValidationError):
            TypeAdapter(SimulatedAmount).validate_python(value)


@pytest.mark.parametrize(
    ("model", "body"), [(SimulationInput, US), (UKSimulationInput, UK)]
)
def test_every_number_the_simulations_take_must_be_finite(model, body):
    """A field added later without a limit of its own is covered too."""

    def takes_a_number(schema):
        return schema.get("type") == "number" or any(
            map(takes_a_number, schema.get("anyOf", []))
        )

    fields = model.model_json_schema()["properties"]
    numbers = [name for name, schema in fields.items() if takes_a_number(schema)]
    assert {"annual_spending", "employment_income", "expected_return"} <= {*numbers}
    for name in numbers:
        for value in (math.nan, math.inf, -math.inf):
            with pytest.raises(ValidationError) as refused:
                model.model_validate({**body, name: value})
            assert any(name in error["loc"] for error in refused.value.errors())


@pytest.mark.parametrize("portfolio", ["simple", "holdings"])
def test_the_largest_accepted_inputs_stay_within_32_bit_floats(monkeypatch, portfolio):
    """102 years at the highest return and volatility, untaxed so that nothing
    slows the growth. Each amount goes through a 32-bit float, as PolicyEngine
    would hold it."""
    largest = {"initial_capital": MAX_SIMULATED_AMOUNT}
    if portfolio == "holdings":
        largest = {
            "holdings": [
                {
                    "account_type": "taxable",
                    "fund": "sp500",
                    "balance": MAX_SIMULATED_AMOUNT,
                }
            ]
        }
    params = SimulationInput(
        **largest,
        annual_spending=MAX_SIMULATED_AMOUNT,
        pension_annual=MAX_SIMULATED_AMOUNT,
        social_security_monthly=MAX_SIMULATED_AMOUNT,
        employment_income=MAX_SIMULATED_AMOUNT,
        employment_growth_rate=0.10,
        retirement_age=100,
        inflation_rate=0.10,
        current_age=18,
        max_age=120,
        return_model="normal" if portfolio == "simple" else "bootstrap",
        expected_return=0.5,
        return_volatility=1.0,
        dividend_yield=0.0,
        n_simulations=20_000,
        random_seed=1,
        include_mortality=False,
    )
    simulator = MonteCarloSimulator(params)
    largest_seen = 0.0

    def untaxed(*, ages, **amounts):
        nonlocal largest_seen
        for name, values in amounts.items():
            if name.endswith("_array"):
                held = np.asarray(values, dtype=np.float32)
                assert np.isfinite(held).all(), name
                largest_seen = max(largest_seen, float(held.max()))
        nothing = np.zeros(len(ages))
        return dict.fromkeys(
            ["federal_income_tax", "state_income_tax", "total_tax"], nothing
        )

    monkeypatch.setattr(simulator.tax_calc, "calculate_batch_taxes", untaxed)
    result = simulator.run()

    json.dumps(result.model_dump(), allow_nan=False)
    portfolio_peak = max(result.percentile_paths["p95"])
    assert max(largest_seen, float(simulator._paths.max()), portfolio_peak) < 3.4e38


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("expected_return", 0.6),
        ("return_volatility", 1.2),
        ("return_volatility", -0.1),
        ("home_value", 2e12),
        ("state", None),
    ],
)
def test_a_saved_simulation_outside_the_limits_leaves_the_rest_listed(
    monkeypatch, caplog, field, value
):
    def row(name: str, **changes) -> dict:
        return {
            "id": name,
            "user_id": "owner",
            "name": name,
            "input_params": {**US, **changes},
            "created_at": "2026-01-02T03:04:05+00:00",
            "updated_at": None,
        }

    async def saved(user_id: str) -> list[dict]:
        assert user_id == "owner"
        return [row("newest"), row("outside", **{field: value}), row("oldest")]

    monkeypatch.setattr("main.get_user_simulations", saved)
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: {"id": "owner"})
    response = client.get("/simulations")
    assert response.status_code == 200
    listed = response.json()
    assert [item["name"] for item in listed] == ["newest", "oldest"]
    assert listed[0]["created_at"] == "2026-01-02T03:04:05+00:00"
    assert listed[0]["input_params"]["annual_spending"] == US["annual_spending"]
    # The log says which row and field, not the amount.
    (logged,) = [r.getMessage() for r in caplog.records if r.name == "main"]
    assert "outside" in logged and field in logged
    assert str(value) not in logged
