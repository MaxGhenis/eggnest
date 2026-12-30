"""Smoke tests for the UK Monte Carlo simulator."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from eggnest.models_uk import UKSimulationInput, UKSimulationResult
from eggnest.simulation_uk import (
    iterate_uk_year_flows,
    run_uk_simulation,
    run_uk_simulation_with_progress,
)
from eggnest.tax_uk import LATEST_PARAMETER_YEAR, UKYearInputs, calculate_uk_tax


@pytest.fixture
def basic_input() -> UKSimulationInput:
    return UKSimulationInput(
        current_age=65,
        max_age=70,
        annual_spending=25000,
        isa_balance=100000,
        sipp_balance=100000,
        gia_balance=0,
        state_pension_annual=11502,
        state_pension_start_age=67,
        n_simulations=200,
        random_seed=7,
    )


def test_uk_tax_batch_runs_quickly():
    n = 100
    inputs = UKYearInputs(
        age=70,
        year=2025,
        state_pension=np.full(n, 11502.0),
        private_pension_income=np.full(n, 20000.0),
        savings_interest=np.zeros(n),
        dividend_income=np.zeros(n),
        employment_income=np.zeros(n),
    )
    result = calculate_uk_tax(inputs)
    assert result.net_income.shape == (n,)
    assert result.total_tax.shape == (n,)
    assert np.all(result.net_income > 0)
    # All paths identical → all outputs identical
    assert np.allclose(result.net_income, result.net_income[0])


def test_future_year_falls_back_to_latest_parameters():
    n = 2
    inputs = UKYearInputs(
        age=75,
        year=2060,
        state_pension=np.full(n, 11502.0),
        private_pension_income=np.full(n, 20000.0),
        savings_interest=np.zeros(n),
        dividend_income=np.zeros(n),
        employment_income=np.zeros(n),
    )
    # Should not raise — clipped to LATEST_PARAMETER_YEAR
    result = calculate_uk_tax(inputs)
    assert result.net_income.shape == (n,)
    assert LATEST_PARAMETER_YEAR >= 2029


def test_run_uk_simulation_returns_structured_result(basic_input):
    result = run_uk_simulation(basic_input)
    assert isinstance(result, UKSimulationResult)
    assert 0.0 <= result.success_rate <= 1.0
    assert 0.0 <= result.strict_horizon_success_rate <= 1.0
    assert result.strict_horizon_success_rate <= result.success_rate
    assert (
        len(result.year_breakdown) == basic_input.max_age - basic_input.current_age + 1
    )
    for key in ("p5", "p25", "p50", "p75", "p95"):
        assert key in result.percentile_paths
        assert len(result.percentile_paths[key]) == len(result.year_breakdown)


def test_streaming_variant_emits_progress_then_result(basic_input):
    events = list(run_uk_simulation_with_progress(basic_input))
    n_years = basic_input.max_age - basic_input.current_age + 1
    progress_events = [e for e in events if e["type"] == "progress"]
    final_events = [e for e in events if e["type"] == "result"]
    assert len(progress_events) == n_years
    assert progress_events[-1]["current_year"] == n_years
    assert len(final_events) == 1
    assert "success_rate" in final_events[0]["result"]


def test_pre_mpa_paths_cannot_touch_sipp():
    """SIPP drawdown is locked until Minimum Pension Age (55 at the earliest),
    so a person whose only savings are in a SIPP cannot meet spending before
    then: every path fails, and the failures are reported as SIPP-locked."""
    inp = UKSimulationInput(
        current_age=50,
        max_age=54,  # every year in this run is pre-MPA
        annual_spending=40000,
        isa_balance=0,
        sipp_balance=500000,
        gia_balance=0,
        state_pension_annual=0,
        state_pension_start_age=67,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )
    result = run_uk_simulation(inp)
    # Every year breakdown should show zero SIPP drawdown pre-MPA, even though
    # the spending target is far above the accessible ISA/GIA (both zero).
    for b in result.year_breakdown:
        assert b.sipp_withdrawal == 0.0, f"SIPP withdrawn at age {b.age} (pre-MPA)"
        assert b.unmet_spending == pytest.approx(b.spending_target)
        assert b.shortfall_share == 1.0
        assert b.sipp_locked_shortfall_share == 1.0
    assert result.success_rate == 0.0
    assert result.strict_horizon_success_rate == 0.0
    assert result.prob_10_year_failure == 1.0
    assert result.sipp_locked_shortfall_rate == 1.0
    # The money is still there, locked, and growing.
    assert result.median_final_value > 500000


def test_isa_bridges_to_mpa_then_sipp_takes_over():
    """With enough ISA to reach 57, the same person succeeds: the SIPP is
    drawn only from Minimum Pension Age. They turn 55 in January 2030, after
    the minimum age rises to 57 (Finance Act 2004 s.279(1))."""
    inp = UKSimulationInput(
        current_age=52,
        max_age=58,
        annual_spending=20000,
        isa_balance=110000,  # five years to 57, with a little room
        sipp_balance=500000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )
    result = run_uk_simulation(inp, today=date(2027, 1, 1))
    assert result.success_rate == 1.0
    assert result.sipp_locked_shortfall_rate == 0.0
    for b in result.year_breakdown:
        if b.age < 57:
            assert b.sipp_withdrawal == 0.0
        assert b.unmet_spending == 0.0
    assert any(b.sipp_withdrawal > 0 for b in result.year_breakdown if b.age >= 57)


def test_strict_success_matches_success_without_mortality(basic_input):
    """Without mortality, success rate is the strict horizon success rate."""
    result = run_uk_simulation(
        basic_input.model_copy(update={"include_mortality": False})
    )
    assert result.strict_horizon_success_rate == result.success_rate


def test_stochastic_earnings_build_up_wealth_pre_retirement():
    """A 35-year-old with stochastic earnings + 8 % savings should end up
    richer than one who just has the same starting pot and does nothing."""
    base = UKSimulationInput(
        current_age=35,
        max_age=66,
        annual_spending=25000,
        isa_balance=0,
        sipp_balance=5000,
        gia_balance=0,
        state_pension_annual=0,
        state_pension_start_age=67,
        employment_income=50000,
        retirement_age=65,
        earnings_model="stochastic",
        savings_rate=0.08,
        sipp_contribution_share=1.0,
        n_simulations=200,
        random_seed=11,
        include_mortality=False,
    )
    no_contrib = base.model_copy(update={"savings_rate": 0.0})
    with_contrib = run_uk_simulation(base)
    without_contrib = run_uk_simulation(no_contrib)
    assert with_contrib.median_final_value > without_contrib.median_final_value
    # Earnings series is non-empty and pinned at year 0.
    assert "p50" in with_contrib.earnings_percentile_paths
    p50 = with_contrib.earnings_percentile_paths["p50"]
    assert p50[0] == pytest.approx(50000, rel=0.01)


def test_flat_earnings_model_reproduces_old_behaviour(basic_input):
    """With earnings_model='flat' and savings_rate=0, result matches default."""
    default = run_uk_simulation(basic_input)
    flat = run_uk_simulation(
        basic_input.model_copy(update={"earnings_model": "flat", "savings_rate": 0.0})
    )
    assert default.success_rate == flat.success_rate


@pytest.mark.parametrize(
    "return_source",
    ["historical_bootstrap", "historical_block_bootstrap", "historical_sequential"],
)
def test_historical_return_sources_produce_valid_result(basic_input, return_source):
    """Every historical return mode should run end-to-end and match the year count."""
    inp = basic_input.model_copy(update={"return_source": return_source})
    result = run_uk_simulation(inp)
    n_years = inp.max_age - inp.current_age + 1
    assert len(result.year_breakdown) == n_years
    assert 0.0 <= result.success_rate <= 1.0
    # With historical UK data the median portfolio should not be exactly zero
    # for a 6-year horizon with a £200k nest egg and £25k spending.
    assert result.median_final_value > 0


def test_historical_bootstrap_differs_from_gaussian(basic_input):
    """The two return models should diverge on the same seed (different draws)."""
    gaus = run_uk_simulation(
        basic_input.model_copy(update={"return_source": "gaussian"})
    )
    hist = run_uk_simulation(
        basic_input.model_copy(update={"return_source": "historical_bootstrap"})
    )
    assert (
        gaus.success_rate != hist.success_rate
        or gaus.median_final_value != hist.median_final_value
    )


def test_tfc_lowers_taxes_vs_full_taxable_sipp(basic_input):
    """The 25 % tax-free split should not produce higher tax than full-taxable SIPP."""
    # Indirect check: when the simulation leans heavily on SIPP (low ISA/GIA),
    # total tax paid should be materially below a naive 20 %-of-SIPP upper bound.
    heavy_sipp = basic_input.model_copy(
        update={
            "isa_balance": 0,
            "gia_balance": 0,
            "sipp_balance": 400_000,
            "annual_spending": 20_000,
            "state_pension_annual": 0,
            "state_pension_start_age": 70,
            "max_age": 72,
        }
    )
    result = run_uk_simulation(heavy_sipp)
    # Year 0 median breakdown
    b0 = result.year_breakdown[0]
    assert b0.sipp_withdrawal > 0, "should be drawing SIPP with no other income"
    # 25 % tax-free portion → effective tax rate should be well below 20 %.
    assert b0.effective_tax_rate < 0.20


@pytest.mark.parametrize(
    "non_sequential_source",
    ["gaussian", "historical_bootstrap", "historical_block_bootstrap"],
)
def test_sequential_exposes_start_years(basic_input, non_sequential_source):
    """Sequential mode populates percentile_path_start_years; other modes don't."""
    seq = run_uk_simulation(
        basic_input.model_copy(update={"return_source": "historical_sequential"})
    )
    assert seq.percentile_path_start_years is not None
    assert set(seq.percentile_path_start_years.keys()) == {
        "p5",
        "p25",
        "p50",
        "p75",
        "p95",
    }
    for y in seq.percentile_path_start_years.values():
        assert 1871 <= y <= 2020, f"percentile start year {y} outside JST range"

    other = run_uk_simulation(
        basic_input.model_copy(update={"return_source": non_sequential_source})
    )
    assert other.percentile_path_start_years is None


