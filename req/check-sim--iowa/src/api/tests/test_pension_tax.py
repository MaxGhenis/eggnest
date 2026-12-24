"""Pensions and annuity payments are taxed, as private pension income (#71).

The worked figures use PolicyEngine-US with 2026 rules, for a single person of
67 with $24,000 of Social Security.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from eggnest.models import AnnuityInput, Holding, SpouseInput
from eggnest.simulation import run_with_and_without_annuity
from eggnest.tax import DatasetTaxCalculator, TaxCalculator
from main import app

from .test_surplus_income import BOTH_MODES, closing_balances, make_simulator


def tax_2026(state, calculator=TaxCalculator, wages=0.0, pension=0.0):
    taxes = calculator(state=state).calculate_batch_taxes(
        capital_gains_array=np.zeros(1),
        social_security_array=np.array([24_000.0]),
        ages=np.array([67]),
        filing_status="single",
        employment_income_array=np.array([wages]),
        pension_income_array=np.array([pension]),
        year=2026,
    )
    return {name: float(np.asarray(value)[0]) for name, value in taxes.items()}


@pytest.mark.parametrize(
    ("pension", "taxable_income", "federal_tax"),
    [
        # Half of Social Security is $12,000, under $25,000, so none is taxable.
        (0, 0, 0),
        # $30,000 + $12,000 is $8,000 over $34,000, so 85% of that plus $4,500
        # is taxable: $11,300. Income of $41,300 less the $16,100 + $2,050
        # standard deduction and the $6,000 senior deduction leaves $17,150:
        # 10% of $12,400 and 12% of $4,750.
        (30_000, 17_150, 1_810),
        # Now the most that can be taxable is: 85%, or $20,400. Income of
        # $80,400 cuts the senior deduction by 6% of $5,400, to $5,676. That
        # leaves $56,574: $1,240 + 12% of $38,000 + 22% of $6,174.
        (60_000, 56_574, 7_158.28),
    ],
)
def test_federal_tax_and_taxable_social_security(pension, taxable_income, federal_tax):
    taxes = tax_2026("TX", pension=pension)
    assert taxes["taxable_income"] == pytest.approx(taxable_income, abs=1)
    assert taxes["federal_income_tax"] == pytest.approx(federal_tax, abs=1)
    assert taxes["state_income_tax"] == 0
    assert taxes["effective_tax_rate"] == pytest.approx(
        federal_tax / (24_000 + pension), abs=1e-4
    )


def test_the_debugging_calculator_taxes_pensions_too():
    # It files a single person jointly, so the figures above don't fit it.
    # Without a deduction for work, wages and a pension are taxed alike.
    pension = tax_2026("TX", DatasetTaxCalculator, pension=60_000)
    wages = tax_2026("TX", DatasetTaxCalculator, wages=60_000)
    assert pension["taxable_income"] == wages["taxable_income"] > 0
    assert pension["federal_income_tax"] == wages["federal_income_tax"] > 0


def test_a_state_that_taxes_pensions():
    # North Carolina leaves out Social Security: 3.99% of $30,000 - $12,750.
    assert tax_2026("NC")["state_income_tax"] == 0
    assert tax_2026("NC", pension=30_000)["state_income_tax"] == pytest.approx(
        688.28, abs=1
    )


def test_a_state_that_exempts_pensions():
    # Illinois taxes the same $30,000 as wages but not as a pension.
    pension = tax_2026("IL", pension=30_000)
    assert pension["state_income_tax"] == 0
    assert pension["federal_income_tax"] == pytest.approx(1_810, abs=1)
    assert tax_2026("IL", wages=30_000)["state_income_tax"] > 1_000


INCOMES = pytest.mark.parametrize(
    "income",
    [
        {"pension_annual": 30_000},
        {"pension_annual": 18_000, "spouse_pension": 12_000},
        {"spouse_pension": 30_000},
        {"annuity": 2_500},
        {"pension_annual": 12_000, "annuity": 1_500},
    ],
    ids=["primary", "both spouses", "spouse", "annuity", "pension and annuity"],
)


def plan(income, **overrides):
    income = dict(income)
    spouse = income.pop("spouse_pension", None)
    annuity = income.pop("annuity", None)
    if spouse is not None:
        income |= {"has_spouse": True, "spouse": SpouseInput(age=67)}
        income["spouse"].pension_annual = spouse
    if annuity is not None:
        income |= {
            "has_annuity": True,
            "annuity": AnnuityInput(monthly_payment=annuity, guarantee_years=20),
        }
    return {"current_age": 67, "max_age": 68, **income, **overrides}


@BOTH_MODES
@INCOMES
def test_the_simulation_pays_the_tax(monkeypatch, portfolio, income):
    # The $30,000 case above. Income exactly covers spending of $54,000, so
    # the portfolio pays the $1,810.
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    simulator = make_simulator(
        **plan(income, annual_spending=54_000, social_security_monthly=2_000),
        **portfolio,
    )
    result = simulator.run()
    assert result.total_taxes_median == pytest.approx(1_810, abs=1)
    assert closing_balances(result) == pytest.approx([98_190], abs=1)


def pension_tax(simulator, rate=0.10):
    """Tax only pension income, noting what each year's call was given."""
    seen = []

    def calculate(capital_gains_array, pension_income_array, **others):
        seen.append(pension_income_array)
        tax = pension_income_array * rate
        return {
            "total_tax": tax,
            "federal_income_tax": tax,
            "state_income_tax": np.zeros_like(tax),
        }

    simulator.tax_calc.calculate_batch_taxes = calculate
    return seen


