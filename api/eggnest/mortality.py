"""Mortality assumptions and survival calculations."""

import csv
from importlib.resources import files
from typing import Literal

import numpy as np


def _load_table(filename: str) -> dict[str, dict[int, float]]:
    table: dict[str, dict[int, float]] = {"male": {}, "female": {}}
    path = files("eggnest").joinpath("data", filename)
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(line for line in source if not line.startswith("#")):
            for gender, rates in table.items():
                rates[int(row["age"])] = float(row[gender])
    for rates in table.values():
        # ONS stops at 100. Hold the last published rate until the model cap.
        last = max(rates)
        for age in range(last + 1, 119):
            rates[age] = rates[last]
        rates[119] = 1.0
    return table


_US = _load_table("us_life_table.csv")
_UK = _load_table("uk_life_table.csv")
MALE_MORTALITY = _US["male"]
FEMALE_MORTALITY = _US["female"]


def get_mortality_rates(gender: Literal["male", "female"]) -> dict[int, float]:
    """Return US rates from the SSA 2023 period life table."""
    if gender not in _US:
        raise ValueError("Gender must be 'male' or 'female'")
    return _US[gender]


def get_uk_mortality_rates(gender: Literal["male", "female"]) -> dict[int, float]:
    """Return UK rates from the ONS 2023 to 2025 national life tables."""
    if gender not in _UK:
        raise ValueError("Gender must be 'male' or 'female'")
    return _UK[gender]


def interpolate_mortality_rate(age: int, gender: Literal["male", "female"]) -> float:
    """Get the interpolated death probability, clamped at the table endpoints."""
    return _interpolate_mortality_rate(age, get_mortality_rates(gender))


def _interpolate_mortality_rate(age: int, mortality_rates: dict[int, float]) -> float:
    ages = sorted(mortality_rates.keys())
    rates = [mortality_rates[a] for a in ages]
    return float(np.interp(age, ages, rates))


def calculate_survival_curve(
    start_age: int, end_age: int, gender: Literal["male", "female"]
) -> list[float]:
    """Return the probability of reaching each age from start_age to end_age."""
    mortality_rates = get_mortality_rates(gender)
    survival = [1.0]  # Probability of surviving to start_age is 1
    cumulative = 1.0

    for age in range(start_age, end_age):
        mort_rate = _interpolate_mortality_rate(age, mortality_rates)
        cumulative *= 1 - mort_rate
        survival.append(cumulative)

    return survival


def generate_alive_mask(
    n_simulations: int,
    n_years: int,
    current_age: int,
    gender: Literal["male", "female"],
    rng: np.random.Generator,
    country: Literal["US", "UK"] = "US",
) -> np.ndarray:
    """
    Generate a boolean mask indicating if the person is alive at each year.

    Column i represents reaching current_age + i.

    Returns:
        Array of shape (n_simulations, n_years + 1) where True means alive.
    """
    mortality_rates = (
        get_uk_mortality_rates(gender)
        if country == "UK"
        else get_mortality_rates(gender)
    )
    alive_mask = np.ones((n_simulations, n_years + 1), dtype=bool)

    for year in range(n_years):
        age = current_age + year
        mort_rate = _interpolate_mortality_rate(age, mortality_rates)

        # Generate random deaths
        deaths = rng.random(n_simulations) < mort_rate

        # Once dead, stay dead
        alive_mask[deaths, year + 1 :] = False

    return alive_mask


def generate_joint_alive_mask(
    n_simulations: int,
    n_years: int,
    primary_age: int,
    primary_gender: Literal["male", "female"],
    spouse_age: int,
    spouse_gender: Literal["male", "female"],
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Generate alive masks for a couple.

    Returns:
        Tuple of (primary_alive, spouse_alive, either_alive) arrays.
        Each array has shape (n_simulations, n_years + 1).
    """
    primary_alive = generate_alive_mask(
        n_simulations, n_years, primary_age, primary_gender, rng
    )
    spouse_alive = generate_alive_mask(
        n_simulations, n_years, spouse_age, spouse_gender, rng
    )
    either_alive = primary_alive | spouse_alive

    return primary_alive, spouse_alive, either_alive