def test_percentile_start_year_matches_path():
    """Every per-percentile start year must be a real JST year, and the
    reported start years must vary across percentiles."""
    from eggnest.historical_returns_uk import load_history

    inp = UKSimulationInput(
        current_age=65,
        max_age=75,
        annual_spending=20000,
        isa_balance=100000,
        sipp_balance=200000,
        gia_balance=0,
        state_pension_annual=11502,
        state_pension_start_age=67,
        n_simulations=300,
        random_seed=13,
        include_mortality=False,
        return_source="historical_sequential",
    )
    result = run_uk_simulation(inp)
    assert result.percentile_path_start_years is not None

    hist_years = {int(y) for y in load_history().year}
    for label, year in result.percentile_path_start_years.items():
        assert 1871 <= year <= 2020
        assert year in hist_years, f"{label} start year {year} not in JST history"

    reported = list(result.percentile_path_start_years.values())
    assert (
        len(set(reported)) > 1
    ), "every percentile returned the same start year — path selection broken"


# --- Tax: person-level income tax and employee NI --------------------------


def _tax_inputs(n=1, **overrides) -> UKYearInputs:
    fields = {
        "age": 70,
        "year": 2026,
        "state_pension": np.zeros(n),
        "private_pension_income": np.zeros(n),
        "savings_interest": np.zeros(n),
        "dividend_income": np.zeros(n),
        "employment_income": np.zeros(n),
    }
    for key, value in overrides.items():
        scalar = key in {"age", "year", "region"}
        fields[key] = value if scalar else np.full(n, float(value))
    return UKYearInputs(**fields)


