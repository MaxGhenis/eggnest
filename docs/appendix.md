# Technical Appendix

## A. Return Distribution Parameters

Historical return distributions are calibrated from Shiller's data (1928-2024) and Damodaran's annual updates.

### Stock Returns (S&P 500)

| Statistic | Value |
|-----------|-------|
| Arithmetic Mean | 11.7% |
| Geometric Mean | 9.8% |
| Standard Deviation | 19.8% |
| Simulation Mean | 7.0% |
| Simulation Std | 18.0% |

We use conservative estimates (7% mean) to account for potential lower future returns compared to historical averages.

### Bond Returns (10-Year Treasury)

| Statistic | Value |
|-----------|-------|
| Arithmetic Mean | 5.2% |
| Geometric Mean | 5.0% |
| Standard Deviation | 7.8% |
| Simulation Mean | 3.0% |
| Simulation Std | 6.0% |

## B. Complete RMD Table

IRS Uniform Lifetime Table (2024):

| Age | Factor | Age | Factor | Age | Factor |
|-----|--------|-----|--------|-----|--------|
| 72 | 27.4 | 82 | 18.5 | 92 | 10.2 |
| 73 | 26.5 | 83 | 17.7 | 93 | 9.6 |
| 74 | 25.5 | 84 | 16.8 | 94 | 9.1 |
| 75 | 24.6 | 85 | 16.0 | 95 | 8.6 |
| 76 | 23.7 | 86 | 15.2 | 96 | 8.1 |
| 77 | 22.9 | 87 | 14.4 | 97 | 7.6 |
| 78 | 22.0 | 88 | 13.7 | 98 | 7.1 |
| 79 | 21.1 | 89 | 12.9 | 99 | 6.7 |
| 80 | 20.2 | 90 | 12.2 | 100 | 6.3 |
| 81 | 19.4 | 91 | 11.5 | 101+ | 5.9 |

## C. Embedded Mortality Assumptions

