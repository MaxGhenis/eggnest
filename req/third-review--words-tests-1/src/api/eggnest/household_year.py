"""The one form in which a simulated household reaches the tax engine.

``simulation.py`` works out who is alive, their ages and what each receives, and
fills this in for every path of a year. This says which kinds of income there
are, what each is to PolicyEngine-US, and how the household then files.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np

from .constants import FILING_STATUS_PE_SITUATION

# What each kind of income is to PolicyEngine-US. The one-year drawdown
# calculator uses the same inputs (us_year_engine._person_inputs).
INCOME_INPUTS = {
    "wages": "employment_income",
    "social_security": "social_security_retirement",
    # Pensions and annuity payments, taxed in full.
    "pension": "taxable_private_pension_income",
    # Some states tax the next two differently: Maryland gives relief to a
    # workplace plan but not an IRA, and New York the other way around.
    "ira_withdrawals": "taxable_ira_distributions",
    "workplace_withdrawals": "taxable_401k_distributions",
    "qualified_dividends": "qualified_dividend_income",
    # What bond funds pay out.
    "ordinary_dividends": "non_qualified_dividend_income",
    "long_term_gains": "long_term_capital_gains",
}


@dataclass(frozen=True)
class HouseholdYear:
    """Every path's household in one calendar year.

    Each array has a row per path and a column per person: the primary, then
    the spouse if the plan has one. Someone who isn't alive has no income and
    isn't on the return. Two people file jointly. One files as
    ``alone_files_as``.
    """

    year: int
    alone_files_as: str
    alive: np.ndarray
    age: np.ndarray
    wages: np.ndarray
    social_security: np.ndarray
    pension: np.ndarray
    ira_withdrawals: np.ndarray
    workplace_withdrawals: np.ndarray
    qualified_dividends: np.ndarray
    ordinary_dividends: np.ndarray
    long_term_gains: np.ndarray

    def __post_init__(self):
        for name in self.columns():
            values = getattr(self, name)
            if values.shape != self.alive.shape:
                raise ValueError(f"{name} must have a value per path and person")
            if name in INCOME_INPUTS and np.any(values[~self.alive]):
                raise ValueError(f"{name} went to someone who isn't alive")

    @classmethod
    def columns(cls) -> list[str]:
        """The fields that hold arrays."""
        return [
            field.name
            for field in fields(cls)
            if field.name not in ("year", "alone_files_as")
        ]

    @property
    def filing_status(self) -> np.ndarray:
        """How each path's household files, as PolicyEngine-US names it."""
        alone = FILING_STATUS_PE_SITUATION[self.alone_files_as]
        return np.where(self.alive.sum(axis=1) == 2, "JOINT", alone)

    def total(self, *kinds: str) -> np.ndarray:
        """Each path's household income of these kinds."""
        return sum(getattr(self, kind).sum(axis=1) for kind in kinds)

    def rows(self, which: np.ndarray) -> HouseholdYear:
        """The households of these paths."""
        return replace(
            self, **{name: getattr(self, name)[which] for name in self.columns()}
        )

    @classmethod
    def join(cls, years: list[HouseholdYear]) -> HouseholdYear:
        """The paths of several plans, one after the other."""
        first = years[0]
        for name in ("year", "alone_files_as"):
            if any(getattr(other, name) != getattr(first, name) for other in years):
                raise ValueError(f"Plans run together must share one {name}")
        return replace(
            first,
            **{
                name: np.concatenate([getattr(year, name) for year in years])
                for name in cls.columns()
            },
        )
