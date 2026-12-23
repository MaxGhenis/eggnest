"""Earnings levels for the earnings-grid comparison.

Pure arithmetic with no PolicyEngine import, so the input model's validator
and ``compare_earnings_grid`` share it. The model also rejects levels too close
together to compare.
"""

from __future__ import annotations

import math

# A grid lists at most this many earnings levels.
MAX_GRID_ROWS = 501


def earnings_grid_values(
    income_min: float, income_max: float, step: float
) -> list[float]:
    """Earnings levels from ``income_min`` to ``income_max``, rounded to cents.

    The levels are ``income_min + i * step`` for each whole step (computed,
    not accumulated), then ``income_max`` if the steps miss it. Rounding to
    cents can merge levels less than a cent apart, so a level is kept only if
    it exceeds the one before. The list therefore strictly increases, starts
    at ``income_min`` and ends at ``income_max``, both rounded to cents.
    The row limit bounds unrounded steps as well as returned levels, so
    it can reject a grid whose levels would round to fewer rows.
    """
    if not all(math.isfinite(value) for value in (income_min, income_max, step)):
        raise ValueError("income_min, income_max and step must be finite")
    if not step > 0:
        raise ValueError("step must be positive")
    if not income_min <= income_max:
        raise ValueError("income_max must be greater than or equal to income_min")
    quotient = (income_max - income_min) / step
    if not math.isfinite(quotient) or quotient >= MAX_GRID_ROWS:
        raise ValueError(f"earnings grid cannot exceed {MAX_GRID_ROWS} rows")
    whole_steps = math.floor(quotient)
    high = round(income_max, 2)
    values: list[float] = []
    for i in range(whole_steps + 1):
        value = round(income_min + i * step, 2)
        # On a half-cent tie, float noise can round a step's level a cent
        # above income_max.
        if value > high:
            break
        if not values or value > values[-1]:
            values.append(value)
    if values[-1] < high:
        if len(values) == MAX_GRID_ROWS:
            raise ValueError(f"earnings grid cannot exceed {MAX_GRID_ROWS} rows")
        values.append(high)
    return values
