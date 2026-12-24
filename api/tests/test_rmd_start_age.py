"""The age at which required withdrawals start, by birth year (#63).

Every expected age is worked out from 26 USC 401(a)(9)(C)(v). Someone born in
1958 reaches 73 in 2031, before 2033, so they start at 73. Someone born in 1960
reaches 74 in 2034, after 2032, so they start at 75. Someone born in 1959
reaches 73 in 2032 and 74 in 2033, so both clauses cover them; proposed 26 CFR
1.401(a)(9)-2(b)(2)(v) (FR Doc. 2024-14543) says 73.
"""

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

import eggnest.models_us_drawdown as us_drawdown_models
from eggnest.core.us_retirement import _assumptions, _sources
from eggnest.drawdown_us import required_minimums
from eggnest.holdings import HoldingsTracker
from eggnest.models import Holding, SimulationInput, SpouseInput
from eggnest.models_us_drawdown import USDrawdownPerson
from eggnest.rmd import calculate_rmd, get_rmd_factor, rmd_start_age
from eggnest.simulation import MonteCarloSimulator

from .stand_in_taxes import no_tax

START_AGES = [(1951, 73), (1958, 73), (1959, 73), (1960, 75), (1961, 75)]


@pytest.mark.parametrize(("birth_year", "start"), START_AGES)
def test_start_age_by_birth_year(birth_year, start):
    assert rmd_start_age(birth_year) == start


def test_the_first_withdrawal_uses_the_divisor_for_the_start_age():
    # The Uniform Lifetime Table divides by 26.5 at 73, 25.5 at 74, 24.6 at 75.
    assert calculate_rmd(26_500, 73, birth_year=1959) == pytest.approx(1_000)
    assert calculate_rmd(26_500, 73, birth_year=1960) == 0
    assert calculate_rmd(25_500, 74, birth_year=1959) == pytest.approx(1_000)
    assert calculate_rmd(25_500, 74, birth_year=1960) == 0
    assert calculate_rmd(24_600, 75, birth_year=1960) == pytest.approx(1_000)


@given(
    birth_year=st.integers(1951, 2008),
    age=st.integers(18, 120),
    cents=st.integers(1, 1_000_000_000),
)
@example(birth_year=1959, age=72, cents=1)
@example(birth_year=1959, age=73, cents=1)
@example(birth_year=1960, age=74, cents=1)
@example(birth_year=1960, age=75, cents=1)
def test_nothing_is_required_before_the_start_age_and_something_always_is_after(
    birth_year, age, cents
):
    balance = cents / 100
    required = calculate_rmd(balance, age, birth_year)
    factor = get_rmd_factor(age, birth_year)
    # The statute's own terms: born early enough to be 73 before 2033, or not
    # (with 1959, which is both, going to 73).
    start = 73 if birth_year + 73 < 2033 else 75
    if age < start:
        assert required == factor == 0
    else:
        assert 0 < required < balance
        assert factor == pytest.approx(required / balance)
    tracker = HoldingsTracker(
        [Holding(account_type="traditional_ira", fund="vt", balance=balance)], 1, 1
    )
    drawn = tracker.withdraw(np.zeros(1), age, birth_year)["traditional_rmd"]
    np.testing.assert_allclose(drawn, required)


def simulate(monkeypatch, *, start_year, primary_dies_after=None, **inputs):
    """Run a flat, tax-free market and return each year's required share of the
    traditional balance, one array of paths per year."""
    monkeypatch.setattr("eggnest.simulation.START_YEAR", start_year)
    params = SimulationInput(
        **{
            "holdings": [
                Holding(account_type="traditional_ira", fund="vt", balance=1_000_000)
            ],
            "annual_spending": 1,
            "state": "TX",
            "n_simulations": 100,
            "random_seed": 1,
            "include_mortality": False,
            "inflation_rate": 0.0,
            **inputs,
        }
    )
    years = params.max_age - params.current_age
    if primary_dies_after is not None:
        # The primary dies on the first 60 paths of 100.
        primary = np.ones((100, years + 1), dtype=bool)
        primary[:60, primary_dies_after:] = False
        spouse = np.ones_like(primary)
        monkeypatch.setattr(
            "eggnest.simulation.generate_joint_alive_mask",
            lambda *args: (primary, spouse, spouse),
        )
    simulator = MonteCarloSimulator(params)
    for holding in simulator.tracker.holdings:
        holding.price_growth = np.zeros((100, years))
        holding.div_yields = np.zeros((100, years))
    simulator.tax_calc.calculate_batch_taxes = no_tax
    withdraw = simulator.tracker.withdraw
    shares = []

    def spy(amount, age, birth_year, alive=None, apply_rmd=True):
        opening = simulator.tracker.traditional_balance.copy()
        result = withdraw(amount, age, birth_year, alive=alive, apply_rmd=apply_rmd)
        if apply_rmd:
            shares.append(result["traditional_rmd"] / opening)
        return result

    simulator.tracker.withdraw = spy
    simulator.run()
    return shares


