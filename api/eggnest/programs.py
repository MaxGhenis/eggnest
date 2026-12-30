"""Agent-facing program catalog for Eggnest calculation surfaces."""

from __future__ import annotations

from .models import ProgramOutput, ProgramSpec
from .models_uk import UKSimulationResult
from .models_uk_drawdown import UKDrawdownYearResult
from .models_us_drawdown import USDrawdownYearResult

PROGRAMS: list[ProgramSpec] = [
    ProgramSpec(
        id="us_household_resources",
        display_name="US household resources",
        country="USA",
        jurisdiction="us",
        scope=(
            "Annual household taxes, credits, selected benefits, and net resources "
            "for a US household."
        ),
        engine="us_household_resources",
        cli="eggnest household run household.yaml --output-format envelope",
        primary_output="household_resources_result.net_income",
        outputs=[
            ProgramOutput(
                name="net_income",
                label="Net household resources",
                kind="scalar",
                unit="USD/year",
                description=(
                    "Gross income minus modeled taxes plus modeled benefits; equals "
                    "PolicyEngine-US household_net_income without health coverage."
                ),
            ),
            ProgramOutput(
                name="total_taxes",
                label="Total taxes",
                kind="scalar",
                unit="USD/year",
                description=(
                    "All taxes before refundable credits: federal income tax after "
                    "non-refundable credits, state and local income taxes, state "
                    "use tax, local occupational taxes, employee payroll taxes "
                    "(including state payroll taxes), and self-employment tax."
                ),
            ),
            ProgramOutput(
                name="total_benefits",
                label="Total benefits",
                kind="scalar",
                unit="USD/year",
                description=(
                    "Modeled benefits other than Social Security and health "
                    "coverage, federal and state refundable tax credits, and the "
                    "Alaska Permanent Fund Dividend, returned by PolicyEngine-US."
                ),
            ),
            ProgramOutput(
                name="marginal_tax_rate",
                label="Marginal tax rate",
                kind="scalar",
                unit="rate",
                description=(
                    "Share of $1,000 more annual wages for the primary earner "
                    "that does not reach net income, including benefit and credit "
                    "phase-outs."
                ),
            ),
        ],
        caveats=[
            "Policy logic is delegated to PolicyEngine-US.",
            "Current household surface captures annual income and the benefits PolicyEngine-US models; detailed monthly expenses are not yet modeled.",
            "Health coverage is excluded from net income.",
            "Taxes every pension as a private one. A government pension can get more relief from its state than this shows.",
            "Medicare premiums depend on income two years earlier, which the household input doesn't ask for. PolicyEngine-US estimates it from this year's income, and the marginal tax rate, the earnings grid and a before-and-after comparison of the same adults hold it at that estimate.",
            "PolicyEngine-US holds amounts as 32-bit floats, which put $400,000 up to 2 cents off and $25 million up to $1 off, so an income that close to a threshold can land on the wrong side of it.",
            "The household input has no county, so PolicyEngine-US places the household in the alphabetically first county in its state (for example Albany County, NY, or Alameda County, CA); county- and city-specific rules are that county's, so New York City income tax and city wage taxes such as Philadelphia's do not apply.",
        ],
    ),
    ProgramSpec(
        id="us_retirement",
        display_name="US retirement simulation",
        country="USA",
        jurisdiction="us",
        scope="Monte Carlo retirement outcomes with PolicyEngine-US tax calculations.",
        engine="us_retirement",
        cli="eggnest core run scenario.yaml --engine us_retirement --output-format envelope",
        primary_output="us_simulation_result.success_rate",
        outputs=[
            ProgramOutput(
                name="success_rate",
                label="Modeled success rate",
                kind="scalar",
                unit="rate",
                description="Share of paths that avoid depletion before death or horizon.",
            ),
            ProgramOutput(
                name="median_final_value",
                label="Median final portfolio value",
                kind="scalar",
                unit="USD",
                description=(
                    "Median portfolio value at the end of the modeled horizon, "
                    "in cash terms (the engine is nominal)."
                ),
            ),
        ],
        caveats=[
            "Educational calculator output only; not financial advice.",
            "Counts federal and state income tax and employee payroll taxes, but not Medicare premiums, benefits, self-employment tax or local taxes.",
            "A couple files jointly through the year of the first death, and the survivor then files as single. Withdrawals, dividends, gains and annuity payments count as the primary person's while alive, then the survivor's.",
            "Treats all of a stock fund's dividends as qualified, which understates tax a little.",
            "For couples, adds no spousal benefit and gives survivors the larger scheduled payment without age rules, the 82.5% floor or a cutoff for credits at death.",
            "For people working before full retirement age, skips the Social Security earnings test.",
            "For traditional accounts, ignores the smaller minimum for a sole beneficiary spouse more than ten years younger and any delay a current employer's 401(k) allows.",
            "Taxes what spending takes from a taxable account as a long-term gain in full, and lets states tax Treasury interest. Both overstate tax.",
            "Doesn't tax the extra withdrawal, from any account, that pays the year's tax. This understates tax.",
            "With money in a list of holdings, returns come from the bootstrap or block bootstrap. Asking for the normal or historical model runs the bootstrap, and a simulation's return_model says so.",
            "Taxes pensions and annuity payments in full, as private pension income. An annuity bought with after-tax money is partly a return of that money, so its tax is overstated.",
        ],
    ),
    ProgramSpec(
        id="uk_retirement",
        display_name="UK retirement simulation",
        country="GBR",
        jurisdiction="uk",
        scope="UK ISA/SIPP/GIA retirement outcomes with PolicyEngine UK tax calculations.",
        engine="uk_retirement",
        cli="eggnest core run scenario.yaml --engine uk_retirement --output-format envelope",
        primary_output="uk_simulation_result.success_rate",
        outputs=[
            ProgramOutput(
                name="success_rate",
                label="Modeled success rate",
                kind="scalar",
                unit="rate",
                # One definition: the result model's own field description.
                description=UKSimulationResult.model_fields["success_rate"].description,
            ),
            ProgramOutput(
                name="median_final_value",
                label="Median final portfolio value",
                kind="scalar",
                unit="GBP",
                description=(
                    "Median portfolio value at the end of the modeled horizon, "
                    "in cash terms."
                ),
            ),
            ProgramOutput(
                name="median_final_value_real",
                label="Median final portfolio value in today's money",
                kind="scalar",
                unit="GBP",
                description=(
                    "Median of each path's final portfolio at that path's own "
                    "prices; the UK simulator page shows this figure."
                ),
            ),
        ],
        caveats=["Educational calculator output only; not financial advice."],
    ),
    ProgramSpec(
        id="uk_drawdown_year",
        display_name="UK drawdown year",
        country="GBR",
        jurisdiction="uk",
        scope=(
            "What drawing a chosen amount from a pension pot, ISA, GIA or cash "
            "costs one person in income tax, National Insurance and Pension "
            "Credit over the 2026/27 tax year, across draws up to at least £180,000 "
            "or 1.25 times the chosen draw, within the balance."
        ),
        engine="uk_drawdown_year",
        cli=(
            "eggnest core run scenario.yaml --engine uk_drawdown_year "
            "--output-format envelope"
        ),
        primary_output="uk_drawdown_year_result.money_to_spend",
        outputs=[
            ProgramOutput(
                name="money_to_spend",
                label="Money to spend",
                kind="scalar",
                unit="GBP/year",
                description=UKDrawdownYearResult.model_fields["at_chosen_draw"]
                .annotation.model_fields["money_to_spend"]
                .description,
            ),
            ProgramOutput(
                name="pension_credit",
                label="Pension Credit",
                kind="object",
                unit="GBP/year",
                description=(
                    "`amount` holds the year's Guarantee Credit for one person, with "
                    "an undrawn pot counted at the annuity income it could buy; "
                    "`engine` and `citations` say what computed it."
                ),
            ),
            ProgramOutput(
                name="next_1000",
                label="Where the next £1,000 goes",
                kind="object",
                unit="share",
                description=(
                    "Shares of the next £1,000 of draw kept, paid in tax and lost "
                    "in Pension Credit; they add to 1. A smaller step near the end "
                    "of the account, and null once it is empty."
                ),
            ),
        ],
        caveats=[
            "Needs the Axiom rules engine and a rulespec-uk checkout.",
            "Covers one person living alone and leaves out Savings Credit, Pension Credit's additions for severe disability, caring and housing costs, Housing Benefit and Council Tax Reduction.",
            "Doesn't cover Scottish taxpayers.",
        ],
    ),
    ProgramSpec(
        id="us_drawdown_year",
        display_name="US drawdown year",
        country="USA",
        jurisdiction="us",
        scope=(
            "What drawing a chosen amount from a traditional IRA or 401(k), a "
            "Roth IRA, taxable investments or cash costs a single person or a "
            "married couple, everyone 65 or older, in 2026 federal and state "
            "income tax and in benefits, and how it moves their Medicare "
            "premiums in 2028. It also shows how that changes with the draw, up to "
            "the larger of $250,000 and 1.25 times the chosen draw, within what the "
            "account holds."
        ),
        engine="us_drawdown_year",
        cli=(
            "eggnest core run scenario.yaml --engine us_drawdown_year "
            "--output-format envelope"
        ),
        primary_output="us_drawdown_year_result.money_to_spend",
        outputs=[
            ProgramOutput(
                name="money_to_spend",
                label="Money to spend",
                kind="scalar",
                unit="USD/year",
                description=USDrawdownYearResult.model_fields["at_chosen_draw"]
                .annotation.model_fields["money_to_spend"]
                .description,
            ),
            ProgramOutput(
                name="benefits",
                label="Benefits",
                kind="object",
                unit="USD/year",
                description="`amount` holds the year's total: "
                + USDrawdownYearResult.model_fields["at_chosen_draw"]
                .annotation.model_fields["benefits"]
                .description,
            ),
            ProgramOutput(
                name="medicare_surcharge",
                label="Medicare surcharge two years on",
                kind="object",
                unit="USD/year",
                description=(
                    "The income-related Part B and Part D premiums Social Security "
                    "sets for 2028 from this year's income, at PolicyEngine-US's "
                    "projections of the 2028 lines and amounts until it holds "
                    "Medicare's own."
                ),
            ),
            ProgramOutput(
                name="next_1000",
                label="Where the next $1,000 goes",
                kind="object",
                unit="share",
                description=(
                    "Shares of the next $1,000 of draw the household keeps, pays "
                    "in tax and loses in benefits; they add to 1. A smaller step "
                    "near the end of the account, and null once less than $1 is "
                    "left."
                ),
            ),
        ],
        caveats=[
            "Covers one person filing single or a married couple filing jointly, everyone 65 or older by the end of 2026.",
            "Counts savings at their balances on January 1, 2026, and doesn't count the value of Medicaid or the Medicare Savings Programs.",
            "Makes two changes to PolicyEngine-US's rules. For SSI: because we count retirement, brokerage and cash balances as SSI resources, we leave retirement withdrawals out of SSI income. That is Eggnest's reading of 20 CFR 416.1103(c); SSA's rules don't say it in words for your own IRA or 401(k). SNAP still counts them. SSI also leaves out interest and dividends (42 USC 1382a(b)(23)), as PolicyEngine-US does without a change. For New York: we leave workplace plan withdrawals out of the $20,000 pension exclusion, which covers payments from an employer's plan only when they are regular (N.Y. Tax Law 612(c)(3-a)). It can also cover one-off payments from a self-employed person's own plan, unless special lump-sum averaging taxes them or the money went in after retirement (20 NYCRR 112.3(c)(2)(ii); Form IT-201-I). The inputs don't tell those apart, so we tax them too.",
            "Applies PolicyEngine-US’s projections of Medicare’s 2028 income lines and amounts until it holds Medicare’s own. The projected lines count only the inflation figures PolicyEngine-US holds, while the law counts inflation through August 2027.",
        ],
    ),
]


def list_programs(jurisdiction: str | None = None) -> list[ProgramSpec]:
    """Return programs available to agent callers."""
    if jurisdiction is None:
        return PROGRAMS
    normalized = jurisdiction.lower()
    return [
        program
        for program in PROGRAMS
        if program.jurisdiction.lower() == normalized
        or program.country.lower() == normalized
    ]
