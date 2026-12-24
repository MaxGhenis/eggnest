"""Monte Carlo simulation engine for retirement planning."""

from datetime import datetime

import numpy as np

from .holdings import HALF_CENT, create_holdings_tracker
from .models import SimulationInput, SimulationResult, YearBreakdown
from .mortality import generate_alive_mask, generate_joint_alive_mask
from .returns import generate_blended_returns
from .tax import TaxCalculator

# Base year for calendar year calculations
START_YEAR = datetime.now().year

# A shortfall counts once it is over half a cent. The millionth of a dollar is
# room for float error: $30,000 - $29,999.995 is a trillionth of a dollar over
# 0.005. The error stays far below this for any household.
SHORTFALL = HALF_CENT + 1e-6


def _display_progress_year(raw_year: float, total_years: int) -> int:
    """Convert fractional internal progress into a human-readable year number."""
    if raw_year <= 0:
        return 0
    if raw_year >= total_years:
        return total_years
    if float(raw_year).is_integer():
        return int(raw_year)
    return min(total_years, int(raw_year) + 1)


def _year_progress_summary(
    paths: np.ndarray,
    year_index: int,
    age: int,
    active: np.ndarray,
    taxes: np.ndarray,
    withdrawals: np.ndarray,
) -> dict[str, float | int]:
    """Build a small progress payload from the latest completed simulated year."""
    values = paths[:, year_index]
    p25, p50, p75 = np.percentile(values, [25, 50, 75])
    return {
        "year": year_index,
        "age": age,
        "median_portfolio": float(p50),
        "p25_portfolio": float(p25),
        "p75_portfolio": float(p75),
        "active_paths": int(np.sum(active)),
        "median_tax": float(np.median(taxes)),
        "median_withdrawal": float(np.median(withdrawals)),
    }


def _household_social_security(
    n_sims: int,
    primary_scheduled: float,
    spouse_scheduled: float,
    primary_alive: np.ndarray,
    spouse_alive: np.ndarray | None,
) -> np.ndarray:
    """Household Social Security income with a survivor rule.

    Both members alive: sum of the two scheduled benefits. Exactly one alive:
    the survivor receives the larger of the two scheduled benefits (the SSA
    survivor rule, simplified). Neither alive: zero.
    """
    primary = np.full(n_sims, float(primary_scheduled))
    if spouse_alive is None:
        return np.where(primary_alive, primary, 0.0)
    spouse = np.full(n_sims, float(spouse_scheduled))
    both = primary_alive & spouse_alive
    exactly_one = primary_alive ^ spouse_alive
    return np.where(
        both,
        primary + spouse,
        np.where(exactly_one, np.maximum(primary, spouse), 0.0),
    )


