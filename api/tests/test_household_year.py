"""What the simulator tells PolicyEngine-US about each household (#72).

Dollar figures are for 2026. Federal ones are worked out beside each case from
the single and joint brackets (10% to $12,400 and $24,800, 12% to $50,400 and
$100,800, then 22%), the standard deduction ($16,100 or $32,200, plus $2,050 or
$1,650 for each person of 65 or over), and the $6,000 deduction for each person
of 65 or over, which falls by 6% of income over $75,000 for one person. State
figures come from issue #72, which worked them out outside this code.
"""

import numpy as np
import pytest
from policyengine_us import Simulation
from pydantic import ValidationError

from eggnest.constants import STATE_FIPS
from eggnest.household_year import INCOME_INPUTS, HouseholdYear
from eggnest.models import AnnuityInput, Holding, SimulationInput, SpouseInput
from eggnest.returns import generate_blended_returns
from eggnest.simulation import MonteCarloSimulator
from eggnest.tax import GROUPS, TaxCalculator
from eggnest.us_year_engine import tax_benefit_system

from .households import household, taxes
from .stand_in_taxes import bill, flat_tax, no_tax


def tax_2026(state, *ages, **facts):
    return taxes(TaxCalculator(state), *ages, **facts)


# --- What each kind of income is taxed as ---


@pytest.mark.parametrize(
    ("state", "as_wages", "as_withdrawal"),
    [
        ("IL", 2_776, 0),
        ("GA", 1_996, 0),
        ("PA", 1_842, 0),
        ("NJ", 1_644, 0),
        # From 65, Iowa deducts the Medicare Part B premium of 12 x $202.90, so
        # $92 less than the $1,302 in #72, from before PolicyEngine-US knew that.
        ("IA", 1_210, 0),
        ("NY", 2_643, 1_563),
    ],
)
def test_an_ira_withdrawal_is_not_wages(state, as_wages, as_withdrawal):
    withdrawal = tax_2026(state, 68, ira_withdrawals=[60_000])
    wages = tax_2026(state, 68, wages=[60_000])
    assert withdrawal["state_income_tax"] == pytest.approx(as_withdrawal, abs=1)
    assert wages["state_income_tax"] == pytest.approx(as_wages, abs=1)
    # $60,000 - $18,150 - $6,000 = $35,850: $1,240 + 12% of $23,450.
    for paid in (withdrawal, wages):
        assert paid["federal_income_tax"] == pytest.approx(4_054, abs=1)
    # Only wages carry payroll tax: 7.65%, and more where a state adds its own.
    assert withdrawal["payroll_tax"] == 0
    assert wages["payroll_tax"] >= 4_590


def test_a_withdrawal_earns_no_credit_for_work():
    withdrawal = tax_2026("CA", 62, ira_withdrawals=[12_000])
    wages = tax_2026("CA", 62, wages=[12_000])
    income_taxes = ("federal_income_tax", "state_income_tax")
    assert [withdrawal[name] for name in income_taxes] == [0, 0]
    assert -sum(wages[name] for name in income_taxes) == pytest.approx(776, abs=1)


@pytest.mark.parametrize(
    ("state", "ira", "workplace"),
    [
        # New York's $20,000 exclusion covers an IRA withdrawal. It covers one
        # from an employer's plan only in a series, which nobody is asked.
        ("NY", 1_563, 2_643),
        # Maryland's covers a workplace plan and not an IRA.
        ("MD", 1_436.50, 0),
    ],
)
def test_states_that_tell_an_ira_from_a_workplace_plan(state, ira, workplace):
    from_ira = tax_2026(state, 68, ira_withdrawals=[60_000])
    from_plan = tax_2026(state, 68, workplace_withdrawals=[60_000])
    assert from_ira["state_income_tax"] == pytest.approx(ira, abs=1)
    assert from_plan["state_income_tax"] == pytest.approx(workplace, abs=1)


