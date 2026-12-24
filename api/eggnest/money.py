"""Amounts of money the one-year drawdown calculators take in.

Both pages show each amount typed into a field to two decimal places, and
both calculators report every figure to the cent (or penny). An amount sent
in finer than that would leave the calculator working on money the page never
showed: a balance of 0.125 left an account of 0.12, and a pot of 1.005 drawn
0.505 put 1.00 twice in the sweep. So each amount comes in rounded to the
cent, half a cent up, on the decimal the number prints as: what
Intl.NumberFormat shows with two decimals (1.005 is 1.01, 0.125 is 0.13).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

_CENT = Decimal("0.01")


def to_the_cent(value: float) -> float:
    """``value`` to the nearest cent, half a cent up, on its printed decimal."""
    # Adding 0.0 turns a rounded -0.0 into 0.0.
    return float(_decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP)) + 0.0


def cents(value: float) -> int:
    """``value`` in whole cents, to the nearest cent as ``to_the_cent`` takes it.

    Sums and differences of amounts go through whole cents: in floats,
    1,000.30 - 100.10 is 900.1999999999999 and 10,000.10 + 0.20 is
    10,000.300000000001, so a draw of the 900.20 left, or withdrawals that
    take exactly a balance of 10,000.30, compared as more than there is.
    Dividing the cents by 100 gives back the float the amount is sent as.
    """
    return int(_decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP) * 100)


def _decimal(value: float) -> Decimal:
    """The decimal ``value`` prints as. float() first, since NumPy 2 prints a
    numpy float as np.float64(1000.0), which Decimal can't read."""
    return Decimal(repr(float(value)))


# An amount of money, in dollars or pounds, rounded to the cent on the way in.
Money = Annotated[float, AfterValidator(to_the_cent)]

# The most a retirement simulation takes for one amount, in dollars or pounds.
# PolicyEngine holds amounts as 32-bit floats, which end near 3.4e38. A trillion
# leaves room for a century of growth at the highest returns the inputs allow.
MAX_SIMULATED_AMOUNT = 1_000_000_000_000


def _zero_or_a_cent(value: float) -> float:
    """Refuse a positive amount too small to divide by, such as 1e-310."""
    if 0 < value < 0.01:
        raise ValueError("Amounts must be zero or at least 0.01")
    return value


# An amount a retirement simulation starts from.
SimulatedAmount = Annotated[
    float,
    Field(ge=0, le=MAX_SIMULATED_AMOUNT, allow_inf_nan=False),
    AfterValidator(_zero_or_a_cent),
]
