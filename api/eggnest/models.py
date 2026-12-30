"""Pydantic models for API requests and responses."""

import math
from decimal import Decimal
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from eggnest.citations import Citation
from eggnest.constants import STATE_FIPS
from eggnest.earnings_grid import earnings_grid_values
from eggnest.money import SimulatedAmount

# Account types for tax treatment
AccountType = Literal[
    "traditional_401k",
    "traditional_ira",
    "roth_401k",
    "roth_ira",
    "taxable",
]

# Supported funds/indexes
FundType = Literal["vt", "sp500", "bnd", "treasury"]

WithdrawalStrategy = Literal[
    "traditional_first", "roth_first", "taxable_first", "pro_rata"
]


class Holding(BaseModel):
    """A single holding in the portfolio."""

    model_config = ConfigDict(allow_inf_nan=False)

    account_type: AccountType = Field(
        ..., description="Type of account (determines tax treatment)"
    )
    fund: FundType = Field(..., description="Fund/index this holding is invested in")
    balance: SimulatedAmount = Field(
        ..., ge=0, description="Current balance in this holding"
    )


class SpouseInput(BaseModel):
    """Spouse details for joint simulation."""

    model_config = ConfigDict(allow_inf_nan=False)

    age: int = Field(..., ge=18, le=100, description="Spouse's current age")
    gender: Literal["male", "female"] = Field(
        default="female", description="Spouse's gender for mortality"
    )
    social_security_monthly: SimulatedAmount = Field(
        default=0, ge=0, description="Spouse's monthly Social Security"
    )
    social_security_start_age: int = Field(
        default=67, ge=62, le=70, description="Age when spouse starts Social Security"
    )
    pension_annual: SimulatedAmount = Field(
        default=0,
        ge=0,
        description="Spouse's annual pension, taxed in full as a private pension",
    )
    employment_income: SimulatedAmount = Field(
        default=0, ge=0, description="Spouse's annual employment income"
    )
    employment_growth_rate: float = Field(
        default=0.03, ge=0, le=0.1, description="Spouse's wage growth rate"
    )
    retirement_age: int = Field(
        default=65, ge=18, le=100, description="Spouse's retirement age"
    )


AnnuityType = Literal["life_with_guarantee", "fixed_period", "life_only"]


class AnnuityInput(BaseModel):
    """Annuity parameters."""

    model_config = ConfigDict(allow_inf_nan=False)

    monthly_payment: SimulatedAmount = Field(
        ...,
        gt=0,
        description=(
            "Monthly annuity payment, before tax. Taxed in full, as if bought "
            "inside a traditional IRA or 401(k)"
        ),
    )
    annuity_type: AnnuityType = Field(
        default="life_with_guarantee",
        description=(
            "life_with_guarantee pays while the primary person lives, and until "
            "its guarantee ends. life_only pays while they live. fixed_period "
            "pays for a set number of years"
        ),
    )
    guarantee_years: int = Field(
        default=15,
        ge=0,
        le=30,
        description=(
            "How many years are guaranteed, dead or alive. A fixed period pays "
            "for this long, so it needs at least 1. life_only has no guarantee "
            "and ignores it"
        ),
    )

    @field_validator("guarantee_years")
    @classmethod
    def _a_fixed_period_has_a_length(cls, years: int, info: ValidationInfo) -> int:
        """A check on this field, so that the error names it."""
        if years < 1 and info.data.get("annuity_type") == "fixed_period":
            raise ValueError("A fixed period needs at least 1 year")
        return years

    @property
    def guaranteed_years(self) -> int:
        """The years it pays whether or not anyone is alive."""
        return 0 if self.annuity_type == "life_only" else self.guarantee_years