def test_new_york_takes_its_changed_rules_only_when_they_matter(monkeypatch):
    built = []
    monkeypatch.setattr(
        "eggnest.tax.tax_benefit_system", lambda *args: built.append(args)
    )
    new_york, maryland = TaxCalculator("NY"), TaxCalculator("MD")
    plan_withdrawal = household(68, workplace_withdrawals=[1])
    new_york._rules(household(68, ira_withdrawals=[60_000], pension=[1]))
    maryland._rules(plan_withdrawal)
    assert built == []
    new_york._rules(plan_withdrawal)
    assert len(built) == 1


@pytest.mark.parametrize(
    ("kind", "federal"),
    [
        # $90,000 of income cuts the $6,000 by $900. $66,750 is taxable. As
        # ordinary income: $1,240 + $4,560 + 22% of $16,350.
        ("ordinary_dividends", 9_397),
        # The wages leave $36,750: $1,240 + 12% of $24,350 = $4,162. The
        # dividends fill the 0% band to $49,450, and 15% of $17,300 is $2,595.
        ("qualified_dividends", 6_757),
    ],
)
def test_only_qualified_dividends_get_the_lower_rates(kind, federal):
    paid = tax_2026("TX", 68, wages=[60_000], **{kind: [30_000]})
    assert paid["federal_income_tax"] == pytest.approx(federal, abs=1)


def test_payroll_tax_on_wages():
    # $83,900 is taxable: $1,240 + $4,560 + 22% of $33,500. And 7.65% of wages.
    paid = tax_2026("TX", 50, wages=[100_000])
    assert paid["federal_income_tax"] == pytest.approx(13_170, abs=1)
    assert paid["payroll_tax"] == pytest.approx(7_650, abs=1)
    assert paid["total_tax"] == pytest.approx(20_820, abs=1)


def test_each_earner_has_their_own_social_security_limit():
    # 7.65% of $300,000, and 0.9% of the $50,000 over $250,000.
    paid = tax_2026("TX", 50, 50, wages=[150_000, 150_000])
    assert paid["payroll_tax"] == pytest.approx(23_400, abs=1)
    # One person with both wages: 6.2% of $184,500, 1.45% of $300,000, and 0.9%
    # of $100,000.
    alone = tax_2026("TX", 50, wages=[300_000])
    assert alone["payroll_tax"] == pytest.approx(16_689, abs=1)


def test_state_payroll_tax_counts():
    # California takes 1.3% for disability insurance in 2026.
    federal = tax_2026("TX", 50, wages=[100_000])["payroll_tax"]
    california = tax_2026("CA", 50, wages=[100_000])["payroll_tax"]
    assert california - federal == pytest.approx(1_300, abs=1)


# --- Who files, and how ---


def test_a_couple_is_two_people():
    # $80,000 - $32,200 - 2 x $1,650 - 2 x $6,000 = $32,500: $2,480 + $924.
    paid = tax_2026("NY", 68, 68, pension=[40_000, 40_000])
    assert paid["federal_income_tax"] == pytest.approx(3_404, abs=1)
    assert paid["state_income_tax"] == pytest.approx(971, abs=1)


def test_a_survivor_files_as_single():
    # $80,000 - $18,150 - $5,700 = $56,150: $1,240 + $4,560 + 22% of $5,750.
    paid = tax_2026("TX", 75, ira_withdrawals=[80_000])
    assert paid["federal_income_tax"] == pytest.approx(7_065, abs=1)


def test_the_filing_status_follows_who_is_alive():
    couple = household(70, 68, pension=[1, 1])
    alive = np.array([[True, True], [True, False], [False, True]])
    three = HouseholdYear.join([couple] * 3)
    three = HouseholdYear(
        year=2026,
        alone_files_as="single",
        alive=alive,
        **{
            name: getattr(three, name) * (alive if name in INCOME_INPUTS else 1)
            for name in three.columns()
            if name != "alive"
        },
    )
    assert list(three.filing_status) == ["JOINT", "SINGLE", "SINGLE"]
    head = household(70, alone_files_as="head_of_household")
    assert list(head.filing_status) == ["HEAD_OF_HOUSEHOLD"]