def test_pension_income_tax_matches_hand_calculation():
    """£11,502 State Pension + £20,000 SIPP income in 2026/27 England: £31,502
    less the £12,570 personal allowance, at 20 % = £3,786.40, and no NI."""
    result = calculate_uk_tax(
        _tax_inputs(state_pension=11502, private_pension_income=20000)
    )
    assert result.income_tax[0] == pytest.approx(3786.40, abs=0.01)
    assert result.employee_ni[0] == 0.0
    assert result.total_tax[0] == pytest.approx(3786.40, abs=0.01)
    assert result.net_income[0] == pytest.approx(31502 - 3786.40, abs=0.01)


def test_state_pension_input_is_taxed_and_engine_imputation_is_off():
    """policyengine-uk-compiled imputes its own State Pension from age 66 and
    ignores the input column; tax_uk switches that off and taxes the modeled
    State Pension instead, so tax depends on income, not on age."""
    split = calculate_uk_tax(
        _tax_inputs(state_pension=11502, private_pension_income=20000)
    )
    combined = calculate_uk_tax(_tax_inputs(private_pension_income=31502))
    assert split.total_tax[0] == pytest.approx(combined.total_tax[0], abs=0.01)
    for age in (60, 66, 67, 75):
        at_age = calculate_uk_tax(
            _tax_inputs(age=age, state_pension=11502, private_pension_income=20000)
        )
        assert at_age.total_tax[0] == pytest.approx(split.total_tax[0], abs=0.01)
    # No income, no tax: nothing is imputed.
    nothing = calculate_uk_tax(_tax_inputs(age=70))
    assert nothing.total_tax[0] == 0.0
    assert nothing.net_income[0] == 0.0


