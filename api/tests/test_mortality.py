"""Properties and boundary cases for the mortality model."""

from bisect import bisect_left

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from eggnest.mortality import (
    FEMALE_MORTALITY,
    MALE_MORTALITY,
    calculate_survival_curve,
    generate_alive_mask,
    generate_joint_alive_mask,
    interpolate_mortality_rate,
)

TABLES = {"male": MALE_MORTALITY, "female": FEMALE_MORTALITY}
GENDERS = st.sampled_from(tuple(TABLES))
AGES = st.integers(min_value=0, max_value=130)
YEARS = st.integers(min_value=0, max_value=130)
SIMULATIONS = st.integers(min_value=0, max_value=64)
SEEDS = st.integers(min_value=0, max_value=2**32 - 1)


def test_mortality_tables_use_the_same_ages_and_female_rates_are_no_higher():
    assert sorted(MALE_MORTALITY) == sorted(FEMALE_MORTALITY)
    # Detect changes to the embedded age grid until a sourced single-year
    # table replaces it (issue #35).
    assert sorted(MALE_MORTALITY) == [*range(6), *range(10, 120, 5), 119]
    exceptions = [
        age for age in MALE_MORTALITY if FEMALE_MORTALITY[age] > MALE_MORTALITY[age]
    ]
    assert not exceptions


@pytest.mark.parametrize("gender", TABLES)
def test_stored_rates_are_valid_and_used_at_stored_ages(gender):
    rates = TABLES[gender]
    for age, rate in rates.items():
        assert 0.0 <= rate <= 1.0, (gender, age, rate)
        assert interpolate_mortality_rate(age, gender) == rate

    adult_ages = sorted(age for age in rates if age >= 10)
    for younger, older in zip(adult_ages, adult_ages[1:], strict=False):
        assert rates[younger] <= rates[older], (gender, younger, older)


@given(gender=GENDERS, age=AGES)
@example(gender="male", age=6)
@example(gender="female", age=118)
@example(gender="female", age=130)
def test_interpolation_is_bounded_and_linear(gender, age):
    rates = TABLES[gender]
    ages = sorted(rates)
    rate = interpolate_mortality_rate(age, gender)
    assert 0.0 <= rate <= 1.0

    right = bisect_left(ages, age)
    if age > ages[-1]:
        assert rate == rates[ages[-1]]
    elif age in rates:
        assert rate == rates[age]
    else:
        younger, older = ages[right - 1], ages[right]
        left_rate, right_rate = rates[younger], rates[older]
        assert min(left_rate, right_rate) <= rate <= max(left_rate, right_rate)
        fraction = (age - younger) / (older - younger)
        assert rate == pytest.approx(left_rate + fraction * (right_rate - left_rate))


@given(start=AGES, years=YEARS, gender=GENDERS)
def test_survival_curve_has_one_bounded_nonincreasing_value_per_age(
    start, years, gender
):
    curve = np.array(calculate_survival_curve(start, start + years, gender))
    assert curve.shape == (years + 1,)
    assert curve[0] == 1.0
    assert ((0.0 <= curve) & (curve <= 1.0)).all()
    assert (np.diff(curve) <= 0.0).all()
    annual_rates = [
        interpolate_mortality_rate(a, gender) for a in range(start, start + years)
    ]
    np.testing.assert_allclose(curve[1:], curve[:-1] * (1.0 - np.array(annual_rates)))


@given(n=SIMULATIONS, years=YEARS, age=AGES, gender=GENDERS, seed=SEEDS)
def test_alive_mask_starts_alive_and_stays_dead(n, years, age, gender, seed):
    mask = generate_alive_mask(n, years, age, gender, np.random.default_rng(seed))
    assert mask.shape == (n, years + 1)
    assert mask.dtype == np.dtype(bool)
    assert mask[:, 0].all()
    assert not (mask[:, 1:] & ~mask[:, :-1]).any()