class SimulationInput(BaseModel):
    """Input parameters for a retirement simulation."""

    model_config = ConfigDict(allow_inf_nan=False)

    # Holdings-based portfolio (preferred)
    holdings: list[Holding] | None = Field(
        default=None,
        description="List of holdings with account types and funds. If provided, overrides initial_capital and stock_allocation.",
    )
    withdrawal_strategy: WithdrawalStrategy = Field(
        default="taxable_first",
        description="Order to withdraw from accounts: taxable_first (most common), traditional_first, roth_first, or pro_rata",
    )

    # Legacy: simple portfolio (for backward compatibility)
    initial_capital: SimulatedAmount | None = Field(
        default=None,
        ge=0,
        description=(
            "Starting investment amount, 0 for no savings (legacy, use holdings "
            "instead)"
        ),
    )
    annual_spending: SimulatedAmount = Field(
        ..., gt=0, description="Desired annual spending need (in today's dollars)"
    )
    home_value: SimulatedAmount = Field(
        default=0,
        ge=0,
        description="Home equity value (not included in portfolio, for net worth display)",
    )
    current_age: int = Field(..., ge=18, le=100, description="Current age")
    max_age: int = Field(
        default=95, ge=50, le=120, description="Planning horizon (max age)"
    )
    gender: Literal["male", "female"] = Field(
        default="male", description="Gender for mortality tables"
    )

    # Income sources
    social_security_monthly: SimulatedAmount = Field(
        default=0, ge=0, description="Monthly Social Security benefits"
    )
    social_security_start_age: int = Field(
        default=67, ge=62, le=70, description="Age when Social Security starts"
    )
    pension_annual: SimulatedAmount = Field(
        default=0,
        ge=0,
        description=(
            "Annual pension/other guaranteed income, taxed in full as a private "
            "pension"
        ),
    )
    employment_income: SimulatedAmount = Field(
        default=0, ge=0, description="Annual employment income (pre-retirement)"
    )
    employment_growth_rate: float = Field(
        default=0.03, ge=0, le=0.1, description="Annual wage growth rate"
    )
    retirement_age: int = Field(
        default=65, ge=18, le=100, description="Age when employment income stops"
    )

    # Tax settings
    state: str = Field(default="CA", description="Two-letter state code")
    filing_status: Literal["single", "married_filing_jointly", "head_of_household"] = (
        Field(
            default="single",
            description=(
                "Tax filing status. Someone with a spouse files jointly through "
                "the year of the first death, then the survivor files as single, "
                "so 'single' with a spouse becomes 'married_filing_jointly'. "
                "Filing jointly needs the spouse's details, and "
                "'head_of_household' is only for someone without a spouse."
            ),
        )
    )

    # Spouse (optional)
    has_spouse: bool = Field(default=False, description="Include spouse in simulation")
    spouse: SpouseInput | None = Field(
        default=None, description="Spouse details if has_spouse is True"
    )

    # Annuity (optional)
    has_annuity: bool = Field(default=False, description="Include annuity income")
    annuity: AnnuityInput | None = Field(
        default=None, description="Annuity details if has_annuity is True"
    )

    # Simulation settings
    n_simulations: int = Field(
        default=10_000, ge=100, le=100_000, description="Number of Monte Carlo paths"
    )
    random_seed: int | None = Field(
        default=None,
        ge=0,
        description="Optional seed for reproducible Monte Carlo paths",
    )
    include_mortality: bool = Field(
        default=True, description="Account for probability of death each year"
    )
    inflation_rate: float = Field(
        default=0.025,
        ge=0.0,
        le=0.10,
        description=(
            "Assumed annual inflation rate. Spending and Social Security grow "
            "at this rate; pension and annuity payments stay fixed in nominal "
            "dollars. The simulation runs in nominal terms to match nominal "
            "historical returns and PolicyEngine tax brackets."
        ),
    )
    return_model: Literal["bootstrap", "block_bootstrap", "historical", "normal"] = (
        Field(
            default="bootstrap",
            description=(
                "Return generation method: bootstrap (default), block_bootstrap, "
                "historical, or normal. With money in a list of holdings, only "
                "the two bootstraps are available, and the other two run bootstrap"
            ),
        )
    )

    # Market assumptions (nominal returns; the engine and historical data are nominal)
    # Note: expected_return, return_volatility, and dividend_yield are only used
    # when return_model="normal"; historical models use historical series.
    expected_return: float = Field(
        default=0.07,
        ge=-1.0,
        le=0.5,
        description="Expected nominal annual total return (only for normal model)",
    )
    return_volatility: float = Field(
        default=0.16,
        ge=0.0,
        le=1.0,
        description="Annual return volatility (only for normal model)",
    )
    dividend_yield: float = Field(
        default=0.02,
        ge=0.0,
        le=0.10,
        description=(
            "Annual dividend yield (only for normal model; historical models "
            "use historical dividend yields)"
        ),
    )

    # Asset allocation
    stock_allocation: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Fraction of portfolio in stocks (0.0 to 1.0). Remainder is bonds.",
    )

    # Index selection
    stock_index: Literal["sp500", "vt"] = Field(
        default="vt",
        description="Stock index: 'sp500' (S&P 500, 1928-2024) or 'vt' (Total World, 2008-2024)",
    )
    bond_index: Literal["treasury", "bnd"] = Field(
        default="bnd",
        description="Bond index: 'treasury' (10-Year, 1928-2024) or 'bnd' (Total Bond Market, 2007-2024)",
    )

    @field_validator("state")
    @classmethod
    def validate_state(cls, state: str) -> str:
        """Normalize and validate US state codes before tax calculation."""
        normalized = state.upper()
        if normalized not in STATE_FIPS:
            raise ValueError(f"Unsupported state code: {state}")
        return normalized

    @model_validator(mode="after")
    def validate_cross_fields(self) -> "SimulationInput":
        """Validate fields whose correctness depends on other inputs."""
        if self.max_age <= self.current_age:
            raise ValueError("max_age must be greater than current_age")
        if not self.holdings and self.initial_capital is None:
            raise ValueError("Either holdings or initial_capital must be provided")
        if self.has_spouse and self.spouse is None:
            raise ValueError("spouse is required when has_spouse is true")
        if self.has_annuity and self.annuity is None:
            raise ValueError("annuity is required when has_annuity is true")
        self._match_filing_status_to_spouse()
        return self

    def _match_filing_status_to_spouse(self) -> None:
        """Refuse a filing status that the household can't use.

        "single" is the default, so with a spouse it means that nobody chose a
        status, as in the household calculator. The input then says jointly,
        and so does everything that reports the input back.
        """
        if self.has_spouse and self.filing_status == "single":
            self.filing_status = "married_filing_jointly"
        if self.has_spouse and self.filing_status == "head_of_household":
            raise ValueError(
                "Someone with a spouse can't file as head of household here. Use "
                "married_filing_jointly, or leave the spouse out"
            )
        if not self.has_spouse and self.filing_status == "married_filing_jointly":
            raise ValueError(
                "Filing jointly needs a spouse. Set has_spouse to true and give "
                "the spouse's details, or choose another filing status"
            )

    @property
    def total_capital(self) -> float:
        """Get total portfolio value from holdings or initial_capital."""
        if self.holdings:
            # Adding decimals gives one total in any order and however split.
            return float(sum(Decimal(str(h.balance)) for h in self.holdings))
        return self.initial_capital or 0

    @property
    def has_traditional_accounts(self) -> bool:
        """Check if portfolio has any traditional (tax-deferred) accounts."""
        if not self.holdings:
            return False
        return any(
            h.account_type in ("traditional_401k", "traditional_ira")
            for h in self.holdings
        )

    @property
    def has_roth_accounts(self) -> bool:
        """Check if portfolio has any Roth (tax-free) accounts."""
        if not self.holdings:
            return False
        return any(h.account_type in ("roth_401k", "roth_ira") for h in self.holdings)

    def get_holdings_by_account_type(self, account_type: str) -> list["Holding"]:
        """Get all holdings for a specific account type."""
        if not self.holdings:
            return []
        return [h for h in self.holdings if h.account_type == account_type]

    def get_balance_by_account_type(self, account_type: str) -> float:
        """Get total balance for a specific account type."""
        return sum(h.balance for h in self.get_holdings_by_account_type(account_type))


