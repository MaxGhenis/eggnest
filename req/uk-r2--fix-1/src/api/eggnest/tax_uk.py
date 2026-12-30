"""UK tax integration via policyengine-uk-compiled (Rust).

Single batched call per simulation year: all N Monte Carlo paths become N
separate households in one Simulation.run_microdata() call. The Rust engine
handles ~0.1ms per household, so a 10k-path year completes in ~1s.

The simulator needs the direct personal tax on the income it models (income
tax plus employee National Insurance), so this module reads person-level
results rather than household ``baseline_net_income`` / ``baseline_total_tax``.
Those household totals add modeled benefits (Universal Credit, Pension Credit,
Housing Benefit) computed without the person's ISA/SIPP/GIA capital, plus
consumption taxes such as VAT, neither of which is a cost or proceed of
drawing income.

The engine sets the Personal Allowance against non-savings income, then
savings, then dividends, whatever tax that gives. ITA 2007 s.25(2) deducts it
where it saves most, so this module takes the allowance off first (see
``split_allowance``). The engine then charges the non-savings income left, with
no allowance of its own, and employee NI. After the freeze we apply its
non-savings rates to each path's rounded bands. This module charges the savings and
dividends left, at the engine's rates and limits, because the engine departs
from the Act there too: it takes the dividend nil rate off the top slice of
dividends (s.13A: the first), and sizes the savings allowance without counting
savings or dividends in a higher band (s.12B(8)). Two orders that cost the same
in law then cost different amounts, so tax would jump as income rose.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from policyengine_uk_compiled import Parameters, Simulation
from policyengine_uk_compiled.engine import (
    BENUNIT_DEFAULTS,
    HOUSEHOLD_DEFAULTS,
    PERSON_DEFAULTS,
)
from policyengine_uk_compiled.models import (
    IncomeTaxParams,
    LabourSupplyParams,
    NationalInsuranceParams,
    StatePensionParams,
)

# PE-UK-rust ships parameters through 2029/30, and later years use that year's.
# From 2026/27 the limits come from _TAX_YEARS_PATH instead, because the engine's
# are out of date.
LATEST_PARAMETER_YEAR = 2029
_TAX_YEARS_PATH = Path(__file__).parent / "data" / "uk_tax_years.yaml"

# 2030/31, the last tax year for which the law sets the Personal Allowance and the
# basic rate limit (Finance Act 2021 s.5, as amended by Finance Act 2026 s.10), and
# policy the National Insurance limits (Budget 2025). See ``_later_limits``.
LAST_SET_LIMITS_YEAR = 2030


def tax_year(start: date) -> int:
    """Tax year containing the first day of a simulated period."""
    return start.year - int((start.month, start.day) < (4, 6))


# policyengine-uk-compiled ignores the ``state_pension`` input column and
# imputes a full new State Pension for everyone over its State Pension age
# (0.20.0: £12,522 in 2026 at age 66+). The simulator's State Pension amount
# and start age are user inputs, so we zero the engine's imputation with this
# overlay, read the overlay's (``reform_``) person results, and pass the
# user's State Pension through the pension-income column: income tax treats
# State Pension and private pension alike as non-savings income, and neither
# attracts National Insurance.
#
# The Personal Allowance is switched off too, because the incomes we pass have
# already had it taken off (see ``split_allowance``). To the engine that is a tax
# rise, which by default makes people under 60 earn less, so its labour supply
# responses are off as well.
@cache
def _engine_overlay(year: int) -> Parameters:
    """What the engine is told to change for a tax year: the switches above, and
    the cited limits of ``_tax_year_figures``."""
    figures = _tax_year_figures(year)
    income_tax = _income_tax_parameters(year)
    return Parameters(
        state_pension=StatePensionParams(
            new_state_pension_weekly=0.0, old_basic_pension_weekly=0.0
        ),
        income_tax=IncomeTaxParams(
            personal_allowance=0.0,
            uk_brackets=income_tax["uk_brackets"],
            scottish_brackets=income_tax["scottish_brackets"],
        ),
        national_insurance=NationalInsuranceParams(
            **figures.get("national_insurance", {})
        ),
        labour_supply=LabourSupplyParams(enabled=False),
    )


# The engine must see exactly the income we pass. A larger gap means it
# imputed or dropped income (as it does with State Pension above), which
# would silently mis-state the tax.
_INCOME_TOLERANCE = 0.01

# ITA 2007 s.12B(3)-(4): the savings allowance, £500 for someone with income in
# the higher rate band, £1,000 below it and nothing above it. The engine has
# these amounts in its code, not its parameters.
_SAVINGS_ALLOWANCE = 1_000.0
_SAVINGS_ALLOWANCE_HIGHER_RATE = 500.0

# ITA 2007 s.25(3A), inserted for 2027-28 onwards by Finance Act 2026 s.6(6), (8).
_NON_SAVINGS_FIRST_FROM = 2027

# Differences below this (£) are float noise, not a lower tax.
_TAX_NOISE = 1e-6


# A tax year's pay by the week is a 52nd of it, whatever day or two are left.
DAYS_IN_52_WEEKS = 52 * 7


@dataclass
class UKYearInputs:
    """Per-path inputs for a single UK simulation year."""

    age: int
    year: int
    state_pension: np.ndarray  # annual, £
    private_pension_income: np.ndarray  # SIPP drawdown (taxable), £
    savings_interest: np.ndarray  # GIA interest, £
    dividend_income: np.ndarray  # GIA dividends, £
    employment_income: np.ndarray  # if still working, £
    region: str = "London"
    # When known, employee NI stops on earnings paid once the person reaches
    # State Pension age (SSCBA 1992 s.6(3)); the simulated year runs from
    # the birthday at ``age`` to the next.
    birth_date: date | None = None
    # When set, the share of this year's earnings paid after State Pension
    # age, for a caller whose year is not birthday to birthday (a single tax
    # year, say). Takes precedence over the birthday-based calculation.
    share_of_year_over_spa: float | None = None
    # Days from the start of the year that the earnings are paid for, evenly,
    # when a job ends part way through it. NI is charged by the week, so the
    # same pay in fewer weeks bears more, and a last part week bears it on its
    # own days' pay. None for a job through the year, paid over 52 weeks; the
    # only case policyengine-uk-compiled takes. A job of exactly 52 weeks ends
    # a day before the year does, so 364 days is not the same as None.
    days_worked: int | None = None
    # Cumulative price growth for NI and intermediate Scottish bands. Without
    # indexed_limits a direct call treats this as one year's growth.
    limit_growth: np.ndarray | None = None
    # Columns are the rounded allowance, basic limit and savings starting limit.
    indexed_limits: np.ndarray | None = None


@dataclass
class UKYearResults:
    """Per-path outputs for a single UK simulation year."""

    # Gross modeled income minus income tax and employee NI. Benefits are not
    # included, and nor are consumption taxes.
    net_income: np.ndarray  # £
    total_tax: np.ndarray  # income tax + employee NI, £
    income_tax: np.ndarray  # £
    employee_ni: np.ndarray  # £
    # The part of income_tax charged on non-savings income (employment,
    # pensions), which sits below savings and dividends (ITA 2007 s.16). The
    # allowance comes off in the order that gives the least tax (s.25(2));
    # where several give the same tax, non-savings income first, as s.25(3A)
    # will require from 2027/28. None from an engine that doesn't report income
    # tax by component.
    non_savings_income_tax: np.ndarray | None = None  # £


def _defaults_frame(defaults: dict, n: int) -> dict[str, np.ndarray]:
    """Broadcast the PE-UK scalar defaults into n-row columns."""
    return {key: np.full(n, value) for key, value in defaults.items()}


def gross_income(inputs: UKYearInputs) -> np.ndarray:
    """Total modeled gross income for each path, £."""
    return (
        inputs.state_pension.astype(float)
        + inputs.private_pension_income.astype(float)
        + inputs.savings_interest.astype(float)
        + inputs.dividend_income.astype(float)
        + inputs.employment_income.astype(float)
    )


@cache
def _engine_income_tax(year: int) -> dict:
    """The engine's own income tax parameters for a tax year it has."""
    return Simulation(year=year).get_baseline_params()["income_tax"]


