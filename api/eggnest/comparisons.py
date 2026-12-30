"""Scenario comparison helpers that reuse the core simulation engines."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from pydantic import BaseModel

from .models import (
    AllocationComparisonResult,
    AllocationInput,
    AllocationResult,
    HistoricalCohortComparisonInput,
    HistoricalCohortComparisonResult,
    HistoricalCohortResult,
    SimulationInput,
    SimulationResult,
    SSTimingComparisonResult,
    SSTimingInput,
    SSTimingResult,
    StateComparisonInput,
    StateComparisonResult,
    StateResult,
    WithdrawalStrategy,
    WithdrawalStrategyComparisonInput,
    WithdrawalStrategyComparisonResult,
    WithdrawalStrategyResult,
)
from .percent import percent
from .returns import (
    generate_blended_historical_cohort_returns,
    get_historical_stats,
    get_return_arrays,
)
from .simulation import MonteCarloSimulator, with_a_seed
from .ss_timing import calculate_adjusted_benefit, get_full_retirement_age


class ComparisonNotPossible(ValueError):
    """The inputs are valid, but this comparison would say nothing about them."""


@dataclass(frozen=True)
class OptionComparison:
    """A comparison that runs one simulation per option.

    The synchronous endpoints and the background jobs share these steps, so
    both give the same rows. ``options`` lists each option once, in an order
    that doesn't depend on the order they were asked for in. ``combine``
    accepts the rows of any non-empty subset of them: a job shows its rows as
    they finish.
    """

    kind: str
    input_model: type[BaseModel]
    # The input's field that lists the options.
    options_field: str
    options: Callable[[Any], list[tuple[str | int | float, SimulationInput]]]
    row: Callable[[Any, Any, SimulationResult], Any]
    combine: Callable[[Any, list], BaseModel]


def _state_options(
    comparison: StateComparisonInput,
) -> list[tuple[str | int | float, SimulationInput]]:
    base = with_a_seed(comparison.base_input)
    states = [base.state, *sorted(set(comparison.compare_states) - {base.state})]
    return [(state, base.model_copy(update={"state": state})) for state in states]


def _state_row(
    comparison: StateComparisonInput, state: str, result: SimulationResult
) -> StateResult:
    return StateResult(
        state=state,
        path_taxes=result.path_taxes,
        success_rate=result.success_rate,
        median_final_value=result.median_final_value,
        total_taxes_median=result.total_taxes_median,
        total_withdrawn_median=result.total_withdrawn_median,
        net_after_tax_median=result.net_withdrawn_median,
    )


def _combine_states(
    comparison: StateComparisonInput, rows: list[StateResult]
) -> StateComparisonResult:
    base_state = comparison.base_input.state
    base_taxes = next(
        (np.asarray(row.path_taxes) for row in rows if row.state == base_state), None
    )
    return StateComparisonResult(
        base_state=base_state,
        results=rows,
        tax_savings_vs_base=(
            {row.state: float(np.median(base_taxes - row.path_taxes)) for row in rows}
            if base_taxes is not None
            else {}
        ),
    )


def _ss_timing_options(
    comparison: SSTimingInput,
) -> list[tuple[str | int | float, SimulationInput]]:
    base = with_a_seed(comparison.base_input)
    return [
        (
            age,
            base.model_copy(
                update={
                    "social_security_monthly": calculate_adjusted_benefit(
                        pia_monthly=comparison.pia_monthly,
                        birth_year=comparison.birth_year,
                        claiming_age=age,
                    ),
                    "social_security_start_age": age,
                }
            ),
        )
        for age in sorted(set(comparison.claiming_ages))
    ]


def _ss_timing_row(
    comparison: SSTimingInput, claiming_age: int, result: SimulationResult
) -> SSTimingResult:
    monthly = calculate_adjusted_benefit(
        pia_monthly=comparison.pia_monthly,
        birth_year=comparison.birth_year,
        claiming_age=claiming_age,
    )
    # Simplified: every year from claiming to the end of the plan.
    years_receiving = max(0, comparison.base_input.max_age - claiming_age)
    return SSTimingResult(
        claiming_age=claiming_age,
        monthly_benefit=round(monthly, 2),
        annual_benefit=round(monthly * 12, 2),
        adjustment_factor=round(monthly / comparison.pia_monthly, 4),
        success_rate=result.success_rate,
        median_final_value=result.median_final_value,
        total_ss_income_median=round(monthly * 12 * years_receiving, 2),
        total_taxes_median=result.total_taxes_median,
        breakeven_vs_62=_breakeven_vs_62(comparison, claiming_age, monthly * 12),
    )


def _breakeven_vs_62(
    comparison: SSTimingInput, claiming_age: int, annual_benefit: float
) -> int | None:
    """Age when claiming later has paid as much in total as claiming at 62.

    Given only when the comparison includes 62 and the plan runs past it.
    """
    if claiming_age <= 62 or 62 not in comparison.claiming_ages:
        return None
    if comparison.base_input.max_age <= 62:
        return None
    annual_at_62 = 12 * calculate_adjusted_benefit(
        comparison.pia_monthly, comparison.birth_year, 62
    )
    if annual_benefit <= annual_at_62:
        return None
    # annual_at_62 * (age - 62) = annual_benefit * (age - claiming_age)
    age = (claiming_age * annual_benefit - 62 * annual_at_62) / (
        annual_benefit - annual_at_62
    )
    return int(round(age)) if age > claiming_age else None


def _combine_ss_timing(
    comparison: SSTimingInput, rows: list[SSTimingResult]
) -> SSTimingComparisonResult:
    return SSTimingComparisonResult(
        birth_year=comparison.birth_year,
        full_retirement_age=get_full_retirement_age(comparison.birth_year),
        pia_monthly=comparison.pia_monthly,
        results=rows,
        highest_success_claiming_age=max(
            rows, key=lambda row: row.success_rate
        ).claiming_age,
        highest_lifetime_income_claiming_age=max(
            rows, key=lambda row: row.total_ss_income_median
        ).claiming_age,
    )


def _allocation_options(
    comparison: AllocationInput,
) -> list[tuple[str | int | float, SimulationInput]]:
    if comparison.base_input.holdings:
        # The simulator takes each holding's own fund and ignores
        # stock_allocation, so every row would be the same portfolio.
        raise ComparisonNotPossible(
            "Stock and bond mixes can't be compared for a list of accounts, "
            "because each account already has its own fund. Enter one portfolio "
            "total instead to compare mixes."
        )
    base = with_a_seed(comparison.base_input)
    return [
        (stocks, base.model_copy(update={"stock_allocation": stocks}))
        for stocks in sorted(set(comparison.allocations))
    ]


def _allocation_row(
    comparison: AllocationInput, stocks: float, result: SimulationResult
) -> AllocationResult:
    bonds = 1.0 - stocks
    history = get_historical_stats()
    expected_return = stocks * history["stock_mean"] + bonds * history["bond_mean"]
    base = comparison.base_input
    stock_price, stock_div, bond_price, bond_div = get_return_arrays(
        base.stock_index, base.bond_index
    )
    annual = stocks * (stock_price + stock_div) + bonds * (bond_price + bond_div)
    volatility = float(np.std(annual))
    return AllocationResult(
        stock_allocation=stocks,
        bond_allocation=bonds,
        success_rate=result.success_rate,
        median_final_value=result.median_final_value,
        percentile_5_final_value=result.percentiles["p5"],
        percentile_95_final_value=result.percentiles["p95"],
        volatility=round(volatility, 4),
        expected_return=round(expected_return, 4),
    )


def _combine_allocations(
    comparison: AllocationInput, rows: list[AllocationResult]
) -> AllocationComparisonResult:
    highest_success = max(rows, key=lambda row: row.success_rate)

    # Lowest volatility among allocations with success rate >= 80%.
    high_success = [row for row in rows if row.success_rate >= 0.8]
    if high_success:
        lowest_volatility = min(high_success, key=lambda row: row.volatility)
        volatility_basis = "tested allocations with at least 80% modeled success"
    else:
        # If no allocation reaches 80%, report lowest volatility overall.
        lowest_volatility = min(rows, key=lambda row: row.volatility)
        volatility_basis = (
            "all tested allocations because none reached 80% modeled success"
        )

    leaders = [row for row in rows if row.success_rate == highest_success.success_rate]
    if len(leaders) > 1:
        comparison_summary = (
            f"{len(leaders)} mixes tie for the highest modeled success rate "
            f"({percent(highest_success.success_rate, 1)}). "
            f"{percent(lowest_volatility.stock_allocation)} stocks has the lowest "
            f"volatility among {volatility_basis}."
        )
    elif highest_success.stock_allocation == lowest_volatility.stock_allocation:
        comparison_summary = (
            f"{percent(highest_success.stock_allocation)} stocks has both the "
            f"highest modeled success rate ({percent(highest_success.success_rate, 1)}) "
            f"and the lowest volatility among {volatility_basis}."
        )
    else:
        comparison_summary = (
            f"{percent(highest_success.stock_allocation)} stocks has the highest "
            f"modeled success rate ({percent(highest_success.success_rate, 1)}); "
            f"{percent(lowest_volatility.stock_allocation)} stocks has the lowest "
            f"volatility among {volatility_basis}."
        )

    return AllocationComparisonResult(
        results=rows,
        highest_success_allocation=highest_success.stock_allocation,
        lowest_volatility_allocation=lowest_volatility.stock_allocation,
        comparison_summary=comparison_summary,
    )


STATE_COMPARISON = OptionComparison(
    "states",
    StateComparisonInput,
    "compare_states",
    _state_options,
    _state_row,
    _combine_states,
)
SS_TIMING_COMPARISON = OptionComparison(
    "ss_timing",
    SSTimingInput,
    "claiming_ages",
    _ss_timing_options,
    _ss_timing_row,
    _combine_ss_timing,
)
ALLOCATION_COMPARISON = OptionComparison(
    "allocations",
    AllocationInput,
    "allocations",
    _allocation_options,
    _allocation_row,
    _combine_allocations,
)
OPTION_COMPARISONS = {
    comparison.kind: comparison
    for comparison in (STATE_COMPARISON, SS_TIMING_COMPARISON, ALLOCATION_COMPARISON)
}


def compare_withdrawal_strategies(
    comparison: WithdrawalStrategyComparisonInput,
) -> WithdrawalStrategyComparisonResult:
    """Compare withdrawal orders under shared market and tax assumptions.

    This does not implement policy logic. Each row reruns the existing simulator,
    which delegates tax calculations to PolicyEngine.
    """
    base_input = comparison.base_input
    base_strategy = base_input.withdrawal_strategy
    strategies = _unique_strategies([base_strategy, *comparison.strategies])
    if comparison.random_seed is not None:
        base_input = base_input.model_copy(
            update={"random_seed": comparison.random_seed}
        )
    # Each path meets the same markets and deaths with every strategy.
    base_input = with_a_seed(base_input)

    raw_results: dict[WithdrawalStrategy, SimulationResult] = {}
    final_values: dict[WithdrawalStrategy, np.ndarray] = {}
    total_taxes: dict[WithdrawalStrategy, np.ndarray] = {}
    for strategy in strategies:
        simulator = MonteCarloSimulator(
            base_input.model_copy(update={"withdrawal_strategy": strategy})
        )
        raw_results[strategy] = simulator.run()
        final_values[strategy] = simulator._final_values
        total_taxes[strategy] = simulator._total_taxes

    base_result = raw_results[base_strategy]
    rows = [
        WithdrawalStrategyResult(
            withdrawal_strategy=strategy,
            success_rate=result.success_rate,
            median_final_value=result.median_final_value,
            total_taxes_median=result.total_taxes_median,
            total_withdrawn_median=result.total_withdrawn_median,
            median_depletion_age=result.median_depletion_age,
            initial_withdrawal_rate=result.initial_withdrawal_rate,
            success_rate_delta_vs_base=result.success_rate - base_result.success_rate,
            median_final_value_delta_vs_base=float(
                np.median(final_values[strategy] - final_values[base_strategy])
            ),
            total_taxes_delta_vs_base=float(
                np.median(total_taxes[strategy] - total_taxes[base_strategy])
            ),
        )
        for strategy, result in raw_results.items()
    ]

    return WithdrawalStrategyComparisonResult(
        base_strategy=base_strategy,
        shared_random_seed=base_input.random_seed,
        results=rows,
        comparison_summary=_summary(rows, base_strategy),
    )


def compare_historical_cohorts(
    comparison: HistoricalCohortComparisonInput,
) -> HistoricalCohortComparisonResult:
    """Compare fixed historical market sequences using the existing simulator.

    This does not implement policy logic. Each historical cohort is a concrete
    market-return path; tax calculations still run through PolicyEngine via the
    simulator's existing tax layer.
    """
    base_input = comparison.base_input
    n_years = base_input.max_age - base_input.current_age
    start_years, return_paths = generate_blended_historical_cohort_returns(
        n_years=n_years,
        stock_allocation=base_input.stock_allocation,
        stock_index=comparison.stock_index,
        bond_index=comparison.bond_index,
        start_years=comparison.start_years,
    )

    params = base_input.model_copy(
        update={
            "n_simulations": len(start_years),
            "return_model": "historical",
            "stock_index": comparison.stock_index,
            "bond_index": comparison.bond_index,
            "include_mortality": comparison.include_mortality,
        }
    )
    simulator = MonteCarloSimulator(params, return_paths=return_paths)
    simulator.run()

    rows = [
        HistoricalCohortResult(
            start_year=int(start_year),
            end_year=int(start_year) + n_years - 1,
            success=bool(simulator._success_mask[path_idx]),
            final_value=float(simulator._final_values[path_idx]),
            total_taxes=float(simulator._total_taxes[path_idx]),
            total_withdrawn=float(simulator._total_withdrawn[path_idx]),
            depletion_age=(
                base_input.current_age + int(simulator._failure_year[path_idx])
                if simulator._failure_year[path_idx] <= n_years
                else None
            ),
        )
        for path_idx, start_year in enumerate(start_years)
    ]

    worst = min(rows, key=lambda row: row.final_value)
    best = max(rows, key=lambda row: row.final_value)
    cohort_success_rate = sum(row.success for row in rows) / len(rows)

    return HistoricalCohortComparisonResult(
        stock_index=comparison.stock_index,
        bond_index=comparison.bond_index,
        stock_allocation=base_input.stock_allocation,
        n_years=n_years,
        cohort_success_rate=cohort_success_rate,
        results=rows,
        worst_start_year=worst.start_year,
        best_start_year=best.start_year,
        worst_final_value=worst.final_value,
        best_final_value=best.final_value,
        comparison_summary=_historical_summary(rows, n_years, cohort_success_rate),
    )


def _unique_strategies(
    strategies: list[WithdrawalStrategy],
) -> list[WithdrawalStrategy]:
    """Deduplicate strategies while preserving caller order."""
    seen: set[WithdrawalStrategy] = set()
    unique = []
    for strategy in strategies:
        if strategy not in seen:
            seen.add(strategy)
            unique.append(strategy)
    return unique


def _historical_summary(
    rows: list[HistoricalCohortResult],
    n_years: int,
    cohort_success_rate: float,
) -> str:
    """Build a factual, non-advice summary of a historical cohort comparison."""
    worst = min(rows, key=lambda row: row.final_value)
    best = max(rows, key=lambda row: row.final_value)
    start_min = min(row.start_year for row in rows)
    start_max = max(row.start_year for row in rows)
    return (
        f"Across {len(rows)} historical cohorts starting {start_min}-{start_max}, "
        f"{cohort_success_rate:.0%} avoided depletion over {n_years} years. "
        f"The lowest ending balance started in {worst.start_year}; "
        f"the highest started in {best.start_year}."
    )


def _summary(
    rows: list[WithdrawalStrategyResult],
    base_strategy: WithdrawalStrategy,
) -> str:
    """Build a factual, non-advice summary of the comparison."""
    highest_success = max(rows, key=lambda row: row.success_rate)
    lowest_taxes = min(rows, key=lambda row: row.total_taxes_median)
    highest_final = max(rows, key=lambda row: row.median_final_value)

    parts = [
        f"{highest_success.withdrawal_strategy} has the highest modeled success rate ({highest_success.success_rate:.0%}).",
        f"{lowest_taxes.withdrawal_strategy} has the lowest median modeled taxes.",
        f"{highest_final.withdrawal_strategy} has the highest median final portfolio value.",
    ]
    if (
        highest_success.withdrawal_strategy
        == lowest_taxes.withdrawal_strategy
        == highest_final.withdrawal_strategy
    ):
        return (
            f"{highest_success.withdrawal_strategy} leads all three modeled metrics "
            f"relative to the base strategy ({base_strategy})."
        )
    return " ".join(parts)
