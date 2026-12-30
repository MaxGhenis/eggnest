"""Tests for the large stack block that PolicyEngine runs in."""

import resource
import sys

import pytest

from eggnest.deep_stack import deep_stack
from eggnest.household import HouseholdCalculator, compare_earnings_grid
from eggnest.tax import DatasetTaxCalculator, TaxCalculator
from eggnest.us_year_engine import PolicyEngineUSYear

CALLS = 2_000
# The frames below the shifted one take more than half a block, and the steps are
# smaller than a frame. So wherever pytest starts the test, some shift puts the
# small calls on the edge of one of Python 3.11's 2,048-slot blocks.
DEPTH = 80
SHIFTS = range(0, 3_000, 8)


def _leaf():
    return None


def _calls_from_a_depth(depth=DEPTH):
    if depth:
        return _calls_from_a_depth(depth - 1)
    for _ in range(CALLS):
        _leaf()
    return depth


def _faults(function, shift):
    """Pages the system hands out while ``function`` runs on a shifted stack."""

    def shifted():
        return function()

    shifted.__code__ = shifted.__code__.replace(
        co_stacksize=shifted.__code__.co_stacksize + shift
    )
    before = resource.getrusage(resource.RUSAGE_SELF).ru_minflt
    shifted()
    return resource.getrusage(resource.RUSAGE_SELF).ru_minflt - before


def test_calls_allocate_no_block_wherever_the_stack_stands():
    worst = max(_faults(deep_stack(_calls_from_a_depth), shift) for shift in SHIFTS)
    assert worst < CALLS / 4


@pytest.mark.skipif(
    sys.version_info[:2] != (3, 11), reason="the API runs on Python 3.11"
)
def test_without_it_some_position_allocates_a_block_on_every_call():
    """The fault is real on the API's Python, so the test above can fail."""
    worst = max(_faults(_calls_from_a_depth, shift) for shift in SHIFTS)
    assert worst >= CALLS


def test_it_passes_arguments_results_and_errors_through():
    @deep_stack
    def divide(top, *, bottom):
        """Divides."""
        return top / bottom

    assert divide(6, bottom=3) == 2
    assert (divide.__name__, divide.__doc__) == ("divide", "Divides.")
    with pytest.raises(ZeroDivisionError):
        divide(1, bottom=0)


@pytest.mark.parametrize(
    "method",
    [
        TaxCalculator._calculate_batch_taxes_with_situation,
        DatasetTaxCalculator.calculate_batch_taxes,
        HouseholdCalculator._calculate_holding,
        HouseholdCalculator._calculate_resources,
        compare_earnings_grid,
        PolicyEngineUSYear.evaluate,
    ],
    ids=lambda method: method.__qualname__,
)
def test_every_policyengine_us_calculation_uses_it(method):
    assert method.__code__ is deep_stack(lambda: None).__code__