def test_net_income_excludes_benefits_and_consumption_taxes():
    """A 60-year-old with no income would get Universal Credit and a 70-year-
    old Pension Credit in PolicyEngine's household totals; the simulator's net
    income counts neither (they ignore the person's savings), and no VAT."""
    for age in (60, 70):
        result = calculate_uk_tax(_tax_inputs(age=age))
        assert result.net_income[0] == 0.0
        assert result.total_tax[0] == 0.0


def test_employment_income_pays_income_tax_and_employee_ni():
    """£40,000 salary, 2026/27: income tax (40,000 - 12,570) x 20 % = £5,486;
    employee NI (40,000 - 12,570) x 8 % = £2,194.40."""
    result = calculate_uk_tax(_tax_inputs(age=40, employment_income=40000))
    assert result.income_tax[0] == pytest.approx(5486.0, abs=0.01)
    assert result.employee_ni[0] == pytest.approx(2194.40, abs=0.01)
    assert result.net_income[0] == pytest.approx(40000 - 5486 - 2194.40, abs=0.01)


def test_scotland_taxes_pension_income_differently_from_london():
    """Scottish income tax bands apply to non-savings income: £60,000 of
    pension income pays more in Scotland than in London (or Wales)."""
    london = calculate_uk_tax(_tax_inputs(private_pension_income=60000))
    scotland = calculate_uk_tax(
        _tax_inputs(private_pension_income=60000, region="Scotland")
    )
    wales = calculate_uk_tax(_tax_inputs(private_pension_income=60000, region="Wales"))
    assert london.income_tax[0] == pytest.approx(11432.0, abs=0.01)
    assert scotland.income_tax[0] > london.income_tax[0] + 1000
    assert wales.income_tax[0] == pytest.approx(london.income_tax[0], abs=0.01)


def test_duplicate_rows_are_computed_once_with_identical_results():
    """Batching deduplicates identical incomes; results must match per-row
    calculation for every path, in order."""
    pensions = np.array([20000.0, 0.0, 20000.0, 55000.0, 0.0, 20000.0])
    batch = calculate_uk_tax(
        UKYearInputs(
            age=70,
            year=2026,
            state_pension=np.full(6, 11502.0),
            private_pension_income=pensions,
            savings_interest=np.zeros(6),
            dividend_income=np.array([0.0, 800.0, 0.0, 0.0, 800.0, 0.0]),
            employment_income=np.zeros(6),
        )
    )
    for i, pension in enumerate(pensions):
        single = calculate_uk_tax(
            _tax_inputs(
                state_pension=11502,
                private_pension_income=pension,
                dividend_income=[0.0, 800.0, 0.0, 0.0, 800.0, 0.0][i],
            )
        )
        assert batch.total_tax[i] == pytest.approx(single.total_tax[0], abs=0.001)
        assert batch.net_income[i] == pytest.approx(single.net_income[0], abs=0.001)