@cache
def _tax_years() -> dict:
    return yaml.safe_load(_TAX_YEARS_PATH.read_text())


@cache
def _tax_year_figures(year: int) -> dict[str, dict]:
    """The cited figures for a tax year from data/uk_tax_years.yaml, by group and
    name. A figure whose first year is later is left out: the engine's stands."""
    figures: dict[str, dict] = {}
    for group, entries_by_name in _tax_years().items():
        for name, entries in entries_by_name.items():
            started = [entry for entry in entries if entry["from"] <= year]
            if started:
                latest = max(started, key=lambda entry: entry["from"])
                figures.setdefault(group, {})[name] = latest["value"]
    return figures


@cache
def _income_tax_parameters(year: int) -> dict:
    """The income tax parameters for a tax year: the engine's, with the cited
    limits in place of its own."""
    params = dict(_engine_income_tax(min(year, LATEST_PARAMETER_YEAR)))
    for name, value in _tax_year_figures(year).get("income_tax", {}).items():
        if name.endswith("_limits"):
            # A band starts where the one below it ends, and the first at £0.
            name = name.replace("_limits", "_brackets")
            params[name] = [
                {"rate": bracket["rate"], "threshold": float(start)}
                for bracket, start in zip(params[name], [0, *value], strict=True)
            ]
        else:
            params[name] = value
    return params