For a person alive at the listed age, Eggnest assumes the following probabilities of death within one year. These values come from `api/eggnest/mortality.py`. Their original source is unknown ([issue #35](https://github.com/MaxGhenis/eggnest/issues/35)).

| Age | Male | Female |
|-----|------|--------|
| 65 | 0.01564 | 0.00964 |
| 70 | 0.02268 | 0.01477 |
| 75 | 0.03374 | 0.02304 |
| 80 | 0.05204 | 0.03797 |
| 85 | 0.08211 | 0.06374 |
| 90 | 0.12889 | 0.10792 |
| 95 | 0.19447 | 0.17501 |

## D. Tax Integration Details

### PolicyEngine Integration

Eggnest's US simulator uses the PolicyEngine-US `Simulation` API to calculate taxes.
The legacy `DatasetTaxCalculator` uses `Microsimulation` with a custom `Dataset` class:

```python
class MonteCarloDataset(Dataset):
    """Custom dataset for batch tax calculations."""

    def generate(self) -> None:
        data = {
            "age": {self.year: self.ages},
            "long_term_capital_gains": {self.year: self.capital_gains},
            "social_security": {self.year: self.social_security},
            "employment_income": {self.year: self.employment_income},
            "filing_status": {self.year: filing_status_values},
            "household_state_fips": {self.year: state_codes},
            # ... entity relationships
        }
        self.save_dataset(data)
```

### Income Classification

| Source | PolicyEngine Variable | Tax Treatment |
|--------|----------------------|---------------|
| Traditional withdrawal | employment_income | Ordinary rates |
| Taxable withdrawal | long_term_capital_gains | LTCG rates |
| Roth withdrawal | (not reported) | Tax-free |
| Social Security | social_security | Partially taxable |
| Pensions and annuity payments | taxable_private_pension_income | Ordinary rates, less any state relief for private pensions |
| Dividends | dividend_income | Qualified rates |

### Supported States

All 50 US states plus DC are supported via PolicyEngine's state tax modules. States without income tax (FL, TX, WA, NV, etc.) correctly return zero state tax.

## E. Simulation Algorithm

Pseudocode for the core simulation loop:

```
function simulate(params, n_simulations):
    paths = zeros(n_simulations, n_years + 1)
    paths[:, 0] = initial_capital

    for sim in range(n_simulations):
        for year in range(n_years):
            age = current_age + year
            calendar_year = START_YEAR + year

            # Calculate income
            spending_need = annual_spending
            other_income = social_security + pension + annuity + employment
            net_need = max(0, spending_need - other_income - dividends)
            surplus_dividends = max(
                0, dividends - max(0, spending_need - other_income))

            # Calculate RMD if applicable
            # (age is the surviving spouse's once the primary dies)
            # (75 if born in 1960 or later, otherwise 73; birth_year is
            # START_YEAR minus that person's age at the start)
            if age >= rmd_start_age(birth_year):
                rmd = traditional_balance / rmd_factor(age)
                rmd = min(rmd, traditional_balance)

            # Determine withdrawals by strategy
            withdrawals = withdraw_by_strategy(
                net_need, rmd, strategy, balances)
            surplus_rmd = max(0, rmd - net_need)

            # Calculate taxes using PolicyEngine
            taxes = calculate_taxes(
                traditional=withdrawals.traditional + rmd,
                taxable=withdrawals.taxable,
                dividends=dividends,
                social_security=ss_income,
                private_pension=pension + annuity,
                year=calendar_year
            )

            # Total withdrawal including taxes
            gross_withdrawal = withdrawals.total + taxes

            # Apply returns
            returns = sample_returns(year)
            new_balance = (balance - gross_withdrawal + surplus_rmd) * (1 + returns)
            new_balance += surplus_dividends

            # Apply mortality
            if random() < mortality_prob(age, gender):
                mark_death(sim, year)
                break

            paths[sim, year + 1] = new_balance

    return compute_statistics(paths)
```

## F. Validation

### Tax Calculation Validation

We validated PolicyEngine tax calculations against:
1. IRS Tax Tables (exact match for simple cases)
2. TurboTax calculations (within rounding error)
3. Manual calculations for edge cases

### Withdrawal Logic Validation

Unit tests verify:
- RMD calculations match IRS table exactly
- Withdrawal order follows specified strategy
- Pro-rata proportions are correct
- Cascading to next account when depleted

### Monte Carlo Convergence

At 10,000 simulations:
- Success rate standard error: ~0.5%
- Median final value standard error: ~2%

Results stabilize after approximately 5,000 simulations for most statistics.

## G. API Reference

### SimulationInput Model

```python
class SimulationInput(BaseModel):
    # Portfolio
    initial_capital: float = None  # Legacy mode
    holdings: list[Holding] = None  # Holdings mode

    # Demographics
    current_age: int
    retirement_age: int
    max_age: int = 95
    gender: Literal["male", "female"]

    # Income
    annual_spending: float
    social_security_monthly: float = 0
    social_security_start_age: int = 67
    pension_annual: float = 0
    employment_income: float = 0

    # Tax
    state: str = "CA"
    filing_status: str = "single"

    # Strategy
    withdrawal_strategy: str = "taxable_first"
    stock_allocation: float = 0.6

    # Simulation
    n_simulations: int = 10000
```

### Holding Model

```python
class Holding(BaseModel):
    account_type: Literal[
        "traditional_401k", "traditional_ira",
        "roth_401k", "roth_ira", "taxable"
    ]
    fund: Literal["vt", "sp500", "bnd", "treasury"]
    balance: float
```

### SimulationResult Model

```python
class SimulationResult(BaseModel):
    success_rate: float
    median_final_value: float
    mean_final_value: float
    total_withdrawn_median: float
    total_taxes_median: float
    net_withdrawn_median: float | None
    total_reinvested_median: float | None
    median_depletion_age: int | None
    percentile_paths: PercentilePaths
    yearly_breakdown: list[YearBreakdown]
```