class MonteCarloSimulator:
    """
    Monte Carlo simulator for retirement planning.

    Features:
    - Vectorized calculations for performance
    - Tax-aware withdrawal modeling using PolicyEngine-US
    - Mortality-adjusted outcomes
    - Spouse/joint modeling
    - Multiple income sources (employment, SS, pension, annuity)
    """

    def __init__(
        self,
        params: SimulationInput,
        return_paths: tuple[np.ndarray, np.ndarray] | None = None,
    ):
        """Initialize simulator with input parameters."""
        self.params = params
        self._rng = np.random.default_rng(params.random_seed)
        self.tax_calc = TaxCalculator(state=params.state)
        self.return_paths: tuple[np.ndarray, np.ndarray] | None = None

        # Create holdings tracker if holdings are provided
        n_years = params.max_age - params.current_age
        self.tracker = create_holdings_tracker(
            params=params,
            n_simulations=params.n_simulations,
            n_years=n_years,
            rng=self._rng,
        )
        if return_paths is not None:
            if self.tracker:
                raise ValueError(
                    "return_paths are only supported for simple portfolio mode"
                )
            price_growth, div_yields = (
                np.asarray(return_paths[0], dtype=float),
                np.asarray(return_paths[1], dtype=float),
            )
            expected_shape = (params.n_simulations, n_years)
            if (
                price_growth.shape != expected_shape
                or div_yields.shape != expected_shape
            ):
                raise ValueError(
                    "return_paths must have shape "
                    f"{expected_shape}; got {price_growth.shape} and {div_yields.shape}"
                )
            self.return_paths = (price_growth, div_yields)

        # Every run starts from here, so running again gives the same result.
        self._rng_state = self._rng.bit_generator.state

    def _simulate_core(self):
        """
        Core simulation generator that yields progress and final result.

        Yields:
            ("progress", year, total_years) tuples during simulation.
            ("tax", arguments) when it needs a year's tax. The caller sends
                back what TaxCalculator.calculate_batch_taxes returns.
            ("result", SimulationResult) as the final yield.
        """
        p = self.params
        n_years = p.max_age - p.current_age
        n_sims = p.n_simulations

        annual_spending = p.annual_spending

        self._rng.bit_generator.state = self._rng_state

        # Initialize paths
        paths = np.zeros((n_sims, n_years + 1))
        if self.tracker:
            self.tracker.reset()
            # Use tracker for holdings-based portfolio
            paths[:, 0] = self.tracker.total_balance
        else:
            # Legacy mode: single total_capital
            paths[:, 0] = p.total_capital if p.total_capital >= HALF_CENT else 0.0

        failure_year = np.full(n_sims, n_years + 1, dtype=float)

        # Generate market returns using selected model and allocation
        # Only needed if NOT using tracker (tracker has its own returns)
        if not self.tracker:
            if self.return_paths is not None:
                price_growth, div_yields = self.return_paths
            else:
                price_growth, div_yields = generate_blended_returns(
                    n_simulations=n_sims,
                    n_years=n_years,
                    stock_allocation=p.stock_allocation,
                    method=p.return_model,
                    expected_stock_return=p.expected_return,
                    stock_volatility=p.return_volatility,
                    stock_index=p.stock_index,
                    bond_index=p.bond_index,
                    dividend_yield=p.dividend_yield,
                    rng=self._rng,
                )
        # Generate mortality masks
        if p.include_mortality:
            if p.has_spouse and p.spouse:
                primary_alive, spouse_alive, either_alive = generate_joint_alive_mask(
                    n_sims,
                    n_years,
                    p.current_age,
                    p.gender,
                    p.spouse.age,
                    p.spouse.gender,
                    self._rng,
                )
            else:
                either_alive = generate_alive_mask(
                    n_sims, n_years, p.current_age, p.gender, self._rng
                )
                primary_alive = either_alive
                spouse_alive = None
        else:
            either_alive = np.ones((n_sims, n_years + 1), dtype=bool)
            primary_alive = either_alive
            # Without mortality the spouse is always alive; a None mask would
            # silently drop spouse income from the household.
            spouse_alive = either_alive if (p.has_spouse and p.spouse) else None

        initial_withdrawal_rate = 0.0

        # Yield initial progress
        yield ("progress", 0, n_years, "Preparing simulation")

        # Track year-by-year data for detailed breakdown
        yearly_employment = np.zeros((n_sims, n_years))
        yearly_ss = np.zeros((n_sims, n_years))
        yearly_pension = np.zeros((n_sims, n_years))
        yearly_dividends = np.zeros((n_sims, n_years))
        yearly_annuity = np.zeros((n_sims, n_years))
        yearly_withdrawal = np.zeros((n_sims, n_years))
        yearly_reinvested = np.zeros((n_sims, n_years))
        yearly_reinvested_rmd = np.zeros((n_sims, n_years))
        yearly_federal_tax = np.zeros((n_sims, n_years))
        yearly_state_tax = np.zeros((n_sims, n_years))
        yearly_total_tax = np.zeros((n_sims, n_years))
        yearly_tax_rate = np.zeros((n_sims, n_years))
        yearly_net_income = np.zeros((n_sims, n_years))
        yearly_return = np.full((n_sims, n_years), np.nan)

        # Process year by year
        for year in range(n_years):
            current_age = p.current_age + year
            current_value = paths[:, year]

            # Once every path has died, carry the frozen estates forward. A
            # living path with no balance still has income and pays tax.
            alive = either_alive[:, year]
            if not np.any(alive):
                paths[:, year + 1] = current_value
                yield ("progress", year + 1, n_years, "Year complete")
                continue
            active = (current_value > 0) & alive

            yield ("progress", year + 0.15, n_years, "Preparing yearly cash flows")

            primary_alive_col = primary_alive[:, year]
            spouse_alive_col = (
                spouse_alive[:, year] if spouse_alive is not None else None
            )
            # Holdings have no owner, so the accounts follow the primary while
            # they live and then the surviving spouse. We know whole ages, so a
            # birth year is the start year minus the age. It sets the age at
            # which required withdrawals start.
            holder_age = np.full(n_sims, current_age)
            holder_birth_year = np.full(n_sims, START_YEAR - p.current_age)
            if p.has_spouse and p.spouse:
                holder_age[~primary_alive_col] = p.spouse.age + year
                holder_birth_year[~primary_alive_col] = START_YEAR - p.spouse.age
            inflation_factor = (1.0 + p.inflation_rate) ** year

            # Spending grows with assumed inflation (the engine is nominal)
            spending_need = annual_spending * inflation_factor

            # Calculate income for this year
            # Primary person; income stops at death
            employment = 0.0
            if p.employment_income > 0 and current_age < p.retirement_age:
                years_worked = min(year, p.retirement_age - p.current_age)
                employment = p.employment_income * (
                    (1 + p.employment_growth_rate) ** years_worked
                )
            employment = np.where(primary_alive_col, employment, 0.0)

            ss_start_age = getattr(p, "social_security_start_age", 67)
            # Social Security receives a COLA at the assumed inflation rate
            social_security = (
                p.social_security_monthly * 12 * inflation_factor
                if current_age >= ss_start_age
                else 0.0
            )
            pension = np.where(primary_alive_col, p.pension_annual, 0.0)

            # Spouse income; stops at death (no survivor pension continuation)
            spouse_employment = 0.0
            spouse_ss_scheduled = 0.0
            spouse_pension = 0.0
            if p.has_spouse and p.spouse:
                spouse_current_age = p.spouse.age + year
                if (
                    p.spouse.employment_income > 0
                    and spouse_current_age < p.spouse.retirement_age
                ):
                    years_worked = min(year, p.spouse.retirement_age - p.spouse.age)
                    spouse_employment = p.spouse.employment_income * (
                        (1 + p.spouse.employment_growth_rate) ** years_worked
                    )
                spouse_ss_start = getattr(p.spouse, "social_security_start_age", 67)
                if spouse_current_age >= spouse_ss_start:
                    spouse_ss_scheduled = (
                        p.spouse.social_security_monthly * 12 * inflation_factor
                    )
                spouse_pension = p.spouse.pension_annual
                if spouse_alive_col is not None:
                    spouse_employment = np.where(
                        spouse_alive_col, spouse_employment, 0.0
                    )
                    spouse_pension = np.where(spouse_alive_col, spouse_pension, 0.0)

            # Household Social Security with the survivor rule applied
            ss_income = _household_social_security(
                n_sims,
                social_security,
                spouse_ss_scheduled,
                primary_alive_col,
                spouse_alive_col,
            )

            # Annuity income
            annuity_income = 0.0
            if p.has_annuity and p.annuity:
                if p.annuity.annuity_type == "fixed_period":
                    if year < p.annuity.guarantee_years:
                        annuity_income = p.annuity.monthly_payment * 12
                elif p.annuity.annuity_type == "life_with_guarantee":
                    # Pay if within guarantee period OR primary is alive
                    annuity_income = p.annuity.monthly_payment * 12
                    if year >= p.annuity.guarantee_years:
                        # Only pay if primary alive after guarantee
                        annuity_income = np.where(
                            primary_alive[:, year], annuity_income, 0
                        )
                else:  # life_only
                    annuity_income = np.where(
                        primary_alive[:, year], p.annuity.monthly_payment * 12, 0
                    )

            # A guarantee that outlives the household pays its estate, which is
            # not household income.
            annuity_income = np.where(alive, annuity_income, 0.0)

            # Portfolio dividend income
            if self.tracker:
                # Only taxable-account dividends are distributed as cash;
                # traditional and Roth dividends reinvest inside their
                # accounts (via apply_growth) without a taxable event.
                dividends_by_holding = self.tracker.taxable_dividends_by_holding(year)
                dividends = np.where(alive, sum(dividends_by_holding), 0.0)
            else:
                # Legacy mode: single taxable portfolio pays out its yield
                dividends = np.where(alive, current_value * div_yields[:, year], 0.0)

            employment_total = employment + spouse_employment
            pension_total = pension + spouse_pension
            # Both are taxed in full as private pension income. The inputs don't
            # say what an annuity cost, so no part of a payment counts as a
            # return of after-tax money. Each is zero where nobody is alive.
            taxable_pension = np.asarray(pension_total + annuity_income).flatten()

            # Total guaranteed income (not including dividends)
            total_guaranteed = (
                employment_total + ss_income + pension_total + annuity_income
            )
            if year == 0 and p.total_capital > 0:
                # Everyone starts alive, so guaranteed income is identical
                # across paths. The initial rate excludes dividends and taxes.
                initial_net_need = max(0.0, annual_spending - total_guaranteed[0])
                initial_withdrawal_rate = initial_net_need / p.total_capital * 100

            # Guaranteed income pays for spending first, then dividends. The
            # dividends left over go back into the portfolio (dead paths have
            # none). Guaranteed income left after spending pays tax before the
            # portfolio does. What is left after that stays outside: the model
            # has no saving from income.
            #
            # The gross surplus goes back. The tax call below already taxes
            # every dividend and the whole RMD, and any of that tax that spare
            # income can't pay leaves the portfolio as a withdrawal. So each
            # year, apart from price growth:
            #   after = before - gross_withdrawal + reinvested
            spare_income = np.maximum(0.0, total_guaranteed - spending_need)
            surplus_dividends = np.maximum(
                0.0, dividends - np.maximum(0.0, spending_need - total_guaranteed)
            )
            surplus_rmd = np.zeros(n_sims)

            # Total income including dividends reduces withdrawal needs
            total_income_for_spending = total_guaranteed + dividends

            # Net withdrawal needed from portfolio; dead paths stop spending
            # so estates freeze at their value at death.
            net_need = np.where(
                alive,
                np.maximum(0.0, spending_need - total_income_for_spending),
                0.0,
            )

            # Handle withdrawals and taxes
            if self.tracker:
                # Use tracker to withdraw with proper tax treatment
                withdrawal_result = self.tracker.withdraw(
                    net_need, holder_age, holder_birth_year, alive=alive
                )
                surplus_rmd = withdrawal_result["reinvested"]

                # Traditional withdrawals are ordinary income (add to employment income)
                trad_withdrawals = (
                    withdrawal_result["traditional"]
                    + withdrawal_result["traditional_rmd"]
                )
                ordinary_income = employment_total + trad_withdrawals

                yield (
                    "progress",
                    year + 0.35,
                    n_years,
                    "Calculating PolicyEngine taxes",
                )
                tax_results = yield (
                    "tax",
                    {
                        "capital_gains_array": np.asarray(
                            withdrawal_result["taxable"]
                        ).flatten(),
                        "social_security_array": np.asarray(ss_income).flatten(),
                        "ages": holder_age,
                        "filing_status": p.filing_status,
                        "dividend_income_array": np.asarray(dividends).flatten(),
                        "employment_income_array": np.asarray(
                            ordinary_income
                        ).flatten(),
                        "pension_income_array": taxable_pension,
                        "year": START_YEAR + year,
                    },
                )

                estimated_taxes = np.asarray(tax_results["total_tax"]).flatten()
                estimated_taxes = np.where(alive, np.maximum(0, estimated_taxes), 0.0)

                # The portfolio pays the tax that spare income can't: take a
                # second withdrawal pass (without re-applying RMDs). The tax on
                # this second withdrawal is approximated as zero, a standard
                # one-iteration simplification.
                tax_need = np.maximum(0.0, estimated_taxes - spare_income)
                tax_withdrawal = self.tracker.withdraw(
                    tax_need,
                    holder_age,
                    holder_birth_year,
                    alive=alive,
                    apply_rmd=False,
                )

                # Dividends arrive through the year, so the surplus joins after
                # growth, as it does inside retirement accounts. It pays any
                # tax the rest of the portfolio couldn't.
                self.tracker.apply_growth(year, alive=alive)
                self.tracker.reinvest_dividends(surplus_dividends, dividends_by_holding)
                late_tax_withdrawal = self.tracker.withdraw(
                    np.maximum(0.0, tax_need - tax_withdrawal["total"]),
                    holder_age,
                    holder_birth_year,
                    alive=alive,
                    apply_rmd=False,
                )
                gross_withdrawal = (
                    withdrawal_result["total"]
                    + tax_withdrawal["total"]
                    + late_tax_withdrawal["total"]
                )
                self.tracker.clear_leftovers()
                new_value = self.tracker.total_balance

            else:
                # Legacy mode pays dividends as income. Price growth comes
                # before withdrawals and cannot wipe out more than the balance.
                price_return = np.maximum(-1.0, price_growth[:, year])
                growth = np.where(alive, current_value * price_return, 0.0)
                available = current_value + growth + surplus_dividends

                # Unfunded spending realizes no gains. As in holdings mode,
                # estimate tax once, without taxing the extra draw for tax.
                funded_need = np.minimum(net_need, available)
                yield (
                    "progress",
                    year + 0.35,
                    n_years,
                    "Calculating PolicyEngine taxes",
                )
                tax_results = yield (
                    "tax",
                    {
                        "capital_gains_array": funded_need,
                        "social_security_array": np.asarray(ss_income).flatten(),
                        "ages": holder_age,
                        "filing_status": p.filing_status,
                        "dividend_income_array": np.asarray(dividends).flatten(),
                        "employment_income_array": np.asarray(
                            employment_total
                        ).flatten(),
                        "pension_income_array": taxable_pension,
                        "year": START_YEAR + year,
                    },
                )
                estimated_taxes = np.asarray(tax_results["total_tax"]).flatten()
                estimated_taxes = np.where(alive, np.maximum(0, estimated_taxes), 0.0)

                tax_need = np.maximum(0.0, estimated_taxes - spare_income)

                gross_withdrawal = np.minimum(available, funded_need + tax_need)
                new_value = available - gross_withdrawal
                new_value = np.where(new_value < HALF_CENT, 0.0, new_value)

            # A path fails in the first year that it needs the portfolio and ends
            # with nothing. With no need, a balance that the market takes under
            # half a cent is no failure, as starting with nothing isn't. A tiny
            # need is rounding: incomes that add up to spending can miss it by a
            # trillionth of a dollar.
            needed = net_need + tax_need > SHORTFALL
            depleted = alive & (new_value <= 0) & needed
            depleted_mask = depleted & (failure_year > year)
            failure_year[depleted_mask] = year + 1

            # Update paths
            paths[:, year + 1] = new_value

            # Store yearly breakdown data
            yearly_employment[:, year] = employment_total
            yearly_ss[:, year] = ss_income
            yearly_pension[:, year] = pension_total
            yearly_dividends[:, year] = dividends
            yearly_annuity[:, year] = annuity_income
            yearly_withdrawal[:, year] = gross_withdrawal
            reinvested = surplus_dividends + surplus_rmd
            yearly_reinvested[:, year] = reinvested
            yearly_reinvested_rmd[:, year] = surplus_rmd
            yearly_federal_tax[:, year] = np.asarray(
                tax_results["federal_income_tax"]
            ).flatten()
            yearly_state_tax[:, year] = np.asarray(
                tax_results["state_income_tax"]
            ).flatten()
            yearly_total_tax[:, year] = estimated_taxes
            cash_received = (
                yearly_employment[:, year]
                + yearly_ss[:, year]
                + yearly_pension[:, year]
                + yearly_dividends[:, year]
                + yearly_annuity[:, year]
                + yearly_withdrawal[:, year]
            )
            yearly_net_income[:, year] = cash_received - estimated_taxes
            # Withdrawals are taxed too, so they belong in the denominator.
            np.divide(
                estimated_taxes,
                cash_received,
                out=yearly_tax_rate[:, year],
                where=cash_received > 0,
            )
            yearly_return[active, year] = (
                new_value + gross_withdrawal - reinvested - current_value
            )[active] / current_value[active]

            # Yield progress after each year, including a small partial result
            # so clients can show useful output while the full run continues.
            yield (
                "progress",
                year + 1,
                n_years,
                "Year complete",
                _year_progress_summary(
                    paths=paths,
                    year_index=year + 1,
                    age=current_age + 1,
                    active=active,
                    taxes=estimated_taxes,
                    withdrawals=gross_withdrawal,
                ),
            )

        # Lifetime totals add up the yearly figures. What withdrawals leave to
        # spend is what they pay out, less an RMD put back and the tax they
        # pay. Taking off the whole year's tax, down to zero, gives that:
        # when spare income pays some of the tax, spending needs nothing from
        # withdrawals, so nothing is left either way. When the withdrawal
        # can't pay all of it, other income pays the rest.
        total_withdrawn = yearly_withdrawal.sum(axis=1)
        total_taxes = yearly_total_tax.sum(axis=1)
        total_reinvested = yearly_reinvested.sum(axis=1)
        net_withdrawn = np.maximum(
            0.0, yearly_withdrawal - yearly_reinvested_rmd - yearly_total_tax
        ).sum(axis=1)

        # Store per-path arrays for downstream use (e.g., annuity comparison)
        self._total_withdrawn = total_withdrawn
        self._total_taxes = total_taxes
        self._net_withdrawn = net_withdrawn

        # Calculate results
        final_values = paths[:, -1]

        # Dead paths stop spending, so depletion can only happen while the
        # household is alive: success = never depleted before death or horizon.
        success_mask = failure_year > n_years

        self._paths = paths
        self._failure_year = failure_year
        self._success_mask = success_mask
        self._final_values = final_values

        success_rate = float(np.mean(success_mask))

        # Percentile paths for charting (sampled at yearly intervals)
        path_bands = np.percentile(paths, [5, 25, 50, 75, 95], axis=0)
        percentile_paths = {
            key: [float(value) for value in band]
            for key, band in zip(
                ["p5", "p25", "p50", "p75", "p95"], path_bands, strict=True
            )
        }

        # Median depletion age
        depleted_sims = failure_year[failure_year <= n_years]
        median_depletion_age = (
            int(p.current_age + np.median(depleted_sims))
            if len(depleted_sims) > 0
            else None
        )

        # Exclude the no-failure sentinel (n_years + 1) even when it is <= 10.
        prob_10_year_failure = float(np.mean(failure_year <= min(10, n_years)))

        # Each figure below is a median across paths. Net income, tax rate and
        # return are worked out on each path first: combining the medians of
        # their parts would mix different paths and can give a figure that no
        # path had.
        year_breakdown = []
        for year in range(n_years):
            current_age = p.current_age + year
            portfolio_start = float(np.median(paths[:, year]))
            portfolio_end = float(np.median(paths[:, year + 1]))

            # Get median values for this year
            employment = float(np.median(yearly_employment[:, year]))
            ss = float(np.median(yearly_ss[:, year]))
            pension_val = float(np.median(yearly_pension[:, year]))
            divs = float(np.median(yearly_dividends[:, year]))
            annuity_val = float(np.median(yearly_annuity[:, year]))
            withdrawal = float(np.median(yearly_withdrawal[:, year]))
            reinvested = float(np.median(yearly_reinvested[:, year]))
            fed_tax = float(np.median(yearly_federal_tax[:, year]))
            state_tax = float(np.median(yearly_state_tax[:, year]))
            total_tax = float(np.median(yearly_total_tax[:, year]))

            total_income = employment + ss + pension_val + divs + annuity_val
            net_income = float(np.median(yearly_net_income[:, year]))
            effective_rate = float(np.median(yearly_tax_rate[:, year]))
            # Paths that began the year with no balance, or after death, have
            # no return.
            returns = yearly_return[~np.isnan(yearly_return[:, year]), year]
            portfolio_return = float(np.median(returns)) if len(returns) else 0.0

            year_breakdown.append(
                YearBreakdown(
                    age=current_age,
                    year_index=year,
                    portfolio_start=portfolio_start,
                    portfolio_end=portfolio_end,
                    portfolio_return=portfolio_return,
                    employment_income=employment,
                    social_security=ss,
                    pension=pension_val,
                    dividends=divs,
                    annuity=annuity_val,
                    total_income=total_income,
                    withdrawal=withdrawal,
                    reinvested=reinvested,
                    federal_tax=fed_tax,
                    state_tax=state_tax,
                    total_tax=total_tax,
                    effective_tax_rate=effective_rate,
                    net_income=net_income,
                )
            )

        result = SimulationResult(
            success_rate=success_rate,
            median_final_value=float(np.median(final_values)),
            mean_final_value=float(np.mean(final_values)),
            percentiles={
                "p5": float(np.percentile(final_values, 5)),
                "p25": float(np.percentile(final_values, 25)),
                "p50": float(np.percentile(final_values, 50)),
                "p75": float(np.percentile(final_values, 75)),
                "p95": float(np.percentile(final_values, 95)),
            },
            median_depletion_age=median_depletion_age,
            median_depletion_year=(
                float(np.median(depleted_sims)) if len(depleted_sims) > 0 else None
            ),
            total_withdrawn_median=float(np.median(total_withdrawn)),
            total_taxes_median=float(np.median(total_taxes)),
            net_withdrawn_median=float(np.median(net_withdrawn)),
            total_reinvested_median=float(np.median(total_reinvested)),
            percentile_paths=percentile_paths,
            year_breakdown=year_breakdown,
            initial_withdrawal_rate=initial_withdrawal_rate,
            prob_10_year_failure=prob_10_year_failure,
        )

        # Yield final result
        yield ("result", result)

    def _events(self):
        """The core's events, with its tax requests answered."""
        steps = self._simulate_core()
        reply = None
        while True:
            try:
                event = steps.send(reply)
            except StopIteration:
                return
            reply = None
            if event[0] == "tax":
                reply = self.tax_calc.calculate_batch_taxes(**event[1])
            else:
                yield event

    def run_with_progress(self):
        """
        Run the Monte Carlo simulation with progress updates.

        Yields progress events during simulation and a complete event at the end.
        Each progress event includes an integer display year plus a fractional
        progress value.
        Final complete event: {"type": "complete", "result": SimulationResult}
        """
        for event in self._events():
            if event[0] == "progress":
                raw_year = float(event[1])
                progress = raw_year / event[2] if event[2] else 0
                yield {
                    "type": "progress",
                    "year": _display_progress_year(raw_year, event[2]),
                    "total_years": event[2],
                    "progress": max(0, min(1, progress)),
                    "message": event[3] if len(event) > 3 else None,
                    "year_summary": event[4] if len(event) > 4 else None,
                }
            elif event[0] == "result":
                yield {"type": "complete", "result": event[1].model_dump()}

    def run(self) -> SimulationResult:
        """Run the Monte Carlo simulation."""
        for event in self._events():
            if event[0] == "result":
                return event[1]
        # Should never reach here, but satisfy type checker
        raise RuntimeError("Simulation did not produce a result")


