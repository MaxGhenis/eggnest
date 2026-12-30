"""Amounts of money the one-year drawdown calculators take in (eggnest.money).

Invariants, for every input:

- ``cents`` reads an amount sent to the cent as its whole number of cents,
  and dividing that by 100 gives back the float the amount was sent as, so
  sums and differences worked in cents land exactly on the cent.
- Every bound on a number either calculator takes in, money or not, holds
  on the figure as sent, before any rounding to the cent: a figure past a
  bound by under half a cent is refused, not rounded onto it. The published
  JSON Schema states each such bound as a standard ``minimum`` or
  ``maximum``, inside ``anyOf`` for a field that may be null, and no
  non-standard ``ge``, ``le``, ``gt`` or ``lt`` keyword appears in it
  (verify4 P1: a27f654 turned ``annuity_income_per_1000`` into ``Money |
  None`` with its limits on the union, which wrote ``ge``/``le`` into the
  schema and took 1000.004 as 1000.00).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from eggnest.models_uk_drawdown import UKDrawdownYearInput
from eggnest.models_us_drawdown import USDrawdownPerson, USDrawdownYearInput
from eggnest.money import cents, to_the_cent

# Up to $100 million or £100 million, the calculators' largest amount.
_ANY_CENTS = st.integers(0, 10_000_000_000)


def from_cents(count: int) -> float:
    """The float an amount of whole cents arrives as: the double nearest
    its decimal, as JSON prints it."""
    return float(f"{count // 100}.{count % 100:02d}")


@given(_ANY_CENTS)
@example(100_030)
@example(90_020)
def test_cents_reads_an_amount_to_the_cent(count):
    amount = from_cents(count)
    assert cents(amount) == count
    assert count / 100 == amount
    assert to_the_cent(amount) == amount


@given(_ANY_CENTS)
@example(100_000)
def test_cents_reads_numpy_floats_as_their_value(count):
    """The sweep's draws are numpy floats, and NumPy 2 prints one as
    np.float64(1000.0), which Decimal can't read. cents() takes the value, not
    the printed form, so the next-$1,000 check can compare sweep draws."""
    amount = from_cents(count)
    assert cents(np.float64(amount)) == count
    assert to_the_cent(np.float64(amount)) == amount


# A valid input for each model, which the bound checks change one field of.
_VALID: dict[type[BaseModel], dict[str, Any]] = {
    USDrawdownPerson: {"birth_year": 1955},
    USDrawdownYearInput: {"state": "TX", "you": {"birth_year": 1955}},
    UKDrawdownYearInput: {"birth_date": "1958-06-15"},
}

_NON_STANDARD = {"ge", "le", "gt", "lt"}


def _non_standard_keywords(node: Any, path: str = "") -> list[str]:
    """Paths in a JSON Schema to any keyword JSON Schema doesn't define for
    bounds. Names under ``properties`` are field names, not keywords."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _NON_STANDARD:
                found.append(f"{path}/{key}")
            if key == "properties" and isinstance(value, dict):
                for name, schema in value.items():
                    found += _non_standard_keywords(schema, f"{path}/{name}")
            else:
                found += _non_standard_keywords(value, f"{path}/{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found += _non_standard_keywords(item, f"{path}/{index}")
    return found


def _number_bounds() -> list[tuple[type[BaseModel], str, str, float]]:
    """Every (model, field, minimum or maximum, bound) the published schema
    gives a number field, including one that may be null."""
    bounds = []
    for model in _VALID:
        for name, schema in model.model_json_schema()["properties"].items():
            numbers = [
                option
                for option in schema.get("anyOf", [schema])
                if option.get("type") == "number"
            ]
            for number in numbers:
                for keyword in ("minimum", "maximum"):
                    if keyword in number:
                        bounds.append((model, name, keyword, number[keyword]))
    return bounds


@pytest.mark.parametrize("model", list(_VALID), ids=lambda model: model.__name__)
def test_the_schema_states_bounds_in_json_schema_keywords(model):
    assert _non_standard_keywords(model.model_json_schema()) == []


@pytest.mark.parametrize("model", list(_VALID), ids=lambda model: model.__name__)
def test_every_number_field_states_both_bounds(model):
    """The bound checks below run on what the schema states, so a field that
    lost its bounds from the schema (as annuity_income_per_1000 did) would
    drop out of them unseen. Every number either calculator takes in has a
    minimum and a maximum."""
    for name, schema in model.model_json_schema()["properties"].items():
        for option in schema.get("anyOf", [schema]):
            if option.get("type") == "number":
                assert "minimum" in option and "maximum" in option, name


@pytest.mark.parametrize(
    ("model", "name", "keyword", "bound"),
    _number_bounds(),
    ids=lambda value: getattr(value, "__name__", str(value)),
)
@pytest.mark.parametrize("past", [0.004, 0.005, 0.01])
def test_a_figure_past_a_bound_is_refused_before_rounding(
    model, name, keyword, bound, past
):
    """1000.004 past a maximum of 1000, or -0.004 past a minimum of 0,
    rounds to the bound at the cent, so a check after rounding would let it
    through."""
    figure = bound + past if keyword == "maximum" else bound - past
    with pytest.raises(ValidationError) as refused:
        model.model_validate({**_VALID[model], name: figure})
    (error,) = refused.value.errors()
    assert error["loc"][0] == name
    expected = "less_than_equal" if keyword == "maximum" else "greater_than_equal"
    assert error["type"] == expected


@pytest.mark.parametrize(
    ("model", "name", "keyword", "bound"),
    _number_bounds(),
    ids=lambda value: getattr(value, "__name__", str(value)),
)
def test_a_figure_at_a_bound_is_accepted(model, name, keyword, bound):
    values = _VALID[model]
    if name == "draw_amount":
        # A draw needs a source that holds it.
        values = {**values, "cash_savings": bound, "draw_source": "cash"}
    assert getattr(model.model_validate({**values, name: bound}), name) == bound