def _tax_in_bands(amount: np.ndarray, bands: list[tuple[float, float]]) -> np.ndarray:
    """Tax on ``amount`` stacked from £0 through (rate, lower limit) bands."""
    tax = np.zeros_like(amount)
    rate_below = 0.0
    for rate, limit in bands:
        tax += (rate - rate_below) * np.maximum(amount - limit, 0.0)
        rate_below = rate
    return tax


def _bands(brackets: list[dict]) -> list[tuple[float, float]]:
    """The engine's brackets as (rate, lower limit) pairs."""
    return [(bracket["rate"], bracket["threshold"]) for bracket in brackets]


def index_limits(growth: np.ndarray, previous: np.ndarray | None = None) -> np.ndarray:
    """One year's increase on each path, from the last rounded sums (ITA ss.57, 21)."""
    if previous is None:
        params = _income_tax_parameters(LAST_SET_LIMITS_YEAR)
        previous = np.array(
            [
                params["personal_allowance"],
                params["uk_brackets"][1]["threshold"],
                params["savings_starter_rate_band"],
            ]
        )
    # ss.57(3), 21(3) and 21(3A): up to £10, £100 and £10.
    units = np.array([10, 100, 10])
    amounts = previous * np.maximum(growth[:, None], 1.0)
    # Avoid rounding an exact multiple up again due to binary arithmetic.
    return np.ceil(np.round(amounts / units, 10)) * units


def _later_limits(params: dict, growth: np.ndarray, limits: np.ndarray) -> dict:
    """Keep the fixed sums nominal and derive the top threshold under s.10(5A)."""
    allowance, basic, starter = limits.T
    higher = params["pa_taper_threshold"] + 2 * allowance
    later = {"personal_allowance": allowance, "savings_starter_rate_band": starter}
    for name in ("uk_brackets", "scottish_brackets"):
        first, *middle, top = params[name]
        # Assume Scotland indexes its intervening limits with prices.
        bands = [first]
        for band in middle:
            limit = basic if name == "uk_brackets" else band["threshold"] * growth
            bands.append(band | {"threshold": limit})
        later[name] = [*bands, top | {"threshold": higher}]
    return params | later


