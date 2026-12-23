"""Tests for agent-facing household resource surfaces."""

import json
import types
import typing

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from pydantic import BaseModel

from eggnest.cli import main as cli_main
from eggnest.core import (
    uk_drawdown_year,
    uk_retirement,
    us_drawdown_year,
    us_household_resources,
    us_retirement,
)
from eggnest.household import compare_earnings_grid, validate_household_payload
from eggnest.models import (
    MAX_ANNUAL_AMOUNT,
    EarningsGridInput,
    HouseholdInput,
    HouseholdResult,
    PersonInput,
    SimulationResult,
)
from eggnest.models_uk import UKSimulationResult
from eggnest.models_uk_drawdown import UKDrawdownYearResult
from eggnest.models_us_drawdown import USDrawdownYearResult
from eggnest.programs import list_programs
from main import app

client = TestClient(app)


def household_input() -> HouseholdInput:
    return HouseholdInput(
        state="TX",
        year=2025,
        people=[
            PersonInput(age=28, employment_income=20_000, is_tax_unit_head=True),
            PersonInput(age=4, is_tax_unit_dependent=True),
        ],
    )


def test_openapi_uses_eggnest_branding():
    response = client.get("/openapi.json")

    assert response.status_code == 200
    openapi = response.json()
    assert openapi["info"]["title"] == "Eggnest API"
    schemas = openapi["components"]["schemas"]
    for name in ("EngineScenario", "EngineResult", "ProgramOutput"):
        assert "Eggnest" in schemas[name]["description"]


def test_program_catalog_exposes_household_resources():
    programs = list_programs(jurisdiction="us")

    household = next(
        program for program in programs if program.id == "us_household_resources"
    )
    assert household.engine == "us_household_resources"
    assert household.primary_output == "household_resources_result.net_income"


# Each engine's output key and the model of the result it returns under it.
RESULTS = {
    "us_household_resources": (us_household_resources.OUTPUT_KEY, HouseholdResult),
    "us_retirement": (us_retirement.OUTPUT_KEY, SimulationResult),
    "uk_retirement": (uk_retirement.OUTPUT_KEY, UKSimulationResult),
    "uk_drawdown_year": (uk_drawdown_year.OUTPUT_KEY, UKDrawdownYearResult),
    "us_drawdown_year": (us_drawdown_year.OUTPUT_KEY, USDrawdownYearResult),
}


def _is_model(annotation) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _kind(annotation) -> str:
    """The catalog kind of a result field's JSON, null aside."""
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        (annotation,) = [
            part for part in typing.get_args(annotation) if part is not type(None)
        ]
    origin = typing.get_origin(annotation) or annotation
    if origin in (int, float):
        return "scalar"
    if origin is list:
        return "series"
    if origin is dict or _is_model(origin):
        return "object"
    raise AssertionError(f"no kind for {annotation}")


def test_the_catalog_lists_every_engine():
    assert {program.engine for program in list_programs()} == set(RESULTS)


@pytest.mark.parametrize("program", list_programs(), ids=lambda program: program.id)
def test_program_outputs_describe_fields_of_their_engine_results(program):
    """Agents read the outputs `GET /programs` names, so each must be a field
    of the result its engine returns, under that engine's output key, and its
    kind must be that field's type (round 2 S1: UK pension_credit and US
    benefits said scalar for an object holding the amount, the engine and its
    citations). An object that holds an `amount` says so, and the primary
    output is a number."""
    output_key, model = RESULTS[program.engine]
    key, _, primary = program.primary_output.partition(".")
    assert key == output_key
    fields = {
        output.name: model.model_fields[output.name] for output in program.outputs
    }
    declared = {output.name: output.kind for output in program.outputs}
    assert declared == {n: _kind(field.annotation) for n, field in fields.items()}
    assert declared[primary] == "scalar"
    for output in program.outputs:
        annotation = fields[output.name].annotation
        if _is_model(annotation) and "amount" in annotation.model_fields:
            assert "`amount`" in output.description, output.name


def test_no_drawdown_scope_claims_every_draw():
    """round 2 A6: the US sweep stops at the larger of $250,000 and 1.25 times
    the draw (docs/us-drawdown-year.md), the UK's at £180,000 or 1.25 times it,
    so neither scope says it covers every draw the account allows."""
    scopes = {program.id: program.scope for program in list_programs()}
    for program, top, limit in (
        (
            "us_drawdown_year",
            "$250,000 and 1.25 times",
            "within what the account holds",
        ),
        ("uk_drawdown_year", "£180,000 or 1.25 times", "within the balance"),
    ):
        assert "every draw" not in scopes[program]
        assert top in scopes[program]
        assert limit in scopes[program]


def test_programs_endpoint_exposes_catalog():
    response = client.get("/programs?jurisdiction=us")

    assert response.status_code == 200
    assert any(program["id"] == "us_household_resources" for program in response.json())


def test_validate_household_payload_returns_next_questions():
    result = validate_household_payload({"people": [{"age": 30}]})

    assert result.status == "needs_input"
    assert "state" in result.missing_inputs
    assert "people[0].income" in result.missing_inputs
    assert result.high_impact_questions


def test_validate_household_endpoint_accepts_partial_payload():
    response = client.post("/household/validate", json={"people": [{"age": 30}]})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "needs_input"
    assert "state" in data["missing_inputs"]


def test_compare_earnings_grid_returns_rows():
    result = compare_earnings_grid(
        EarningsGridInput(
            base_input=household_input(),
            income_min=0,
            income_max=2_000,
            step=1_000,
        )
    )

    assert len(result.rows) == 3
    assert result.rows[0].employment_income == 0
    assert result.rows[-1].employment_income == 2_000
    assert result.comparison_summary
    assert any(citation.id == "us:statutes/7/2017" for citation in result.citations)