@BOTH_MODES
@INCOMES
def test_income_left_after_spending_pays_it_first(portfolio, income):
    # $3,000 of tax. $28,000 of spending leaves $2,000 to pay it.
    simulator = make_simulator(**plan(income, annual_spending=28_000), **portfolio)
    pension_tax(simulator)
    result = simulator.run()
    assert result.total_taxes_median == pytest.approx(3_000)
    assert result.total_withdrawn_median == pytest.approx(1_000)
    assert closing_balances(result) == pytest.approx([99_000])


@BOTH_MODES
def test_tax_stops_with_each_income(monkeypatch, portfolio):
    """In year two the primary has died on paths 0-29, the spouse on 30-59 and
    both on 60-99. Each pension ends with its owner. The annuity's guarantee
    is income only while either is alive."""
    primary = np.ones((100, 3), dtype=bool)
    spouse = primary.copy()
    primary[:30, 1:] = primary[60:, 1:] = False
    spouse[30:, 1:] = False
    monkeypatch.setattr(
        "eggnest.simulation.generate_joint_alive_mask",
        lambda *args: (primary, spouse, primary | spouse),
    )
    income = {"pension_annual": 10_000, "spouse_pension": 5_000, "annuity": 100}
    simulator = make_simulator(
        **plan(
            income,
            max_age=69,
            annual_spending=1_000,
            include_mortality=True,
            filing_status="married_filing_jointly",
        ),
        **portfolio,
    )
    seen = pension_tax(simulator)
    simulator.run()
    np.testing.assert_allclose(seen[0], 16_200)
    np.testing.assert_allclose(seen[1][:30], 6_200)
    np.testing.assert_allclose(seen[1][30:60], 11_200)
    np.testing.assert_array_equal(seen[1][60:], 0)
    np.testing.assert_allclose(simulator._total_taxes[60:], 1_620)


def test_holdings_keep_withdrawals_and_pensions_apart():
    # At 73 the required withdrawal from $265,000 is $10,000. Only the pension
    # goes in the pension input, and its $500 of tax comes out as well.
    simulator = make_simulator(
        holdings=[
            Holding(account_type="traditional_ira", fund="vt", balance=265_000),
        ],
        current_age=73,
        max_age=74,
        annual_spending=10_000,
        pension_annual=5_000,
    )
    seen = pension_tax(simulator)
    assert simulator.run().total_withdrawn_median == pytest.approx(10_500)
    np.testing.assert_allclose(seen[0], 5_000)


def test_the_comparison_taxes_the_annuity_on_the_plans_side_only(monkeypatch):
    """$12,000 of annuity taxed 10%, with $20,000 of spending."""
    calls = []

    def calculate(self, capital_gains_array, pension_income_array, **others):
        calls.append(sorted(set(pension_income_array)))
        tax = pension_income_array * 0.10
        return {
            "total_tax": tax,
            "federal_income_tax": tax,
            "state_income_tax": np.zeros_like(tax),
        }

    monkeypatch.setattr(TaxCalculator, "calculate_batch_taxes", calculate)
    simulator = make_simulator(
        **plan({"annuity": 1_000}, annual_spending=20_000),
        return_model="normal",
        expected_return=0,
        return_volatility=0,
        dividend_yield=0,
    )
    params = simulator.params
    entered, without, net_withdrawn = run_with_and_without_annuity(params)
    assert calls == [[0, 12_000]]
    # The plan draws the $8,000 gap and the $1,200 of tax.
    assert entered.total_withdrawn_median == pytest.approx(9_200)
    assert entered.total_taxes_median == pytest.approx(1_200)
    assert without.total_taxes_median == 0
    np.testing.assert_allclose(net_withdrawn, 20_000)

    body = (
        TestClient(app)
        .post(
            "/compare-annuity",
            json={
                "simulation_input": params.model_dump(mode="json"),
                "annuity_monthly_payment": 1_000,
                "annuity_guarantee_years": 1,
            },
        )
        .json()
    )
    # The guaranteed total stays before tax, and the summary says so.
    assert body["annuity_total_guaranteed"] == 12_000
    assert body["simulation_result"]["total_taxes_median"] == pytest.approx(1_200)
    assert "guarantee total before tax" in body["comparison_summary"]


def test_the_state_comparison_taxes_the_pension():
    params = make_simulator(
        **plan(
            {"pension_annual": 60_000}, annual_spending=60_000, include_mortality=False
        )
    ).params
    response = TestClient(app).post(
        "/compare-states",
        json={
            "base_input": params.model_dump(mode="json") | {"state": "NC"},
            "compare_states": ["IL"],
        },
    )
    assert response.status_code == 200, response.text
    taxes = {
        row["state"]: row["total_taxes_median"] for row in response.json()["results"]
    }
    # Federal tax is the same, and only North Carolina taxes the pension.
    assert taxes["NC"] > taxes["IL"] + 1_500 > 1_500
