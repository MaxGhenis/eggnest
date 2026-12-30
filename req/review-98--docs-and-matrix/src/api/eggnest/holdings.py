"""Holdings-based portfolio management for simulation.

Tracks multiple holdings with different account types and funds,
handles per-fund returns, RMDs, and withdrawal ordering.
"""

from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from .models import Holding, SimulationInput
from .returns import BOND_FUNDS, generate_fund_returns
from .rmd import get_rmd_factor

# Less than this is a rounding error, not money.
HALF_CENT = 0.005
# Floats can put an amount of exactly half a cent on either side of it: $5.005
# less $5 comes to 0.00499999999999989, and $30,000 less $29,999.995 to a
# trillionth of a dollar over 0.005. So the line for a balance sits a millionth
# of a dollar below half a cent, and the line for a shortfall as far above it.
# The error grows with the balances and with the years, so a plan of about $10
# million or more that grows for decades can still end exactly half a cent up and
# fall either way. So can any amount within float error of the lines themselves,
# $0.004999 and $0.005001.
FLOAT_ERROR = 1e-6


def is_money(balance: float | np.ndarray) -> bool | np.ndarray:
    """Whether a balance counts: half a cent or more. Any less is $0.

    With ``is_shortfall`` this is the one rule for the edge. An amount of
    exactly half a cent always goes the household's way.
    """
    return balance > HALF_CENT - FLOAT_ERROR


def is_shortfall(amount: float | np.ndarray) -> bool | np.ndarray:
    """Whether an amount still to be found counts: more than half a cent."""
    return amount > HALF_CENT + FLOAT_ERROR


# Account type categories
TRADITIONAL_ACCOUNTS = ("traditional_401k", "traditional_ira")
ROTH_ACCOUNTS = ("roth_401k", "roth_ira")
IRA_ACCOUNT = "traditional_ira"
TAXABLE_ACCOUNTS = ("taxable",)

# Withdrawal order for each strategy
WITHDRAWAL_ORDER = {
    "taxable_first": [TAXABLE_ACCOUNTS, TRADITIONAL_ACCOUNTS, ROTH_ACCOUNTS],
    "traditional_first": [TRADITIONAL_ACCOUNTS, TAXABLE_ACCOUNTS, ROTH_ACCOUNTS],
    "roth_first": [ROTH_ACCOUNTS, TAXABLE_ACCOUNTS, TRADITIONAL_ACCOUNTS],
}


def merge_holdings(holdings: list[Holding]) -> dict[tuple[str, str], float]:
    """The total held of each fund in each account type, in a fixed order.

    How a household lists its holdings is not a fact about its money. So the
    totals come out the same, to the last bit, in whatever order and however
    many parts the holdings arrive. Adding the decimals does that: adding
    floats can move a total across the half-cent line.
    """
    totals: dict[tuple[str, str], Decimal] = {}
    for h in holdings:
        key = (h.account_type, h.fund)
        totals[key] = totals.get(key, Decimal(0)) + Decimal(str(h.balance))
    return {key: float(totals[key]) for key in sorted(totals)}


@dataclass
class HoldingState:
    """State of a single holding during simulation."""

    account_type: str
    fund: str
    opening_balance: float
    balance: np.ndarray  # (n_simulations,) current balance across all sims
    price_growth: np.ndarray  # (n_simulations, n_years) pre-generated returns
    div_yields: np.ndarray  # (n_simulations, n_years) pre-generated dividends