def test_compare_earnings_grid_endpoint_returns_rows():
    response = client.post(
        "/compare-earnings-grid",
        json={
            "base_input": household_input().model_dump(),
            "income_min": 0,
            "income_max": 2_000,
            "step": 1_000,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert len(data["rows"]) == 3
    assert data["income_max"] == 2_000
    assert any(citation["id"] == "us:statutes/7/2017" for citation in data["citations"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("income_min", "NaN"),
        ("income_max", "1e309"),
        ("step", "Infinity"),
    ],
)
def test_compare_earnings_grid_endpoint_rejects_nonfinite_numbers(field, value):
    body = (
        f'{{"base_input": {household_input().model_dump_json()}, "{field}": {value}}}'
    )
    response = client.post(
        "/compare-earnings-grid",
        content=body,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", field]
    assert error["type"] == "finite_number"


@pytest.mark.parametrize("value", ["1e100", "1e300", "1e309", "Infinity", "NaN"])
@pytest.mark.parametrize(
    "path", ["/calculate-household", "/compare-earnings-grid", "/compare-life-event"]
)
def test_household_endpoints_reject_amounts_too_large_to_calculate(path, value):
    """These reached PolicyEngine, whose NaN answers became a 500."""
    household = household_input().model_dump(mode="json")
    household["people"][0]["pension_income"] = "AMOUNT"
    body = {
        "/calculate-household": household,
        "/compare-earnings-grid": {"base_input": household, "income_max": 0},
        "/compare-life-event": {"before": household, "after": household},
    }[path]
    response = client.post(
        path,
        content=json.dumps(body).replace('"AMOUNT"', value),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"][-1] == "pension_income"
    assert error["type"] in {"finite_number", "less_than_equal"}


@pytest.mark.parametrize("field", ["income_min", "income_max"])
def test_earnings_grid_rejects_earnings_too_large_to_calculate(field):
    grid = {"income_min": 0, "income_max": 1e300, "step": 1e300, field: 1e300}
    response = client.post(
        "/compare-earnings-grid",
        json={"base_input": household_input().model_dump(mode="json"), **grid},
    )

    assert response.status_code == 422
    assert ["body", field] in [error["loc"] for error in response.json()["detail"]]


def test_the_largest_accepted_amount_is_calculated():
    """The ceiling is low enough that PolicyEngine's answer is a number."""
    household = household_input().model_dump(mode="json")
    amounts = [name for name in household["people"][0] if name.endswith("income")]
    for name in [*amounts, "social_security", "capital_gains"]:
        household["people"][0][name] = MAX_ANNUAL_AMOUNT
    response = client.post(
        "/compare-earnings-grid",
        json={
            "base_input": household,
            "income_min": MAX_ANNUAL_AMOUNT,
            "income_max": MAX_ANNUAL_AMOUNT,
        },
    )

    assert response.status_code == 200
    assert response.json()["rows"][0]["total_taxes"] > MAX_ANNUAL_AMOUNT


@pytest.mark.parametrize("path", ["/core/simulate", "/core/jobs"])
def test_core_scenarios_reject_amounts_too_large_to_calculate(path):
    household = household_input().model_dump(mode="json")
    household["people"][0]["pension_income"] = "AMOUNT"
    scenario = {
        "engine": "us_household_resources",
        "country": "USA",
        "inputs": household,
    }
    response = client.post(
        path,
        content=json.dumps(scenario).replace('"AMOUNT"', "Infinity"),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert "pension_income" in response.text


def test_validation_errors_keep_fastapis_shape():
    """The API-wide handler changes nothing but numbers JSON cannot encode."""
    response = client.post("/household/resources", json={"state": 5})

    assert response.status_code == 422
    assert response.json()["detail"] == [
        {
            "type": "string_type",
            "loc": ["body", "state"],
            "msg": "Input should be a valid string",
            "input": 5,
        },
        {
            "type": "missing",
            "loc": ["body", "people"],
            "msg": "Field required",
            "input": {"state": 5},
        },
    ]


def test_programs_list_cli_outputs_json():
    result = CliRunner().invoke(cli_main, ["programs", "list", "--jurisdiction", "us"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert any(
        program["id"] == "us_household_resources" for program in payload["programs"]
    )


def test_household_validate_cli_outputs_json(tmp_path):
    household_file = tmp_path / "household.yaml"
    household_file.write_text("""
people:
  - age: 30
""")

    result = CliRunner().invoke(
        cli_main,
        ["household", "validate", str(household_file)],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["status"] == "needs_input"
    assert "state" in payload["missing_inputs"]


def test_household_run_cli_outputs_legacy_json(tmp_path):
    household_file = tmp_path / "household.yaml"
    household_file.write_text("""
state: TX
year: 2025
people:
  - age: 28
    employment_income: 20000
    is_tax_unit_head: true
  - age: 4
    is_tax_unit_dependent: true
""")

    result = CliRunner().invoke(
        cli_main,
        ["household", "run", str(household_file), "--output-format", "legacy"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["total_income"] == 20_000
    assert "net_income" in payload


def test_compare_earnings_grid_cli_outputs_json(tmp_path):
    household_file = tmp_path / "household.yaml"
    household_file.write_text("""
state: TX
year: 2025
people:
  - age: 28
    employment_income: 20000
    is_tax_unit_head: true
  - age: 4
    is_tax_unit_dependent: true
""")

    result = CliRunner().invoke(
        cli_main,
        [
            "compare",
            "earnings-grid",
            str(household_file),
            "--income-min",
            "0",
            "--income-max",
            "2000",
            "--step",
            "1000",
        ],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload["rows"]) == 3
    assert payload["income_max"] == 2_000
