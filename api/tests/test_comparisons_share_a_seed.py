"""Compare plans without paying for a tax calculation on every path."""

import pytest
from fastapi.testclient import TestClient

from eggnest.simulation import MonteCarloSimulator
from eggnest.tax import TaxCalculator
from main import app

from .stand_in_taxes import no_tax


@pytest.fixture
def seeds(monkeypatch):
    seen = []
    original = MonteCarloSimulator.run

    def run(simulator):
        seen.append(simulator.params.random_seed)
        return original(simulator)

    monkeypatch.setattr(MonteCarloSimulator, "run", run)
    monkeypatch.setattr(
        TaxCalculator, "calculate_batch_taxes", lambda _, year: no_tax(year)
    )
    return seen


PLAN = {
    "current_age": 65,
    "max_age": 66,
    "n_simulations": 200,
    "initial_capital": 500_000,
    "annual_spending": 60_000,
}


@pytest.mark.parametrize(
    "path,options",
    [
        ("/compare-allocations", {"allocations": [0.2, 0.6]}),
        (
            "/compare-ss-timing",
            {"birth_year": 1960, "pia_monthly": 2000, "claiming_ages": [66, 67]},
        ),
    ],
)
def test_shared_draws(seeds, path, options):
    response = TestClient(app).post(path, json={"base_input": PLAN, **options})
    assert response.status_code == 200
    assert len(seeds) == 2
    assert seeds[0] == seeds[1] is not None


def test_blended_returns_and_tie(seeds):
    result = TestClient(app).post(
        "/compare-allocations",
        json={"base_input": dict(PLAN, random_seed=0), "allocations": [0.2, 0.6]},
    )
    assert seeds == [0, 0]
    body = result.json()
    # Population deviations of annual VT/BND blends over 2008–2024.
    assert [row["volatility"] for row in body["results"]] == [0.0606, 0.1174]
    assert "tie" in body["comparison_summary"].lower()
