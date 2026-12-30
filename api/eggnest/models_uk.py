"""Pydantic models for the UK simulator."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .money import SimulatedAmount

UKAccountType = Literal["isa", "sipp", "gia"]
UKReturnSource = Literal[
    "gaussian",
    "historical_bootstrap",
    "historical_block_bootstrap",
    "historical_sequential",
]
UKEarningsModel = Literal["flat", "deterministic", "stochastic"]
UKRegion = Literal[
    "London",
    "South East",
    "South West",
    "East Midlands",
    "West Midlands",
    "Yorkshire and the Humber",
    "North East",
    "North West",
    "East of England",
    "Scotland",
    "Wales",
    "Northern Ireland",
]


class UKSimulationInput(BaseModel):
    """Input parameters for a UK retirement simulation."""

    model_config = ConfigDict(allow_inf_nan=False)

    # Demographics
    current_age: int = Field(ge=18, le=100)
    max_age: int = Field(ge=25, le=120)
    gender: Literal["male", "female"] = "male"
    region: UKRegion = "London"

    # Accounts (GBP)
    isa_balance: SimulatedAmount = Field(default=0.0)
    sipp_balance: SimulatedAmount = Field(default=0.0)
    gia_balance: SimulatedAmount = Field(default=0.0)

    # Spending
    annual_spending: SimulatedAmount
    spending_mode: Literal["real", "nominal"] = "real"

    # Income sources (annual, GBP)
    state_pension_annual: SimulatedAmount = Field(
        default=12547.60,
        description=(
            "Annual State Pension in today's money: what is in payment now, or "
            "what the person would get at State Pension age without deferring. It "
            "rises with prices each year. Default: the full new State Pension for "
            "2026/27, £241.30 a week x 52 (gov.uk/new-state-pension/what-youll-get)."
        ),
    )
    state_pension_start_age: int | None = Field(
        ge=55,
        le=75,
        default=None,
        description=(
            "Age at which the person claims the State Pension. Left out, or "
            "below their State Pension age, they claim on the day they reach "
            "that age, because nothing is payable sooner. Claiming later raises "
            "the pension for life."
        ),
    )
    other_pension_income: SimulatedAmount = Field(
        default=0.0,
        description=(
            "Annual pension already in payment, before tax, apart from the State "
            "Pension: a final salary pension or an annuity, say. It is paid from "
            "the first year for life."
        ),
    )
    other_pension_rises: bool = Field(
        default=True,
        description=(
            "Whether other_pension_income rises with prices each year. If not, it "
            "stays the same in cash terms."
        ),
    )
    employment_income: SimulatedAmount = Field(
        default=0.0,
        description=(
            "Gross employment earnings. If earnings_model='stochastic', this "
            "is the year-0 starting level, not a flat value for all years."
        ),
    )
    retirement_age: int = Field(ge=18, le=80, default=67)
    earnings_model: UKEarningsModel = Field(
        default="flat",
        description=(
            "How employment income evolves over pre-retirement years: 'flat' "
            "holds employment_income constant (original behaviour), "
            "'deterministic' applies a UK age-wage hump profile, 'stochastic' "
            "adds AR(1) permanent + iid transitory shocks calibrated from the "
            "UK earnings-dynamics literature (Blundell-Pistaferri-Preston-style)."
        ),
    )
    earnings_persistent_sigma: float = Field(
        ge=0.0,
        le=0.5,
        default=0.10,
        description=(
            "Stdev of annual innovation to the persistent log-earnings "
            "component (σ_η). UK calibration ≈ 0.10; multiply by ~1.4 for US."
        ),
    )
    earnings_transitory_sigma: float = Field(
        ge=0.0,
        le=0.5,
        default=0.20,
        description=(
            "Stdev of the transitory log-earnings shock (σ_ε). "
            "UK calibration ≈ 0.20; multiply by ~1.3 for US."
        ),
    )
    earnings_persistence: float = Field(
        ge=0.0,
        le=1.0,
        default=0.97,
        description="AR(1) coefficient on the persistent earnings component (ρ).",
    )
    earnings_profile_peak_growth: float = Field(
        ge=0.0,
        le=1.5,
        default=0.40,
        description=(
            "Entry-to-peak log-earnings growth in the deterministic age profile. "
            "UK ≈ 0.40 (compressed); US ≈ 0.55."
        ),
    )
    savings_rate: float = Field(
        ge=0.0,
        le=1.0,
        default=0.08,
        description=(
            "Fraction of gross pre-retirement earnings that the person saves from "
            "their own pay each year. Nothing is added for an employer's "
            "contributions or tax relief."
        ),
    )
    sipp_contribution_share: float = Field(
        ge=0.0,
        le=1.0,
        default=1.0,
        description=(
            "Share of annual savings routed to SIPP (rest → ISA). " "1.0 = all pension."
        ),
    )

    # Return model
    return_source: UKReturnSource = Field(
        default="historical_block_bootstrap",
        description=(
            "How to generate annual returns: 'gaussian' uses expected_return/"
            "return_volatility; the historical_* variants sample from 150 years "
            "of UK equity + gilt + CPI history (JST Macrohistory)."
        ),
    )

    # Market assumptions (decimal fractions; only used when return_source='gaussian')
    expected_return: float = Field(ge=-0.1, le=0.2, default=0.055)
    return_volatility: float = Field(ge=0.0, le=0.5, default=0.15)
    dividend_yield: float = Field(ge=0.0, le=0.15, default=0.025)
    # Equity/gilt allocation split (only used for historical sampling).
    equity_weight: float = Field(
        ge=0.0,
        le=1.0,
        default=0.6,
        description="Portfolio weight on UK equities (balance: UK gilts).",
    )

    # Inflation (only used when return_source='gaussian')
    inflation_rate: float = Field(ge=0.0, le=0.15, default=0.025)

    # Monte Carlo controls
    n_simulations: int = Field(ge=100, le=50000, default=5000)
    random_seed: int = Field(ge=0, default=42)
    include_mortality: bool = True

    @model_validator(mode="after")
    def validate_cross_fields(self) -> UKSimulationInput:
        """Validate fields whose correctness depends on other inputs.

        The UK simulator runs max_age - current_age + 1 years inclusively, so
        max_age == current_age is a valid single-year simulation.
        """
        if self.max_age < self.current_age:
            raise ValueError("max_age must be at least current_age")
        return self


class UKYearBreakdown(BaseModel):
    """Per-year median results from the UK simulation."""

    year_index: int
    age: int
    portfolio_start: float
    portfolio_end: float
    spending_target: float
    # Net income plus gross account withdrawals, less cash_set_aside and plus
    # cash_used: the cash available before contributions.
    total_income: float
    # Employment income, pensions in payment and GIA dividends less income tax
    # and employee NI (including tax on SIPP draws). Benefits are not modeled.
    net_income: float = 0.0
    withdrawal: float
    # Pension and ISA contributions paid out of earnings.
    contributions: float = 0.0
    # Spending the accounts could not cover this year (median across paths).
    unmet_spending: float = 0.0
    # Share of all simulated paths that are alive this year and have more than
    # £1 of unmet spending (the denominator includes paths that have died).
    shortfall_share: float = 0.0
    # Share of all simulated paths that are alive this year with unmet
    # spending while their SIPP held money they were under the Minimum Pension
    # Age to draw (55, or 57 from 6 April 2028).
    sipp_locked_shortfall_share: float = 0.0
    # GIA dividends not needed for spending, reinvested in the GIA.
    reinvested_dividends: float = 0.0
    # Part of the SIPP draw at 55, after tax, held as cash for the year at 56,
    # when the rise in the Minimum Pension Age shuts the SIPP again.
    cash_set_aside: float = 0.0
    # That cash, spent this year.
    cash_used: float = 0.0
    total_tax: float
    inflation_rate: float
    portfolio_return: float
    effective_tax_rate: float
    state_pension: float
    other_pension_income: float = 0.0
    employment_income: float
    sipp_withdrawal: float
    # Taxable portion of the SIPP draw (gross minus tax-free cash); the
    # income figure pension credit screening should use.
    sipp_taxable_withdrawal: float = 0.0
    isa_withdrawal: float
    gia_withdrawal: float


class UKCitationRef(BaseModel):
    """Statute or regulation citation backing a computed number."""

    id: str
    url: str


class UKPensionCreditScreen(BaseModel):
    """Guarantee credit (Pension Credit) screening across simulated paths.

    Computed with the Axiom rules engine from statute encodings: State
    Pension Credit Act 2002 s.2 with SI 2002/1792 reg 6 (minimum guarantee)
    and reg 15(6) (income deemed from capital), for a sample of simulated
    paths in each year they are alive at or past the qualifying age. A
    screening estimate, not a benefits decision.
    """

    status: Literal["screened", "under_qualifying_age"] = Field(
        description=(
            "'under_qualifying_age' when the person reaches Pension Credit "
            "qualifying age only after max_age, so nothing is screened."
        )
    )
    qualifying_age_years: int
    qualifying_age_months: int = Field(
        description="Months past qualifying_age_years (State Pension age)."
    )
    weekly_minimum_guarantee: float | None = Field(
        default=None,
        description=(
            "Single claimant's standard minimum guarantee today (reg 6). Later "
            "years raise it with prices, as the State Pension."
        ),
    )
    paths_screened: int = 0
    share_of_paths_indicated: float = Field(
        default=0.0,
        description=(
            "Share of screened paths with guarantee credit indicated in at "
            "least one year they are alive from the qualifying age."
        ),
    )
    ages: list[int] = Field(
        default=[], description="Simulated ages from the first qualifying year."
    )
    share_indicated_by_age: list[float] = Field(
        default=[],
        description="Share of screened paths alive at each age with credit indicated.",
    )
    median_annual_amount_by_age: list[float] = Field(
        default=[],
        description=(
            "Median annual guarantee credit in today's money among paths "
            "indicated at each age (0 when none), pro rata in the year the "
            "qualifying age falls."
        ),
    )
    median_annual_amount: float = Field(
        default=0.0,
        description=(
            "Median guarantee credit in today's money across every path-year "
            "with credit indicated, at its full-year rate (the qualifying year "
            "is not pro rata here); 0 when none."
        ),
    )
    first_age_indicated: int | None = Field(
        default=None,
        description="Median first age with credit among indicated paths.",
    )
    citations: list[UKCitationRef] = []


class UKSimulationResult(BaseModel):
    """Aggregated simulation output."""

    metadata: dict
    success_rate: float = Field(
        description=(
            "Share of paths with no year, while alive, in which more than £1 "
            "of the spending target went unmet."
        )
    )
    strict_horizon_success_rate: float = Field(
        description=(
            "Share of paths meeting the spending target in every year to "
            "max_age, ignoring mortality."
        )
    )
    sipp_locked_shortfall_rate: float = Field(
        default=0.0,
        description=(
            "Share of paths with a year, while alive, of unmet spending while "
            "their SIPP held money they were under the Minimum Pension Age to "
            "draw (55, or 57 from 6 April 2028). These paths also count as "
            "failures in success_rate."
        ),
    )
    median_final_value: float
    median_final_value_real: float
    percentiles: dict[str, float]
    percentiles_real: dict[str, float]
    percentile_paths: dict[str, list[float]]
    tax_percentile_paths: dict[str, list[float]] = {}
    earnings_percentile_paths: dict[str, list[float]] = {}
    year_breakdown: list[UKYearBreakdown]
    initial_withdrawal_rate: float
    prob_10_year_failure: float = Field(
        description=(
            "Share of paths whose first year of unmet spending, while alive, "
            "falls in the first ten simulated years."
        )
    )
    percentile_path_start_years: dict[str, int] | None = Field(
        default=None,
        description=(
            "Per-percentile start year of the representative cohort: for each "
            "p ∈ {5,25,50,75,95}, the start year of the sim whose final "
            "portfolio value is closest to that percentile. Only populated for "
            "sequential sampling."
        ),
    )
    pension_credit: UKPensionCreditScreen | None = Field(
        default=None,
        description=(
            "Guarantee credit screening for up to 500 evenly spaced simulated "
            "paths, computed from statute encodings via the Axiom rules "
            "engine when it is configured; null otherwise."
        ),
    )
