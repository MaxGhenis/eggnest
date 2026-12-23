"""Tests for household tax and benefits calculator."""

import pytest
from fastapi.testclient import TestClient

from eggnest.household import HouseholdCalculator
from eggnest.models import (
    HouseholdInput,
    PersonInput,
)
from main import app

client = TestClient(app)


class TestPersonInput:
    """Test PersonInput model."""

    def test_adult_person(self):
        """Test creating an adult person."""
        person = PersonInput(
            age=35,
            employment_income=75000,
            is_tax_unit_head=True,
        )
        assert person.age == 35
        assert person.employment_income == 75000

    def test_child_person(self):
        """Test creating a child."""
        child = PersonInput(
            age=5,
            employment_income=0,
            is_tax_unit_head=False,
        )
        assert child.age == 5
        assert child.is_tax_unit_dependent is True  # Should default for children

    def test_person_defaults(self):
        """Test default values for person."""
        person = PersonInput(age=30)
        assert person.employment_income == 0
        assert person.self_employment_income == 0
        assert person.social_security == 0


class TestHouseholdInput:
    """Test HouseholdInput model."""

    def test_single_filer(self):
        """Test single filer household."""
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=30, employment_income=50000, is_tax_unit_head=True)
            ],
        )
        assert household.filing_status == "single"
        assert len(household.people) == 1

    def test_married_couple(self):
        """Test married filing jointly household."""
        household = HouseholdInput(
            state="TX",
            year=2025,
            filing_status="married_filing_jointly",
            people=[
                PersonInput(age=40, employment_income=80000, is_tax_unit_head=True),
                PersonInput(age=38, employment_income=60000, is_tax_unit_spouse=True),
            ],
        )
        assert household.filing_status == "married_filing_jointly"
        assert len(household.people) == 2

    def test_family_with_children(self):
        """Test family with children."""
        household = HouseholdInput(
            state="NY",
            year=2025,
            filing_status="married_filing_jointly",
            people=[
                PersonInput(age=35, employment_income=100000, is_tax_unit_head=True),
                PersonInput(age=33, employment_income=50000, is_tax_unit_spouse=True),
                PersonInput(age=8, is_tax_unit_dependent=True),
                PersonInput(age=5, is_tax_unit_dependent=True),
            ],
        )
        assert len(household.people) == 4


class TestHouseholdCalculator:
    """Test HouseholdCalculator class."""

    def test_calculate_single_filer(self):
        """Test calculation for single filer."""
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=30, employment_income=50000, is_tax_unit_head=True)
            ],
        )
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        assert result.federal_income_tax >= 0
        assert result.state_income_tax >= 0
        assert result.total_income == 50000
        assert "federal_income_tax" in result.tax_breakdown
        assert "fica" in result.tax_breakdown

    def test_calculate_with_children_gets_ctc(self):
        """Test that family with children gets Child Tax Credit."""
        household = HouseholdInput(
            state="TX",
            year=2025,
            filing_status="married_filing_jointly",
            people=[
                PersonInput(age=35, employment_income=80000, is_tax_unit_head=True),
                PersonInput(age=33, employment_income=0, is_tax_unit_spouse=True),
                PersonInput(age=8, is_tax_unit_dependent=True),
            ],
        )
        without_child = household.model_copy(update={"people": household.people[:2]})
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        # At $80,000 the CTC is non-refundable: it lowers federal income tax
        # rather than appearing as a benefit.
        assert result.non_refundable_tax_credits > 0
        assert result.non_refundable_credit_breakdown["non_refundable_ctc"] > 0
        assert "refundable_ctc" not in result.benefits
        assert (
            result.federal_income_tax < calc.calculate(without_child).federal_income_tax
        )

    def test_low_income_gets_eitc(self):
        """Test that low-income family gets EITC."""
        household = HouseholdInput(
            state="FL",
            year=2025,
            filing_status="single",
            people=[
                PersonInput(age=28, employment_income=20000, is_tax_unit_head=True),
                PersonInput(age=4, is_tax_unit_dependent=True),
            ],
        )
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        # Low income with child should get EITC
        assert result.benefits.get("eitc", 0) > 0

    def test_net_income_calculation(self):
        """Test net income after taxes and benefits."""
        household = HouseholdInput(
            state="WA",  # No state income tax
            year=2025,
            people=[
                PersonInput(age=40, employment_income=100000, is_tax_unit_head=True)
            ],
        )
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        # Net income = gross - taxes + benefits
        expected_net = result.total_income - result.total_taxes + result.total_benefits
        assert abs(result.net_income - expected_net) < 1  # Allow small rounding

    def test_marginal_tax_rate(self):
        """Test marginal tax rate calculation."""
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=35, employment_income=75000, is_tax_unit_head=True)
            ],
        )
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        # Marginal rate should be reasonable (between 0 and 60%)
        assert 0 <= result.marginal_tax_rate <= 0.60

    def test_zero_income_household(self):
        """Test household with zero income."""
        household = HouseholdInput(
            state="CA",
            year=2025,
            people=[PersonInput(age=25, employment_income=0, is_tax_unit_head=True)],
        )
        calc = HouseholdCalculator()
        result = calc.calculate(household)

        assert result.total_income == 0
        assert result.federal_income_tax == 0