class YearBreakdown(BaseModel):
    """One simulated year, each figure a median across paths.

    Different paths can supply each median, so the figures need not add up.
    """

    age: int = Field(..., description="Age during this year")
    year_index: int = Field(..., description="Year index (0 = first year)")

    # Portfolio
    portfolio_start: float = Field(..., description="Portfolio value at start of year")
    portfolio_end: float = Field(..., description="Portfolio value at end of year")
    portfolio_return: float = Field(
        ...,
        description=(
            "Median of the year's investment gain as a share of the opening "
            "balance, across living paths that open the year with savings. It "
            "leaves out dividends paid as income. With "
            "holdings, withdrawals come out before the year's growth."
        ),
    )

    # Income sources
    employment_income: float = Field(default=0, description="Employment income")
    social_security: float = Field(default=0, description="Social Security benefits")
    pension: float = Field(default=0, description="Pension income")
    dividends: float = Field(default=0, description="Dividend income from portfolio")
    annuity: float = Field(
        default=0, description="Annuity payments while anyone in the household is alive"
    )
    total_income: float = Field(
        ...,
        description=(
            "Median of each path's own income for the year, before portfolio "
            "withdrawals. The medians above need not add up to it"
        ),
    )

    # Withdrawals and taxes
    withdrawal: float = Field(..., description="Amount withdrawn from portfolio")
    reinvested: float = Field(
        default=0,
        description=(
            "Taxable dividends and required withdrawals beyond spending, put "
            "back into the portfolio. Income and withdrawal count them too."
        ),
    )
    federal_tax: float = Field(
        default=0,
        description=(
            "Federal income tax, below zero when refundable credits exceed it. "
            "All three taxes are zero when credits exceed their sum."
        ),
    )
    state_tax: float = Field(
        default=0,
        description="State income tax, below zero when refundable credits exceed it",
    )
    payroll_tax: float | None = Field(
        default=None,
        description=(
            "Payroll taxes that employees pay on their own wages: Social "
            "Security, Medicare and state programs. Null only in a result saved "
            "by a release that left them out of total_tax."
        ),
    )
    total_tax: float = Field(
        ...,
        description=(
            "Federal and state income tax plus payroll tax, or zero if credits "
            "exceed them"
        ),
    )
    effective_tax_rate: float = Field(
        default=0,
        description=(
            "Median of each path's total tax, payroll tax included, as a share "
            "of its income plus "
            "withdrawals; 0 on a path with neither"
        ),
    )

    # Net
    net_income: float = Field(
        ...,
        description=(
            "Median of each path's income plus withdrawal minus taxes, before "
            "any reinvestment"
        ),
    )


class SimulationResult(BaseModel):
    """Results from a retirement simulation."""

    return_model: str | None = Field(
        default=None,
        description=(
            "The return model this ran. A plan with money in a list of holdings "
            "runs the bootstrap when it asks for historical or normal. Null only "
            "in a result saved by a release without this field."
        ),
    )
    success_rate: float = Field(
        ..., description="Probability of not running out of money"
    )
    median_final_value: float = Field(..., description="Median portfolio value at end")
    mean_final_value: float = Field(..., description="Mean portfolio value at end")
    percentiles: dict[str, float] = Field(
        ..., description="Portfolio value percentiles (p5, p25, p50, p75, p95)"
    )
    median_depletion_age: int | None = Field(
        None, description="Median age at depletion (if applicable)"
    )
    total_withdrawn_median: float = Field(
        ..., description="Median total withdrawals over simulation"
    )
    total_taxes_median: float = Field(
        ...,
        description=(
            "Median total income and payroll taxes paid while alive, including "
            "tax on other income "
            "after the portfolio runs out"
        ),
    )
    # Stored only for comparison workers. Public state rows exclude it.
    path_taxes: list[float] | None = Field(None, exclude_if=lambda v: v is None)
    net_withdrawn_median: float | None = Field(
        default=None,
        description=(
            "Median of each path's withdrawals after tax, leaving out required "
            "withdrawals put back into the portfolio. Income left after "
            "spending pays each year's tax first, then that year's withdrawals "
            "do. Other income pays any tax they can't, which isn't subtracted "
            "here. Subtracting the two "
            "medians above can give a different figure. "
            "Null only in a result saved by a release without this field."
        ),
    )
    total_reinvested_median: float | None = Field(
        default=None,
        description=(
            "Median of each path's total put back into the portfolio: taxable "
            "dividends and required withdrawals beyond spending, before tax. "
            "Tax on them is in total taxes, and they are taxed again when "
            "withdrawn for spending, because the simulator doesn't track cost "
            "basis. "
            "Null only in a result saved by a release without this field."
        ),
    )

    # For charting
    percentile_paths: dict[str, list[float]] = Field(
        ..., description="Time series of percentile values (by age)"
    )

    # Year-by-year breakdown (medians across paths)
    year_breakdown: list[YearBreakdown] = Field(
        default_factory=list,
        description="Year-by-year medians across paths",
    )

    # Withdrawal rate info
    initial_withdrawal_rate: float = Field(
        ...,
        description=(
            "First-year spending not met by other income, before dividends and "
            "taxes, as a percentage of the starting portfolio; 0 without one"
        ),
    )

    # Additional statistics
    prob_10_year_failure: float = Field(
        default=0,
        description=(
            "Probability of running out of money during the first 10 years "
            "or the full simulation horizon, whichever is shorter"
        ),
    )

    # Backward compatibility
    median_depletion_year: float | None = Field(
        None, description="DEPRECATED: Use median_depletion_age instead"
    )


SimulationJobState = Literal["queued", "running", "succeeded", "failed"]


