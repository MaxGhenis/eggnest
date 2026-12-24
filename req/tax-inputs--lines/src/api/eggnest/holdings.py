"""Holdings-based portfolio management for simulation.

Tracks multiple holdings with different account types and funds,
handles per-fund returns, RMDs, and withdrawal ordering.
"""

from dataclasses import dataclass

import numpy as np

from .models import Holding, SimulationInput
from .returns import BOND_FUNDS, generate_fund_returns
from .rmd import get_rmd_factor

# Less than this is a rounding error, not money: a balance under half a cent is
# $0, and so is a shortfall of half a cent or less.
HALF_CENT = 0.005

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

    Each holding has its own balance array and fund-specific returns.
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

        # Generate returns for each unique fund (shared across holdings with same fund)
        self._fund_returns: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        # Sorted, because the order decides which random draws each fund gets,
        # and Python orders a set of strings differently in each process.
        for fund in sorted({h.fund for h in holdings}):
            price_growth, div_yields = generate_fund_returns(
                fund=fund,
                n_simulations=n_simulations,
                n_years=n_years,
                method=return_method,
                rng=self._rng,
            )
            self._fund_returns[fund] = (price_growth, div_yields)

        # Create holding states
        self.holdings: list[HoldingState] = []
        for h in holdings:
            price_growth, div_yields = self._fund_returns[h.fund]
            self.holdings.append(
                HoldingState(
                    account_type=h.account_type,
                    fund=h.fund,
                    opening_balance=h.balance,
                    balance=np.full(n_simulations, h.balance, dtype=float),
                    price_growth=price_growth,
                    div_yields=div_yields,
                )
            )

        # A surplus RMD needs a taxable holding to go to. Open an empty one in
        # the first traditional holding's fund, sharing the returns drawn above.
        first_traditional = next(
            (h for h in self.holdings if h.account_type in TRADITIONAL_ACCOUNTS), None
        )
        has_taxable = any(h.account_type in TAXABLE_ACCOUNTS for h in self.holdings)
        if first_traditional and not has_taxable:
            self.holdings.append(
                HoldingState(
                    account_type="taxable",
                    fund=first_traditional.fund,
                    opening_balance=0.0,
                    balance=np.zeros(n_simulations),
                    price_growth=first_traditional.price_growth,
                    div_yields=first_traditional.div_yields,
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
        full. Small balances that add up to half a cent or more are real
        money, so on each path the largest holding takes them in. The portfolio
        therefore changes by less than half a cent however many holdings it has.
        """
        balances = np.stack([h.balance for h in self.holdings])
        small = balances < HALF_CENT
        largest = np.argmax(balances, axis=0)
        leftovers = np.where(small, balances, 0.0).sum(axis=0)
        balances[small] = 0.0
        balances[largest, np.arange(self.n_simulations)] += leftovers
        balances[balances < HALF_CENT] = 0.0
        for h, balance in zip(self.holdings, balances, strict=True):
            h.balance = balance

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

    def _deposit_taxable(self, amount: np.ndarray) -> None:
        """Add cash to taxable holdings in proportion to their balances.

        Where they are all empty, the first one takes it.
        """
        taxable = [h for h in self.holdings if h.account_type in TAXABLE_ACCOUNTS]
        if not taxable:
            return
        total = sum(h.balance for h in taxable)
        for i, h in enumerate(taxable):
            share = np.divide(
                h.balance,
                total,
                out=np.full(self.n_simulations, float(i == 0)),
                where=total > 0,
            )
            h.balance = h.balance + amount * share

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

        Handles RMDs first, then additional withdrawals as needed. An RMD
        larger than the amount needed goes into taxable holdings, so
        ``after = before - total + reinvested`` on every path.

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
        result["traditional_ira"] += self._withdraw_from_category(
            TRADITIONAL_ACCOUNTS, rmd_withdrawal
        )
        result["traditional_rmd"] = rmd_withdrawal
        surplus_rmd = np.maximum(0, rmd_withdrawal - remaining)
        remaining = np.maximum(0, remaining - rmd_withdrawal)
        self._deposit_taxable(surplus_rmd)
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
                result["traditional_ira"] += self._withdraw_from_category(
                    category, withdrawal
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
                result["traditional_ira"] += self._withdraw_from_category(
                    category, withdrawal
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
    ) -> np.ndarray:
        """
        Withdraw amount from holdings in a category (pro-rata within category).

        The household says how much it holds in each account, not which one it
        draws on first. Taking from each by balance also gives each account
        its own RMD, because they all share one factor.

        Args:
            category: Account types to withdraw from
            amount: Amount to withdraw (n_simulations,)

        Returns:
            The part that came from traditional IRAs (n_simulations,)
        """
        from_iras = np.zeros(self.n_simulations)
        # Get holdings in this category
        cat_holdings = [h for h in self.holdings if h.account_type in category]
        if not cat_holdings:
            return from_iras

        # Calculate total balance in category
        cat_total = sum(h.balance for h in cat_holdings)

        # Withdraw pro-rata from each holding
        for h in cat_holdings:
            # Avoid division by zero - use np.divide with where parameter
            proportion = np.divide(
                h.balance, cat_total, out=np.zeros_like(h.balance), where=cat_total > 0
            )
            withdrawal = amount * proportion
            if h.account_type == IRA_ACCOUNT:
                from_iras += withdrawal
            # Taking everything leaves exactly zero, not a rounding remainder
            # that would hide a path running out.
            h.balance = np.where(
                amount >= cat_total, 0.0, np.maximum(0, h.balance - withdrawal)
            )
        return from_iras


def create_holdings_tracker(
    params: SimulationInput,
    n_simulations: int,
    n_years: int,
    rng: np.random.Generator | None = None,
) -> HoldingsTracker | None:
    """
    Create a HoldingsTracker from SimulationInput if holdings are provided.

    Args:
        params: Simulation input parameters
        n_simulations: Number of simulations
        n_years: Number of years
        rng: Random number generator

    Returns:
        HoldingsTracker if holdings provided, None otherwise (use legacy mode)
    """
    if not params.holdings:
        return None

    return HoldingsTracker(
        holdings=params.holdings,
        n_simulations=n_simulations,
        n_years=n_years,
        withdrawal_strategy=params.withdrawal_strategy,
        return_method=(
            params.return_model
            if params.return_model in ("bootstrap", "block_bootstrap")
            else "bootstrap"
        ),
        rng=rng,
    )
