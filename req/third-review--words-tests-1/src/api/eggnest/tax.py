"""The US simulator's taxes, from PolicyEngine-US.

``HouseholdYear`` describes the households, and this module sends them to
PolicyEngine-US.
"""

from __future__ import annotations

import numpy as np
from policyengine_core.simulations import SimulationBuilder
from policyengine_us import Simulation

from .constants import STATE_FIPS
from .deep_stack import deep_stack
from .household_year import INCOME_INPUTS, HouseholdYear
from .us_year_engine import NEW_YORK_EXCLUSION_SOURCES, tax_benefit_system

GROUPS = ("household", "tax_unit", "family", "spm_unit", "marital_unit")
# The simulator starts in the current year, so its New York change covers them all.
CHANGED_FROM = 2026


class TaxCalculator:
    """Works out a year's taxes with PolicyEngine-US."""

    def __init__(self, state: str = "CA"):
        self.state = state

    @deep_stack
    def calculate_batch_taxes(self, households: HouseholdYear) -> dict[str, np.ndarray]:
        """Each path's taxes for the year, in dollars.

        Income taxes are after refundable credits, so they can be negative.
        ``payroll_tax`` is what employees pay on their own wages, state payroll
        taxes included, as in the household calculator. It is zero, as every
        tax is, for a path where nobody is alive.
        """
        names = ("federal_income_tax", "state_income_tax", "payroll_tax")
        taxes = {name: np.zeros(len(households.alive)) for name in names}
        living = np.flatnonzero(households.alive.any(axis=1))
        if len(living):
            # Many paths can be in the same position, such as every one that
            # has run out of savings. PolicyEngine-US sees each household once.
            _, first, which = np.unique(
                np.hstack(
                    [getattr(households, n)[living] for n in households.columns()]
                ),
                axis=0,
                return_index=True,
                return_inverse=True,
            )
            distinct = households.rows(living[first])
            for name, values in self._evaluate(distinct).items():
                taxes[name][living] = values[which.reshape(-1)]
        taxes["total_tax"] = sum(taxes[name] for name in names)
        return taxes

    def _evaluate(self, households: HouseholdYear) -> dict[str, np.ndarray]:
        sim = self.simulation(households)
        return {
            name: np.asarray(sim.calculate(variable, households.year), dtype=float)
            for name, variable in (
                ("federal_income_tax", "income_tax"),
                ("state_income_tax", "state_income_tax"),
                ("payroll_tax", "employee_payroll_tax"),
            )
        }

    def simulation(self, households: HouseholdYear) -> Simulation:
        """The PolicyEngine-US simulation of these households, in path order.

        Every household needs someone alive. PolicyEngine-US takes one list per
        variable much faster than one object per person, but then puts each
        person in groups of their own, so a couple is put together afterwards.
        """
        year = households.year
        # One row per living person, in path order, the primary first.
        path, person = np.nonzero(households.alive)
        n_paths = len(households.alive)
        if len(np.unique(path)) != n_paths:
            raise ValueError("Every household needs someone alive")
        # The first person on the return heads it: the primary while alive.
        is_head = np.diff(path, prepend=-1) > 0
        people = {
            "age": households.age[path, person],
            "is_tax_unit_head": is_head,
            "is_tax_unit_spouse": ~is_head,
        }
        for kind, variable in INCOME_INPUTS.items():
            people[variable] = getattr(households, kind)[path, person]

        sim = Simulation(
            situation={
                name: {str(year): values.tolist()} for name, values in people.items()
            },
            tax_benefit_system=self._rules(households),
        )
        builder = SimulationBuilder()
        builder.populations = sim.populations
        for group in GROUPS:
            population = builder.declare_entity(group, np.arange(n_paths))
            builder.join_with_persons(population, path, np.zeros(len(path), dtype=int))
        sim.set_input("state_fips", year, np.full(n_paths, STATE_FIPS[self.state]))
        sim.set_input("filing_status", year, households.filing_status)
        return sim

    def _rules(self, households: HouseholdYear):
        """PolicyEngine-US's rules, or None for the ones it starts with.

        New York leaves out a withdrawal from an employer's plan only if it is
        one of a series, which nobody is asked, so workplace withdrawals come
        out of its exclusion here as in the drawdown calculator. The change
        takes about 20 seconds to build, once per process, and moves nothing
        in a year without such a withdrawal, so those years go without it.
        """
        if self.state == "NY" and households.workplace_withdrawals.any():
            return tax_benefit_system(CHANGED_FROM, (NEW_YORK_EXCLUSION_SOURCES,))
        return None