class SimulationJobStatus(BaseModel):
    """Status snapshot for a background simulation job."""

    job_id: str = Field(..., description="Opaque simulation job identifier")
    status: SimulationJobState = Field(..., description="Current job state")
    current_year: float = Field(
        default=0,
        ge=0,
        description="Human-readable current simulated year number",
    )
    total_years: int = Field(..., ge=0, description="Total simulated years")
    progress: float = Field(
        default=0,
        ge=0,
        le=1,
        description="Progress fraction from 0 to 1",
    )
    message: str | None = Field(
        default=None, description="Short human-readable progress message"
    )
    year_summary: dict[str, Any] | None = Field(
        default=None,
        description="Latest completed simulated year preview, when available",
    )
    result: SimulationResult | None = Field(
        default=None, description="Simulation result when status is succeeded"
    )
    error: str | None = Field(
        default=None, description="Error message when status is failed"
    )
    created_at: str = Field(..., description="ISO timestamp when the job was created")
    updated_at: str = Field(..., description="ISO timestamp for the latest job update")
    completed_at: str | None = Field(
        default=None, description="ISO timestamp when the job finished"
    )


class AnnuityComparison(BaseModel):
    """Input for comparing a portfolio with an annuity."""

    simulation_input: SimulationInput = Field(
        ...,
        description=(
            "The plan, with the annuity to compare. The annuity's side takes its "
            "payment, type and years from here, and the portfolio's side leaves "
            "it out."
        ),
    )
    annuity_monthly_payment: SimulatedAmount | None = Field(
        default=None,
        gt=0,
        json_schema_extra={"deprecated": True},
        description=(
            "No longer needed: the plan's annuity says it. A different figure "
            "from the plan's is refused"
        ),
    )
    annuity_guarantee_years: int | None = Field(
        default=None,
        json_schema_extra={"deprecated": True},
        description=(
            "No longer needed: the plan's annuity says it. A different figure "
            "from the plan's is refused"
        ),
    )

    @model_validator(mode="after")
    def _use_the_plans_annuity(self) -> "AnnuityComparison":
        """There is one annuity: the plan's. The old fields may only repeat it."""
        plan = self.simulation_input
        if not plan.has_annuity or plan.annuity is None:
            raise ValueError(
                "simulation_input needs the annuity to compare: set has_annuity "
                "and annuity"
            )
        for sent, planned, name in (
            (
                self.annuity_monthly_payment,
                plan.annuity.monthly_payment,
                "annuity_monthly_payment",
            ),
            (
                self.annuity_guarantee_years,
                plan.annuity.guarantee_years,
                "annuity_guarantee_years",
            ),
        ):
            if sent is not None and sent != planned:
                raise ValueError(
                    f"{name} is {sent}, but the plan's annuity says {planned}. "
                    f"Leave {name} out"
                )
        return self


class AnnuityComparisonResult(BaseModel):
    """A portfolio's withdrawals beside what an annuity pays, path by path."""

    simulation_result: SimulationResult = Field(
        ..., description="The plan as entered, with its annuity if it has one"
    )
    annuity_type: AnnuityType = Field(..., description="The plan's annuity type")
    annuity_guaranteed_years: int = Field(
        ...,
        description=(
            "Years within the plan that the annuity pays dead or alive. 0 for "
            "life_only"
        ),
    )
    annuity_total_guaranteed: float | None = Field(
        ...,
        description=(
            "The payments guaranteed within the plan's years added up, before "
            "tax. Null if the annuity guarantees none, as life_only does. "
            "Nothing is compared with it"
        ),
    )
    annuity_median_total_paid: float = Field(
        ...,
        description=(
            "Median of what the annuity pays on each path within the plan's "
            "years, before tax: while the primary person lives, and until any "
            "guarantee ends. Guaranteed payments count after everyone has died too"
        ),
    )
    probability_simulation_beats_annuity: float = Field(
        ...,
        description=(
            "Share of paths where withdrawals after tax, in the same plan "
            "without its annuity, add up to more than the annuity pays before "
            "tax on the same path"
        ),
    )
    simulation_median_total_income: float = Field(
        ...,
        description=(
            "Median withdrawals after tax in the same plan without its annuity, "
            "facing the same markets and deaths"
        ),
    )
    comparison_summary: str = Field(
        ..., description="The measured figures above, in words"
    )


class SavedSimulation(BaseModel):
    """A saved simulation for a user."""

    id: str | None = None
    user_id: str | None = None
    name: str
    input_params: SimulationInput
    created_at: str | None = None
    updated_at: str | None = None


class MortalityRates(BaseModel):
    """Mortality rates by age."""

    ages: list[int]
    rates: list[float]
    survival_curve: list[float]


class StateComparisonInput(BaseModel):
    """Input for comparing outcomes across states."""

    base_input: SimulationInput
    compare_states: list[str] = Field(
        ..., min_length=1, max_length=10, description="List of state codes to compare"
    )

    @field_validator("compare_states")
    @classmethod
    def validate_compare_states(cls, states: list[str]) -> list[str]:
        """Normalize and validate comparison state codes."""
        normalized_states = [state.upper() for state in states]
        unsupported = sorted(set(normalized_states) - set(STATE_FIPS))
        if unsupported:
            raise ValueError(f"Unsupported state code(s): {', '.join(unsupported)}")
        return normalized_states


class StateResult(BaseModel):
    """Summary result for a single state."""

    path_taxes: list[float] = Field(default_factory=list, exclude=True)
    state: str
    success_rate: float
    median_final_value: float
    total_taxes_median: float
    total_withdrawn_median: float
    net_after_tax_median: float = Field(
        ..., description="Median withdrawals after tax, as net_withdrawn_median"
    )