class TestLifeEventComparison:
    """Test life event comparison functionality."""

    def test_adding_child_comparison(self):
        """Test comparing before/after adding a child."""
        # Before: Single person
        before = HouseholdInput(
            state="CA",
            year=2025,
            people=[
                PersonInput(age=30, employment_income=60000, is_tax_unit_head=True)
            ],
        )

        # After: Same person with a child
        after = HouseholdInput(
            state="CA",
            year=2025,
            filing_status="head_of_household",
            people=[
                PersonInput(age=30, employment_income=60000, is_tax_unit_head=True),
                PersonInput(age=0, is_tax_unit_dependent=True),  # Newborn
            ],
        )

        calc = HouseholdCalculator()
        comparison = calc.compare(before, after)

        # Adding a child should reduce taxes (CTC) and change filing status
        assert comparison.tax_change < 0  # Taxes should decrease
        assert comparison.benefit_change >= 0  # Benefits should increase or stay same
        assert comparison.net_income_change > 0  # Net income should increase

    def test_marriage_comparison(self):
        """Test comparing before/after marriage."""
        # Before: Two single people (calculated separately, but we model just one)
        before = HouseholdInput(
            state="NY",
            year=2025,
            people=[
                PersonInput(age=28, employment_income=70000, is_tax_unit_head=True)
            ],
        )

        # After: Married filing jointly
        after = HouseholdInput(
            state="NY",
            year=2025,
            filing_status="married_filing_jointly",
            people=[
                PersonInput(age=28, employment_income=70000, is_tax_unit_head=True),
                PersonInput(age=26, employment_income=50000, is_tax_unit_spouse=True),
            ],
        )

        calc = HouseholdCalculator()
        comparison = calc.compare(before, after)

        # Should have some change (marriage bonus/penalty depends on income levels)
        assert comparison.before_result is not None
        assert comparison.after_result is not None