@given(
    n=SIMULATIONS,
    years=YEARS,
    primary_age=AGES,
    spouse_age=AGES,
    primary_gender=GENDERS,
    spouse_gender=GENDERS,
    seed=SEEDS,
)
@example(
    n=1,
    years=1,
    primary_age=119,
    spouse_age=30,
    primary_gender="male",
    spouse_gender="female",
    seed=0,
)
@example(
    n=64,
    years=20,
    primary_age=65,
    spouse_age=65,
    primary_gender="male",
    spouse_gender="female",
    seed=0,
)
def test_joint_masks_match_each_person_and_their_union(
    n, years, primary_age, spouse_age, primary_gender, spouse_gender, seed
):
    primary, spouse, either = generate_joint_alive_mask(
        n,
        years,
        primary_age,
        primary_gender,
        spouse_age,
        spouse_gender,
        np.random.default_rng(seed),
    )

    # Replay the shared generator in the same order as the joint simulation.
    rng = np.random.default_rng(seed)
    expected_primary = generate_alive_mask(n, years, primary_age, primary_gender, rng)
    expected_spouse = generate_alive_mask(n, years, spouse_age, spouse_gender, rng)
    np.testing.assert_array_equal(primary, expected_primary)
    np.testing.assert_array_equal(spouse, expected_spouse)
    np.testing.assert_array_equal(either, primary | spouse)


@pytest.mark.parametrize("gender", TABLES)
def test_simulated_survival_matches_the_curve_at_each_age(gender):
    n, start, end = 40_000, 65, 120
    curve = np.array(calculate_survival_curve(start, end, gender))
    mask = generate_alive_mask(
        n, end - start, start, gender, np.random.default_rng(4537)
    )
    observed = mask.mean(axis=0)

    # Use five binomial standard errors per age and allow for one simulated person.
    tolerance = 5 * np.sqrt(curve * (1 - curve) / n) + 1 / n
    np.testing.assert_array_less(np.abs(observed - curve), tolerance)


@pytest.mark.parametrize("gender", TABLES)
@pytest.mark.parametrize("start", [119, 120])
def test_certain_death_takes_effect_at_the_next_age(start, gender):
    assert interpolate_mortality_rate(start, gender) == 1.0
    assert calculate_survival_curve(start, start + 2, gender) == [1.0, 0.0, 0.0]
    mask = generate_alive_mask(3, 2, start, gender, np.random.default_rng(0))
    np.testing.assert_array_equal(mask, [[True, False, False]] * 3)


@pytest.mark.parametrize("gender", TABLES)
def test_negative_age_uses_the_age_zero_rate(gender):
    rate = TABLES[gender][0]
    assert interpolate_mortality_rate(-1, gender) == rate
    assert calculate_survival_curve(-1, 1, gender) == pytest.approx(
        [1.0, 1.0 - rate, (1.0 - rate) ** 2]
    )
    negative = generate_alive_mask(1_000, 1, -1, gender, np.random.default_rng(0))
    newborn = generate_alive_mask(1_000, 1, 0, gender, np.random.default_rng(0))
    np.testing.assert_array_equal(negative, newborn)


def test_zero_years_returns_only_the_initial_age():
    assert calculate_survival_curve(65, 65, "female") == [1.0]
    mask = generate_alive_mask(3, 0, 65, "female", np.random.default_rng(0))
    np.testing.assert_array_equal(mask, [[True]] * 3)


def test_interpolation_rejects_unknown_gender():
    with pytest.raises(ValueError, match="Gender must be 'male' or 'female'"):
        interpolate_mortality_rate(65, "unknown")


@pytest.mark.parametrize("years", [0, 1])
def test_survival_curve_rejects_unknown_gender(years):
    with pytest.raises(ValueError, match="Gender must be 'male' or 'female'"):
        calculate_survival_curve(65, 65 + years, "unknown")


@pytest.mark.parametrize("years", [0, 1])
def test_alive_mask_rejects_unknown_gender(years):
    with pytest.raises(ValueError, match="Gender must be 'male' or 'female'"):
        generate_alive_mask(3, years, 65, "unknown", np.random.default_rng(0))