class StateComparisonResult(BaseModel):
    """Results comparing outcomes across states."""

    base_state: str
    results: list[StateResult]
    tax_savings_vs_base: dict[str, float] = Field(
        ...,
        description=(
            "Median across paths of the tax each path saves over its years by "
            "living in this state instead of the base state, facing the same "
            "markets and deaths. Positive means lower modeled taxes. It need not "
            "equal the difference between the two states' median taxes. "
            "Empty in a background job whose base state has no result."
        ),
    )


class SSTimingInput(BaseModel):
    """Input for Social Security timing comparison."""

    base_input: SimulationInput
    birth_year: int = Field(
        ..., ge=1900, le=2010, description="Birth year (determines Full Retirement Age)"
    )
    # Claiming at 62 can pay as little as 70% of this, and a simulation takes no
    # benefit under a cent. Two cents is the least that stays above one.
    pia_monthly: float = Field(
        ...,
        ge=0.02,
        le=10000,
        description="Primary Insurance Amount (monthly benefit at FRA)",
    )
    claiming_ages: list[int] = Field(
        default=[62, 63, 64, 65, 66, 67, 68, 69, 70],
        min_length=1,
        max_length=9,
        description="Claiming ages to compare (62-70)",
    )


class SSTimingResult(BaseModel):
    """Result for a single claiming age."""

    claiming_age: int
    monthly_benefit: float = Field(
        ..., description="Adjusted monthly benefit at this claiming age"
    )
    annual_benefit: float = Field(..., description="Annual benefit (monthly * 12)")
    adjustment_factor: float = Field(
        ..., description="Factor applied to PIA (e.g., 0.7 = 30% reduction)"
    )
    success_rate: float
    median_final_value: float
    total_ss_income_median: float = Field(
        ..., description="Total SS income over lifetime (median)"
    )
    total_taxes_median: float
    breakeven_vs_62: int | None = Field(
        None, description="Age at which cumulative benefits exceed claiming at 62"
    )


class SSTimingComparisonResult(BaseModel):
    """Results comparing Social Security claiming strategies."""

    birth_year: int
    full_retirement_age: float
    pia_monthly: float
    results: list[SSTimingResult]
    highest_success_claiming_age: int = Field(
        ..., description="Claiming age with the highest modeled success rate"
    )
    highest_lifetime_income_claiming_age: int = Field(
        ...,
        description="Claiming age with the highest modeled lifetime Social Security income",
    )


class AllocationInput(BaseModel):
    """Input for asset allocation comparison."""

    base_input: SimulationInput
    allocations: list[float] = Field(
        default=[0.2, 0.4, 0.6, 0.8, 1.0],
        min_length=1,
        max_length=10,
        description="Stock allocations to compare (0.0 to 1.0)",
    )

    def model_post_init(self, __context) -> None:
        """Validate allocations are between 0 and 1."""
        for alloc in self.allocations:
            if not 0.0 <= alloc <= 1.0:
                raise ValueError(f"Allocation {alloc} must be between 0.0 and 1.0")


class AllocationResult(BaseModel):
    """Result for a single asset allocation."""

    stock_allocation: float = Field(..., description="Fraction in stocks (0.0 to 1.0)")
    bond_allocation: float = Field(..., description="Fraction in bonds (0.0 to 1.0)")
    success_rate: float
    median_final_value: float
    percentile_5_final_value: float = Field(
        ..., description="5th percentile final value (worst case)"
    )
    percentile_95_final_value: float = Field(
        ..., description="95th percentile final value (best case)"
    )
    volatility: float = Field(..., description="Standard deviation of annual returns")
    expected_return: float = Field(..., description="Mean annual return")


class AllocationComparisonResult(BaseModel):
    """Results comparing asset allocation strategies."""

    results: list[AllocationResult]
    highest_success_allocation: float = Field(
        ..., description="Stock allocation with the highest modeled success rate"
    )
    lowest_volatility_allocation: float = Field(
        ...,
        description="Stock allocation with lowest volatility among tested options that meet the success threshold",
    )
    comparison_summary: str = Field(
        ..., description="Plain language factual summary of the modeled comparison"
    )


ComparisonJobState = Literal["queued", "running", "succeeded", "partial", "failed"]


class ComparisonOptionStatus(BaseModel):
    """How one option of a background comparison is doing."""

    option: str | int | float = Field(
        ..., description="State code, claiming age or stock allocation"
    )
    status: SimulationJobState
    progress: float = Field(..., ge=0, le=1, description="1 once it has ended")
    error: str | None = Field(default=None, description="Why it failed, if it did")


class ComparisonJobStatus(BaseModel):
    """Status of a background comparison, with the rows finished so far."""

    job_id: str
    kind: Literal["states", "ss_timing", "allocations"]
    status: ComparisonJobState = Field(
        ...,
        description="partial: every option has ended, and some of them failed",
    )
    progress: float = Field(..., ge=0, le=1, description="Mean over the options")
    options: list[ComparisonOptionStatus]
    result: (
        StateComparisonResult
        | SSTimingComparisonResult
        | AllocationComparisonResult
        | None
    ) = Field(
        default=None,
        description=(
            "What the synchronous endpoint returns, covering only the options "
            "that have succeeded so far. Null until one does."
        ),
    )
    error: str | None = Field(default=None, description="Set when status is failed")
    created_at: str
    updated_at: str
    completed_at: str | None = None


class WithdrawalStrategyComparisonInput(BaseModel):
    """Input for comparing holdings withdrawal-order strategies."""

    base_input: SimulationInput
    strategies: list[WithdrawalStrategy] = Field(
        default=["taxable_first", "traditional_first", "roth_first", "pro_rata"],
        min_length=1,
        max_length=4,
        description="Withdrawal strategies to compare. The base input strategy is always included.",
    )
    random_seed: int | None = Field(
        default=0,
        ge=0,
        description="Shared seed used for all strategy runs so differences reflect withdrawal order rather than different market paths. Set null to use the base input's seed, or one drawn for all the runs if it has none.",
    )

    @model_validator(mode="after")
    def require_holdings(self) -> "WithdrawalStrategyComparisonInput":
        """Withdrawal-order comparisons are only meaningful with holdings mode."""
        if not self.base_input.holdings:
            raise ValueError("holdings are required to compare withdrawal strategies")
        return self


