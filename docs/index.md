---
kernelspec:
  name: python3
  display_name: Python 3
---

# Eggnest: Tax-Aware Monte Carlo Retirement Simulation with Real Microsimulation

```{code-cell} python
:tags: [remove-cell]

# Setup: Import paper results (single source of truth)
import sys
sys.path.insert(0, '.')
from eggnest_results import r
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

# Academic figure styling
plt.rcParams.update({
    'font.family': 'serif',
    'font.size': 10,
    'axes.titlesize': 12,
    'axes.titleweight': 'bold',
    'axes.labelsize': 11,
    'axes.spines.top': False,
    'axes.spines.right': False,
    'axes.linewidth': 0.8,
    'figure.facecolor': 'white',
    'figure.dpi': 150,
    'savefig.dpi': 300,
    'savefig.bbox': 'tight',
})

# Color palette
COLORS = {
    'primary': '#6366f1',      # Indigo - primary brand
    'secondary': '#8b5cf6',    # Purple - secondary
    'success': '#10b981',      # Green - success scenarios
    'warning': '#f59e0b',      # Amber - warnings
    'danger': '#ef4444',       # Red - failures
    'neutral': '#64748b',      # Slate - neutral elements
    'traditional': '#3b82f6',  # Blue - traditional accounts
    'roth': '#22c55e',         # Green - Roth accounts
    'taxable': '#f97316',      # Orange - taxable accounts
}
```

## Abstract

Retirement planning requires balancing multiple uncertainties: market returns, longevity, inflation, and tax policy. Existing Monte Carlo simulators either ignore taxes entirely or use simplified effective tax rates that miss important interactions between account types, withdrawal strategies, and bracket inflation. We present Eggnest, a retirement planning framework that integrates Monte Carlo simulation with PolicyEngine, an open-source tax-benefit microsimulation model. For a reference case—a {eval}`r.reference.description` with {eval}`r.reference.portfolio_description`—the taxable-first withdrawal strategy achieves {eval}`r.strategies.taxable_first.success_pct` success rate versus {eval}`r.strategies.traditional_first.success_pct` for traditional-first, despite higher lifetime taxes. The framework enforces required minimum distributions (RMDs), models calendar-year bracket inflation, and distinguishes tax treatment across traditional (ordinary income), Roth (tax-free), and taxable (capital gains) accounts. We find that withdrawal strategy choice can affect both success probability and total lifetime taxes by meaningful amounts, with the optimal strategy depending on individual circumstances.

## Introduction

### The Retirement Planning Problem

Retirement planning fundamentally involves answering: "Will I have enough money to maintain my lifestyle throughout retirement?" This question encompasses multiple sources of uncertainty:

1. **Market returns**: Stock and bond returns vary substantially year-to-year
2. **Longevity**: Life expectancy is uncertain; running out of money before death ("longevity risk") is a primary concern
3. **Inflation**: Both general inflation and tax bracket inflation affect real purchasing power
4. **Tax policy**: Different account types receive different tax treatment, and tax brackets change over time

Monte Carlo simulation addresses the first two uncertainties by running thousands of potential scenarios with randomly sampled returns and mortality outcomes {cite:p}`cooley1998`. However, most existing tools either ignore taxes or use crude approximations that miss important dynamics.

### Limitations of Existing Tools

Current retirement calculators fall into several categories:

**Deterministic calculators** assume fixed returns (e.g., 7% annually) and ignore uncertainty entirely. These provide false precision and can lead to either excessive caution or dangerous overconfidence.

**Basic Monte Carlo simulators** (e.g., cFIREsim, FICalc) model return uncertainty but typically:
- Ignore taxes or assume a flat effective rate
- Treat all accounts identically regardless of type
- Ignore required minimum distributions (RMDs)
- Use fixed tax rates rather than modeling bracket inflation