def run_together(simulators: list[MonteCarloSimulator]) -> list[SimulationResult]:
    """Run plans that share a state, filing status, horizon and set of deaths.

    Each result is the same as from ``run()``. PolicyEngine has a large fixed
    cost per call, so one call a year for all the plans takes less time than
    one each.
    """
    if len({simulator.params.state for simulator in simulators}) > 1:
        raise ValueError("Plans run together must share one state")
    steps = [simulator._simulate_core() for simulator in simulators]
    replies: list[dict | None] = [None] * len(steps)
    while True:
        events = []
        for step, reply in zip(steps, replies, strict=True):
            event = step.send(reply)
            while event[0] == "progress":
                event = next(step)
            events.append(event)
        if all(kind == "result" for kind, _ in events):
            return [result for _, result in events]
        if any(kind == "result" for kind, _ in events):
            raise ValueError("Plans run together must need tax in the same years")

        requests = [request for _, request in events]
        shared, columns = {}, {}
        for name, value in requests[0].items():
            values = [request[name] for request in requests]
            if isinstance(value, np.ndarray):
                columns[name] = np.concatenate(values)
            elif all(other == value for other in values):
                shared[name] = value
            else:
                raise ValueError(f"Plans run together must share one {name}")

        # Many paths have the same income, such as every one where the
        # household has died. PolicyEngine sees each combination once.
        _, first, which = np.unique(
            np.column_stack(list(columns.values())),
            axis=0,
            return_index=True,
            return_inverse=True,
        )
        taxes = simulators[0].tax_calc.calculate_batch_taxes(
            **shared, **{name: column[first] for name, column in columns.items()}
        )
        sizes = [len(request["capital_gains_array"]) for request in requests]
        paths = np.split(which.reshape(-1), np.cumsum(sizes)[:-1])
        replies = [
            {name: np.asarray(value)[rows] for name, value in taxes.items()}
            for rows in paths
        ]