def test_region_flows_from_simulation_inputs_to_tax():
    """The simulator passes inputs.region to the tax engine: the same
    SIPP-funded retirement pays more tax, and so draws more, in Scotland."""
    base = UKSimulationInput(
        current_age=67,
        max_age=69,
        annual_spending=60000,
        sipp_balance=1_000_000,
        state_pension_annual=11502,
        state_pension_start_age=67,
        return_source="gaussian",
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=5,
        include_mortality=False,
    )
    london = run_uk_simulation(base)
    scotland = run_uk_simulation(base.model_copy(update={"region": "Scotland"}))
    for lon, sco in zip(london.year_breakdown, scotland.year_breakdown, strict=True):
        assert sco.total_tax > lon.total_tax + 1000
        assert sco.sipp_withdrawal > lon.sipp_withdrawal
        assert lon.unmet_spending == sco.unmet_spending == 0.0


def test_total_return_applies_to_isa_and_sipp():
    """ISA and SIPP dividends reinvest inside the wrapper: a £100,000 ISA and
    a £100,000 SIPP at a fixed 5 % total return (2.5 % of it dividends) are
    each worth £105,000 a year later."""
    for account in ("isa_balance", "sipp_balance", "gia_balance"):
        inp = UKSimulationInput(
            current_age=60,
            max_age=60,
            annual_spending=0,
            state_pension_annual=0,
            state_pension_start_age=75,
            return_source="gaussian",
            expected_return=0.05,
            return_volatility=0.0,
            dividend_yield=0.025,
            inflation_rate=0.0,
            n_simulations=100,
            random_seed=1,
            include_mortality=False,
            **{account: 100000},
        )
        result = run_uk_simulation(inp)
        # The GIA pays its £2,500 dividend out; it falls within the dividend
        # and personal allowances, so all of it is reinvested.
        assert result.median_final_value == pytest.approx(105000, abs=0.01), account


def test_contributions_are_not_spendable():
    """Earnings saved into an ISA cannot also fund spending: £10,000 of
    earnings, £10,000 of spending and a 50 % savings rate leave a £5,000 gap
    the ISA has to fund."""
    inp = UKSimulationInput(
        current_age=40,
        max_age=40,
        annual_spending=10000,
        employment_income=10000,
        retirement_age=67,
        savings_rate=0.5,
        sipp_contribution_share=0.0,
        state_pension_annual=0,
        state_pension_start_age=75,
        return_source="gaussian",
        expected_return=0.0,
        return_volatility=0.0,
        dividend_yield=0.0,
        inflation_rate=0.0,
        spending_mode="nominal",
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )
    result = run_uk_simulation(inp)
    b = result.year_breakdown[0]
    assert b.contributions == pytest.approx(5000)
    assert b.isa_withdrawal == pytest.approx(5000)
    assert b.unmet_spending == 0.0
    assert result.median_final_value == pytest.approx(0.0, abs=0.01)


# --- Cases the property tests reach only rarely ------------------------------


def test_success_counts_only_years_the_person_is_alive():
    """From 85 to 105 a £200,000 ISA cannot fund £30,000 a year: every path
    runs short eventually (strict success 0), but many people die first, so
    the mortality-adjusted success rate is well above zero."""
    inp = UKSimulationInput(
        current_age=85,
        max_age=105,
        annual_spending=30000,
        isa_balance=200000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=400,
        random_seed=3,
        include_mortality=True,
    )
    result = run_uk_simulation(inp)
    assert result.strict_horizon_success_rate == 0.0
    assert 0.3 < result.success_rate < 0.9