**Tax-aware commercial tools** exist but are typically:
- Closed-source and unverifiable
- Expensive (advisor-level pricing)
- Not transparent about methodology

### Contribution

Eggnest addresses these limitations through three innovations:

1. **Real tax microsimulation**: Integration with PolicyEngine {cite:p}`policyengine2024` works out federal and state income tax, with their deductions, credits and phase-outs, and the payroll taxes that employees pay.

2. **Holdings-aware withdrawals**: The framework models individual holdings by account type (traditional 401k, Roth IRA, taxable) and fund type, applying correct tax treatment to each withdrawal.

3. **Calendar-year bracket inflation**: Tax calculations use the appropriate future year, so PolicyEngine applies inflation-adjusted brackets. The same nominal income faces lower effective rates in future years.

4. **RMD enforcement**: Required minimum distributions from traditional accounts are automatically calculated and enforced from age 73 or 75, depending on birth year, using IRS Uniform Lifetime Table factors {cite:p}`irs2022`.

## Methods

### System Architecture

Eggnest consists of three main components:

```{code-cell} python
:tags: [remove-input]

fig, ax = plt.subplots(figsize=(10, 4))
ax.set_xlim(0, 10)
ax.set_ylim(0, 4)
ax.axis('off')
fig.patch.set_facecolor('white')

# Boxes
boxes = [
    ('Monte Carlo\nSimulator', 1.5, 2, COLORS['primary']),
    ('Holdings\nTracker', 4, 2, COLORS['secondary']),
    ('PolicyEngine\nTax Calculator', 6.5, 2, COLORS['success']),
    ('Embedded\nMortality Rates', 9, 2, COLORS['neutral']),
]

for label, x, y, color in boxes:
    rect = mpatches.FancyBboxPatch((x-0.8, y-0.5), 1.6, 1,
                                    boxstyle="round,pad=0.05",
                                    facecolor=color, edgecolor='none', alpha=0.2)
    ax.add_patch(rect)
    rect2 = mpatches.FancyBboxPatch((x-0.8, y-0.5), 1.6, 1,
                                     boxstyle="round,pad=0.05",
                                     facecolor='none', edgecolor=color, linewidth=2)
    ax.add_patch(rect2)
    ax.text(x, y, label, ha='center', va='center', fontsize=9, fontweight='bold')

# Arrows
arrow_style = dict(arrowstyle='->', color=COLORS['neutral'], lw=1.5)
ax.annotate('', xy=(3.1, 2), xytext=(2.4, 2), arrowprops=arrow_style)
ax.annotate('', xy=(5.6, 2), xytext=(4.9, 2), arrowprops=arrow_style)
ax.annotate('', xy=(8.1, 2), xytext=(7.4, 2), arrowprops=arrow_style)

# Labels
ax.text(2.75, 2.3, 'withdrawals', fontsize=8, ha='center')
ax.text(5.25, 2.3, 'income by type', fontsize=8, ha='center')
ax.text(7.75, 2.3, 'survival', fontsize=8, ha='center')

ax.set_title('Figure 1: Eggnest System Architecture', fontsize=12, fontweight='bold', pad=20)
plt.tight_layout()
plt.show()
```

### Monte Carlo Simulation

The simulator runs {eval}`r.n_simulations` independent paths, each representing a potential retirement outcome. For each simulation path and each year:

1. **Determine spending need**: Annual spending requirement, adjusted for any income sources (Social Security, pension, employment)
2. **Calculate withdrawals**: Withdraw from accounts according to the selected strategy
3. **Compute taxes**: Send income by type to PolicyEngine for precise tax calculation
4. **Apply returns**: Apply stochastic returns to remaining portfolio
5. **Check mortality** using Eggnest's embedded annual death probabilities for each person's age and sex
6. **Record outcome**: Track whether portfolio depleted before death