def _for_rows(params: dict, rows: np.ndarray) -> dict:
    """``params`` for these rows, where ``_later_limits`` gave an amount for each."""

    def pick(value):
        if isinstance(value, np.ndarray):
            return value[rows]
        if isinstance(value, list):
            return [{key: pick(part) for key, part in band.items()} for band in value]
        return value

    return {name: pick(value) for name, value in params.items()}


def _savings_allowance(taxable: np.ndarray, params: dict) -> np.ndarray:
    """ITA 2007 s.12B. Income of any kind above a limit counts, whether or not a
    0% rate covers it (s.12B(8)), so total taxable income decides the amount."""
    _, (_, basic_limit), (_, higher_limit) = _bands(params["uk_brackets"])
    return np.where(
        taxable > higher_limit + _TAX_NOISE,
        0.0,
        np.where(
            taxable > basic_limit + _TAX_NOISE,
            params.get("savings_allowance_higher_rate", _SAVINGS_ALLOWANCE_HIGHER_RATE),
            params.get("savings_allowance", _SAVINGS_ALLOWANCE),
        ),
    )


def _savings_and_dividend_tax(
    first: np.ndarray, second: np.ndarray, taxable: np.ndarray, params: dict
) -> np.ndarray:
    """Income tax on savings taxable from ``first`` to ``second`` and dividends
    from there to ``taxable``, stacked on non-savings income (ITA 2007 s.16).

    A Scottish taxpayer's keep the UK rates and limits (ss.11A, 12B(8), 13(5)).
    """
    main = _bands(params["uk_brackets"])
    (_, bottom), (_, basic_limit), (_, higher_limit) = main
    dividend_bands = [
        (params["dividend_basic_rate"], bottom),
        (params["dividend_higher_rate"], basic_limit),
        (params["dividend_additional_rate"], higher_limit),
    ]
    # ss.12-12A: savings are free up to the starting rate limit, and then for
    # the savings allowance.
    free_savings = np.minimum(
        np.maximum(first, params["savings_starter_rate_band"])
        + _savings_allowance(taxable, params),
        second,
    )
    # s.13A: the first dividends are free.
    free_dividends = np.minimum(second + params["dividend_allowance"], taxable)
    return (
        _tax_in_bands(second, main)
        - _tax_in_bands(free_savings, main)
        + _tax_in_bands(taxable, dividend_bands)
        - _tax_in_bands(free_dividends, dividend_bands)
    )