def test_tax_free_cash_stops_at_the_lump_sum_allowance():
    """UFPLS tax-free cash is 25% of each draw only until the £268,275 lump
    sum allowance is used up; after that the whole draw is taxable."""
    from eggnest.simulation_uk import LSA_CAP

    inp = UKSimulationInput(
        current_age=60,
        max_age=69,
        annual_spending=250000,
        sipp_balance=3_000_000,
        state_pension_annual=0,
        state_pension_start_age=75,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )
    taken = np.zeros(inp.n_simulations)
    taxed_in_full = False
    for flows in iterate_uk_year_flows(inp):
        taken += flows.sipp_tax_free_cash
        drew = flows.withdrawal_sipp > 0
        taxed_in_full |= bool(np.any(drew & (flows.sipp_tax_free_cash == 0)))
    assert np.all(taken <= LSA_CAP + 0.01)
    assert taken.max() == pytest.approx(LSA_CAP, abs=0.01)
    assert taxed_in_full


def _sipp_only(current_age: int, max_age: int) -> UKSimulationInput:
    """Someone with £20,000 a year to spend and only a SIPP to spend it from."""
    return UKSimulationInput(
        current_age=current_age,
        max_age=max_age,
        annual_spending=20000,
        sipp_balance=500000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )


@pytest.mark.parametrize(
    ("current_age", "today", "shut_ages", "short_ages"),
    [
        # 55 on 5 April 2028, the last day that 55 is enough. Shut out at 56,
        # on 5 April 2029, but the draw at 55 covers that year.
        (54, date(2027, 4, 5), [54, 56], [54]),
        # 55 on 6 April 2028, the day the minimum rises.
        (54, date(2027, 4, 6), [54, 55, 56], [54, 55, 56]),
        # 55 already, but 56 only on 6 April 2028: again, 55 covers 56.
        (55, date(2027, 4, 6), [56], []),
        # 56 on 5 April 2028, so 57 before the next draw: no shut year.
        (55, date(2027, 4, 5), [], []),
        # 56 on the day it rises, then 57. No earlier draw to cover it.
        (56, date(2028, 4, 6), [56], [56]),
        (56, date(2028, 4, 5), [], []),
        # The first runs of 2027: 55 falls after the rise for a 45-year-old.
        (45, date(2027, 1, 1), list(range(45, 57)), list(range(45, 57))),
        (57, date(2028, 4, 6), [], []),
        (65, date(2027, 1, 1), [], []),
    ],
)
def test_sipp_opens_at_the_minimum_age_in_force(
    current_age, today, shut_ages, short_ages
):
    """Finance Act 2004 s.279(1): 55 before 6 April 2028 and 57 from then,
    for a draw on the birthday that starts each simulated year. Shut years
    draw nothing, and count as SIPP-locked failures unless a draw at 55 could
    cover them."""
    inp = _sipp_only(current_age, max(current_age, 58))
    for flows in iterate_uk_year_flows(inp, today=today):
        shut, short = flows.age in shut_ages, flows.age in short_ages
        assert np.all((flows.withdrawal_sipp == 0) == shut), flows.age
        assert np.all(flows.failed == short), flows.age
        assert np.all(flows.sipp_locked == short), flows.age


def _shut_at_56(**changes) -> UKSimulationInput:
    """Someone with fixed £20,000 spending who, run on 6 April 2027, can draw
    at 55 but not at 56."""
    return _sipp_only(55, 58).model_copy(update={"spending_mode": "nominal"} | changes)


def _turns_55_on_6_april_2027(**changes) -> list:
    """That person's yearly flows."""
    return list(iterate_uk_year_flows(_shut_at_56(**changes), today=date(2027, 4, 6)))


