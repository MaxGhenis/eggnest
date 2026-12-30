from types import SimpleNamespace

import pytest

from eggnest.models import SimulationInput, SpouseInput, SSTimingInput
from eggnest.simulation import MonteCarloSimulator
from eggnest.ss_timing import calculate_adjusted_benefit
from main import compare_ss_timing_endpoint

from .stand_in_taxes import no_tax


def plan(**kwargs):
    return SimulationInput(
        initial_capital=500000,
        annual_spending=40000,
        social_security_monthly=2000,
        n_simulations=100,
        include_mortality=False,
        inflation_rate=0,
        **kwargs,
    )


@pytest.mark.parametrize(
    "age,basis,monthly",
    [
        (62, {}, 2000.0000),
        (62, {"social_security_basis": "fra"}, 1400.0000),
        (70, {"social_security_basis": "fra"}, 2480.0000),
    ],
)
def test_claim(monkeypatch, age, basis, monthly):
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    sim = MonteCarloSimulator(
        plan(current_age=62, max_age=71, social_security_start_age=age, **basis)
    )
    monkeypatch.setattr(sim.tax_calc, "calculate_batch_taxes", no_tax)
    years = sim.run().year_breakdown
    assert years[age - 62].social_security / 12 == pytest.approx(monthly, abs=0.0001)


def test_spouse(monkeypatch):
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    sim = MonteCarloSimulator(
        plan(
            current_age=70,
            has_spouse=True,
            filing_status="married_filing_jointly",
            spouse=SpouseInput(
                age=62,
                social_security_basis="fra",
                social_security_monthly=1000,
                social_security_start_age=62,
            ),
        )
    )
    monkeypatch.setattr(sim.tax_calc, "calculate_batch_taxes", no_tax)
    assert sim.run().year_breakdown[0].social_security / 12 == 2700.0000


def test_older_credit():
    assert calculate_adjusted_benefit(2000, 1942, 70) == pytest.approx(
        2625.0000, abs=0.0001
    )


def test_remaining_ages(monkeypatch):
    summary = SimpleNamespace(
        success_rate=1, median_final_value=0, total_taxes_median=0
    )
    monkeypatch.setattr(MonteCarloSimulator, "run", lambda self: summary)
    rows = compare_ss_timing_endpoint(
        SSTimingInput(
            base_input=plan(current_age=65, social_security_basis="fra"),
            birth_year=1960,
            pia_monthly=2000,
        )
    ).results
    assert [r.claiming_age for r in rows] == list(range(65, 71))
    assert rows[0].monthly_benefit == 1733.33
    assert rows[0].total_ss_income_median == 624000
    assert rows[2].breakeven_vs_earliest == 80