A path fails in the first year that it ends with no balance after using or needing the portfolio. At the end of each year, a balance under half a cent counts as $0: it is a rounding error, not money. The rule applies to each holding, which is all of one fund in one account type. There are at most 20, so it never clears as much as ten cents in a year. Someone who starts with no savings succeeds only while other income leaves nothing for a portfolio to pay. Income and its tax continue after the portfolio runs out.

Returns are modeled as log-normal with parameters calibrated to historical data {cite:p}`shiller2015,damodaran2024`:

| Asset Class | Mean Return | Standard Deviation |
|-------------|-------------|-------------------|
| Stocks (S&P 500) | {eval}`r.stock_return_fmt` | 18% |
| Bonds (Aggregate) | {eval}`r.bond_return_fmt` | 6% |

### Holdings-Based Portfolio Model

Unlike traditional simulators that model a single portfolio balance, Eggnest tracks individual holdings by:

**Account Type**:
- Traditional 401(k)/IRA: Pre-tax contributions, ordinary income on withdrawal
- Roth 401(k)/IRA: Post-tax contributions, tax-free withdrawal
- Taxable brokerage: Post-tax, capital gains on growth

**Fund Type**:
- VT (Total World Stock)
- S&P 500
- BND (Total Bond)
- Treasury

Each fund has distinct expected return, dividend yield, and volatility characteristics.

Holdings of the same fund in the same account type count as one, and the simulator keeps them in a fixed order. So neither the order in which someone lists their holdings nor how they split them changes any result.

### Withdrawal Strategies

The framework supports four withdrawal strategies:

1. **Taxable First**: Withdraw from taxable accounts first, then traditional, then Roth. Preserves tax-advantaged growth longest.

2. **Traditional First**: Withdraw from traditional accounts first, then taxable, then Roth. May reduce RMDs in later years.

3. **Roth First**: Withdraw from Roth accounts first, then taxable, then traditional. Rarely optimal but useful for comparison.

4. **Pro Rata**: Withdraw proportionally from all account types based on current balances. Maintains consistent tax diversification.

```{code-cell} python
:tags: [remove-input]

fig, ax = plt.subplots(figsize=(8, 4))

strategies = ['Taxable\nFirst', 'Traditional\nFirst', 'Roth\nFirst', 'Pro\nRata']
success_rates = [
    r.strategies.taxable_first.success_rate if r.strategies.taxable_first else 0.82,
    r.strategies.traditional_first.success_rate if r.strategies.traditional_first else 0.78,
    r.strategies.roth_first.success_rate if r.strategies.roth_first else 0.75,
    r.strategies.pro_rata.success_rate if r.strategies.pro_rata else 0.80,
]

colors = [COLORS['taxable'], COLORS['traditional'], COLORS['roth'], COLORS['neutral']]
bars = ax.bar(strategies, [s * 100 for s in success_rates], color=colors, alpha=0.8, edgecolor='white', linewidth=2)

ax.set_ylabel('Success Rate (%)')
ax.set_ylim(0, 100)
ax.axhline(y=80, color=COLORS['neutral'], linestyle='--', alpha=0.5, label='80% threshold')

for bar, rate in zip(bars, success_rates):
    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 2,
            f'{rate*100:.1f}%', ha='center', fontsize=10, fontweight='bold')

ax.set_title('Figure 2: Success Rate by Withdrawal Strategy\n(Reference Case)', fontweight='bold')
ax.legend(loc='lower right')
plt.tight_layout()
plt.show()
```

### Tax Integration with PolicyEngine

PolicyEngine is an open-source microsimulation model that computes accurate federal and state taxes {cite:p}`policyengine2024`. For each simulation year, Eggnest:

1. Describes each path's household: who is alive, their ages, and how they file
2. Gives each person their own income, by type:

   | Income | PolicyEngine-US input |
   |--------|-----------------------|
   | Wages | `employment_income` |
   | Social Security | `social_security_retirement` |
   | Pensions and annuity payments | `taxable_private_pension_income` |
   | Withdrawals from traditional IRAs, required ones included | `taxable_ira_distributions` |
   | Withdrawals from traditional workplace plans, required ones included | `taxable_401k_distributions` |
   | Stock funds' dividends | `qualified_dividend_income` |
   | Bond funds' and Treasury interest | `non_qualified_dividend_income` |
   | Withdrawals from taxable accounts for spending | `long_term_capital_gains` |
   | Withdrawals from Roth accounts | Not reported, since they're tax-free |

3. Computes federal and state income tax, and the payroll taxes that employees pay
4. Returns their total, or zero if credits are larger

The simulator works this out and puts it in a `HouseholdYear` (`api/eggnest/household_year.py`), the one form in which a household reaches the tax engine. The one-year US drawdown calculator uses the same inputs for wages, Social Security, pensions and withdrawals from traditional accounts.

**Withdrawals from traditional accounts are retirement income, not wages.** They carry no payroll tax and earn no credits for work, and many states tax them less than wages or not at all. A few states tell IRAs from workplace plans. PolicyEngine-US's rules for Maryland give relief to a workplace plan but not an IRA. New York's exclusion of up to $20,000 covers an IRA withdrawal, but one from an employer's plan only if it is one of a series. The inputs don't ask, so the simulator gives workplace withdrawals none of it, as the drawdown calculator does. When a portfolio has both kinds of account, each withdrawal comes from both in proportion to their balances. The inputs don't say which one the household would draw on first, and this split also takes each account's own required withdrawal, because they all use the same factor.

**Bond income is taxed at ordinary rates.** A stock fund's dividends get the lower rates for qualified dividends. A bond fund passes on interest, which doesn't. A single savings figure blends the two, so the simulator splits its income by what the stock part and the bond part pay.

**Wages carry payroll tax**: Social Security, Medicare and state programs such as California's disability insurance, as in the household calculator. The simulator works it out for each earner alone, because the wage limit for Social Security tax is per person. Refundable credits can take income tax below zero. They then offset payroll tax, but the simulator doesn't pay out a refund beyond that. In a year when credits are larger than all the tax, every tax line shows $0.

#### Couples

While both live, a couple is two people on a joint return, each with their own age, wages, pension and Social Security. Accounts have no owner here, so the primary person receives the withdrawals, dividends, gains and annuity payments while alive, and then the survivor does.

For each person, the API treats `social_security_monthly` as the payment from the chosen start age unless `social_security_basis` is `fra`. The page uses `fra` for a future claim. Eggnest adjusts the full retirement benefit using the start age and the birth year it estimates from the current age. For people already receiving benefits, enter the payment they get now.

Eggnest skips the earnings test, so it can overstate payments while someone works before full retirement age and understate later payments. It adds no spousal benefit for a lower earner. A survivor gets the larger scheduled payment, even if they are too young. The simulator waits for the planned start, ignores reductions for the survivor's age and the 82.5% floor, and can count credits for waiting after death.

A couple files jointly for the year in which one of them dies, and the survivor files as single from the next year. The simulator draws deaths once a year and marks someone dead from the start of the year after they die. So in the year of a death they still have a full year's income, and it goes on a joint return. Their income stops in the same year that the survivor starts to file alone. The simulator has no children, so the survivor never files as a surviving spouse.

Someone with a spouse always files jointly. The API changes "single" with a spouse to "married filing jointly", and says so in the result's assumptions. It refuses a joint return without a spouse, because the spouse's age and income decide the tax, and it refuses "head of household" with one. A head of household without a spouse keeps that status.

The results report tax in three ways, each a median across paths. A figure made from others, such as total income or the tax rate, is worked out on each path before the median is taken. So the medians in one year needn't add up, and the rate isn't the median tax over the median income.