def test_the_draw_at_55_covers_the_year_at_56():
    """£40,000 after tax at 55 is two years' spending. A quarter of the draw D
    is tax free and the rest is taxed at 20% above the £12,570 allowance, so
    D - 0.2(0.75D - 12,570) = 40,000 and D is £44,101."""
    at_55, at_56, at_57, _ = _turns_55_on_6_april_2027()
    assert np.allclose(at_55.withdrawal_sipp, 37486 / 0.85, atol=1.0)
    assert np.allclose(at_55.cash_set_aside, 20000, atol=0.01)
    assert np.allclose(at_55.cash_end, 20000, atol=0.01)
    assert np.all(at_56.withdrawal_sipp == 0)
    assert np.allclose(at_56.cash_used, 20000, atol=0.01)
    assert not at_56.failed.any()
    # Back to one year at a time: the draw less its tax is one year's spending.
    assert np.allclose(at_57.withdrawal_sipp - at_57.total_tax, 20000, atol=1.0)
    assert np.all(at_57.cash_set_aside == 0)


def test_published_totals_count_the_cash_held_for_56():
    """The £44,101 draw leaves £455,899 in the SIPP, which grows 4% to
    £474,135. With the £20,000 of cash the person ends the year with £494,135
    and starts the next with it. Each year has £20,000 to live on: the cash
    counts in the year it's spent, not the year it's drawn."""
    result = run_uk_simulation(_shut_at_56(), today=date(2027, 4, 6))
    at_55, at_56, *_ = result.year_breakdown
    assert at_55.portfolio_end == pytest.approx(494135, abs=1.0)
    assert result.percentile_paths["p50"][0] == pytest.approx(494135, abs=1.0)
    assert at_56.portfolio_start == pytest.approx(494135, abs=1.0)
    # The cash is spent at 56, and the SIPP grows another 4%.
    assert at_56.portfolio_end == pytest.approx(474135 * 1.04, abs=1.0)
    # The draw may leave up to 50p more than the target.
    assert at_55.total_income == pytest.approx(20000, abs=0.51)
    assert at_56.total_income == pytest.approx(20000, abs=0.01)
    assert at_55.cash_set_aside == pytest.approx(20000, abs=0.01)
    assert at_56.cash_used == pytest.approx(20000, abs=0.01)


@pytest.mark.parametrize(
    ("changes", "set_aside"),
    [
        # The £30,000 ISA pays £20,000 at 55 and half of 56.
        (
            {"isa_balance": 30000.0, "expected_return": 0.0, "dividend_yield": 0.0},
            10000,
        ),
        # The £10,000 left in the ISA grows 4% to £10,400 first.
        ({"isa_balance": 30000.0}, 9600),
        # Pay of £12,000, below tax and National Insurance, less £2,400 saved
        # leaves £10,400 to find. Half the saving is in the ISA and can pay
        # £1,200 of it; the half in the SIPP is locked.
        (
            {
                "employment_income": 12000.0,
                "savings_rate": 0.2,
                "sipp_contribution_share": 0.5,
            },
            9200,
        ),
        # The last year of pay, £12,000, covers £11,000 of spending at 55, so
        # the GIA's £200 of dividends are reinvested. £5,000 x 1.06 + 200 is
        # £5,500, which pays £220 of dividends at 56: 11,000 - 5,500 - 220.
        # The rest of the surplus pay is spent, not saved.
        (
            {
                "employment_income": 12000.0,
                "retirement_age": 56,
                "savings_rate": 0.0,
                "annual_spending": 11000.0,
                "gia_balance": 5000.0,
                "expected_return": 0.10,
                "dividend_yield": 0.04,
            },
            5280,
        ),
    ],
    ids=["isa", "isa-growth", "pay-and-saving", "reinvested-dividends"],
)
def test_the_draw_at_55_counts_other_money_for_56(changes, set_aside):
    """The SIPP sets aside only what pay, the ISA and the GIA will leave
    unpaid at 56, so the cash and both accounts are empty after it."""
    at_55, at_56, *_ = _turns_55_on_6_april_2027(**changes)
    assert np.allclose(at_55.cash_set_aside, set_aside, atol=0.01)
    assert np.allclose(at_56.cash_used, set_aside, atol=0.01)
    assert not at_55.failed.any() and not at_56.failed.any()
    for left in (at_56.cash_end, at_56.isa_end, at_56.gia_end):
        assert np.allclose(left, 0, atol=0.01)