class WithdrawalStrategyResult(BaseModel):
    """Summary result for one withdrawal strategy."""

    withdrawal_strategy: WithdrawalStrategy
    success_rate: float
    median_final_value: float
    total_taxes_median: float
    total_withdrawn_median: float
    median_depletion_age: int | None = None
    initial_withdrawal_rate: float
    success_rate_delta_vs_base: float
    median_final_value_delta_vs_base: float = Field(
        ...,
        description=(
            "Median across paths of each path's final value less its final value "
            "with the base strategy. It need not equal the difference between "
            "the two medians"
        ),
    )
    total_taxes_delta_vs_base: float = Field(
        ...,
        description=(
            "Median across paths of each path's total taxes less its total taxes "
            "with the base strategy, in the same way"
        ),
    )


class WithdrawalStrategyComparisonResult(BaseModel):
    """Results comparing withdrawal-order strategies under shared assumptions."""

    base_strategy: WithdrawalStrategy
    shared_random_seed: int | None
    results: list[WithdrawalStrategyResult]
    comparison_summary: str = Field(
        ..., description="Plain language factual summary of the modeled comparison"
    )


class HistoricalCohortComparisonInput(BaseModel):
    """Input for comparing contiguous historical market cohorts."""

    base_input: SimulationInput
    start_years: list[int] | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Optional historical cohort start years. If omitted, all valid start years are used.",
    )
    stock_index: Literal["sp500", "vt"] = Field(
        default="sp500",
        description="Stock index for historical cohorts. S&P 500 has the longest built-in history.",
    )
    bond_index: Literal["treasury", "bnd"] = Field(
        default="treasury",
        description="Bond index for historical cohorts. 10-year Treasury has the longest built-in history.",
    )
    include_mortality: bool = Field(
        default=False,
        description="Whether to include stochastic mortality in cohort outcomes. Defaults false to isolate market sequences.",
    )

    @field_validator("start_years")
    @classmethod
    def validate_start_years(cls, start_years: list[int] | None) -> list[int] | None:
        """Reject duplicate start years so each result row is a distinct cohort."""
        if start_years is None:
            return None
        duplicates = sorted(
            year for year in set(start_years) if start_years.count(year) > 1
        )
        if duplicates:
            raise ValueError(
                "Duplicate start year(s): "
                f"{', '.join(str(year) for year in duplicates)}"
            )
        return start_years

    @model_validator(mode="after")
    def require_simple_portfolio(self) -> "HistoricalCohortComparisonInput":
        """Historical cohorts currently use simple stock/bond allocation mode."""
        if self.base_input.holdings:
            raise ValueError(
                "historical cohort comparison currently requires simple stock/bond portfolio mode"
            )
        return self


class HistoricalCohortResult(BaseModel):
    """Summary result for one historical cohort start year."""

    start_year: int
    end_year: int
    success: bool
    final_value: float
    total_taxes: float
    total_withdrawn: float
    depletion_age: int | None = None


class HistoricalCohortComparisonResult(BaseModel):
    """Results comparing contiguous historical market cohorts."""

    stock_index: Literal["sp500", "vt"]
    bond_index: Literal["treasury", "bnd"]
    stock_allocation: float
    n_years: int
    cohort_success_rate: float
    results: list[HistoricalCohortResult]
    worst_start_year: int
    best_start_year: int
    worst_final_value: float
    best_final_value: float
    comparison_summary: str = Field(
        ..., description="Plain language factual summary of the modeled comparison"
    )


# === Household Tax Calculator Models ===


# PolicyEngine holds amounts as 32-bit floats, which keep about seven digits, so
# comparing two nearby incomes can report rounding as a tax cliff. When they are
# at least 1/100,000 of the household's total income apart, rounding moved the
# marginal rate by 0.6 of a percentage point at most in 192 measured cases.
# An income within cents of a threshold can still land on its wrong side: they
# hold $400,000.01 as $400,000.00, where a couple loses $50 of child tax credit
# (26 USC 24(b)(1)), and are up to $1 off at $25 million. Rounding what we send
# can't fix that, since PolicyEngine's own sums round again, so programs.py
# lists it as a caveat.
# Eggnest's own marginal rate compares incomes $1,000 apart (MARGINAL_RATE_DELTA
# in household.py), so a household's total is capped too. Above $33.5 million
# (2**25) these floats are $4 or more apart. From $67.1 million (2**26) of capital
# gains, that made PolicyEngine-US take turns between itemizing and the standard
# deduction as wages rose, which reported cliffs of $1,204 to $3,017 that the
# law doesn't have. $25 million stays below both.
MAX_ANNUAL_AMOUNT = 25_000_000
COMPARABLE_STEPS = 100_000


def _to_cents(amount: float) -> float:
    """Whole cents, so no positive amount is too small to divide by."""
    return round(amount, 2)


AnnualAmount = Annotated[
    float,
    Field(ge=0, le=MAX_ANNUAL_AMOUNT, allow_inf_nan=False),
    AfterValidator(_to_cents),
]


def _check_total_income(total: float) -> None:
    if round(total, 2) > MAX_ANNUAL_AMOUNT:
        raise ValueError(
            f"household income cannot total more than ${MAX_ANNUAL_AMOUNT:,} a year"
        )