def test_the_dead_have_no_income():
    couple = household(70, 68, pension=[0, 5])
    facts = {name: getattr(couple, name) for name in couple.columns()}
    facts["alive"] = np.array([[True, False]])
    with pytest.raises(ValueError, match="pension went to someone who isn't alive"):
        HouseholdYear(year=2026, alone_files_as="single", **facts)


def test_a_path_where_everyone_has_died_pays_nothing():
    both = HouseholdYear.join(
        [household(50, wages=[100_000]), household(70, wages=[0])]
    )
    facts = {name: getattr(both, name) for name in both.columns()}
    facts["alive"] = np.array([[True], [False]])
    # New Mexico pays a credit to someone of 70 with no income.
    paid = TaxCalculator("NM").calculate_batch_taxes(
        HouseholdYear(year=2026, alone_files_as="single", **facts)
    )
    assert all(values[0] > 0 and values[1] == 0 for values in paid.values())
    assert tax_2026("NM", 70)["state_income_tax"] < 0


# --- One list per variable gives what one household at a time gives ---

VARIABLES = {
    "federal_income_tax": "income_tax",
    "state_income_tax": "state_income_tax",
    "payroll_tax": "employee_payroll_tax",
}
MIXED = [
    ((68,), {"ira_withdrawals": [60_000]}),
    ((70, 66), {"pension": [30_000, 12_000], "social_security": [24_000, 9_000]}),
    ((30, 28), {"wages": [9_000, 7_000]}),
    ((66,), {"social_security": [9_000], "long_term_gains": [40_000]}),
    ((80, 60), {"workplace_withdrawals": [45_000, 0], "wages": [0, 210_000]}),
    ((75,), {"qualified_dividends": [20_000], "ordinary_dividends": [9_000]}),
    ((62,), {}),
]


def alone_in_policyengine(state, ages, income, year=2026, status=None):
    """The taxes of one household in a PolicyEngine-US run of its own, written
    out person by person as its own examples are."""
    people = {
        f"person {i}": {
            "age": {year: age},
            **{
                INCOME_INPUTS[kind]: {year: amounts[i]}
                for kind, amounts in income.items()
            },
        }
        for i, age in enumerate(ages)
    }
    members = list(people)
    status = status or ("JOINT" if len(ages) == 2 else "SINGLE")
    # The drawdown calculator's rules leave workplace plans out of New York's
    # exclusion. Its other change is to benefits.
    sim = Simulation(
        tax_benefit_system=tax_benefit_system(2026) if state == "NY" else None,
        situation={
            "people": people,
            "households": {
                "h": {"members": members, "state_fips": {year: STATE_FIPS[state]}}
            },
            "tax_units": {"t": {"members": members, "filing_status": {year: status}}},
            "families": {"f": {"members": members}},
            "spm_units": {"s": {"members": members}},
            "marital_units": {"m": {"members": members}},
        },
    )
    return {
        name: float(sim.calculate(variable, year)[0])
        for name, variable in VARIABLES.items()
    }


def mixed_households():
    """Couples and single people as paths of one plan for a couple."""
    paths = []
    for ages, income in MIXED:
        spare = 2 - len(ages)
        one = household(
            *ages,
            *[0] * spare,
            **{kind: [*amounts, *[0] * spare] for kind, amounts in income.items()},
        )
        facts = {name: getattr(one, name) for name in one.columns()}
        facts["alive"] = np.array([[True, spare == 0]])
        paths.append(HouseholdYear(year=2026, alone_files_as="single", **facts))
    return HouseholdYear.join(paths)


