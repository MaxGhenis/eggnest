"""Delete stored comparisons, after a rollback to a version without them.

The API deletes each comparison about an hour after it was submitted. A version
from before comparison jobs doesn't know their keys and never does, so after a
rollback somebody has to. See "After a rollback" in the README.

It touches only the three kinds of key below, never the other jobs. Without
--delete it only counts them. It needs the modal package and a Modal login:

    uv run --no-project --with modal python api/scripts/delete_comparisons.py
"""

from __future__ import annotations

import argparse
from collections import Counter

DICT_NAME = "eggnest-job-statuses"
# As in eggnest/comparison_jobs.py. This script runs without the API's
# packages, so a test compares the two.
PREFIXES = ("comparison:", "comparison-option:", "comparison-claim:")


def comparison_keys(store) -> list[str]:
    return [
        key
        for key in store.keys()  # noqa: SIM118 - a Modal Dict is not iterable
        if isinstance(key, str) and key.startswith(PREFIXES)
    ]


def describe(keys: list[str]) -> str:
    counts = Counter(key.split(":", 1)[0] + ":" for key in keys)
    return ", ".join(f"{counts[prefix]} {prefix}…" for prefix in PREFIXES)


def delete_comparisons(store) -> int:
    """Delete every comparison key, and return how many are left."""
    for key in comparison_keys(store):
        store.pop(key, None)
    return len(comparison_keys(store))


def main() -> None:
    # Without allow_abbrev=False, --d would mean --delete.
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", 1)[0], allow_abbrev=False
    )
    parser.add_argument("--env", help="Modal environment, if not the default one")
    parser.add_argument("--delete", action="store_true", help="delete, not only count")
    args = parser.parse_args()

    import modal

    store = modal.Dict.from_name(DICT_NAME, environment_name=args.env)
    print(f"Found {describe(comparison_keys(store))}")
    if args.delete:
        print(f"Deleted them. {delete_comparisons(store)} left.")
    else:
        print("Nothing deleted. Add --delete to delete them.")


if __name__ == "__main__":
    main()
