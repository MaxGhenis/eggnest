"""Check annual probabilities and remaining lifetimes against the supplied editions."""

import pytest

from eggnest import mortality


@pytest.mark.parametrize(
    "age,male,female",
    [
        (0, 0.006015, 0.005125),
        (17, 0.000819, 0.000323),
        (18, 0.000999, 0.000372),
        (42, 0.003419, 0.001845),
        (65, 0.016455, 0.010188),
        (66, 0.017574, 0.010880),
        (75, 0.033802, 0.023846),
        (85, 0.092680, 0.071752),
        (100, 0.366568, 0.329680),
        (118, 0.882480, 0.882480),
    ],
)
def test_ssa_2023(age, male, female):
    assert mortality.interpolate_mortality_rate(age, "male") == male
    assert mortality.interpolate_mortality_rate(age, "female") == female


@pytest.mark.parametrize(
    "age,male,female",
    [
        (0, 0.004635, 0.003706),
        (17, 0.000293, 0.000160),
        (18, 0.000461, 0.000198),
        (42, 0.001901, 0.001133),
        (65, 0.011649, 0.007736),
        (66, 0.012838, 0.008671),
        (75, 0.030185, 0.020786),
        (85, 0.092404, 0.068893),
        (99, 0.361196, 0.320140),
        (100, 0.397635, 0.344990),
    ],
)
def test_ons_2023_to_2025(age, male, female):
    assert mortality.get_uk_mortality_rates("male")[age] == male
    assert mortality.get_uk_mortality_rates("female")[age] == female


@pytest.mark.parametrize(
    "country,gender,expected",
    [
        ("us", "male", 18.12),
        ("us", "female", 20.66),
        ("uk", "male", 18.92),
        ("uk", "female", 21.34),
    ],
)
def test_lifetime_from_65(country, gender, expected):
    if country == "uk":
        rates = mortality.get_uk_mortality_rates(gender)
        assert all(rates[age] == rates[100] for age in range(101, 119))
    else:
        rates = mortality.get_mortality_rates(gender)
    assert sorted(rates) == list(range(120))
    assert all(0 <= rate <= 1 for rate in rates.values())
    assert rates[119] == 1

    # Assume deaths fall halfway through each year.
    survival = 1.0
    years = 0.0
    for age in range(65, 120):
        years += survival * (1 - rates[age] / 2)
        survival *= 1 - rates[age]
    assert years == pytest.approx(expected, abs=0.1)