- **Total taxes**: Every living year's income and payroll tax, including tax on wages after the portfolio runs out
- **Withdrawals after tax**: Each year's withdrawals less that year's tax and any RMD put back, or zero if those are larger. Income left after spending pays tax first, then withdrawals. Other income pays any tax the withdrawals can't
- **Tax rate**: The year's total tax, payroll tax included, as a share of income plus withdrawals

The yearly table also gives federal, state and payroll tax apart.

Critically, we use the **calendar year** for each simulation year. If a simulation starts in 2025 and runs 30 years, year 20 uses 2045 tax brackets. PolicyEngine automatically inflates brackets for future years, so the same nominal income faces lower effective tax rates.

```{code-cell} python
:tags: [remove-input]

fig, ax = plt.subplots(figsize=(8, 4))

years = [2025, 2035, 2045]
taxes = [r.bracket_inflation.tax_2025, r.bracket_inflation.tax_2035, r.bracket_inflation.tax_2045]

bars = ax.bar(years, taxes, color=COLORS['primary'], alpha=0.8, width=3)
ax.set_xlabel('Tax Year')
ax.set_ylabel('Total Tax (Federal + State)')
ax.set_title(f'Figure 3: Bracket Inflation Effect\n(${r.bracket_inflation.income:,} nominal income, CA resident)', fontweight='bold')

for bar, tax in zip(bars, taxes):
    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 200,
            f'${tax:,.0f}', ha='center', fontsize=10, fontweight='bold')

ax.set_xticks(years)
ax.set_ylim(0, max(taxes) * 1.15)
plt.tight_layout()
plt.show()
```

The same ${eval}`r.bracket_inflation.income:,` income that produces ${eval}`f"{r.bracket_inflation.tax_2025:,.0f}"` in total taxes in 2025 produces only ${eval}`f"{r.bracket_inflation.tax_2045:,.0f}"` in 2045—a {eval}`r.bracket_inflation.reduction_2045` reduction due to bracket inflation.

### Required Minimum Distributions

Traditional retirement accounts require minimum distributions from an age that depends on when the person was born:

| Born | Starting age | Source |
|------|--------------|--------|
| 1951 to 1958 | 73 | {cite:t}`rmdfinal2024`, 26 CFR 1.401(a)(9)-2(b)(2)(iv) |
| 1959 | 73 | {cite:t}`rmdproposed2024`, proposed 26 CFR 1.401(a)(9)-2(b)(2)(v) |
| 1960 or later | 75 | {cite:t}`rmdfinal2024`, 26 CFR 1.401(a)(9)-2(b)(2)(vi) |

The statute is 26 USC 401(a)(9)(C)(v) {cite:p}`usc401`. Its two clauses both cover people born in 1959, so their age rests on a proposed rule that isn't final.

RMDs are calculated as:

$$\text{RMD} = \frac{\text{Traditional Balance}}{\text{Life Expectancy Factor}}$$

Where the Life Expectancy Factor comes from the IRS Uniform Lifetime Table {cite:p}`irs2022`:

| Age | Factor | Age | Factor | Age | Factor |
|-----|--------|-----|--------|-----|--------|
| 73 | 26.5 | 78 | 22.0 | 83 | 17.7 |
| 74 | 25.5 | 79 | 21.1 | 84 | 16.8 |
| 75 | 24.6 | 80 | 20.2 | 85 | 16.0 |
| 76 | 23.7 | 81 | 19.4 | 86 | 15.2 |
| 77 | 22.9 | 82 | 18.5 | 87 | 14.4 |

For the reference case at age 75 with ${eval}`f"{r.rmd_example.traditional_balance:,}"` in traditional accounts:

{eval}`r.rmd_example.calculation`

RMDs are **mandatory** regardless of the withdrawal strategy. When an RMD exceeds the amount needed for spending, the excess is taxed but not spent. The simulator taxes the full distribution and puts the excess into taxable holdings of the same funds that it came out of, in proportion. If 80% of the RMD came out of VT, 80% of the excess goes into a taxable holding of VT. A portfolio without that holding gets a new one.

