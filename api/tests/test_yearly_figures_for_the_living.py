"""Yearly medians count households with at least one living member."""

import numpy as np

from eggnest.models import SimulationInput
from eggnest.simulation import MonteCarloSimulator

from .stand_in_taxes import bill


def test_surviving_spouse_without_savings(monkeypatch):
    primary, spouse = np.ones((2, 100, 4), dtype=bool)
    primary[:, 1:] = False
    spouse[40:, 1:] = False
    spouse[:, 2:] = False
    monkeypatch.setattr(
        "eggnest.simulation.generate_joint_alive_mask",
        lambda *args: (primary, spouse, primary | spouse),
    )
    simulator = MonteCarloSimulator(
        SimulationInput(
            state="TX",
            current_age=95,
            max_age=98,
            initial_capital=0,
            annual_spending=15000,
            social_security_monthly=1000,
            inflation_rate=0,
            has_spouse=True,
            spouse={"age": 90, "gender": "female"},
            n_simulations=100,
        )
    )
    simulator.tax_calc.calculate_batch_taxes = lambda h: bill(
        h.total("social_security") * 0.1
    )
    result = simulator.run()
    first, survivor, empty = result.year_breakdown
    assert survivor.social_security == survivor.total_income == 12000.0000
    assert survivor.federal_tax == survivor.total_tax == 1200.0000
    assert survivor.effective_tax_rate == 0.1000
    assert survivor.net_income == 10800.0000
    assert [row.share_alive for row in (first, survivor, empty)] == [1, 0.4, 0]
    # Sixty paths pay just the first year's tax.
    assert result.total_taxes_median == 1200.0000


def test_living_withdrawals_and_frozen_estates(monkeypatch):
    alive = np.ones((100, 3), dtype=bool)
    alive[40:, 1:] = False
    monkeypatch.setattr("eggnest.simulation.generate_alive_mask", lambda *a: alive)
    plan = SimulationInput(
        state="TX",
        current_age=65,
        max_age=67,
        initial_capital=15000,
        annual_spending=5000,
        inflation_rate=0,
        n_simulations=100,
    )
    for mortality in (True, False):
        simulator = MonteCarloSimulator(
            plan.model_copy(update={"include_mortality": mortality}),
            return_paths=tuple(np.zeros((3, 100, 2))),
        )
        simulator.tax_calc.calculate_batch_taxes = lambda h: bill(
            h.total("long_term_gains") * 0.25
        )
        result = simulator.run()
        second = result.year_breakdown[1]
        assert second.withdrawal == 6250.0000
        assert second.total_tax == 1250.0000
        assert second.share_alive == (0.4 if mortality else 1)
        # With mortality, 60 estates freeze after just one $6,250 draw.
        assert result.median_final_value == (8750.0000 if mortality else 2500.0000)
        assert result.percentile_paths["p50"][-1] == result.median_final_value


def test_progress_counts_living_households_even_without_savings(monkeypatch):
    alive = np.ones((100, 3), dtype=bool)
    alive[40:, 1:] = False
    monkeypatch.setattr("eggnest.simulation.generate_alive_mask", lambda *a: alive)
    simulator = MonteCarloSimulator(
        SimulationInput(
            state="TX",
            current_age=65,
            max_age=67,
            initial_capital=0,
            annual_spending=5000,
            pension_annual=10000,
            n_simulations=100,
        )
    )
    simulator.tax_calc.calculate_batch_taxes = lambda h: bill(h.total("pension") / 10)
    summaries = [
        event["year_summary"]
        for event in simulator.run_with_progress()
        if event.get("year_summary")
    ]
    assert summaries[1]["active_paths"] == 0
    assert summaries[1]["median_tax"] == 1000.0000
    assert summaries[1]["share_alive"] == 0.4


def test_tax_engine_gets_no_annuity_after_household_death(monkeypatch):
    alive = np.ones((100, 3), dtype=bool)
    alive[:60, 1:] = False
    monkeypatch.setattr("eggnest.simulation.generate_alive_mask", lambda *args: alive)
    payments = []

    def record_income(households):
        # The tax engine receives annuity payments in the pension column.
        payments.append(households.pension.copy())
        return bill(np.zeros(100))

    for kind in ("fixed_period", "life_with_guarantee"):
        simulator = MonteCarloSimulator(
            SimulationInput(
                state="TX",
                current_age=65,
                max_age=67,
                initial_capital=100_000,
                annual_spending=12_000,
                n_simulations=100,
                has_annuity=True,
                annuity={
                    "annuity_type": kind,
                    "monthly_payment": 1000,
                    "guarantee_years": 10,
                },
            )
        )
        payments.clear()
        simulator.tax_calc.calculate_batch_taxes = record_income
        simulator.run()
        first, second = payments
        np.testing.assert_array_equal(first, 12000.0000)
        np.testing.assert_array_equal(second[:60], 0.0000)
        np.testing.assert_array_equal(second[60:], 12000.0000)