def _savings_top_limits(
    first: np.ndarray, savings: np.ndarray, dividends: np.ndarray, taxable: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """How low and how high taxable savings can end, stacked on ``first``, with
    no income over-relieved and dividends making up the rest of ``taxable``."""
    return np.maximum(first, taxable - dividends), np.minimum(first + savings, taxable)


def split_allowance(
    non_savings: np.ndarray,
    savings: np.ndarray,
    dividends: np.ndarray,
    *,
    year: int,
    scottish: bool,
    params: dict | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Take off the Personal Allowance in the order the law sets, and return
    the non-savings, savings and dividend income left taxable. ``params`` are the
    year's income tax parameters unless the caller has others.

    ITA 2007 s.25(2): the order that reduces income tax most. s.25(3A), from
    2027/28: non-savings income first, then the better of savings and dividends.
    Where orders tie, the most goes to non-savings income. Orders that differ
    only between savings and dividends can tie too, and any of those may be used.

    Every order leaves the same total taxable, so the choice is two numbers:
    where taxable non-savings income ends (``first``) and where savings stacked
    on it end (``second``), with dividends on top (s.16). The tax is continuous
    in the two, and linear except across the straight lines where a band, a 0%
    rate or an income starts or ends. So it is lowest where two lines cross, and
    this charges every crossing. axiom_uk.allowance_splits needs fewer points
    because it has no Scottish bands to cover.
    """
    params = params or _income_tax_parameters(year)
    total = non_savings + savings + dividends
    # s.35(2), without the rounding up to a pound of s.35(3), as the engine has it.
    allowance = np.maximum(
        params["personal_allowance"]
        - params["pa_taper_rate"]
        * np.maximum(total - params["pa_taper_threshold"], 0.0),
        0.0,
    )
    taxable = np.maximum(total - allowance, 0.0)

    # Start from non-savings income first, then savings, then dividends.
    first = np.maximum(taxable - savings - dividends, 0.0)
    second, highest = _savings_top_limits(first, savings, dividends, taxable)
    most = np.minimum(non_savings, taxable)
    if year >= _NON_SAVINGS_FIRST_FROM:
        most = first
    open_ = np.flatnonzero((most > first) | (highest > second))
    if open_.size:
        first[open_], second[open_] = _least_tax_split(
            first[open_],
            most[open_],
            savings[open_],
            dividends[open_],
            taxable[open_],
            params=_for_rows(params, open_),
            scottish=scottish,
        )
    return first, second - first, taxable - second


def _least_tax_split(
    least: np.ndarray,
    most: np.ndarray,
    savings: np.ndarray,
    dividends: np.ndarray,
    taxable: np.ndarray,
    *,
    params: dict,
    scottish: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """The (first, second) of ``split_allowance`` that bear the least tax, with
    ``first`` between ``least`` and ``most``."""
    _, (_, basic_limit), (_, higher_limit) = _bands(params["uk_brackets"])
    # Scottish rates cover non-savings income only (s.11A).
    non_savings_bands = _bands(
        params["scottish_brackets"] if scottish else params["uk_brackets"]
    )
    starting_limit = params["savings_starter_rate_band"]
    dividend_nil = params["dividend_allowance"]
    savings_allowance = _savings_allowance(taxable, params)

    def charge(first, second):
        return _tax_in_bands(first, non_savings_bands) + _savings_and_dividend_tax(
            first, second, taxable, params
        )

    # The lines: ``first`` at a value, ``second`` at a value, and ``second`` a
    # set distance above ``first``.
    firsts = [
        least,
        most,
        starting_limit,
        *(limit for _, limit in non_savings_bands[1:]),
        basic_limit - savings_allowance,
        higher_limit - savings_allowance,
    ]
    seconds = [
        taxable - dividends,
        taxable,
        taxable - dividend_nil,
        starting_limit + savings_allowance,
        basic_limit,
        higher_limit,
        basic_limit - dividend_nil,
        higher_limit - dividend_nil,
    ]
    gaps = [0.0, savings, savings_allowance]
    crossings = [(first, second) for first in firsts for second in seconds]
    crossings += [(first, first + gap) for first in firsts for gap in gaps]
    crossings += [(second - gap, second) for second in seconds for gap in gaps]

    best_first = least
    best_second, _ = _savings_top_limits(least, savings, dividends, taxable)
    best_tax = charge(best_first, best_second)
    for first, second in crossings:
        # A crossing outside what can be taxable moves to the nearest that can.
        first = np.clip(first, least, most)
        lowest, highest = _savings_top_limits(first, savings, dividends, taxable)
        second = np.clip(second, lowest, highest)
        tax = charge(first, second)
        better = (tax < best_tax - _TAX_NOISE) | (
            (tax < best_tax + _TAX_NOISE) & (first < best_first - _TAX_NOISE)
        )
        best_first = np.where(better, first, best_first)
        best_second = np.where(better, second, best_second)
        best_tax = np.where(better, tax, best_tax)
    return best_first, best_second


def _engine_direct_tax(
    inputs: UKYearInputs, rows: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(Income tax, NI) on ``rows`` of (state pension, private pension, savings
    interest, dividends, employment, NI growth and optional rounded limits).

    Only NI scales uniformly after the freeze. Keep income tax in nominal pounds
    and apply the engine's rates at the individual limits for those years."""
    n = int(rows.shape[0])
    ids = np.arange(n)
    id_strs = ids.astype(str)
    growth = rows[:, 5]
    state_pension, private_pension, savings, dividends, employment = rows[:, :5].T
    scottish = inputs.region == "Scotland"
    params = _income_tax_parameters(inputs.year)
    if inputs.limit_growth is not None:
        params = _later_limits(params, growth, rows[:, 6:])
    non_savings = state_pension + private_pension + employment
    taxable_non_savings, taxable_savings, taxable_dividends = split_allowance(
        non_savings,
        savings,
        dividends,
        year=inputs.year,
        scottish=scottish,
        params=params,
    )

    ni_pay = employment / growth
    persons = _defaults_frame(PERSON_DEFAULTS, n)
    persons.update(
        person_id=ids,
        benunit_id=ids,
        household_id=ids,
        age=np.full(n, int(inputs.age)),
        state_pension=np.zeros(n),
        private_pension_income=state_pension + private_pension,
        # Restate pay at frozen prices for NI. Restore the difference and
        # deduct the allowance in other income, which NI ignores.
        employment_income=ni_pay,
        other_income=taxable_non_savings - non_savings + (employment - ni_pay),
    )

    benunits = _defaults_frame(BENUNIT_DEFAULTS, n)
    benunits.update(benunit_id=ids, household_id=ids, person_ids=id_strs)

    households = _defaults_frame(HOUSEHOLD_DEFAULTS, n)
    households.update(
        household_id=ids,
        benunit_ids=id_strs,
        person_ids=id_strs,
        region=np.full(n, inputs.region),
    )

    sim = Simulation(
        year=min(inputs.year, LATEST_PARAMETER_YEAR),
        persons=pd.DataFrame(persons),
        benunits=pd.DataFrame(benunits),
        households=pd.DataFrame(households),
    )
    result = sim.run_microdata(policy=_engine_overlay(inputs.year))

    person = result.persons.sort_values("person_id").reset_index(drop=True)
    # With no allowance, the engine's total income and what it taxes are both
    # the taxable non-savings income we passed.
    for column in ("reform_total_income", "reform_taxable_income"):
        engine_income = person[column].to_numpy(dtype=float)
        gaps = np.abs(engine_income - taxable_non_savings)
        if not np.all(gaps <= _INCOME_TOLERANCE):
            worst = int(np.argmax(gaps))
            raise RuntimeError(
                f"policyengine-uk-compiled {column} differs from the modeled "
                f"taxable non-savings income (row {worst}: engine "
                f"£{engine_income[worst]:,.2f}, modeled "
                f"£{taxable_non_savings[worst]:,.2f}); refusing to use its tax."
            )
    second = taxable_non_savings + taxable_savings
    rest = _savings_and_dividend_tax(
        taxable_non_savings, second, second + taxable_dividends, params
    )
    non_savings_tax = person["reform_income_tax"].to_numpy(dtype=float)
    if inputs.limit_growth is not None:
        name = "scottish_brackets" if scottish else "uk_brackets"
        non_savings_tax = _tax_in_bands(taxable_non_savings, _bands(params[name]))
    return (
        # The engine rounds its tax to the penny, so this does too.
        np.round(non_savings_tax + rest, 2),
        person["reform_employee_ni"].to_numpy(dtype=float) * growth,
    )


def tax_year_birth_date(inputs: UKYearInputs) -> date:
    """With no birth date given, take the person to be ``age`` for the
    whole tax year that starts in ``year``."""
    return date(inputs.year - inputs.age, 4, 6)


def share_of_year_over_state_pension_age(inputs: UKYearInputs) -> float:
    """Share of the simulated year after State Pension age.

    policyengine-uk-compiled charges employee NI at every age; primary
    Class 1 contributions are not payable on earnings paid after State
    Pension age (SSCBA 1992 s.6(3)), so callers scale employee NI by one
    minus this share. Without a birth date the person is taken to be
    ``age`` for the whole tax year starting in ``year``.
    """
    if inputs.share_of_year_over_spa is not None:
        return inputs.share_of_year_over_spa
    birth_date = inputs.birth_date or tax_year_birth_date(inputs)
    from .state_pension_age import (
        anniversary,
        share_of_period_from,
        state_pension_age_date,
    )

    start = anniversary(birth_date, inputs.age)
    end = anniversary(birth_date, inputs.age + 1)
    # Both sexes share one State Pension age for births from 6 December
    # 1953; anyone born earlier reached it, as a man or a woman, by
    # December 2018, before any simulated year.
    reached = state_pension_age_date(birth_date, "female")
    return share_of_period_from(start, end, reached)


def calculate_uk_tax(inputs: UKYearInputs) -> UKYearResults:
    """Run a single batched UK tax calculation for all paths in one year.

    Paths with identical incomes (common before retirement, or when no path
    holds a GIA) are sent to the engine once.
    """
    if inputs.days_worked is not None:
        raise ValueError("policyengine-uk-compiled charges NI on a full year's pay")
    rows = np.column_stack(
        [
            inputs.state_pension.astype(float),
            inputs.private_pension_income.astype(float),
            inputs.savings_interest.astype(float),
            inputs.dividend_income.astype(float),
            inputs.employment_income.astype(float),
            (
                np.ones(len(inputs.employment_income))
                if inputs.limit_growth is None
                else np.maximum(inputs.limit_growth, 1.0)
            ),
        ]
    )
    if inputs.limit_growth is not None:
        limits = inputs.indexed_limits
        if limits is None:
            # A direct one-year call supplies a single increase.
            limits = index_limits(inputs.limit_growth)
        rows = np.column_stack((rows, limits))
    unique_rows, inverse = np.unique(rows, axis=0, return_inverse=True)
    income_tax, employee_ni = _engine_direct_tax(inputs, unique_rows)
    inverse = inverse.reshape(-1)
    income_tax = income_tax[inverse]
    employee_ni = employee_ni[inverse] * (
        1.0 - share_of_year_over_state_pension_age(inputs)
    )
    direct_tax = income_tax + employee_ni
    return UKYearResults(
        net_income=gross_income(inputs) - direct_tax,
        total_tax=direct_tax,
        income_tax=income_tax,
        employee_ni=employee_ni,
    )


POLICYENGINE_UK_TAX_ENGINE = "policyengine-uk-compiled"
AXIOM_UK_TAX_ENGINE = "axiom-rules-engine"


def uk_tax_engine_name(calculator) -> str:
    """Which backend a UK tax calculator is, for result metadata."""
    if calculator is calculate_uk_tax:
        return POLICYENGINE_UK_TAX_ENGINE
    if getattr(calculator, "__module__", None) == "eggnest.axiom_uk":
        return AXIOM_UK_TAX_ENGINE
    return getattr(calculator, "__name__", "custom")


def get_uk_tax_calculator():
    """Resolve the UK tax backend from EGGNEST_UK_TAX_ENGINE.

    "policyengine" (default) uses policyengine-uk-compiled. "axiom" uses the
    experimental Axiom rules engine backend (statute-encoded rules); it
    requires the engine binary and a rulespec-uk checkout, and falls back to
    PolicyEngine with a warning when unavailable.
    """
    import os

    choice = os.environ.get("EGGNEST_UK_TAX_ENGINE", "policyengine").lower()
    if choice == "axiom":
        from . import axiom_uk

        if axiom_uk.available():
            return axiom_uk.calculate_uk_tax_axiom
        import logging

        logging.getLogger(__name__).warning(
            "EGGNEST_UK_TAX_ENGINE=axiom but the Axiom engine is unavailable; "
            "falling back to policyengine-uk-compiled"
        )
    return calculate_uk_tax