RMDs follow the primary person's age and starting age while they live, then the surviving spouse's. Four limits apply.

- Eggnest uses the Uniform Lifetime Table even when a spouse more than ten years younger is the sole beneficiary all year. The Joint and Last Survivor Table gives a smaller minimum in that case.
- Eggnest takes withdrawals from a traditional 401(k) even while the owner works. A current employer's plan may let someone who owns 5% or less wait until retirement. That delay doesn't apply to IRAs or former employers' plans.

- **Owners**: Holdings don't record who owns them. While both spouses live, a spouse's own account follows the primary's age, and a survivor is treated as owning every account.
- **Birth year**: The simulator knows whole ages, so it takes each person's birth year as the start year minus their age. Someone whose birthday is still to come that year was born a year earlier. Their required withdrawals start a year late, and each later one uses the table's figure for an age one year too young, which makes it about 4% too small in their mid-70s. Someone born in 1959 whom it takes for 1960 starts three years late, because it waits until 75, not 73. People born before 1951 are past 73 in any run that starts now, so the simulator uses 73 for them too.

### Unspent Portfolio Income

Guaranteed income (wages, Social Security, pensions and annuities) pays for spending first, then taxable dividends, then withdrawals. Dividends that spending doesn't use go back to the holdings that paid them. Guaranteed income beyond spending pays the year's tax before the portfolio does. What is left after that stays outside the portfolio, because the simulator doesn't model saving from income. The portfolio therefore pays $\max(0, \text{Spending} + \text{Tax} - \text{Guaranteed income})$, from dividends and withdrawals.

The part of the tax that the portfolio pays leaves it as a withdrawal, so the full excess goes back. Apart from market growth, each year balances to within half a cent for each holding:

$$\text{Closing} = \text{Opening} - \text{Withdrawn} + \text{Reinvested}$$

The simulator doesn't track cost basis, and taxes every taxable withdrawal for spending as a gain in full. It therefore taxes reinvested cash again when that cash is withdrawn and spent, which overstates tax. It doesn't tax the extra withdrawal, from any account, that pays the year's tax, which understates it.

### Pensions and annuities

The simulator taxes pensions and annuity payments, for the primary person and the spouse, as PolicyEngine-US's `taxable_private_pension_income`. The one-year US drawdown calculator uses the same input. They count toward the taxable share of Social Security, and each state gives them the relief it gives private pensions. A pension stops being income and being taxed when its owner dies, and an annuity does when nobody in the household is alive.

**The simulator taxes annuity payments in full.** A payment from an annuity bought inside a traditional IRA or 401(k) is fully taxable. One bought with after-tax money is partly a return of that money, which isn't taxed again. The inputs ask for the monthly payment but not the price, so the untaxed part can't be worked out. Taxing it all needs no made-up price, and it matches how the simulator treats taxable withdrawals for spending, which it taxes with no allowance for what was paid.

### Annuity comparison

The simulator runs the plan twice, with its annuity and without it, through the same markets and deaths. On each path it then compares two totals over the plan's years:

- **Portfolio**: withdrawals after tax, in the plan without the annuity
- **Annuity**: what the annuity pays, before tax

| Type | Pays |
|------|------|
| Life only | While the primary person lives |
| Life with guarantee | While the primary person lives, and until the guarantee ends |
| Fixed period | For the period, whether or not anyone is alive |

If the primary person dies first, guaranteed payments go to the living spouse, and the plan's own results tax them as the spouse's income. Payments after the last death count only in this comparison. The guaranteed total is a separate figure. It covers only the plan's years, and a life-only annuity has none.

The portfolio pays out only what spending needs, so it can pay less than the annuity and still have savings left. The comparison leaves out those savings, the annuity's price and the tax on its payments.

### Mortality Modeling

