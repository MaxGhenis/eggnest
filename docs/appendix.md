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

IRS Uniform Lifetime Table, from Table III in Appendix B of Publication 590-B (2025):

| Age | Factor | Age | Factor | Age | Factor |
|-----|--------|-----|--------|-----|--------|
| 72 | 27.4 | 89 | 12.9 | 106 | 4.3 |
| 73 | 26.5 | 90 | 12.2 | 107 | 4.1 |
| 74 | 25.5 | 91 | 11.5 | 108 | 3.9 |
| 75 | 24.6 | 92 | 10.8 | 109 | 3.7 |
| 76 | 23.7 | 93 | 10.1 | 110 | 3.5 |
| 77 | 22.9 | 94 | 9.5 | 111 | 3.4 |
| 78 | 22.0 | 95 | 8.9 | 112 | 3.3 |
| 79 | 21.1 | 96 | 8.4 | 113 | 3.1 |
| 80 | 20.2 | 97 | 7.8 | 114 | 3.0 |
| 81 | 19.4 | 98 | 7.3 | 115 | 2.9 |
| 82 | 18.5 | 99 | 6.8 | 116 | 2.8 |
| 83 | 17.7 | 100 | 6.4 | 117 | 2.7 |
| 84 | 16.8 | 101 | 6.0 | 118 | 2.5 |
| 85 | 16.0 | 102 | 5.6 | 119 | 2.3 |
| 86 | 15.2 | 103 | 5.2 | 120 and over | 2.0 |
| 87 | 14.4 | 104 | 4.9 |  |  |
| 88 | 13.7 | 105 | 4.6 |  |  |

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

Eggnest's US simulator uses the PolicyEngine-US `Simulation` API. For each year it builds a `HouseholdYear` (`api/eggnest/household_year.py`), with an array for each fact and a row for each path. `TaxCalculator` (`api/eggnest/tax.py`) then sends each distinct household once:

```python
HouseholdYear(
    year=2026,
    alone_files_as="single",      # how one person files; two file jointly
    alive=...,                    # (paths, people)
    age=...,
    wages=...,
    social_security=...,
    pension=...,                  # pensions and annuity payments
    ira_withdrawals=...,
    workplace_withdrawals=...,
    qualified_dividends=...,
    ordinary_dividends=...,
    long_term_gains=...,
)
```

A household where everyone has died isn't sent, and pays no tax. The simulator runs PolicyEngine-US's rules unchanged, except in New York, where it takes workplace plan withdrawals out of the pension exclusion, as the drawdown calculator does.

### Income Classification

| Source | PolicyEngine Variable | Tax Treatment |
|--------|----------------------|---------------|
| Wages | employment_income | Ordinary rates, plus payroll tax |
| Traditional IRA withdrawal | taxable_ira_distributions | Ordinary rates, less any state relief for IRAs |
| Traditional workplace plan withdrawal | taxable_401k_distributions | Ordinary rates, less any state relief for plans |
| Taxable withdrawal for spending | long_term_capital_gains | Long-term gains rates, on the whole amount |
| Roth withdrawal | (not reported) | Tax-free |
| Social Security | social_security_retirement | Partially taxable |
| Pensions and annuity payments | taxable_private_pension_income | Ordinary rates, less any state relief for private pensions |
| Stock funds' dividends | qualified_dividend_income | Qualified rates |
| Bond funds' and Treasury interest | non_qualified_dividend_income | Ordinary rates |

The extra withdrawal that pays the year's tax isn't reported, from any account.

### Taxes Counted

| Figure | PolicyEngine Variable |
|--------|----------------------|
| Federal tax | income_tax (after refundable credits) |
| State tax | state_income_tax (after refundable credits) |
| Payroll tax | employee_payroll_tax (Social Security, Medicare and state programs) |

### Supported States

All 50 US states plus DC are supported via PolicyEngine's state tax modules. States with no income tax, such as Florida, Texas and Nevada, return zero. Washington taxes large long-term gains and pays a credit to low earners, so its state tax can be above or below zero.

## E. Simulation Algorithm

This is what `api/eggnest/simulation.py` and `api/eggnest/holdings.py` do for a plan with a list of holdings. The code works on every path at once, and here each path has its own loop.