class PersonInput(BaseModel):
    """Input for a single person in a household."""

    age: int = Field(..., ge=0, le=120, description="Person's age")
    employment_income: AnnualAmount = Field(
        default=0, description="Annual employment income"
    )
    self_employment_income: AnnualAmount = Field(
        default=0, description="Annual self-employment income"
    )
    social_security: AnnualAmount = Field(
        default=0, description="Annual Social Security benefits"
    )
    pension_income: AnnualAmount = Field(
        default=0,
        description="Annual pension income, taxed in full as a private pension",
    )
    investment_income: AnnualAmount = Field(
        default=0, description="Annual investment income (dividends, interest)"
    )
    capital_gains: AnnualAmount = Field(default=0, description="Annual capital gains")

    # Tax unit roles
    is_tax_unit_head: bool = Field(
        default=False, description="Is this person the tax unit head?"
    )
    is_tax_unit_spouse: bool = Field(
        default=False, description="Is this person the spouse?"
    )
    is_tax_unit_dependent: bool = Field(
        default=False, description="Is this person a dependent?"
    )

    @property
    def total_income(self) -> float:
        """Every annual amount entered for this person."""
        return (
            self.employment_income
            + self.self_employment_income
            + self.social_security
            + self.pension_income
            + self.investment_income
            + self.capital_gains
        )

    @model_validator(mode="after")
    def validate_roles(self) -> "PersonInput":
        """The head, the spouse and a dependent are different people."""
        roles = (
            self.is_tax_unit_head,
            self.is_tax_unit_spouse,
            self.is_tax_unit_dependent,
        )
        if sum(roles) > 1:
            raise ValueError(
                "a person can be only one of tax unit head, spouse and dependent"
            )
        return self

    def model_post_init(self, __context) -> None:
        """Auto-set dependent status for children under 19."""
        if self.age < 19 and not self.is_tax_unit_head and not self.is_tax_unit_spouse:
            object.__setattr__(self, "is_tax_unit_dependent", True)


def _with_head(people: list[PersonInput]) -> list[PersonInput]:
    """The people, one of them made tax unit head.

    The first who is neither a dependent nor a spouse; failing that, the first
    spouse. If everyone is a dependent, as everyone under 19 is by default, the
    oldest, then the one who earns most, then the one with most income: an
    18-year-old, not their baby. Dependents still tied go by most wages, then
    most of each other kind of income, so only identical people go by the order
    they are listed in.
    """

    def order(i: int) -> tuple[bool, bool, tuple[float, ...]]:
        person = people[i]
        if not person.is_tax_unit_dependent:
            return (False, person.is_tax_unit_spouse, ())
        ranking = (
            person.age,
            person.employment_income + person.self_employment_income,
            person.total_income,
            person.employment_income,
            person.social_security,
            person.pension_income,
            person.investment_income,
        )
        return (True, False, tuple(-value for value in ranking))

    index = min(range(len(people)), key=order)
    head = people[index].model_copy(
        update={
            "is_tax_unit_head": True,
            "is_tax_unit_spouse": False,
            "is_tax_unit_dependent": False,
        }
    )
    return [*people[:index], head, *people[index + 1 :]]


class HouseholdInput(BaseModel):
    """Input for a household tax calculation."""

    state: str = Field(..., description="Two-letter state code")
    year: int = Field(default=2025, ge=2020, le=2035, description="Tax year")
    filing_status: Literal[
        "single",
        "married_filing_jointly",
        "married_filing_separately",
        "head_of_household",
    ] = Field(default="single", description="Tax filing status")
    people: list[PersonInput] = Field(
        ..., min_length=1, description="People in the household"
    )

    @field_validator("state")
    @classmethod
    def validate_household_state(cls, state: str) -> str:
        """Normalize and validate state codes before PolicyEngine calls."""
        normalized = state.upper()
        if normalized not in STATE_FIPS:
            raise ValueError(f"Unsupported state code: {state}")
        return normalized

    @property
    def total_income(self) -> float:
        """Every annual amount entered for the household."""
        return sum(person.total_income for person in self.people)

    @model_validator(mode="after")
    def validate_total_income(self) -> "HouseholdInput":
        """Keep the total where a $1,000 raise can still be measured."""
        _check_total_income(self.total_income)
        return self

    def model_post_init(self, __context) -> None:
        """Name a tax unit head, then infer filing status from the household."""
        if not any(person.is_tax_unit_head for person in self.people):
            object.__setattr__(self, "people", _with_head(self.people))

        spouses = sum(1 for p in self.people if p.is_tax_unit_spouse)
        dependents = sum(1 for p in self.people if p.is_tax_unit_dependent)

        # Auto-set filing status if not explicitly set (still "single")
        if self.filing_status == "single":
            if spouses > 0:
                object.__setattr__(self, "filing_status", "married_filing_jointly")
            elif dependents > 0:
                object.__setattr__(self, "filing_status", "head_of_household")