@pytest.mark.parametrize("state", ["CA", "NY", "MD"])
def test_together_or_one_at_a_time(state):
    together = TaxCalculator(state).calculate_batch_taxes(mixed_households())
    for path, (ages, income) in enumerate(MIXED):
        for name, alone in alone_in_policyengine(state, ages, income).items():
            assert together[name][path] == alone, (ages, name)


def test_each_household_has_groups_of_its_own():
    sim = TaxCalculator("CA").simulation(mixed_households())
    owners = [path for path, (ages, _) in enumerate(MIXED) for _ in ages]
    for group in GROUPS:
        population = sim.populations[group]
        assert population.count == len(MIXED)
        np.testing.assert_array_equal(population.members_entity_id, owners)
        assert list(population.nb_persons()) == [len(ages) for ages, _ in MIXED]
    assert list(sim.calculate("is_tax_unit_head", 2026)) == [
        i == 0 for ages, _ in MIXED for i in range(len(ages))
    ]
    np.testing.assert_array_equal(
        sim.calculate("is_tax_unit_spouse", 2026),
        ~sim.calculate("is_tax_unit_head", 2026),
    )


def test_a_repeated_household_goes_in_once(monkeypatch):
    calculator = TaxCalculator("TX")
    evaluate, sent = calculator._evaluate, []
    monkeypatch.setattr(
        calculator, "_evaluate", lambda h: sent.append(len(h.alive)) or evaluate(h)
    )
    rich, poor = household(50, wages=[100_000]), household(50, wages=[20_000])
    paid = calculator.calculate_batch_taxes(
        HouseholdYear.join([rich, poor, rich, rich, poor])
    )
    assert sent == [2]
    assert paid["payroll_tax"] == pytest.approx([7_650, 1_530, 7_650, 7_650, 1_530])


# --- What the simulator puts in ---


def plan(**overrides) -> MonteCarloSimulator:
    return MonteCarloSimulator(
        SimulationInput(
            **{
                "annual_spending": 50_000,
                "current_age": 70,
                "max_age": 74,
                "state": "TX",
                "n_simulations": 100,
                "random_seed": 3,
                "inflation_rate": 0.0,
                "include_mortality": False,
                **({} if "holdings" in overrides else {"initial_capital": 500_000}),
                **overrides,
            }
        )
    )


def watch(simulator, tax=no_tax) -> list[HouseholdYear]:
    """Run with a stand-in tax, and return each year's households."""
    seen = []

    def calculate(households):
        seen.append(households)
        return tax(households)

    simulator.tax_calc.calculate_batch_taxes = calculate
    simulator.run()
    return seen


COUPLE = {
    "current_age": 70,
    "max_age": 74,
    "include_mortality": True,
    "filing_status": "married_filing_jointly",
    "has_spouse": True,
    "social_security_monthly": 2_000,
    "pension_annual": 30_000,
    "employment_income": 20_000,
    "employment_growth_rate": 0,
    "retirement_age": 72,
    "spouse": SpouseInput(
        age=66,
        social_security_monthly=1_000,
        social_security_start_age=68,
        pension_annual=10_000,
        employment_income=50_000,
        employment_growth_rate=0,
        retirement_age=69,
    ),
    "has_annuity": True,
    "annuity": AnnuityInput(
        monthly_payment=100, annuity_type="fixed_period", guarantee_years=10
    ),
    "holdings": [
        Holding(account_type="traditional_ira", fund="vt", balance=1_000_000),
    ],
    "annual_spending": 200_000,
}


def couple_through_a_death(monkeypatch, who_dies):
    """Someone reaches the starts of years one and two and dies during year
    two, so they are first marked dead in year three."""
    masks = {name: np.ones((100, 5), dtype=bool) for name in ("primary", "spouse")}
    masks[who_dies][:, 2:] = False
    monkeypatch.setattr(
        "eggnest.simulation.generate_joint_alive_mask",
        lambda *args: (*masks.values(), masks["primary"] | masks["spouse"]),
    )
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    simulator = plan(**COUPLE)
    return simulator, watch(simulator)