```
function simulate(plan):
    # Holdings of one fund in one account type are one holding, in a fixed
    # order. Each fund in a traditional account also gets a taxable holding,
    # empty if the household has none.
    holdings = merge(plan.holdings)
    set each holding under $0.005 to $0

    # A price return and a dividend yield for each fund, path and year. Then
    # who is alive at the start of each year. Everyone is in year 0.
    # If no holding has money in it, the plan runs as a single savings figure
    # of $0 instead, in the return model it asked for.
    price, yield = draw_returns(funds that hold money, paths, years)
    alive = draw_deaths(people, paths, years)

    for each path:
        for year in 0 .. max_age - current_age - 1:
            if nobody is alive:
                leave every balance as it is, and go to the next year

            # The primary holds the accounts while alive, then the spouse
            holder = primary if alive, otherwise spouse
            inflation = (1 + inflation_rate) ^ year

            # 1. Income and spending
            spending = annual_spending * inflation
            wages = each living person's, until their retirement age
            social_security = each living person's from their start age,
                times inflation. Someone who outlives a spouse gets the
                larger of the two.
            pensions = each living person's
            annuity = its payment, if the primary is alive (not for a
                fixed period) or its guarantee hasn't ended
            guaranteed = wages + social_security + pensions + annuity
            dividends = sum of balance * yield over taxable holdings

            # 2. Spending uses guaranteed income, then dividends, then
            #    withdrawals
            spare_income = max(0, guaranteed - spending)
            surplus_dividends = max(
                0, dividends - max(0, spending - guaranteed))
            net_need = max(0, spending - guaranteed - dividends)

            # 3. The required withdrawal. The factor is 0 before the holder's
            #    start age, which their birth year sets:
            #    START_YEAR - age at the start of the plan
            rmd = traditional balance * rmd_factor(holder's age, birth year)
            take rmd from traditional holdings, by balance
            surplus_rmd = max(0, rmd - net_need)
            put surplus_rmd into taxable holdings of the funds that rmd came
                out of, in proportion

            # 4. The rest of what spending needs, as far as balances allow
            spending_draw = withdraw(max(0, net_need - rmd), strategy)

            # 5. Tax on the year's income, for whoever is alive. Two people
            #    file jointly. PolicyEngine-US works it out.
            tax = max(0, policyengine_tax(
                calendar year = START_YEAR + year,
                each person's wages, social security and pension,
                and for the holder:
                    private pension income      = annuity
                    traditional withdrawals     = rmd + the traditional part
                                                  of spending_draw, split
                                                  into IRAs and workplace
                                                  plans
                    long-term gains             = the taxable part of
                                                  spending_draw
                    qualified dividends         = stock funds' dividends
                    ordinary dividends          = bond funds' dividends))

            # 6. Spare income pays tax first, then the portfolio does. No tax
            #    is worked out on this second withdrawal.
            tax_need = max(0, tax - spare_income)
            tax_draw = withdraw(tax_need, strategy)

            # 7. Growth, on what is left
            each taxable holding *= 1 + price
            each other holding *= 1 + price + yield

            # 8. Unspent dividends join after growth, in the holdings that
            #    paid them, and pay any tax the rest couldn't
            add surplus_dividends to taxable holdings, by dividends paid
            late_draw = withdraw(tax_need - tax_draw, strategy)
            set each holding under $0.005 to $0

            # 9. The year's record
            withdrawn = rmd + spending_draw + tax_draw + late_draw
            reinvested = surplus_dividends + surplus_rmd
            closing = sum of all holdings
            if closing is 0 and net_need + tax_need is over $0.005:
                the path fails, if it hasn't failed already

    success_rate = share of paths that never fail
    balances and lifetime totals include all paths, with estates frozen at death
    for each year:
        share_alive = fraction of paths with someone alive as the year starts
        if share_alive is zero, show no yearly figures
        take medians of income, withdrawals, reinvestment, taxes and tax rates
            over paths with someone alive, including those without savings
        for the median return, also require a positive opening balance


function withdraw(amount, strategy):
    # Never more than the balance. Returns what it took.
    taxable_first:      taxable, then traditional, then Roth
    traditional_first:  traditional, then taxable, then Roth
    roth_first:         Roth, then taxable, then traditional
    pro_rata:           all three, by balance
    within each of the three, take from its holdings by balance
```

**The portfolio pays tax only when other income can't.** Take $100 of savings in a taxable account, $100 of wages, $90 of spending, $2 of dividends and $5 of tax, with flat prices. Wages cover spending and leave $10, which pays the $5. The $2 of dividends goes back into the account, so it closes with $102. The other $5 of wages stays outside, because the simulator has no saving from income.

**Exactly half a cent** can land on either side of $0.005 in floats. So the code draws the line a millionth of a dollar to the household's side: a balance of half a cent counts as money, and a shortfall of half a cent counts as covered. Float error grows with the balances and with the years, so a plan of about $10 million or more that grows for decades can still end exactly half a cent up and fall either way. So can an amount within float error of either line, $0.004999 of balance or $0.005001 of shortfall.

**A single savings figure** (`initial_capital`) follows the same steps with one taxable balance and three differences. It has no required withdrawals. The stock and bond parts' yields are kept apart for tax. Growth comes before withdrawals: the balance grows by its price return, surplus dividends join it, and then spending and tax come out, as far as it allows.

## F. Validation

### Tax Calculation Validation

Tests check 2026 figures from PolicyEngine-US against amounts worked out outside the code: federal tax on wages, pensions, IRA withdrawals and both kinds of dividend, payroll tax for one and two earners, and state tax in several states. They also check that sending every path together gives exactly what sending one household at a time gives.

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