class TestHouseholdEndpoint:
    """Test /calculate-household API endpoint."""

    def test_calculate_endpoint_returns_result(self):
        """Test that endpoint returns valid result."""
        response = client.post(
            "/calculate-household",
            json={
                "state": "CA",
                "year": 2025,
                "people": [
                    {"age": 35, "employment_income": 75000, "is_tax_unit_head": True}
                ],
            },
        )
        assert response.status_code == 200

        data = response.json()
        assert "federal_income_tax" in data
        assert "state_income_tax" in data
        assert "total_income" in data
        assert "net_income" in data

    def test_calculate_endpoint_with_family(self):
        """Test endpoint with family."""
        response = client.post(
            "/calculate-household",
            json={
                "state": "TX",
                "year": 2025,
                "filing_status": "married_filing_jointly",
                "people": [
                    {"age": 40, "employment_income": 100000, "is_tax_unit_head": True},
                    {"age": 38, "employment_income": 60000, "is_tax_unit_spouse": True},
                    {"age": 10, "is_tax_unit_dependent": True},
                    {"age": 7, "is_tax_unit_dependent": True},
                ],
            },
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_income"] == 160000
        # The CTC for 2 children is non-refundable at this income
        assert data["non_refundable_tax_credits"] > 0
        assert data["non_refundable_credit_breakdown"]["non_refundable_ctc"] > 0
        assert data["net_income"] == pytest.approx(
            data["total_income"] - data["total_taxes"] + data["total_benefits"]
        )

    def test_calculate_endpoint_validates_state(self):
        """Test that endpoint validates state code."""
        response = client.post(
            "/calculate-household",
            json={
                "state": "XX",  # Invalid state
                "year": 2025,
                "people": [
                    {"age": 30, "employment_income": 50000, "is_tax_unit_head": True}
                ],
            },
        )
        # Should either reject or handle gracefully
        assert response.status_code in [200, 400, 422]


class TestCompareEndpoint:
    """Test /compare-life-event API endpoint."""

    def test_compare_endpoint_returns_result(self):
        """Test that compare endpoint returns valid result."""
        response = client.post(
            "/compare-life-event",
            json={
                "before": {
                    "state": "CA",
                    "year": 2025,
                    "people": [
                        {
                            "age": 30,
                            "employment_income": 60000,
                            "is_tax_unit_head": True,
                        }
                    ],
                },
                "after": {
                    "state": "CA",
                    "year": 2025,
                    "filing_status": "head_of_household",
                    "people": [
                        {
                            "age": 30,
                            "employment_income": 60000,
                            "is_tax_unit_head": True,
                        },
                        {"age": 0, "is_tax_unit_dependent": True},
                    ],
                },
                "event_name": "Having a child",
            },
        )
        assert response.status_code == 200

        data = response.json()
        assert "before_result" in data
        assert "after_result" in data
        assert "tax_change" in data
        assert "benefit_change" in data
        assert "net_income_change" in data

    def test_compare_income_change(self):
        """Test comparing income change scenario."""
        response = client.post(
            "/compare-life-event",
            json={
                "before": {
                    "state": "CA",
                    "year": 2025,
                    "people": [
                        {
                            "age": 35,
                            "employment_income": 75000,
                            "is_tax_unit_head": True,
                        }
                    ],
                },
                "after": {
                    "state": "CA",
                    "year": 2025,
                    "people": [
                        {
                            "age": 35,
                            "employment_income": 100000,
                            "is_tax_unit_head": True,
                        }
                    ],
                },
                "event_name": "Getting a raise",
            },
        )
        assert response.status_code == 200

        data = response.json()
        # Higher income should mean higher taxes
        assert data["tax_change"] > 0
        # But also higher net income
        assert data["net_income_change"] > 0


def _two_earner_grid(state, wages, **grid):
    """A couple with an 8-year-old; the second earner's wages vary."""
    response = client.post(
        "/compare-earnings-grid",
        json={
            "base_input": {
                "state": state,
                "people": [
                    {"age": 40, "employment_income": wages},
                    {"age": 38, "is_tax_unit_spouse": True},
                    {"age": 8},
                ],
            },
            "person_index": 1,
            **grid,
        },
    )
    assert response.status_code == 200
    return response.json()


def test_each_california_worker_gets_a_calworks_disregard():
    """PolicyEngine-US dropped CalWORKs to zero at $8,000 and $11,000 here.

    Its 32-bit sum of the couple's earnings differed from the exact one by a
    fraction of a cent, so it took one $450 disregard instead of two.
    """
    grid = _two_earner_grid("CA", 20_000, income_min=7_000, income_max=14_000)

    # The last step, off the program, is the law's own.
    assert [row["benefits"].get("tanf", 0) for row in grid["rows"]] == pytest.approx(
        [4_200, 3_700, 3_200, 2_700, 2_200, 1_700, 0, 0], abs=1
    )
    assert [cliff["from_income"] for cliff in grid["cliffs"]] == [12_000]


@pytest.mark.parametrize("wages", [10_000, 15_100, 22_345.67])
def test_calworks_never_rises_with_wages_or_comes_back(wages):
    grid = _two_earner_grid("CA", wages, income_min=6_000, income_max=30_000)
    grants = [row["benefits"].get("tanf", 0) for row in grid["rows"]]

    assert grants[0] > 0
    assert grants == sorted(grants, reverse=True)


@pytest.mark.parametrize(
    ("wages", "spouse_wages", "dividends"),
    [
        (12_088.46, 20_262.57, 396.97),
        (18_333.33, 14_414.67, 0),
        (20_000, 12_748, 0),
    ],
)
def test_a_family_exactly_at_the_calworks_limit_qualifies(
    wages, spouse_wages, dividends
):
    """$21,948 a year after two disregards, the 2025 limit for three people."""
    assert wages + spouse_wages - 24 * 450 + dividends == pytest.approx(21_948)
    people = [
        {"age": 40, "employment_income": wages, "investment_income": dividends},
        {
            "age": 38,
            "employment_income": spouse_wages,
            "is_tax_unit_spouse": True,
        },
        {"age": 8},
    ]
    at_limit = client.post(
        "/household/resources", json={"state": "CA", "people": people}
    )
    people[0]["employment_income"] += 0.05
    over = client.post("/household/resources", json={"state": "CA", "people": people})

    assert at_limit.json()["benefits"].get("tanf", 0) > 1_000
    assert "tanf" not in over.json()["benefits"]


def test_calworks_counts_unearned_income():
    """The correction keeps income other than wages in the test."""
    base = {
        "state": "CA",
        "people": [{"age": 40, "employment_income": 6_000}, {"age": 8}],
    }
    grants = []
    for dividends in (0, 3_000, 60_000):
        base["people"][0]["investment_income"] = dividends
        response = client.post("/calculate-household", json=base)
        assert response.status_code == 200
        grants.append(response.json()["benefits"].get("tanf", 0))

    assert grants[0] > grants[1] > grants[2] == 0


ADULT = {"age": 35, "employment_income": 30_000}


@pytest.mark.parametrize(
    ("people", "head", "filing_status"),
    [
        ([{"age": 6}, ADULT], 1, "head_of_household"),
        ([{"age": 17, "employment_income": 3_000}], 0, "single"),
        ([{"age": 33, "is_tax_unit_spouse": True}, ADULT], 1, "married_filing_jointly"),
        ([{"age": 25, "is_tax_unit_dependent": True}, ADULT], 1, "head_of_household"),
        ([{"age": 6}, {"age": 33, "is_tax_unit_spouse": True}], 1, "head_of_household"),
        # Everyone is a dependent by default or by flag.
        ([{"age": 1}, {**ADULT, "age": 18}], 1, "head_of_household"),
        ([{**ADULT, "age": 18}, {"age": 1}], 0, "head_of_household"),
        (
            [{"age": 1}, {**ADULT, "is_tax_unit_dependent": True}],
            1,
            "head_of_household",
        ),
        ([{"age": 17}, {**ADULT, "age": 17}], 1, "head_of_household"),
    ],
)
def test_the_order_people_are_listed_in_does_not_matter(people, head, filing_status):
    """A child or a spouse listed first, with no head named, used to be a 500."""
    household = {"state": "TX", "people": people}
    parsed = HouseholdInput.model_validate(household)
    assert [person.is_tax_unit_head for person in parsed.people] == [
        i == head for i in range(len(people))
    ]
    assert parsed.filing_status == filing_status

    result = client.post("/calculate-household", json=household)
    # The head first, and named: the request that always worked.
    named = [{**people[head], "is_tax_unit_head": True}]
    named[0].pop("is_tax_unit_spouse", None)
    named[0].pop("is_tax_unit_dependent", None)
    named += [person for i, person in enumerate(people) if i != head]
    expected = client.post("/calculate-household", json={**household, "people": named})

    assert result.status_code == expected.status_code == 200
    assert result.json()["net_income"] == pytest.approx(
        expected.json()["net_income"], abs=0.01
    )
    assert result.json()["marginal_tax_rate"] == pytest.approx(
        expected.json()["marginal_tax_rate"], abs=1e-4
    )
