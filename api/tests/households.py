"""Households for the tax tests."""

import numpy as np

from eggnest.household_year import INCOME_INPUTS, HouseholdYear


def household(*ages, year=2026, alone_files_as="single", **income):
    """One household in one path. Each kind of income is an amount per person."""
    shape = (1, len(ages))
    unknown = set(income) - set(INCOME_INPUTS)
    assert not unknown, unknown
    return HouseholdYear(
        year=year,
        alone_files_as=alone_files_as,
        alive=np.ones(shape, dtype=bool),
        age=np.array(ages, dtype=float).reshape(shape),
        **{
            kind: np.array(income.get(kind, [0] * len(ages)), dtype=float).reshape(
                shape
            )
            for kind in INCOME_INPUTS
        },
    )


def taxes(calculator, *ages, **facts):
    """A calculator's figures for one household."""
    result = calculator.calculate_batch_taxes(household(*ages, **facts))
    return {name: float(values[0]) for name, values in result.items()}
