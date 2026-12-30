"""Monte Carlo simulation engine for retirement planning."""

from datetime import datetime

import numpy as np

from .holdings import (
    create_holdings_tracker,
    is_money,
    is_shortfall,
    return_model_used,
)
from .household_year import HouseholdYear
from .models import AnnuityInput, SimulationInput, SimulationResult, YearBreakdown
from .mortality import generate_alive_mask, generate_joint_alive_mask
from .returns import generate_blended_returns
from .ss_timing import calculate_adjusted_benefit
from .tax import TaxCalculator

# Base year for calendar year calculations
START_YEAR = datetime.now().year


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


def _social_security_by_person(
    scheduled: list[float], alive_by_person: np.ndarray
) -> np.ndarray:
    """Each person's Social Security, with a survivor rule.

    While both are alive, each receives their own benefit. A survivor receives
    the larger of the two (the SSA survivor rule, simplified).

    Args:
        scheduled: Each person's own benefit for the year
        alive_by_person: A row per path and a column per person
    """
    survivor = alive_by_person.any(axis=1) & ~alive_by_person.all(axis=1)
    benefit = np.where(survivor[:, None], max(scheduled), np.array(scheduled))
    return np.where(alive_by_person, benefit, 0.0)


def annuity_payments(annuity: AnnuityInput, primary_alive: np.ndarray) -> np.ndarray:
    """What an annuity pays each year on each path, before tax.

    A life annuity pays while the primary person lives. A guarantee pays until
    it ends, dead or alive, and a fixed period is all guarantee.

    Args:
        primary_alive: A row per path and a column per year
    """
    pays = np.arange(primary_alive.shape[1]) < annuity.guaranteed_years
    if annuity.annuity_type != "fixed_period":
        pays = pays | primary_alive
    return np.where(
        np.broadcast_to(pays, primary_alive.shape), annuity.monthly_payment * 12, 0.0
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
        return_paths: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
    ):
        """Initialize simulator with input parameters.

        ``return_paths`` replaces the generated returns, with the three arrays
        ``generate_blended_returns`` gives.
        """
        self.params = params
        self._rng = np.random.default_rng(params.random_seed)
        self.tax_calc = TaxCalculator(state=params.state)
        self.return_paths: tuple[np.ndarray, ...] | None = None

        # Create holdings tracker if any holding has money in it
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
            expected_shape = (params.n_simulations, n_years)
            paths = tuple(np.asarray(path, dtype=float) for path in return_paths)
            if [path.shape for path in paths] != [expected_shape] * 3:
                raise ValueError(
                    "return_paths must be three arrays of shape "
                    f"{expected_shape}; got {[path.shape for path in paths]}"
                )
            self.return_paths = paths

        # Every run starts from here, so running again gives the same result.
        self._rng_state = self._rng.bit_generator.state

    def _simulate_core(self):
        """
        Core simulation generator that yields progress and final result.

        Yields:
            ("progress", year, total_years) tuples during simulation.
            ("tax", HouseholdYear) when it needs a year's tax. The caller sends
                back what TaxCalculator.calculate_batch_taxes returns.
            ("result", SimulationResult) as the final yield.
        """
        p = self.params

        def monthly_benefit(person, age):
            if person.social_security_basis == "paid":
                return person.social_security_monthly
            return calculate_adjusted_benefit(
                person.social_security_monthly,
                START_YEAR - age,
                person.social_security_start_age,
            )

        primary_ss = monthly_benefit(p, p.current_age)
        spouse_ss = (
            monthly_benefit(p.spouse, p.spouse.age) if p.has_spouse and p.spouse else 0
        )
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
            # A single savings figure, or holdings with nothing in them
            savings = 0.0 if p.holdings else p.total_capital
            paths[:, 0] = savings if is_money(savings) else 0.0

        failure_year = np.full(n_sims, n_years + 1, dtype=float)

        # Generate market returns using selected model and allocation
        # Only needed if NOT using tracker (tracker has its own returns)
        if not self.tracker:
            if self.return_paths is not None:
                price_growth, stock_yields, bond_yields = self.return_paths
            else:
                price_growth, stock_yields, bond_yields = generate_blended_returns(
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
            div_yields = stock_yields + bond_yields

        # Generate mortality masks. Column i says who reaches the start of year
        # i, so someone first marked dead in year i died during year i - 1.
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

        annuity_paid = (
            annuity_payments(p.annuity, primary_alive[:, :n_years])
            if p.has_annuity and p.annuity
            else np.zeros((n_sims, n_years))
        )

        initial_withdrawal_rate = 0.0

        # Yield initial progress
        yield ("progress", 0, n_years, "Preparing simulation")

        # Track year-by-year data for detailed breakdown
        yearly_employment = np.zeros((n_sims, n_years))
        yearly_ss = np.zeros((n_sims, n_years))
        yearly_pension = np.zeros((n_sims, n_years))
        yearly_dividends = np.zeros((n_sims, n_years))
        yearly_annuity = np.zeros((n_sims, n_years))
        yearly_income = np.zeros((n_sims, n_years))
        yearly_withdrawal = np.zeros((n_sims, n_years))
        yearly_reinvested = np.zeros((n_sims, n_years))
        yearly_reinvested_rmd = np.zeros((n_sims, n_years))
        yearly_federal_tax = np.zeros((n_sims, n_years))
        yearly_state_tax = np.zeros((n_sims, n_years))
        yearly_payroll_tax = np.zeros((n_sims, n_years))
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

            # A column per person: the primary, then the spouse if there is one
            masks = (
                [primary_alive]
                if spouse_alive is None
                else [primary_alive, spouse_alive]
            )
            alive_by_person = np.column_stack([mask[:, year] for mask in masks])
            primary_alive_col = alive_by_person[:, 0]
            # Holdings have no owner, so the accounts follow the primary while
            # they live and then the surviving spouse. We know whole ages, so a
            # birth year is the start year minus the age. It sets the age at
            # which required withdrawals start.
            holder = np.where(primary_alive_col, 0, alive_by_person.shape[1] - 1)

            def to_holder(amount, holder=holder, shape=alive_by_person.shape):
                """Give each path's amount to whoever holds the accounts."""
                by_person = np.zeros(shape)
                by_person[np.arange(n_sims), holder] = amount
                return by_person

            holder_age = np.full(n_sims, current_age)
            holder_birth_year = np.full(n_sims, START_YEAR - p.current_age)
            if p.has_spouse and p.spouse:
                holder_age[~primary_alive_col] = p.spouse.age + year
                holder_birth_year[~primary_alive_col] = START_YEAR - p.spouse.age
            inflation_factor = (1.0 + p.inflation_rate) ** year

            # Spending grows with assumed inflation (the engine is nominal)
            spending_need = annual_spending * inflation_factor

            # Calculate income for this year
            # Primary person
            employment = 0.0
            if p.employment_income > 0 and current_age < p.retirement_age:
                years_worked = min(year, p.retirement_age - p.current_age)
                employment = p.employment_income * (
                    (1 + p.employment_growth_rate) ** years_worked
                )

            ss_start_age = getattr(p, "social_security_start_age", 67)
            # Social Security receives a COLA at the assumed inflation rate
            social_security = (
                primary_ss * 12 * inflation_factor
                if current_age >= ss_start_age
                else 0.0
            )
            wages_by_person = [employment]
            ss_scheduled = [social_security]
            pensions = [p.pension_annual]
            ages = [current_age]

            # Spouse
            if p.has_spouse and p.spouse:
                spouse_employment = 0.0
                spouse_ss_scheduled = 0.0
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
                    spouse_ss_scheduled = spouse_ss * 12 * inflation_factor
                wages_by_person.append(spouse_employment)
                ss_scheduled.append(spouse_ss_scheduled)
                pensions.append(p.spouse.pension_annual)
                ages.append(spouse_current_age)

            # Wages and pensions stop at their owner's death: no pension
            # continues to a survivor.
            wages = np.where(alive_by_person, wages_by_person, 0.0)
            pension = np.where(alive_by_person, pensions, 0.0)
            social_security_paid = _social_security_by_person(
                ss_scheduled, alive_by_person
            )
            employment_total = wages.sum(axis=1)
            pension_total = pension.sum(axis=1)
            ss_income = social_security_paid.sum(axis=1)

            # Annuity income. Guaranteed payments after the primary's death go to
            # a living spouse, as the spouse's income. After the last death
            # they are no longer household income, and only the annuity
            # comparison counts them.
            annuity_income = np.where(alive, annuity_paid[:, year], 0.0)

            # Portfolio dividend income
            if self.tracker:
                # Only taxable-account dividends are distributed as cash;
                # traditional and Roth dividends reinvest inside their
                # accounts (via apply_growth) without a taxable event.
                dividends_by_holding = self.tracker.taxable_dividends_by_holding(year)
                dividends = np.where(alive, sum(dividends_by_holding), 0.0)
                qualified, ordinary = self.tracker.split_dividends(dividends_by_holding)
            else:
                # Legacy mode: single taxable portfolio pays out its yield
                dividends = np.where(alive, current_value * div_yields[:, year], 0.0)
                qualified = current_value * stock_yields[:, year]
                ordinary = current_value * bond_yields[:, year]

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
            no_withdrawal = np.zeros(n_sims)

            # Total income including dividends reduces withdrawal needs
            income = total_guaranteed + dividends

            # Net withdrawal needed from portfolio; dead paths stop spending
            # so estates freeze at their value at death.
            net_need = np.where(
                alive,
                np.maximum(0.0, spending_need - income),
                0.0,
            )

            # Withdraw what spending needs, and note what each part is taxed as
            if self.tracker:
                withdrawal_result = self.tracker.withdraw(
                    net_need, holder_age, holder_birth_year, alive=alive
                )
                surplus_rmd = withdrawal_result["reinvested"]
                gains = withdrawal_result["taxable"]
                from_iras = withdrawal_result["traditional_ira"]
                from_workplace_plans = np.maximum(
                    0.0,
                    withdrawal_result["traditional"]
                    + withdrawal_result["traditional_rmd"]
                    - from_iras,
                )
            else:
                # Legacy mode pays dividends as income. Price growth comes
                # before withdrawals and cannot wipe out more than the balance.
                price_return = np.maximum(-1.0, price_growth[:, year])
                growth = np.where(alive, current_value * price_return, 0.0)
                available = current_value + growth + surplus_dividends

                # Unfunded spending realizes no gains.
                funded_need = np.minimum(net_need, available)
                gains = funded_need
                from_iras = from_workplace_plans = no_withdrawal

            # Tax the household. A HouseholdYear is the one form in which it
            # reaches the tax engine. Accounts have no owner here, so what comes
            # out of them, and any annuity, goes to the primary while alive and
            # then to the survivor.
            #
            # Someone first marked dead this year died during last year, when
            # they still had a full year's income. So a couple files jointly
            # through the year of a death, and the survivor alone from the next
            # year, the first in which the dead person's income has stopped.
            #
            # Pensions and annuity payments are taxed in full. The inputs don't
            # say what an annuity cost, so no part of a payment counts as a
            # return of after-tax money.
            yield ("progress", year + 0.35, n_years, "Calculating PolicyEngine taxes")
            tax_results = yield (
                "tax",
                HouseholdYear(
                    year=START_YEAR + year,
                    alone_files_as=(
                        "single"
                        if p.filing_status == "married_filing_jointly"
                        else p.filing_status
                    ),
                    alive=alive_by_person,
                    age=np.broadcast_to(ages, alive_by_person.shape),
                    wages=wages,
                    social_security=social_security_paid,
                    pension=pension + to_holder(annuity_income),
                    ira_withdrawals=to_holder(from_iras),
                    workplace_withdrawals=to_holder(from_workplace_plans),
                    qualified_dividends=to_holder(np.where(alive, qualified, 0.0)),
                    ordinary_dividends=to_holder(np.where(alive, ordinary, 0.0)),
                    long_term_gains=to_holder(gains),
                ),
            )
            # Credits can take income tax below zero. They offset payroll tax,
            # but the household isn't paid a refund beyond that. Such a path
            # pays nothing, so its lines are $0 and still add up to its total.
            estimated_taxes = np.maximum(0.0, tax_results["total_tax"])
            federal_tax, state_tax, payroll_tax = (
                np.where(estimated_taxes > 0, tax_results[name], 0.0)
                for name in ("federal_income_tax", "state_income_tax", "payroll_tax")
            )

            # The portfolio pays the tax that spare income can't. The extra
            # draw for tax isn't taxed, a standard one-iteration simplification.
            tax_need = np.maximum(0.0, estimated_taxes - spare_income)

            if self.tracker:
                # A second withdrawal pass, without re-applying RMDs.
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
                gross_withdrawal = np.minimum(available, funded_need + tax_need)
                new_value = available - gross_withdrawal
                new_value = np.where(is_money(new_value), new_value, 0.0)

            # A path fails in the first year that it needs the portfolio and ends
            # with nothing. With no need, a balance that the market takes under
            # half a cent is no failure, as starting with nothing isn't. A tiny
            # need is rounding: incomes that add up to spending can miss it by a
            # trillionth of a dollar.
            needed = is_shortfall(net_need + tax_need)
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
            yearly_federal_tax[:, year] = federal_tax
            yearly_state_tax[:, year] = state_tax
            yearly_payroll_tax[:, year] = payroll_tax
            yearly_total_tax[:, year] = estimated_taxes
            yearly_income[:, year] = income
            cash_received = income + gross_withdrawal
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
        self._annuity_paid = annuity_paid.sum(axis=1)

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

        # Each figure below is a median across paths. Total income, net income,
        # tax rate and return are worked out on each path first: combining the
        # medians of their parts would mix different paths and can give a figure
        # that no path had.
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
            payroll_tax = float(np.median(yearly_payroll_tax[:, year]))
            total_tax = float(np.median(yearly_total_tax[:, year]))

            total_income = float(np.median(yearly_income[:, year]))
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
                    payroll_tax=payroll_tax,
                    total_tax=total_tax,
                    effective_tax_rate=effective_rate,
                    net_income=net_income,
                )
            )

        result = SimulationResult(
            return_model=return_model_used(p),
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
                reply = self.tax_calc.calculate_batch_taxes(event[1])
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
        taxes = simulators[0].tax_calc.calculate_batch_taxes(
            HouseholdYear.join(requests)
        )
        ends = np.cumsum([len(request.alive) for request in requests])[:-1]
        by_plan = {name: np.split(values, ends) for name, values in taxes.items()}
        replies = [
            {name: values[plan] for name, values in by_plan.items()}
            for plan in range(len(requests))
        ]


def with_a_seed(params: SimulationInput) -> SimulationInput:
    """The plan with a random seed, drawn now if it has none.

    Runs that are compared path by path need to share one, so that each path
    meets the same markets and deaths in every run.
    """
    if params.random_seed is not None:
        return params
    seed = int(np.random.default_rng().integers(2**32))
    return params.model_copy(update={"random_seed": seed})


def run_with_and_without_annuity(
    params: SimulationInput,
) -> tuple[SimulationResult, SimulationResult, np.ndarray, np.ndarray]:
    """Simulate a plan, and the same plan without its annuity.

    Both see the same markets and deaths. An annuity uses no random draws, so
    sharing a seed is enough.

    Returns:
        The plan's result and the result without the annuity. Then, for each
        path, the withdrawals after tax without the annuity, and what the
        annuity pays.
    """
    if not params.has_annuity:
        raise ValueError("The plan has no annuity to compare")

    params = with_a_seed(params)
    without = params.model_copy(update={"has_annuity": False, "annuity": None})
    simulators = [MonteCarloSimulator(params), MonteCarloSimulator(without)]
    result, portfolio_result = run_together(simulators)
    return (
        result,
        portfolio_result,
        simulators[1]._net_withdrawn,
        simulators[0]._annuity_paid,
    )


def compare_to_annuity(
    portfolio_result: SimulationResult,
    annuity: AnnuityInput,
    n_years: int,
    net_withdrawn: np.ndarray,
    annuity_paid: np.ndarray,
) -> dict:
    """Compare a portfolio's withdrawals with an annuity's payments, path by path.

    Withdrawals are after the household's tax and annuity payments are before
    it. Neither side counts what the annuity costs or the savings left over.

    Args:
        portfolio_result: The plan without the annuity, which would otherwise
            count on both sides
        n_years: The plan's years. Payments after them don't count.
        net_withdrawn: Each path's withdrawals after tax, in that same plan
        annuity_paid: What the annuity pays on each of the same paths
    """
    median_withdrawn = portfolio_result.net_withdrawn_median
    if median_withdrawn is None:
        raise ValueError(
            "This result was saved by an earlier release, without after-tax "
            "withdrawals. Run the simulation again to compare it to an annuity."
        )

    guaranteed_years = min(annuity.guaranteed_years, n_years)
    median_paid = float(np.median(annuity_paid))
    n_paths = len(net_withdrawn)
    # Equal totals can differ by a rounding error, which isn't being ahead.
    ahead = int(np.sum(is_shortfall(net_withdrawn - annuity_paid)))
    succeeds = round(portfolio_result.success_rate * n_paths)

    return {
        "annuity_type": annuity.annuity_type,
        "annuity_guaranteed_years": guaranteed_years,
        "annuity_total_guaranteed": (
            annuity.monthly_payment * 12 * guaranteed_years
            if guaranteed_years
            else None
        ),
        "annuity_median_total_paid": median_paid,
        "probability_simulation_beats_annuity": ahead / n_paths,
        "simulation_median_total_income": median_withdrawn,
        # Only what was measured, so it holds for every plan.
        "comparison_summary": (
            "Without the annuity, the portfolio's withdrawals after tax add up "
            "to more than the annuity pays before tax in "
            f"{ahead:,} of {n_paths:,} simulated paths. The median is "
            f"${median_withdrawn:,.0f} of withdrawals and ${median_paid:,.0f} of "
            "annuity payments. Without the annuity, the plan succeeds in "
            f"{succeeds:,} of {n_paths:,} paths."
        ),
    }