@pytest.mark.parametrize(
    ("age_in_2026", "expected"),
    [
        # Shares at 72, 73, 74 and 75, from divisors of 26.5, 25.5 and 24.6.
        pytest.param(68, [0, 1 / 26.5, 1 / 25.5, 1 / 24.6], id="born 1958"),
        pytest.param(67, [0, 1 / 26.5, 1 / 25.5, 1 / 24.6], id="born 1959"),
        pytest.param(66, [0, 0, 0, 1 / 24.6], id="born 1960"),
        pytest.param(65, [0, 0, 0, 1 / 24.6], id="born 1961"),
    ],
)
def test_simulator_takes_birth_year_as_start_year_minus_age(
    monkeypatch, age_in_2026, expected
):
    shares = simulate(monkeypatch, start_year=2026, current_age=age_in_2026, max_age=76)
    at_72 = 72 - age_in_2026
    np.testing.assert_allclose([share[0] for share in shares[at_72:]], expected)
    np.testing.assert_allclose(shares[:at_72], 0)


def test_the_same_age_in_a_later_run_starts_later(monkeypatch):
    # Aged 73 in 2032 is born 1959. Aged 73 in 2033 is born 1960.
    inputs = {"current_age": 73, "max_age": 76}
    before = simulate(monkeypatch, start_year=2032, **inputs)
    after = simulate(monkeypatch, start_year=2033, **inputs)
    np.testing.assert_allclose(
        [share[0] for share in before], [1 / 26.5, 1 / 25.5, 1 / 24.6]
    )
    np.testing.assert_allclose([share[0] for share in after], [0, 0, 1 / 24.6])


class TestCoupleEitherSideOf1960:
    """One spouse born in 1959 and one in 1960, in a run that starts in 2032."""

    COUPLE = {
        "start_year": 2032,
        "primary_dies_after": 1,
        "include_mortality": True,
        "filing_status": "married_filing_jointly",
        "has_spouse": True,
    }

    def test_survivor_born_in_1960_stops_until_75(self, monkeypatch):
        shares = simulate(
            monkeypatch,
            current_age=73,
            max_age=77,
            spouse=SpouseInput(age=72),
            **self.COUPLE,
        )
        # 2032: the primary is alive on every path, 73 and born in 1959.
        np.testing.assert_allclose(shares[0], 1 / 26.5)
        # 2033 and 2034: the survivor is 73, then 74, and starts at 75.
        np.testing.assert_allclose(shares[1][:60], 0)
        np.testing.assert_allclose(shares[2][:60], 0)
        np.testing.assert_allclose(shares[3][:60], 1 / 24.6)
        # Where the primary lives, their own withdrawals carry on: 74, 75, 76.
        for year, divisor in ((1, 25.5), (2, 24.6), (3, 23.7)):
            np.testing.assert_allclose(shares[year][60:], 1 / divisor)

    def test_survivor_born_in_1959_starts_at_73(self, monkeypatch):
        shares = simulate(
            monkeypatch,
            current_age=72,
            max_age=76,
            spouse=SpouseInput(age=73),
            **self.COUPLE,
        )
        # 2032: only the primary's age counts, and they are 72.
        np.testing.assert_allclose(shares[0], 0)
        # 2033 on: the survivor is 74, 75 and 76.
        for year, divisor in ((1, 25.5), (2, 24.6), (3, 23.7)):
            np.testing.assert_allclose(shares[year][:60], 1 / divisor)
        # Where the primary lives, they are 73 and 74, then start at 75.
        np.testing.assert_allclose(shares[1][60:], 0)
        np.testing.assert_allclose(shares[2][60:], 0)
        np.testing.assert_allclose(shares[3][60:], 1 / 24.6)