class HouseholdResult(BaseModel):
    """Results from a household tax calculation.

    ``net_income = total_income - total_taxes + total_benefits``, which equals
    PolicyEngine-US ``household_net_income`` (health coverage excluded). Taxes
    are before refundable credits; refundable credits are counted once, in
    ``benefits``.
    """

    # Taxes, all before refundable credits
    federal_income_tax: float = Field(
        ...,
        description=(
            "Federal income tax after non-refundable credits and before refundable "
            "credits; refundable credits are counted in benefits."
        ),
    )
    state_income_tax: float = Field(
        ...,
        description=(
            "State income tax before refundable credits; PolicyEngine-US "
            "figures state elections, such as Wisconsin's retirement income "
            "exclusion, inside it"
        ),
    )
    payroll_tax: float = Field(
        default=0,
        description=(
            "Employee payroll taxes (Social Security, Medicare, Additional "
            "Medicare, state payroll) plus self-employment tax"
        ),
    )
    other_taxes: float = Field(
        default=0,
        description=(
            "Taxes other than federal income, state income and payroll taxes: "
            "state use tax, local income and occupational taxes, and any flat "
            "tax a PolicyEngine-US reform adds"
        ),
    )
    total_taxes: float = Field(..., description="All taxes before refundable credits")

    # Benefits, including refundable credits
    benefits: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Benefits and refundable tax credits by program, keyed by "
            "PolicyEngine-US variable name"
        ),
    )
    total_benefits: float = Field(
        default=0, description="Total benefits, including refundable tax credits"
    )
    refundable_tax_credits: float = Field(
        default=0,
        description="Federal and state refundable tax credits (part of total_benefits)",
    )
    non_refundable_tax_credits: float = Field(
        default=0,
        description=(
            "Federal non-refundable credits used (already subtracted in "
            "federal_income_tax)"
        ),
    )
    non_refundable_credit_breakdown: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Federal non-refundable credits by PolicyEngine-US variable name; "
            "unavailable_non_refundable_credits (negative) is the part that "
            "exceeds the tax the credits can offset. Sums to "
            "non_refundable_tax_credits."
        ),
    )

    # Income summary
    total_income: float = Field(
        ..., description="Total gross income entered, including Social Security"
    )
    net_income: float = Field(
        ..., description="total_income - total_taxes + total_benefits"
    )

    # Tax details
    tax_breakdown: dict[str, float] = Field(
        default_factory=dict, description="Taxes by type; sums to total_taxes"
    )
    marginal_tax_rate: float = Field(
        default=0,
        description=(
            "Share of $1,000 more wages for the primary earner (the non-dependent "
            "person with the highest earnings) that does not reach net income "
            "(taxes plus benefit and credit reductions)"
        ),
    )
    effective_tax_rate: float = Field(
        default=0, description="total_taxes / total_income"
    )
    citations: list[Citation] = Field(
        default_factory=list,
        description="Deduplicated source links for the fields in this result",
    )
    output_citations: dict[str, list[Citation]] = Field(
        default_factory=dict,
        description="Source links keyed by result field, e.g. benefits.snap",
    )


class LifeEventComparisonInput(BaseModel):
    """Input for comparing life events."""

    before: HouseholdInput
    after: HouseholdInput
    event_name: str = Field(default="Life Event", description="Name of the life event")


class LifeEventComparison(BaseModel):
    """Results comparing before/after a life event."""

    event_name: str
    before_result: HouseholdResult
    after_result: HouseholdResult
    tax_change: float = Field(
        ..., description="Change in total taxes (positive = more taxes)"
    )
    benefit_change: float = Field(
        ..., description="Change in total benefits (positive = more benefits)"
    )
    net_income_change: float = Field(
        ..., description="Change in net income (positive = better off)"
    )


class ProgramOutput(BaseModel):
    """A machine-readable output exposed by an Eggnest program."""

    name: str
    label: str
    kind: Literal["scalar", "judgment", "object", "series"]
    description: str
    unit: str | None = None


class ProgramSpec(BaseModel):
    """A program or engine an AI agent can safely call."""

    id: str
    display_name: str
    country: str
    jurisdiction: str
    scope: str
    engine: str
    cli: str
    primary_output: str
    outputs: list[ProgramOutput]
    caveats: list[str] = Field(default_factory=list)


class HouseholdValidationResult(BaseModel):
    """Validation response designed for agent intake loops."""

    status: Literal["ready", "needs_input", "invalid"]
    missing_inputs: list[str] = Field(default_factory=list)
    high_impact_questions: list[str] = Field(default_factory=list)
    safe_defaults_used: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class EarningsGridInput(BaseModel):
    """Input for comparing household resources across earned-income levels."""

    base_input: HouseholdInput
    person_index: int = Field(
        default=0,
        ge=0,
        description="Index of the person whose employment income varies.",
    )
    income_min: AnnualAmount = Field(default=0, description="Lowest annual earnings.")
    income_max: AnnualAmount = Field(
        default=80_000, description="Highest annual earnings."
    )
    step: float = Field(
        default=1_000,
        gt=0,
        allow_inf_nan=False,
        description="Annual earnings increment.",
    )

    @model_validator(mode="after")
    def validate_grid(self) -> "EarningsGridInput":
        """Keep grids bounded and aligned with the household shape."""
        if self.person_index >= len(self.base_input.people):
            raise ValueError("person_index must refer to an existing household member")
        levels = earnings_grid_values(self.income_min, self.income_max, self.step)
        top_total = (
            self.base_input.total_income
            - self.base_input.people[self.person_index].employment_income
            + levels[-1]
        )
        _check_total_income(top_total)
        # Whole cents, so that a gap exactly at the limit passes.
        total_cents = round(top_total * 100)
        gaps = [round((high - low) * 100) for low, high in pairwise(levels)]
        if any(gap < 100 or gap * COMPARABLE_STEPS < total_cents for gap in gaps):
            finest = max(100, math.ceil(total_cents / COMPARABLE_STEPS)) / 100
            raise ValueError(
                f"earnings levels must be at least ${finest:,.2f} apart at this "
                "household's income; use a larger step, or an income_max that "
                "whole steps reach"
            )
        return self


class EarningsGridPoint(BaseModel):
    """Household resources at one annual earnings level."""

    employment_income: float
    total_income: float
    net_income: float
    total_taxes: float
    total_benefits: float
    benefits: dict[str, float] = Field(default_factory=dict)
    delta_net_income: float | None = None
    effective_marginal_rate: float | None = None


class EarningsGridCliff(BaseModel):
    """A grid interval where higher earnings reduce net resources."""

    from_income: float
    to_income: float
    net_income_change: float
    tax_change: float
    benefit_change: float
    effective_marginal_rate: float
    benefit_changes: dict[str, float] = Field(default_factory=dict)


class EarningsGridComparisonResult(BaseModel):
    """Results comparing household resources across earned-income levels."""

    person_index: int
    income_min: float
    income_max: float
    step: float
    rows: list[EarningsGridPoint]
    cliffs: list[EarningsGridCliff] = Field(default_factory=list)
    largest_cliff: EarningsGridCliff | None = None
    comparison_summary: str
    citations: list[Citation] = Field(default_factory=list)
    output_citations: dict[str, list[Citation]] = Field(default_factory=dict)
