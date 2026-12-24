"""One way to write a share as a percentage, the way the page's tables do."""

from decimal import ROUND_HALF_UP, Decimal


def percent(share: float, decimals: int = 0) -> str:
    """``share`` as a percentage: 0.29 is "29%".

    Rounds to the nearest, and a half up, as JavaScript's Math.round and
    toFixed do. In floats 0.29 * 100 is 28.999999999999996, so cutting the
    decimals off would say 28%.
    """
    unit = Decimal(1).scaleb(-decimals)
    return f"{Decimal(float(share) * 100).quantize(unit, rounding=ROUND_HALF_UP)}%"