def paid_to(year: HouseholdYear, kind: str) -> list[float]:
    """The primary's and the spouse's amounts, the same on every path."""
    amounts = getattr(year, kind)
    assert (amounts == amounts[0]).all()
    return amounts[0].tolist()


def test_the_primary_dies_first(monkeypatch):
    _, years = couple_through_a_death(monkeypatch, "primary")
    # Year two is the year of the death: a joint return with two full incomes.
    # The survivor files as single from year three, when the primary's income
    # has stopped, and holds the accounts and the annuity.
    assert [y.filing_status[0] for y in years] == ["JOINT"] * 2 + ["SINGLE"] * 2
    assert [y.year for y in years] == [2026, 2027, 2028, 2029]
    assert [y.age[0].tolist() for y in years] == [
        [70, 66],
        [71, 67],
        [72, 68],
        [73, 69],
    ]
    assert [paid_to(y, "wages") for y in years] == [
        [20_000, 50_000],
        [20_000, 50_000],
        [0, 50_000],
        [0, 0],
    ]
    # $1,200 of annuity goes to whoever holds the accounts.
    assert [paid_to(y, "pension") for y in years] == [
        [31_200, 10_000],
        [31_200, 10_000],
        [0, 11_200],
        [0, 11_200],
    ]
    # The spouse claims at 68. The survivor's benefit is the larger one.
    assert [paid_to(y, "social_security") for y in years] == [
        [24_000, 0],
        [24_000, 0],
        [0, 24_000],
        [0, 24_000],
    ]
    # Spending of $200,000 less that income.
    assert [paid_to(y, "ira_withdrawals") for y in years] == [
        pytest.approx([64_800, 0]),
        pytest.approx([64_800, 0]),
        pytest.approx([0, 114_800]),
        pytest.approx([0, 164_800]),
    ]


def test_the_spouse_dies_first(monkeypatch):
    _, years = couple_through_a_death(monkeypatch, "spouse")
    assert [y.filing_status[0] for y in years] == ["JOINT"] * 2 + ["SINGLE"] * 2
    assert [paid_to(y, "wages") for y in years] == [
        [20_000, 50_000],
        [20_000, 50_000],
        [0, 0],
        [0, 0],
    ]
    assert [paid_to(y, "pension") for y in years] == [
        [31_200, 10_000],
        [31_200, 10_000],
        [31_200, 0],
        [31_200, 0],
    ]
    assert [paid_to(y, "social_security") for y in years] == [[24_000, 0]] * 4
    assert [paid_to(y, "ira_withdrawals") for y in years] == [
        pytest.approx([64_800, 0]),
        pytest.approx([64_800, 0]),
        pytest.approx([144_800, 0]),
        pytest.approx([144_800, 0]),
    ]


@pytest.mark.parametrize(
    ("who_dies", "ages", "pensions"),
    [
        ("primary", [(75, 73), (76, 74), (75,), (76,)], [[50, 30]] * 2 + [[30]] * 2),
        ("spouse", [(75, 73), (76, 74), (77,), (78,)], [[50, 30]] * 2 + [[50]] * 2),
    ],
)
def test_the_tax_through_a_death_year_by_year(monkeypatch, who_dies, ages, pensions):
    """With PolicyEngine-US's own taxes, against a run for each year's return."""
    masks = {name: np.ones((100, 5), dtype=bool) for name in ("primary", "spouse")}
    masks[who_dies][:, 2:] = False
    monkeypatch.setattr(
        "eggnest.simulation.generate_joint_alive_mask",
        lambda *args: (*masks.values(), masks["primary"] | masks["spouse"]),
    )
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    simulator = plan(
        initial_capital=0,
        annual_spending=20_000,
        current_age=75,
        max_age=79,
        include_mortality=True,
        filing_status="married_filing_jointly",
        has_spouse=True,
        pension_annual=50_000,
        spouse=SpouseInput(age=73, pension_annual=30_000),
    )
    result = simulator.run()
    for row, people, amounts, year in zip(
        result.year_breakdown, ages, pensions, range(2026, 2030), strict=True
    ):
        income = {"pension": [amount * 1_000 for amount in amounts]}
        alone = alone_in_policyengine("TX", people, income, year=year)
        assert row.federal_tax == alone["federal_income_tax"], year
        assert row.total_tax == pytest.approx(sum(alone.values()))
    # Year one is the $32,500 of taxable income in the couple's case above.
    assert result.year_breakdown[0].total_tax == pytest.approx(3_404, abs=1)