def run_with_and_without_annuity(
    params: SimulationInput,
) -> tuple[SimulationResult, SimulationResult, np.ndarray]:
    """Simulate a plan, and the same plan without its annuity.

    Both see the same markets and deaths. An annuity uses no random draws, so
    sharing a seed is enough.

    Returns:
        The plan's result, then the result and each path's withdrawals after
        tax without the annuity.
    """
    if not params.has_annuity:
        simulator = MonteCarloSimulator(params)
        result = simulator.run()
        return result, result, simulator._net_withdrawn

    if params.random_seed is None:
        seed = int(np.random.default_rng().integers(2**32))
        params = params.model_copy(update={"random_seed": seed})
    without = params.model_copy(update={"has_annuity": False, "annuity": None})
    simulators = [MonteCarloSimulator(params), MonteCarloSimulator(without)]
    result, portfolio_result = run_together(simulators)
    return result, portfolio_result, simulators[1]._net_withdrawn


def compare_to_annuity(
    simulation_result: SimulationResult,
    annuity_monthly_payment: float,
    annuity_guarantee_years: int,
    n_years: int,
    net_withdrawn: np.ndarray | None = None,
) -> dict:
    """Compare simulation results to an annuity option.

    The guaranteed total is what the insurer pays, before the household's tax.

    Args:
        simulation_result: The portfolio's side: the plan without the annuity,
            which would otherwise count on both sides.
        net_withdrawn: Per-path withdrawals after tax from the simulator.
            When provided, the actual fraction of paths beating the annuity
            is computed instead of a heuristic estimate.
    """
    annuity_total = annuity_monthly_payment * 12 * annuity_guarantee_years

    # Withdrawals after tax, from the same per-path totals as the share below
    sim_total = simulation_result.net_withdrawn_median
    if sim_total is None:
        raise ValueError(
            "This result was saved by an earlier release, without after-tax "
            "withdrawals. Run the simulation again to compare it to an annuity."
        )

    # Compute real probability from path-level data
    if net_withdrawn is not None:
        prob_beats = float(np.mean(net_withdrawn > annuity_total))
    else:
        # Fallback: simple estimate from median
        prob_beats = float(sim_total > annuity_total) * 0.5 + 0.25

    # Summarize the modeled comparison without suggesting an action.
    if simulation_result.success_rate > 0.9 and prob_beats > 0.6:
        comparison_summary = (
            "Without the annuity, portfolio withdrawals after tax exceed its "
            f"guarantee total before tax in {prob_beats:.0%} of simulated paths, with low "
            "modeled depletion risk."
        )
    elif simulation_result.success_rate < 0.7:
        comparison_summary = (
            "Without the annuity, the portfolio shows material depletion risk; "
            "the annuity guarantee total before tax is shown for comparison."
        )
    else:
        comparison_summary = (
            "The modeled comparison is mixed: without the annuity, portfolio "
            "outcomes vary materially across simulated market paths."
        )

    return {
        "annuity_total_guaranteed": annuity_total,
        "probability_simulation_beats_annuity": prob_beats,
        "simulation_median_total_income": sim_total,
        "comparison_summary": comparison_summary,
    }
