"""Parity report: Axiom rules engine vs policyengine-uk-compiled.

Runs a scenario grid through both UK tax backends and marks every difference
over £1. No difference is known or excused, so it exits non-zero if there is
one, and can run as a gate.

Usage:
    EGGNEST_AXIOM_ENGINE_BIN=... EGGNEST_RULESPEC_UK_ROOT=... \
        uv run python scripts/uk_engine_parity.py [--output report.md]
"""

from __future__ import annotations

import argparse
import itertools
import sys
from datetime import date

import numpy as np

from eggnest import axiom_uk
from eggnest.state_pension_age import state_pension_age_date
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax

TOLERANCE = 1.0  # pounds; rounding differences below this are a match

AGES = [45, 60, 70]
EMPLOYMENT = [0.0, 30_000.0, 60_000.0]
PENSION = [0.0, 15_000.0, 45_000.0, 110_000.0]
DIVIDENDS = [0.0, 5_000.0]
SAVINGS = [0.0, 2_000.0]
STATE_PENSION_AT_70 = 11_502.0
YEAR = 2025


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=None, help="write a markdown report here")
    args = parser.parse_args()

    if not axiom_uk.available():
        print(
            "Axiom engine unavailable: set EGGNEST_AXIOM_ENGINE_BIN and "
            "EGGNEST_RULESPEC_UK_ROOT",
            file=sys.stderr,
        )
        return 2

    rows = []
    for age, employment, pension, dividends, savings in itertools.product(
        AGES, EMPLOYMENT, PENSION, DIVIDENDS, SAVINGS
    ):
        if employment > 0 and pension > 0:
            continue  # keep the grid focused
        # A person aged `age` throughout the tax year: born on its first day.
        birth = date(YEAR - age, 4, 6)
        over_spa = state_pension_age_date(birth, "female") <= birth.replace(year=YEAR)
        state_pension = STATE_PENSION_AT_70 if over_spa else 0.0
        case = {
            "age": age,
            "employment": employment,
            "pension": pension,
            "dividends": dividends,
            "savings": savings,
            "state_pension": state_pension,
        }
        inputs = UKYearInputs(
            age=age,
            year=YEAR,
            state_pension=np.array([state_pension]),
            private_pension_income=np.array([pension]),
            savings_interest=np.array([savings]),
            dividend_income=np.array([dividends]),
            employment_income=np.array([employment]),
            birth_date=birth,
        )
        axiom = float(axiom_uk.calculate_uk_tax_axiom(inputs).total_tax[0])
        pe = float(calculate_uk_tax(inputs).total_tax[0])
        delta = pe - axiom
        rows.append(
            {
                **case,
                "axiom": axiom,
                "policyengine": pe,
                "delta": delta,
                "match": abs(delta) <= TOLERANCE,
            }
        )

    matched = sum(row["match"] for row in rows)
    lines = [
        "# UK tax engine parity: Axiom vs policyengine-uk-compiled",
        "",
        f"Tax year {YEAR}/{YEAR + 1}. {len(rows)} scenarios; "
        f"{matched} exact within £{TOLERANCE:.0f}; "
        f"{len(rows) - matched} differ.",
        "",
        "| age | employment | pension | dividends | savings | Axiom | PolicyEngine | delta | result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['age']} | {row['employment']:,.0f} | {row['pension']:,.0f} "
            f"| {row['dividends']:,.0f} | {row['savings']:,.0f} "
            f"| {row['axiom']:,.2f} | {row['policyengine']:,.2f} "
            f"| {row['delta']:+,.2f} | {'match' if row['match'] else 'DIFFERS'} |"
        )
    report = "\n".join(lines)
    if args.output:
        with open(args.output, "w") as handle:
            handle.write(report + "\n")
    print(report)
    return 0 if matched == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