HALF_AND_HALF = [
    Holding(account_type="traditional_ira", fund="vt", balance=300_000),
    Holding(account_type="traditional_401k", fund="vt", balance=100_000),
]


@pytest.mark.parametrize("strategy", ["traditional_first", "pro_rata"])
def test_withdrawals_split_by_what_each_account_holds(strategy):
    simulator = plan(
        holdings=HALF_AND_HALF,
        withdrawal_strategy=strategy,
        annual_spending=20_000,
        max_age=71,
    )
    (year,) = watch(simulator)
    assert paid_to(year, "ira_withdrawals") == [pytest.approx(15_000)]
    assert paid_to(year, "workplace_withdrawals") == [pytest.approx(5_000)]
    assert paid_to(year, "wages") == [0]


def test_required_withdrawals_split_too(monkeypatch):
    # At 75 the table divides by 24.6. Spending needs almost none of it.
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    simulator = plan(
        holdings=HALF_AND_HALF, annual_spending=1, current_age=75, max_age=76
    )
    (year,) = watch(simulator)
    assert paid_to(year, "ira_withdrawals") == [pytest.approx(300_000 / 24.6)]
    assert paid_to(year, "workplace_withdrawals") == [pytest.approx(100_000 / 24.6)]


def test_bond_funds_pay_ordinary_dividends():
    simulator = plan(
        holdings=[
            Holding(account_type="taxable", fund=fund, balance=balance)
            for fund, balance in (
                ("vt", 100_000),
                ("sp500", 10_000),
                ("bnd", 20_000),
                ("treasury", 1_000),
            )
        ],
        max_age=71,
    )
    for holding in simulator.tracker.holdings:
        holding.div_yields = np.full((100, 1), 0.02)
    (year,) = watch(simulator)
    assert paid_to(year, "qualified_dividends") == [pytest.approx(2_200)]
    assert paid_to(year, "ordinary_dividends") == [pytest.approx(420)]


def test_a_single_figure_splits_its_dividends_by_its_stock_share():
    # 60% stocks and 40% bonds, both paying 2% of $500,000.
    simulator = plan(
        return_model="normal", dividend_yield=0.02, stock_allocation=0.6, max_age=71
    )
    (year,) = watch(simulator)
    assert paid_to(year, "qualified_dividends") == [pytest.approx(6_000)]
    assert paid_to(year, "ordinary_dividends") == [pytest.approx(4_000)]


def test_spare_income_pays_payroll_tax_first():
    # $60,000 of wages and $50,000 of spending leave $10,000. Tax is $6,000 of
    # income tax and $4,590 of payroll tax, so the portfolio pays $590.
    simulator = plan(
        return_model="normal",
        expected_return=0,
        return_volatility=0,
        dividend_yield=0,
        stock_allocation=1,
        employment_income=60_000,
        retirement_age=80,
        max_age=71,
    )
    watch(simulator, lambda h: flat_tax(h, ordinary=0.10, payroll=0.0765))
    row = simulator.run().year_breakdown[0]
    assert row.federal_tax == pytest.approx(6_000)
    assert row.payroll_tax == pytest.approx(4_590)
    assert row.total_tax == pytest.approx(10_590)
    assert row.withdrawal == pytest.approx(590)
    assert row.portfolio_end == pytest.approx(499_410)
    assert row.net_income == pytest.approx(50_000)
    assert row.effective_tax_rate == pytest.approx(10_590 / 60_590)


