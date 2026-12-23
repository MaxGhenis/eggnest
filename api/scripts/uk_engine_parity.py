"""Parity report: Axiom rules engine vs policyengine-uk-compiled.

Runs a scenario grid through both UK tax backends and classifies every
difference as either a known encoding gap (with the statute that closes
it) or an unexplained discrepancy. Exits non-zero on unexplained
discrepancies so this can run as a gate once the gap list is empty.

Usage:
    EGGNEST_AXIOM_ENGINE_BIN=... EGGNEST_RULESPEC_UK_ROOT=... \
        uv run python scripts/uk_engine_parity.py [--output report.md]
"""

from __future__ import annotations

import argparse
import itertools
import sys
from datetime import date
from unittest.mock import patch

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


def _expected_gap_bound(case: dict) -> tuple[float, list[str]]:
    """Maximum |delta| the known policyengine-uk-compiled quirks can explain.

    Each entry excuses only the delta it can actually produce, so a genuine
    bug cannot hide behind a known difference. The former encoding gaps
    (dividend nil rate, savings allowances) closed with rulespec-uk PR #48,
    so dividends/savings cases must now match exactly. NI percentages are
    read from the SSCBA 1992 s.8 encoding; the remaining magnitudes come
    from the cited values file.
    """
    params = axiom_uk._statutory_inputs()
    income_tax = params["income_tax_rates"]

    bound = 0.0
    reasons = []
    if case["dividends"] > 0:
        # Both engines apply the s.13A nil rate, but they place it in
        # different bands when it straddles a boundary: the encoding follows
        # the statutory "first £500" (bottom-up); policyengine-uk-compiled
        # relieves the top slice. The difference is bounded by the nil-rate
        # amount at the spread between the highest and lowest dividend rates.
        nil_amount = axiom_uk._artifact_parameter(
            "ita_s13A", "dividend_nil_rate_allowance", YEAR
        )
        dividend_rates = params["dividend_tax"]
        bound += min(case["dividends"], nil_amount) * (
            dividend_rates["dividend_additional_rate"]
            - dividend_rates["dividend_ordinary_rate"]
        )
        reasons.append(
            "dividend nil-rate band placement: encoding nil-rates the first "
            "slice (ITA 2007 s.13A); policyengine-uk-compiled relieves the "
            "top slice"
        )
    if case["savings"] > 0 and case["dividends"] > 0:
        # s.12B(3) sizes the savings allowance counting income charged at the
        # dividend upper/additional rates (the encoding's reading);
        # policyengine-uk-compiled sizes it before dividend stacking, so the
        # tiers can differ by one step. Bound: one tier step at the highest
        # rate the displaced savings could bear.
        tier_step = axiom_uk._artifact_parameter(
            "ita_s12B", "savings_allowance_higher_rate_amount", YEAR
        )
        bound += tier_step * income_tax["additional_rate"]
        reasons.append(
            "savings allowance sizing: ITA 2007 s.12B(3) counts dividend-band "
            "income (encoding); policyengine-uk-compiled sizes the allowance "
            "before dividend stacking"
        )
    return bound, reasons


def _allowance_in_fixed_order(non_savings, savings, dividends, taxable, *_, **__):
    """policyengine-uk-compiled's one split of the Personal Allowance, in place
    of axiom_uk.allowance_splits: off non-savings income, then savings, then
    dividends, whatever tax that gives."""
    taxable_dividends = np.minimum(dividends, taxable)
    taxable_savings = np.minimum(savings, taxable - taxable_dividends)
    return [
        (
            taxable - taxable_savings - taxable_dividends,
            taxable_savings,
            taxable_dividends,
        )
    ]


def classify(case: dict, delta: float, order_saves: float) -> str | None:
    """Attribute a PE-vs-Axiom delta to known gaps, if they can explain it.

    ``order_saves`` is what the least-tax order of the Personal Allowance (ITA
    2007 s.25(2)) takes off the Axiom tax here, worked out for the case, so it
    excuses exactly that much; the other gaps must cover the rest."""
    if abs(delta) <= TOLERANCE:
        return None
    reasons = []
    if order_saves > TOLERANCE:
        reasons.append(
            "allowance order: ITA 2007 s.25(2) sets the allowance where it saves "
            f"most (encoding, £{order_saves:,.2f} here); policyengine-uk-compiled "
            "takes it off non-savings income, then savings, then dividends"
        )
    rest = delta - order_saves
    if abs(rest) <= TOLERANCE:
        return "; ".join(reasons)
    bound, others = _expected_gap_bound(case)
    if others and abs(rest) <= bound + TOLERANCE:
        return "; ".join(reasons + others)
    return "UNEXPLAINED"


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
    unexplained = 0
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
        with patch.object(axiom_uk, "allowance_splits", _allowance_in_fixed_order):
            fixed_order = axiom_uk.calculate_uk_tax_axiom(inputs).total_tax[0]
        delta = pe - axiom
        reason = classify(case, delta, float(fixed_order) - axiom)
        if reason == "UNEXPLAINED":
            unexplained += 1
        rows.append(
            {
                **case,
                "axiom": axiom,
                "policyengine": pe,
                "delta": delta,
                "reason": reason,
            }
        )

    matched = sum(1 for row in rows if row["reason"] is None)
    lines = [
        "# UK tax engine parity: Axiom vs policyengine-uk-compiled",
        "",
        f"Tax year {YEAR}/{YEAR + 1}. {len(rows)} scenarios; "
        f"{matched} exact within £{TOLERANCE:.0f}; "
        f"{len(rows) - matched} differ ({unexplained} unexplained).",
        "",
        "| age | employment | pension | dividends | savings | Axiom | PolicyEngine | delta | classification |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['age']} | {row['employment']:,.0f} | {row['pension']:,.0f} "
            f"| {row['dividends']:,.0f} | {row['savings']:,.0f} "
            f"| {row['axiom']:,.2f} | {row['policyengine']:,.2f} "
            f"| {row['delta']:+,.2f} | {row['reason'] or 'match'} |"
        )
    report = "\n".join(lines)
    if args.output:
        with open(args.output, "w") as handle:
            handle.write(report + "\n")
    print(report)
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main())