def test_a_pot_too_small_for_both_years_pays_for_55_first():
    """All of a £30,000 pot leaves less than two years' spending after tax: 55
    is met, and 56 falls short with nothing left in the SIPP."""
    at_55, at_56, *_ = _turns_55_on_6_april_2027(sipp_balance=30000.0)
    assert not at_55.failed.any()
    # 30,000 - 0.2(22,500 - 12,570) = 28,014, so £8,014 is left for 56.
    assert np.allclose(at_55.cash_set_aside, 8014, atol=0.1)
    assert at_56.failed.all()
    assert np.allclose(at_56.unmet_spending, 11986, atol=0.1)
    assert not at_56.sipp_locked.any()


def test_stopping_work_at_55_leaves_two_years_without_the_sipp():
    """A 45-year-old who stops at 55 has to spend from the ISA until 57. One
    with a single year's spending in it falls short at 56, one with two
    years' does not."""
    working = _sipp_only(45, 60).model_copy(
        update={
            "employment_income": 60000.0,
            "retirement_age": 55,
            "spending_mode": "nominal",
        }
    )
    # The ISA doesn't grow, so it holds the same at 55 as at 45.
    working.expected_return = 0.0
    working.dividend_yield = 0.0
    today = date(2027, 1, 1)
    for years_of_isa, short_ages in [(0, [55, 56]), (1, [56]), (2, [])]:
        inp = working.model_copy(update={"isa_balance": 20500.0 * years_of_isa})
        short = [
            flows.age
            for flows in iterate_uk_year_flows(inp, today=today)
            if flows.failed.any()
        ]
        assert short == short_ages
        result = run_uk_simulation(inp, today=today)
        assert result.success_rate == (0.0 if short_ages else 1.0)
        assert result.sipp_locked_shortfall_rate == (1.0 if short_ages else 0.0)
        assert [
            b.age for b in result.year_breakdown if b.sipp_locked_shortfall_share > 0
        ] == short_ages


def test_sipp_can_be_drawn_from_age_55_before_the_rise():
    """Before 6 April 2028, 55 is old enough: a SIPP-only 55-year-old draws
    from the SIPP in the first year and meets spending."""
    inp = UKSimulationInput(
        current_age=55,
        max_age=57,
        annual_spending=20000,
        sipp_balance=500000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.04,
        return_volatility=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=False,
    )
    result = run_uk_simulation(inp, today=date(2027, 1, 1))
    assert result.year_breakdown[0].sipp_withdrawal > 20000
    assert result.success_rate == 1.0
    assert result.sipp_locked_shortfall_rate == 0.0


def test_sipp_locked_shortfalls_count_only_living_years(monkeypatch):
    """The ISA covers the first year (with room for inflation noise) but not
    the second, when spending falls short while the SIPP is locked. Half the
    paths die after the first year, so only the living half is flagged (and
    fails)."""
    import eggnest.simulation_uk as simulation_uk

    def half_die_after_first_year(n_sims, n_years, *_args):
        alive = np.ones((n_sims, n_years + 1), dtype=bool)
        alive[::2, 1:] = False
        return alive

    monkeypatch.setattr(simulation_uk, "generate_alive_mask", half_die_after_first_year)
    inp = UKSimulationInput(
        current_age=50,
        max_age=53,
        annual_spending=30000,
        isa_balance=40000,
        sipp_balance=500000,
        state_pension_annual=0,
        state_pension_start_age=67,
        return_source="gaussian",
        expected_return=0.0,
        return_volatility=0.0,
        dividend_yield=0.0,
        inflation_rate=0.0,
        n_simulations=100,
        random_seed=1,
        include_mortality=True,
    )
    result = run_uk_simulation(inp)
    assert result.year_breakdown[0].unmet_spending == 0.0
    assert result.strict_horizon_success_rate == 0.0
    assert result.sipp_locked_shortfall_rate == pytest.approx(0.5)
    assert result.success_rate == pytest.approx(0.5)