def test_credits_offset_payroll_tax_but_are_never_paid_out():
    """At 62 in Texas, $12,000 of wages earns a federal credit of $577 and
    carries $918 of payroll tax."""
    wages = {"employment_income": 12_000, "retirement_age": 80}
    simulator = plan(
        initial_capital=0, annual_spending=1, current_age=62, max_age=63, **wages
    )
    row = simulator.run().year_breakdown[0]
    assert row.federal_tax == pytest.approx(-577, abs=2)
    assert row.payroll_tax == pytest.approx(918, abs=1)
    assert row.total_tax == pytest.approx(row.federal_tax + row.payroll_tax, abs=0.01)


@pytest.mark.parametrize("saved_in", ["one figure", "holdings"])
@pytest.mark.parametrize(
    ("payroll", "expected"),
    [
        # $494 + $192 of credits less $1,071 of payroll tax leaves $385 to pay.
        (1_071, (-494, -192, 1_071, 385)),
        # Less $600, the credits are $86 larger. Nothing is paid out.
        (600, (0, 0, 0, 0)),
    ],
)
def test_the_tax_lines_add_up_to_the_total(saved_in, payroll, expected):
    savings = (
        {"initial_capital": 20_000}
        if saved_in == "one figure"
        else {"holdings": [Holding(account_type="taxable", fund="vt", balance=20_000)]}
    )
    simulator = plan(employment_income=14_000, retirement_age=80, **savings)
    watch(simulator, lambda h: bill(np.full(len(h.alive), -494.0), -192, payroll))
    for row in simulator.run().year_breakdown:
        lines = (row.federal_tax, row.state_tax, row.payroll_tax, row.total_tax)
        assert lines == pytest.approx(expected)


def test_the_dead_have_no_tax_lines():
    """New Mexico pays a rebate to someone with no income (#72). At 85 to 94
    with $5,000 invested, most rows are of households that have died."""
    simulator = MonteCarloSimulator(
        SimulationInput(
            initial_capital=5_000,
            annual_spending=60_000,
            state="NM",
            current_age=65,
            max_age=95,
            n_simulations=200,
            random_seed=42,
        )
    )
    for row in simulator.run().year_breakdown[-10:]:
        assert (row.federal_tax, row.state_tax, row.total_tax) == (0, 0, 0)


# --- What must not change ---


@pytest.mark.parametrize(
    ("method", "price", "income"),
    [
        ("bootstrap", 44.1187, 24.67178),
        ("block_bootstrap", 35.25316, 24.80266),
        ("historical", 35.30912, 24.83932),
        ("normal", 52.871494191953744, 24.737647058823534),
    ],
)
def test_seeded_returns_are_the_same_as_before(method, price, income):
    # The sums came from 6c179ec, before stocks' and bonds' yields came apart.
    growth, stocks, bonds = generate_blended_returns(
        50, 20, 0.6, method=method, rng=np.random.default_rng(9)
    )
    assert growth.sum() == pytest.approx(price, rel=1e-12)
    assert (stocks + bonds).sum() == pytest.approx(income, rel=1e-12)