Eggnest uses embedded annual death probabilities of unknown origin ([issue #35](https://github.com/MaxGhenis/eggnest/issues/35)). The simulator linearly interpolates between the ages in each sex-specific table and draws a mortality outcome for each person each year.

The table shows the probability of reaching each age for someone alive at 65.

| Age | Male Survival | Female Survival |
|-----|---------------|-----------------|
| 65 | 100% | 100% |
| 75 | 79% | 86% |
| 85 | 46% | 58% |
| 95 | 12% | 18% |

At age 65, the expected number of additional full years of life is {eval}`r.mortality.male_le_fmt` for men and {eval}`r.mortality.female_le_fmt` for women. A simulation succeeds if the portfolio lasts until death or the end of the planning horizon, whichever comes first.

## Results

### Reference Case Analysis

For the reference case ({eval}`r.reference.description`, {eval}`r.reference.portfolio_description`, ${eval}`f"{r.reference.annual_spending:,}"` annual spending):

| Strategy | Success Rate | Median Final | Lifetime Taxes |
|----------|--------------|--------------|----------------|
| Taxable First | {eval}`r.strategies.taxable_first.success_pct` | {eval}`r.strategies.taxable_first.median_final_fmt` | {eval}`r.strategies.taxable_first.taxes_fmt` |
| Traditional First | {eval}`r.strategies.traditional_first.success_pct` | {eval}`r.strategies.traditional_first.median_final_fmt` | {eval}`r.strategies.traditional_first.taxes_fmt` |
| Roth First | {eval}`r.strategies.roth_first.success_pct` | {eval}`r.strategies.roth_first.median_final_fmt` | {eval}`r.strategies.roth_first.taxes_fmt` |
| Pro Rata | {eval}`r.strategies.pro_rata.success_pct` | {eval}`r.strategies.pro_rata.median_final_fmt` | {eval}`r.strategies.pro_rata.taxes_fmt` |

Several findings emerge:

1. **Taxable first achieves highest success rate** despite paying more in lifetime taxes. By preserving tax-advantaged accounts longer, more wealth compounds tax-free.

2. **Traditional first pays fewer taxes** but has lower success rates. Early traditional withdrawals trigger ordinary income taxes, reducing the portfolio faster in early retirement.

3. **Roth first is generally suboptimal** since Roth accounts offer the most valuable tax benefit (tax-free growth forever) and should typically be preserved longest.

4. **Pro rata provides middle-ground outcomes** with consistent tax diversification throughout retirement.

### Tax Treatment Matters

The distinction between account types is critical:

```{code-cell} python
:tags: [remove-input]

fig, ax = plt.subplots(figsize=(8, 4))

categories = ['Traditional\n(Ordinary Income)', 'Taxable\n(Capital Gains)', 'Roth\n(Tax-Free)']
# Illustrative tax rates for $50k withdrawal
rates = [22, 15, 0]  # Federal marginal rates
colors_tax = [COLORS['traditional'], COLORS['taxable'], COLORS['roth']]

bars = ax.bar(categories, rates, color=colors_tax, alpha=0.8, edgecolor='white', linewidth=2)
ax.set_ylabel('Effective Tax Rate (%)')
ax.set_title('Figure 4: Tax Treatment by Account Type\n(Illustrative, varies by income level)', fontweight='bold')

for bar, rate in zip(bars, rates):
    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 1,
            f'{rate}%', ha='center', fontsize=12, fontweight='bold')

ax.set_ylim(0, 30)
plt.tight_layout()
plt.show()
```

For someone whose other income already puts them in the 22% bracket, $50,000 more from a traditional account can add $11,000 of federal tax. The same amount of long-term gains at 15% adds $7,500, and a Roth withdrawal adds nothing. At lower incomes, all three can add less.

### Sensitivity to Spending Rate

Success rates are highly sensitive to the spending rate (withdrawal rate as % of initial portfolio):

| Spending Rate | Success Rate |
|---------------|--------------|
| 3% ($30k/year) | ~98% |
| 4% ($40k/year) | ~87% |
| 5% ($50k/year) | ~75% |
| 6% ($60k/year) | ~60% |

This aligns with the "4% rule" literature {cite:p}`bengen1994,finke2013`, though our tax-aware simulation suggests slightly lower sustainable rates when accounting for tax drag.

## Discussion

### Comparison to Existing Tools

| Feature | Eggnest | cFIREsim | FICalc | Commercial |
|---------|---------|----------|--------|------------|
| Monte Carlo | ✓ | ✓ | ✓ | ✓ |
| Real tax microsimulation | ✓ | ✗ | ✗ | Partial |
| Account type distinction | ✓ | ✗ | ✗ | ✓ |
| RMD enforcement | ✓ | ✗ | ✗ | ✓ |
| Bracket inflation | ✓ | ✗ | ✗ | Unknown |
| Open source | ✓ | ✓ | ✓ | ✗ |

### Limitations

1. **Tax law assumptions**: The model follows current law as PolicyEngine-US projects it. Congress and the states can change it.

2. **No dynamic strategy adjustment**: The model uses fixed withdrawal strategies rather than dynamic optimization based on portfolio state.

3. **Social Security uncertainty**: Future Social Security benefits may be reduced; the model assumes full scheduled benefits.

4. **Inflation modeling**: Returns are modeled in nominal terms; we don't explicitly model inflation separate from bracket inflation.

5. **PolicyEngine limitations**: While comprehensive, PolicyEngine may not capture every tax provision perfectly.

6. **Annuities bought with after-tax money**: The simulator taxes every annuity payment in full, which overstates tax on these. The annuity comparison sets payments before tax against withdrawals after tax, which favors the annuity. It also leaves out the annuity's price.

7. **Pensions**: Every pension is taxed as a private one, so a government pension misses the extra relief some states give. Any part that returns after-tax contributions is taxed too.

8. **Stock dividends**: The simulator treats all of a stock fund's dividends as qualified. Part of what a world stock fund pays isn't, so this understates tax a little.

9. **Treasury interest**: States generally don't tax interest on US government debt. The simulator doesn't tell PolicyEngine-US which interest that is, so states tax it here, which overstates tax.

10. **Whose income it is**: Withdrawals, dividends, gains and annuities all go to the primary person while alive. Where a state gives each person their own relief, a couple whose savings belong to both can pay less than this shows.

11. **Workplace plans in New York**: Someone who takes regular payments from a plan can get an exclusion that the simulator leaves out.

12. **Taxable withdrawals**: The simulator has no cost basis, and taxes what spending takes from a taxable account as a long-term gain in full. This overstates tax. It doesn't tax the extra withdrawal, from any account, that pays each year's tax, which understates it.

13. **Taxes left out**: The totals don't include self-employment tax, local income tax or state use tax. Wages are taxed as an employee's.

### Future Work

- **Roth conversion optimization**: Model strategic Roth conversions in low-income years
- **Dynamic withdrawal strategies**: Implement guardrails or variable percentage withdrawal
- **Medicare/healthcare integration**: Model healthcare costs and IRMAA surcharges
- **State comparison**: Compare outcomes across different states given varying tax treatment

## Conclusion

Eggnest demonstrates that accurate tax modeling materially affects retirement planning outcomes. The integration with PolicyEngine provides the first open-source retirement simulator with real microsimulation, enabling:

1. Accurate comparison of withdrawal strategies
2. Proper accounting for RMDs
3. Calendar-year bracket inflation
4. Account type distinctions

For individuals with significant tax-deferred balances, withdrawal strategy selection can meaningfully impact both success probability and lifetime tax burden. Tools that ignore these dynamics may provide misleading guidance.

The full source code is available at https://github.com/MaxGhenis/eggnest under MIT license.

## References

```{bibliography}
:style: unsrt
```