class TestStatedRule:
    @staticmethod
    def _rule(monkeypatch, **inputs):
        monkeypatch.setattr("eggnest.core.us_retirement.START_YEAR", 2026)
        params = SimulationInput(
            initial_capital=1, annual_spending=1, max_age=95, **inputs
        )
        return _assumptions(params)["account_rules"]["traditional_accounts"]

    def test_gives_each_persons_own_start_age(self, monkeypatch):
        rule = self._rule(
            monkeypatch, current_age=65, has_spouse=True, spouse=SpouseInput(age=67)
        )
        assert "the primary counts as born in 1961 and starts at 75" in rule
        assert "the spouse counts as born in 1959 and starts at 73" in rule

    def test_leaves_out_a_spouse_who_isnt_simulated(self, monkeypatch):
        rule = self._rule(monkeypatch, current_age=68, spouse=SpouseInput(age=60))
        assert "born in 1958 and starts at 73" in rule
        assert "the spouse counts" not in rule

    def test_gives_no_age_to_someone_past_it(self, monkeypatch):
        # Born in 1946 and 1950. Earlier law set their ages, not 73.
        rule = self._rule(
            monkeypatch, current_age=80, has_spouse=True, spouse=SpouseInput(age=76)
        )
        assert "the primary counts as born in 1946 and has already started" in rule
        assert "the spouse counts as born in 1950 and has already started" in rule
        assert "73 for people born from 1951 through 1959" in rule
        assert "born before 1960" not in rule

    def test_sources_say_1959_rests_on_a_proposed_rule(self):
        notes = {source.name: source.notes for source in _sources()}
        assert "26 USC 401(a)(9)(C)(v)" in notes
        (proposed,) = [name for name in notes if name.startswith("Proposed")]
        assert "1959" in notes[proposed] and "isn't final" in notes[proposed]


class TestOneYearDrawdownCalculator:
    """It covers 2026, when 73 is right for everyone it reaches."""

    @staticmethod
    def _inputs(birth_year, tax_year):
        # model_construct skips the 2026-only checks, as a later release might.
        person = USDrawdownPerson.model_construct(
            birth_year=birth_year, traditional_balance=246_000.0
        )
        return us_drawdown_models.USDrawdownYearInput.model_construct(
            you=person, spouse=None, tax_year=tax_year, draw_source="traditional"
        )

    def test_73_is_right_for_everyone_who_owes_a_minimum_in_2026(self):
        field = USDrawdownPerson.model_fields["birth_year"]
        oldest, youngest = (
            next(getattr(m, key) for m in field.metadata if hasattr(m, key))
            for key in ("ge", "le")
        )
        for birth_year in range(oldest, youngest + 1):
            owes = bool(required_minimums(self._inputs(birth_year, 2026)))
            assert owes == (2026 - birth_year >= 73), birth_year

    @pytest.mark.parametrize(
        ("tax_year", "birth_year", "amount", "first_year"),
        [
            # 73 in 2026: 246,000 / 26.5.
            (2026, 1953, 9_283.02, True),
            # 74 in 2033, born 1959: 246,000 / 25.5.
            (2033, 1959, 9_647.06, False),
            # 74 in 2034, born 1960: nothing until 75.
            (2034, 1960, None, None),
            (2035, 1960, 10_000.00, True),
        ],
    )
    def test_a_later_tax_year_would_use_the_right_age(
        self, monkeypatch, tax_year, birth_year, amount, first_year
    ):
        monkeypatch.setattr(us_drawdown_models, "SUPPORTED_TAX_YEAR", tax_year)
        found = required_minimums(self._inputs(birth_year, tax_year))
        if amount is None:
            assert found == []
        else:
            assert [(m.amount, m.first_year) for m in found] == [(amount, first_year)]
