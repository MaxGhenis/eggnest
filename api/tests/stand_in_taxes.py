"""Flat taxes that stand in for PolicyEngine-US in the simulator's tests."""

import numpy as np

# Retirement account withdrawals, which PolicyEngine-US taxes like wages but
# without payroll tax or credits for work.
RETIREMENT = ("ira_withdrawals", "workplace_withdrawals")
DIVIDENDS = ("qualified_dividends", "ordinary_dividends")


def held(tracker, account_type, fund="vt"):
    """The tracker's one holding of this fund in this account type."""
    (holding,) = [
        h for h in tracker.holdings if (h.account_type, h.fund) == (account_type, fund)
    ]
    return holding


def bill(federal, state=0.0, payroll=0.0):
    """What TaxCalculator.calculate_batch_taxes returns, from each path's taxes."""
    federal, state, payroll = np.broadcast_arrays(
        *(np.asarray(tax, dtype=float) for tax in (federal, state, payroll))
    )
    return {
        "federal_income_tax": federal,
        "state_income_tax": state,
        "payroll_tax": payroll,
        "total_tax": federal + state + payroll,
    }


def no_tax(households):
    return bill(np.zeros(len(households.alive)))


def flat_tax(households, ordinary=0.0, gains=0.0, dividends=0.0, payroll=0.0):
    """One rate for each kind of income. ``ordinary`` covers wages and
    withdrawals from traditional accounts."""
    return bill(
        households.total("wages", *RETIREMENT) * ordinary
        + households.total("long_term_gains") * gains
        + households.total(*DIVIDENDS) * dividends,
        payroll=households.total("wages") * payroll,
    )
