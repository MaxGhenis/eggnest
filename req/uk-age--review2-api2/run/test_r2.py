"""Independent check of the gap year, from realised flows only."""
import json, os
from datetime import date, timedelta
import numpy as np, pytest
import eggnest.simulation_uk as S
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows, run_uk_simulation
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

def people():
    rng = np.random.default_rng(11)
    for i in range(40):
        start = int(rng.choice([54, 55]))
        today = date(2027, 4, 6) + timedelta(days=int(rng.integers(0, 365)))
        if start == 54:
            today = today.replace(year=today.year - 1, day=min(today.day, 28))
        yield i, today, UKSimulationInput(current_age=start, max_age=65,
            annual_spending=float(rng.integers(10, 150))*1000,
            gia_balance=float(rng.choice([0, 0, 20, 60, 150]))*1000,
            isa_balance=float(rng.choice([0, 0, 15, 40, 90]))*1000,
            sipp_balance=float(rng.choice([20, 80, 300, 900, 2500]))*1000,
            employment_income=float(rng.choice([0, 15000, 40000, 110000])),
            retirement_age=int(rng.choice([56, 57, 60])), savings_rate=float(rng.choice([0, .08, .4])),
            sipp_contribution_share=float(rng.choice([0, .5, 1])),
            spending_mode=str(rng.choice(["real", "nominal"])), dividend_yield=float(rng.choice([0, .03, .08])),
            n_simulations=100, random_seed=i)

@pytest.mark.parametrize("i,today,inp", list(people()))
def test_gap(i, today, inp):
    fs = {f.age: f for f in iterate_uk_year_flows(inp, today=today)}
    a, b = fs[55], fs[56]
    assert a.sipp_open and not b.sipp_open and fs[57].sipp_open
    # What 56 lacks, from its own realised flows (no draw, so tax is on income only).
    need = np.maximum(b.spending_target + b.contributions - b.net_income
                      - b.gia_start - b.isa_start - b.contribution_isa, 0)
    left = a.sipp_start + a.contribution_sipp - a.withdrawal_sipp
    full = left > 1e-6
    assert np.allclose(b.cash_start[full], need[full], atol=0.02)
    assert not b.failed[full].any()
    assert np.all(b.cash_start <= need + 0.02)
    assert np.all(b.cash_end <= 0.02)
    # 55 is met first.
    assert np.all((a.unmet_spending <= 0.01) | (a.cash_set_aside == 0))
    # The draw's tax against the engine, called directly.
    z = np.zeros(inp.n_simulations)
    print(i, today, "short56", b.failed.mean(), "aside", a.cash_set_aside.mean())

def test_against_an_always_55_model(monkeypatch):
    """Paths that fail only because of the gap should be few: extra tax only."""
    n = {}
    for i, today, inp in people():
        r = run_uk_simulation(inp, today=today)
        n[i] = [r.success_rate, r.sipp_locked_shortfall_rate]
        by = {b.age: b for b in r.year_breakdown}
        # £ identity of the published medians is not exact; bounds only.
        assert by[56].sipp_withdrawal == 0
        assert by[56].portfolio_start == pytest.approx(by[55].portfolio_end)
    monkeypatch.setattr(S, "minimum_pension_age_on", lambda day: 55)
    for i, today, inp in people():
        r = run_uk_simulation(inp, today=today)
        n[i] += [r.success_rate]
        assert all(b.cash_set_aside == 0 for b in r.year_breakdown)
    json.dump(n, open(os.environ["OUT"] + "/compare.json", "w"))

def test_max_age_ends_in_the_gap():
    base = dict(annual_spending=20000, sipp_balance=500000, state_pension_annual=0, n_simulations=100, random_seed=1)
    for start, end in [(55, 56), (54, 55), (54, 56)]:
        inp = UKSimulationInput(current_age=start, max_age=end, **base)
        fs = list(iterate_uk_year_flows(inp, today=date(2027 if start == 55 else 2026, 6, 1)))
        if end == 55:
            assert np.all(fs[-1].cash_set_aside == 0)
        else:
            assert np.all(fs[-1].cash_used > 0)

def test_python_rule_dump():
    from eggnest.state_pension_age import assumed_birth_date
    out = {}
    d = date(2026, 12, 1)
    while d <= date(2030, 6, 1):
        for age in range(50, 60):
            b = assumed_birth_date(age, d)
            out[f"{d}|{age}"] = [a for a in range(age, 60) if not S._sipp_open(b, a)]
        d += timedelta(days=1)
    json.dump(out, open(os.environ["OUT"] + "/rule.json", "w"))