@pytest.mark.parametrize(
    ("inputs", "mean_final", "failure_years"),
    [
        ({"return_model": "bootstrap"}, 683_395.7853705644, 4_175),
        ({"return_model": "block_bootstrap"}, 599_536.8877748391, 4_200),
        ({"return_model": "historical"}, 543_450.2446579025, 4_200),
        ({"return_model": "normal"}, 677_262.827638474, 4_199),
        (
            {
                "holdings": [
                    Holding(account_type="traditional_ira", fund="vt", balance=300_000),
                    # The IRA's own fund, where its surplus goes now and then.
                    Holding(account_type="taxable", fund="vt", balance=100_000),
                    Holding(account_type="roth_ira", fund="sp500", balance=50_000),
                ]
            },
            1_696_064.5662502656,
            4_194,
        ),
    ],
    ids=["bootstrap", "block_bootstrap", "historical", "normal", "holdings"],
)
def test_seeded_markets_and_deaths_are_the_same_as_before(
    inputs, mean_final, failure_years
):
    """A couple with no tax, so only markets and deaths decide. The figures came
    from 6c179ec."""
    simulator = MonteCarloSimulator(
        SimulationInput(
            **{"initial_capital": 400_000, **inputs},
            annual_spending=30_000,
            current_age=70,
            max_age=90,
            state="TX",
            n_simulations=200,
            random_seed=5,
            stock_allocation=0.6,
            filing_status="married_filing_jointly",
            has_spouse=True,
            spouse=SpouseInput(age=66, social_security_monthly=900),
            pension_annual=9_000,
        )
    )
    watch(simulator)
    assert simulator._final_values.mean() == pytest.approx(mean_final, rel=1e-9)
    assert simulator._failure_year.sum() == failure_years


@pytest.mark.parametrize(
    ("state", "spending", "success"),
    [("CA", 24_000, 1), ("NM", 30_000, 0)],
)
def test_a_plan_with_only_social_security_is_the_same_as_before(
    monkeypatch, state, spending, success
):
    # Every figure came from 6c179ec, but for New Mexico's state tax. It showed
    # a low-income credit as tax below zero beside a total of $0.
    monkeypatch.setattr("eggnest.simulation.START_YEAR", 2026)
    result = plan(
        initial_capital=0,
        annual_spending=spending,
        current_age=67,
        max_age=90,
        state=state,
        n_simulations=200,
        random_seed=5,
        social_security_monthly=2_000,
        include_mortality=True,
        inflation_rate=0.025,
    ).run()
    assert result.success_rate == success
    assert result.total_taxes_median == result.median_final_value == 0
    rows = result.year_breakdown[::6]
    assert {row.state_tax for row in result.year_breakdown} == {0}
    assert [row.net_income for row in rows] == pytest.approx(
        [24_000, 27_832.64, 32_277.33, 37_431.81], abs=0.01
    )
    assert {row.payroll_tax for row in result.year_breakdown} == {0}


# --- Filing statuses that don't fit the household ---


def entered(**overrides):
    return SimulationInput(
        initial_capital=1, annual_spending=1, current_age=65, **overrides
    )


def test_someone_with_a_spouse_files_jointly():
    spouse = {"has_spouse": True, "spouse": SpouseInput(age=60)}
    assert entered(**spouse).filing_status == "married_filing_jointly"
    single = entered(filing_status="single", **spouse)
    assert single.filing_status == "married_filing_jointly"
    assert single.model_dump()["filing_status"] == "married_filing_jointly"


def test_a_spouse_and_head_of_household_is_refused():
    with pytest.raises(ValidationError, match="can't file as head of household"):
        entered(
            filing_status="head_of_household",
            has_spouse=True,
            spouse=SpouseInput(age=60),
        )


@pytest.mark.parametrize("details", [{}, {"spouse": SpouseInput(age=60)}])
def test_filing_jointly_without_a_spouse_is_refused(details):
    with pytest.raises(ValidationError, match="Filing jointly needs a spouse"):
        entered(filing_status="married_filing_jointly", **details)


def test_a_head_of_household_without_a_spouse_stays_one():
    simulator = plan(filing_status="head_of_household", max_age=71)
    (year,) = watch(simulator)
    assert set(year.filing_status) == {"HEAD_OF_HOUSEHOLD"}