class HoldingsTracker:
    """
    Tracks portfolio holdings through a Monte Carlo simulation.

    Holdings of one fund in one account type count as one, so neither the order
    in which they are given nor how they are split changes a result. Each has
    its own balance array and fund-specific returns.
    Handles RMDs for traditional accounts and withdrawal ordering.
    """

    def __init__(
        self,
        holdings: list[Holding],
        n_simulations: int,
        n_years: int,
        withdrawal_strategy: str = "taxable_first",
        return_method: str = "bootstrap",
        rng: np.random.Generator | None = None,
    ):
        """
        Initialize holdings tracker.

        Args:
            holdings: List of Holding objects from user input
            n_simulations: Number of Monte Carlo simulations
            n_years: Number of years to simulate
            withdrawal_strategy: Order to withdraw from accounts
            return_method: Bootstrap method for returns
            rng: Random number generator
        """
        self.n_simulations = n_simulations
        self.n_years = n_years
        self.withdrawal_strategy = withdrawal_strategy
        self._rng = rng or np.random.default_rng()

        merged = merge_holdings(holdings)

        # Each fund's returns are shared by every holding of it. A fund that holds
        # nothing draws none: an empty holding stays empty, so listing one must
        # not change what other funds draw, or who dies when, which is drawn
        # next. Sorted, because the order decides which random draws each fund
        # gets, and Python orders a set of strings differently in each process.
        funds = {fund for _, fund in merged}
        drawn = {fund for (_, fund), total in merged.items() if is_money(total)}
        nothing = np.zeros((n_simulations, n_years))
        self._fund_returns: dict[str, tuple[np.ndarray, np.ndarray]] = dict.fromkeys(
            funds, (nothing, nothing)
        )
        for fund in sorted(drawn):
            self._fund_returns[fund] = generate_fund_returns(
                fund=fund,
                n_simulations=n_simulations,
                n_years=n_years,
                method=return_method,
                rng=self._rng,
            )

        # A surplus RMD goes back into the fund it came out of, so each fund in
        # a traditional account needs a taxable holding. Open the missing ones
        # empty. They share the returns drawn above.
        for account_type, fund in list(merged):
            if account_type in TRADITIONAL_ACCOUNTS:
                merged.setdefault(("taxable", fund), 0.0)

        self.holdings: list[HoldingState] = []
        for (account_type, fund), balance in sorted(merged.items()):
            price_growth, div_yields = self._fund_returns[fund]
            self.holdings.append(
                HoldingState(
                    account_type=account_type,
                    fund=fund,
                    opening_balance=balance,
                    balance=np.full(n_simulations, balance, dtype=float),
                    price_growth=price_growth,
                    div_yields=div_yields,
                )
            )
        self.clear_leftovers()

    def reset(self) -> None:
        """Return every holding to its opening balance, keeping its returns."""
        for h in self.holdings:
            h.balance = np.full(self.n_simulations, h.opening_balance, dtype=float)
        self.clear_leftovers()

    def clear_leftovers(self) -> None:
        """Set every balance under half a cent to $0.

        Rounding leaves a trillionth of a cent in a holding that was spent in
        full. A holding is all of one fund in one account type, so there are at
        most 20, and this clears under ten cents a year however they were entered.
        """
        for h in self.holdings:
            h.balance = np.where(is_money(h.balance), h.balance, 0.0)

    @property
    def total_balance(self) -> np.ndarray:
        """Total portfolio balance across all holdings (n_simulations,)."""
        return sum(h.balance for h in self.holdings)

    def get_balance_by_account_category(self, category: tuple[str, ...]) -> np.ndarray:
        """Get total balance for an account category (n_simulations,)."""
        balances = [h.balance for h in self.holdings if h.account_type in category]
        if balances:
            return sum(balances)
        return np.zeros(self.n_simulations)

    @property
    def traditional_balance(self) -> np.ndarray:
        """Total traditional (tax-deferred) balance."""
        return self.get_balance_by_account_category(TRADITIONAL_ACCOUNTS)

    @property
    def roth_balance(self) -> np.ndarray:
        """Total Roth (tax-free) balance."""
        return self.get_balance_by_account_category(ROTH_ACCOUNTS)

    @property
    def taxable_balance(self) -> np.ndarray:
        """Total taxable balance."""
        return self.get_balance_by_account_category(TAXABLE_ACCOUNTS)

    def apply_growth(self, year: int, alive: np.ndarray | None = None) -> None:
        """Apply one year of growth to all holdings.

        Taxable holdings grow at the price-only return because their dividends
        are distributed as cash income. Traditional and Roth holdings grow at
        the total return: dividends inside tax-advantaged accounts are not
        distributions, so they reinvest untaxed.

        When an alive mask is provided, dead paths are frozen at their value
        at death instead of continuing to grow.
        """
        for h in self.holdings:
            rate = h.price_growth[:, year]
            if h.account_type not in TAXABLE_ACCOUNTS:
                rate = rate + h.div_yields[:, year]
            growth = h.balance * rate
            if alive is not None:
                growth = np.where(alive, growth, 0.0)
            h.balance = h.balance + growth

    def get_dividends(self, year: int) -> dict[str, np.ndarray]:
        """
        Get dividend income by account category for a year.

        Only the 'taxable' category is paid out as cash (and taxed as dividend
        income); traditional and Roth dividends reinvest inside their accounts
        via apply_growth and are reported here for information only.

        Returns:
            Dict with keys 'traditional', 'roth', 'taxable' containing
            dividend amounts (n_simulations,) for each category.
        """
        result = {
            "traditional": np.zeros(self.n_simulations),
            "roth": np.zeros(self.n_simulations),
            "taxable": np.zeros(self.n_simulations),
        }

        for h in self.holdings:
            divs = h.balance * h.div_yields[:, year]
            if h.account_type in TRADITIONAL_ACCOUNTS:
                result["traditional"] += divs
            elif h.account_type in ROTH_ACCOUNTS:
                result["roth"] += divs
            else:
                result["taxable"] += divs

        return result

    def taxable_dividends_by_holding(self, year: int) -> list[np.ndarray]:
        """Each taxable holding's dividends for a year, zero for the others."""
        return [
            (
                h.balance * h.div_yields[:, year]
                if h.account_type in TAXABLE_ACCOUNTS
                else np.zeros(self.n_simulations)
            )
            for h in self.holdings
        ]

    def split_dividends(
        self, paid_by_holding: list[np.ndarray]
    ) -> tuple[np.ndarray, np.ndarray]:
        """These dividends as (qualified, ordinary), by what each fund holds."""
        qualified, ordinary = np.zeros((2, self.n_simulations))
        for h, paid in zip(self.holdings, paid_by_holding, strict=True):
            if h.fund in BOND_FUNDS:
                ordinary += paid
            else:
                qualified += paid
        return qualified, ordinary

    def reinvest_dividends(
        self, surplus: np.ndarray, paid_by_holding: list[np.ndarray]
    ) -> None:
        """Return unspent dividends to the holdings that paid them, by share."""
        total = sum(paid_by_holding)
        for h, paid in zip(self.holdings, paid_by_holding, strict=True):
            share = np.divide(paid, total, out=np.zeros_like(total), where=total > 0)
            h.balance = h.balance + surplus * share

    def _reinvest_rmd(
        self, surplus: np.ndarray, taken: list[tuple[str, np.ndarray]]
    ) -> None:
        """Put a surplus RMD into taxable holdings of the funds it came out of.

        Args:
            surplus: The part of the RMD that spending doesn't need
            taken: Each traditional holding's fund and its part of the RMD
        """
        total = sum(amount for _, amount in taken)
        for fund, amount in taken:
            share = np.divide(amount, total, out=np.zeros_like(amount), where=total > 0)
            (home,) = [
                h
                for h in self.holdings
                if h.account_type in TAXABLE_ACCOUNTS and h.fund == fund
            ]
            home.balance = home.balance + surplus * share

    def calculate_rmd(
        self, age: int | np.ndarray, birth_year: int | np.ndarray
    ) -> np.ndarray:
        """
        Calculate Required Minimum Distribution for traditional accounts.

        Args:
            age: Current age of the account holder, or one age per path
            birth_year: The holder's birth year, or one per path. It sets the
                age at which RMDs start.

        Returns:
            RMD amount (n_simulations,)
        """
        factor = np.vectorize(get_rmd_factor, otypes=[float])(age, birth_year)
        return np.maximum(0.0, self.traditional_balance * factor)

    def withdraw(
        self,
        amount: np.ndarray,
        age: int | np.ndarray,
        birth_year: int | np.ndarray,
        alive: np.ndarray | None = None,
        apply_rmd: bool = True,
    ) -> dict[str, np.ndarray]:
        """
        Withdraw from portfolio following withdrawal strategy.

        Handles RMDs first, then additional withdrawals as needed. The part of
        an RMD beyond the amount needed goes into taxable holdings of the same
        funds, so ``after = before - total + reinvested`` on every path.

        Args:
            amount: Total amount needed (n_simulations,)
            age: Current age for the RMD, or one age per path
            birth_year: Birth year for the RMD's start age, or one per path
            alive: Optional mask; dead paths take no withdrawals or RMDs
            apply_rmd: Skip the RMD step (e.g. a second same-year withdrawal)

        Returns:
            Dict with withdrawal amounts by tax category:
            - 'traditional_rmd': RMD amount (a retirement distribution)
            - 'traditional': Additional traditional withdrawal (the same)
            - 'traditional_ira': the part of those two from IRAs. The rest is
              from workplace plans, which some states tax differently.
            - 'roth': Roth withdrawal (tax-free)
            - 'taxable': Taxable withdrawal (capital gains)
            - 'total': Total withdrawn, including any RMD then reinvested
            - 'reinvested': RMD beyond the amount needed, put into taxable
              holdings. It is part of 'traditional_rmd', so the caller taxes
              that and nothing more here.
        """
        result = {
            "traditional_rmd": np.zeros(self.n_simulations),
            "traditional": np.zeros(self.n_simulations),
            "traditional_ira": np.zeros(self.n_simulations),
            "roth": np.zeros(self.n_simulations),
            "taxable": np.zeros(self.n_simulations),
            "total": np.zeros(self.n_simulations),
        }

        remaining = np.where(alive, amount, 0.0) if alive is not None else amount.copy()

        # Step 1: Handle RMDs first (must be taken from traditional)
        if apply_rmd:
            rmd = self.calculate_rmd(age, birth_year)
            rmd_withdrawal = np.minimum(rmd, self.traditional_balance)
            if alive is not None:
                rmd_withdrawal = np.where(alive, rmd_withdrawal, 0.0)
        else:
            rmd_withdrawal = np.zeros(self.n_simulations)
        rmd_by_holding = self._withdraw_from_category(
            TRADITIONAL_ACCOUNTS, rmd_withdrawal
        )
        result["traditional_ira"] += self._from_iras(rmd_by_holding)
        result["traditional_rmd"] = rmd_withdrawal
        surplus_rmd = np.maximum(0, rmd_withdrawal - remaining)
        remaining = np.maximum(0, remaining - rmd_withdrawal)
        self._reinvest_rmd(
            surplus_rmd, [(h.fund, amount) for h, amount in rmd_by_holding]
        )
        result["reinvested"] = surplus_rmd

        # Step 2: Withdraw any remaining need.
        if self.withdrawal_strategy == "pro_rata":
            # Withdraw proportionally from all account types
            # Calculate proportions based on CURRENT balances (after RMD)
            total_bal = self.total_balance
            # Store the amount to distribute (before any withdrawals in this step)
            amount_to_distribute = remaining.copy()

            for category, key in [
                (TAXABLE_ACCOUNTS, "taxable"),
                (TRADITIONAL_ACCOUNTS, "traditional"),
                (ROTH_ACCOUNTS, "roth"),
            ]:
                cat_balance = self.get_balance_by_account_category(category)
                # Proportion of portfolio in this category
                proportion = np.divide(
                    cat_balance,
                    total_bal,
                    out=np.zeros_like(cat_balance),
                    where=total_bal > 0,
                )
                # Use original amount_to_distribute for all categories (not decremented remaining)
                withdrawal = np.minimum(amount_to_distribute * proportion, cat_balance)
                result["traditional_ira"] += self._from_iras(
                    self._withdraw_from_category(category, withdrawal)
                )
                result[key] += withdrawal

            # Update remaining after all pro-rata withdrawals
            remaining = np.maximum(
                0,
                remaining
                - (result["taxable"] + result["traditional"] + result["roth"]),
            )
        else:
            # Sequential withdrawal based on strategy
            order = WITHDRAWAL_ORDER.get(
                self.withdrawal_strategy, WITHDRAWAL_ORDER["taxable_first"]
            )
            for category in order:
                if category == TAXABLE_ACCOUNTS:
                    key = "taxable"
                elif category == TRADITIONAL_ACCOUNTS:
                    key = "traditional"
                else:
                    key = "roth"

                cat_balance = self.get_balance_by_account_category(category)
                withdrawal = np.minimum(remaining, cat_balance)
                result["traditional_ira"] += self._from_iras(
                    self._withdraw_from_category(category, withdrawal)
                )
                result[key] += withdrawal
                remaining = np.maximum(0, remaining - withdrawal)

        result["total"] = (
            result["traditional_rmd"]
            + result["traditional"]
            + result["roth"]
            + result["taxable"]
        )
        return result

    def _withdraw_from_category(
        self,
        category: tuple[str, ...],
        amount: np.ndarray,
    ) -> list[tuple[HoldingState, np.ndarray]]:
        """
        Withdraw amount from holdings in a category (pro-rata within category).

        The household says how much it holds in each account, not which one it
        draws on first. Taking from each by balance also gives each account
        its own RMD, because they all share one factor.

        Args:
            category: Account types to withdraw from
            amount: Amount to withdraw (n_simulations,)

        Returns:
            Each holding in the category, with what came out of it
        """
        # Get holdings in this category
        cat_holdings = [h for h in self.holdings if h.account_type in category]
        if not cat_holdings:
            return []

        # Calculate total balance in category
        cat_total = sum(h.balance for h in cat_holdings)

        # Withdraw pro-rata from each holding
        taken = []
        for h in cat_holdings:
            # Avoid division by zero - use np.divide with where parameter
            proportion = np.divide(
                h.balance, cat_total, out=np.zeros_like(h.balance), where=cat_total > 0
            )
            withdrawal = amount * proportion
            taken.append((h, withdrawal))
            # Taking everything leaves exactly zero, not a rounding remainder
            # that would hide a path running out.
            h.balance = np.where(
                amount >= cat_total, 0.0, np.maximum(0, h.balance - withdrawal)
            )
        return taken

    def _from_iras(self, taken: list[tuple[HoldingState, np.ndarray]]) -> np.ndarray:
        """The part of a withdrawal that came from traditional IRAs."""
        return sum(
            (amount for h, amount in taken if h.account_type == IRA_ACCOUNT),
            np.zeros(self.n_simulations),
        )


