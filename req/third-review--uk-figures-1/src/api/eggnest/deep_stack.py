"""Run PolicyEngine without paying for Python 3.11's stack blocks.

Python 3.11, which the API runs on, keeps the frames of running functions in
16 KB blocks. It allocates a block when a call doesn't fit in the current one
and frees it as soon as that call returns. PolicyEngine makes millions of small
calls from a deep stack, so many of them fall on the edge of a block, and each
of those asks the system for memory and gives it straight back. In Modal's
sandbox that is slow. Where the edges fall depends on the caller's depth: the
same simulation took 143 seconds from one address and 442 from another. Python
3.13.13 and 3.14.4 keep a spare block, which cures it.

A call whose own frame is large gets a block of the next power of two, and the
calls beneath it share what is left. ``deep_stack`` makes one such call.
"""

from collections.abc import Callable
from functools import wraps

# Slots of 8 bytes. Just over 512 KB, so the block is 1 MB and nearly half of
# it is left for the calls beneath.
FRAME_SLOTS = 70_000


def _call(function: Callable, args: tuple, kwargs: dict):
    return function(*args, **kwargs)


# Python reserves this much for the frame and never touches the unused part.
_call.__code__ = _call.__code__.replace(co_stacksize=FRAME_SLOTS)


def deep_stack(function: Callable) -> Callable:
    """Run ``function``, and all it calls, inside one large stack block."""

    @wraps(function)
    def wrapper(*args, **kwargs):
        return _call(function, args, kwargs)

    return wrapper
