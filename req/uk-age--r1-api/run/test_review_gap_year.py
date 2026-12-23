"""Reviewer's cases, round 1. The first is expected to FAIL while finding 1 is
open; the rest check the date rule by brute force and should pass."""
from datetime import date, timedelta

import numpy as np

from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import _sipp_open, iterate_uk_year_flows, run_uk_simulation
from eggnest.state_pension_age import assumed_birth_date

RISE = date(2028, 4, 6)


def person(age, max_age, **kw):
    base = dict(
        current_age=age, max_age=max_age, annual_spending=20000, sipp_balance=500000,
        state_pension_annual=0, return_source="gaussian", expected_return=0.04,
        return_volatility=0.0, inflation_rate=0.0, n_simulations=100, random_seed=1,
        include_mortality=False,
    )
    return UKSimulationInput(**(base | kw))


def test_gap_year_is_payable_from_a_larger_draw_at_55():
    """55 on 6 April 2027 with £500,000: about £44,000 gross at 55 leaves two
    years' £20,000 after tax, and the law allows it. The simulator says 0%."""
    r = run_uk_simulation(person(55, 60), today=date(2027, 4, 6))
    assert r.success_rate == 1.0


def test_open_rule_by_brute_force():
    day = date(2026, 12, 1)
    while day <= date(2030, 6, 1):
        for age in range(50, 60):
            born = assumed_birth_date(age, day)
            for later in range(age, 60):
                try:
                    birthday = date(day.year + later - age, day.month, day.day)
                except ValueError:
                    birthday = date(day.year + later - age, 3, 1)
                want = later >= (55 if birthday < RISE else 57)
                assert _sipp_open(born, later) == want, (day, age, later)
        day += timedelta(days=1)


def test_leap_day_run_date():
    for f in iterate_uk_year_flows(person(55, 58), today=date(2028, 2, 29)):
        assert np.all((f.withdrawal_sipp > 0) == (f.age != 56)), f.age


def test_retirement_at_55_has_no_earnings_at_55():
    inp = person(45, 57, employment_income=50000, retirement_age=55, isa_balance=500000)
    for f in iterate_uk_year_flows(inp, today=date(2026, 12, 23)):
        assert np.all((f.employment_income > 0) == (f.age < 55))
        assert np.all((f.withdrawal_sipp > 0) <= (f.age >= 57))