def holds_money(params: SimulationInput) -> bool:
    """Whether a plan lists holdings with money in them.

    A list with none in it is the same plan as a single savings figure of $0,
    and runs as that. So the two meet the same markets and deaths, in every
    return model.
    """
    return any(
        is_money(total) for total in merge_holdings(params.holdings or []).values()
    )


def return_model_used(params: SimulationInput) -> str:
    """The return model that a plan runs with, which its results name.

    A list of holdings draws each fund's returns from that fund's own history,
    one year or one block of years at a time. The other two models don't exist
    for it, so it runs the bootstrap when asked for them.
    """
    if params.return_model in ("normal", "historical") and holds_money(params):
        return "bootstrap"
    return params.return_model


def create_holdings_tracker(
    params: SimulationInput,
    n_simulations: int,
    n_years: int,
    rng: np.random.Generator | None = None,
) -> HoldingsTracker | None:
    """
    Create a HoldingsTracker from SimulationInput if it lists money in holdings.

    Args:
        params: Simulation input parameters
        n_simulations: Number of simulations
        n_years: Number of years
        rng: Random number generator

    Returns:
        HoldingsTracker if any holding has money in it, None otherwise (use
        legacy mode)
    """
    if not holds_money(params):
        return None

    return HoldingsTracker(
        holdings=params.holdings,
        n_simulations=n_simulations,
        n_years=n_years,
        withdrawal_strategy=params.withdrawal_strategy,
        return_method=return_model_used(params),
        rng=rng,
    )
