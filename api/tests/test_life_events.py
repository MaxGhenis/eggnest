from datetime import date

import pytest

from eggnest import models
from eggnest.household import HouseholdCalculator, validate_household_payload
from eggnest.models import HouseholdInput


@pytest.mark.parametrize("calendar, expected", [(2026, 2026), (2040, 2035)])
def test_household_year(monkeypatch, calendar, expected):
    class Clock(date):
        @classmethod
        def today(cls):
            return cls(calendar, 1, 1)

    monkeypatch.setattr(models, "date", Clock, raising=False)
    data = {"state": "CA", "people": [{"age": 35, "employment_income": 0}]}
    assert HouseholdInput(**data).year == expected
    assert validate_household_payload(data).safe_defaults_used["year"] == expected
    assert HouseholdInput(**data, year=2025).year == 2025


def test_explicit_single_with_child():
    data = {"state": "CA", "year": 2026, "people": [{"age": 35}, {"age": 0}]}
    assert HouseholdInput(**data, filing_status="single").filing_status == "single"
    assert HouseholdInput(**data).filing_status == "head_of_household"


def test_joint_newborn():
    adults = [
        {"age": 35, "employment_income": 75000},
        {"age": 35, "is_tax_unit_spouse": True},
    ]
    data = {"state": "CA", "year": 2025, "filing_status": "married_filing_jointly"}
    result = HouseholdCalculator().compare(
        HouseholdInput(**data, people=adults),
        HouseholdInput(**data, people=[*adults, {"age": 0}]),
    )
    # $2,385 + 12% of $19,650, then the $2,200 credit.
    assert result.before_result.federal_income_tax == 4743.0000
    assert result.after_result.federal_income_tax == 2543.0000


def test_current_example():
    head = {"age": 35, "employment_income": 75000}
    spouse = {"age": 33, "employment_income": 60000, "is_tax_unit_spouse": True}
    calc = HouseholdCalculator()
    single = calc.calculate(HouseholdInput(state="CA", year=2026, people=[head]))
    joint = calc.calculate(HouseholdInput(state="CA", year=2026, people=[head, spouse]))
    # Issue example: $58,900 and $102,800 taxable respectively.
    assert single.federal_income_tax == 7670.0000
    assert joint.federal_income_tax == 12040.0000
