"""Regression tests for the age indexing of the mortality API."""

import pytest
from fastapi.testclient import TestClient

from eggnest.mortality import calculate_survival_curve, interpolate_mortality_rate
from main import app

client = TestClient(app)


@pytest.mark.parametrize(("start", "end"), [(65, 65), (65, 67), (118, 119)])
def test_mortality_survival_has_one_value_per_age(start, end):
    response = client.get(
        "/mortality/male", params={"start_age": start, "end_age": end}
    )
    assert response.status_code == 200

    data = response.json()
    assert data["ages"] == list(range(start, end + 1))
    assert data["survival_curve"] == calculate_survival_curve(start, end, "male")


def test_mortality_rates_are_interpolated_between_stored_ages():
    response = client.get("/mortality/female", params={"start_age": 65, "end_age": 67})
    assert response.status_code == 200
    data = response.json()

    assert data["rates"] == [
        interpolate_mortality_rate(age, "female") for age in data["ages"]
    ]
