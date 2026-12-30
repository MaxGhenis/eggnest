/** Client for the one-year US drawdown calculator. */

import { apiFetch, LONG_TIMEOUT_MS } from "./api";

export type USDrawSource = "traditional" | "roth" | "taxable" | "cash";
export type USFilingStatus = "single" | "married_filing_jointly";
export type USDrawOwner = "you" | "spouse";
/** An IRA, or a workplace plan such as a 401(k) or 403(b). */
export type USTraditionalAccount = "ira" | "workplace_plan";
export type USMarkerKind =
  "benefit_ends" | "coverage_ends" | "medicare_surcharge_step" | "required_minimum_reached";
export type USCoverage = "medicaid" | "msp" | "csfp";
// Older responses carry only health coverage.
export type Eligibility = Record<"medicaid" | "msp", boolean> & { csfp?: boolean };

export interface USDrawdownPerson {
  birth_year: number;
  social_security: number;
  pension_income: number;
  government_pension_income: number;
  earnings: number;
  traditional_balance: number;
  roth_balance: number;
  other_traditional_withdrawals: number;
  /** Where the other traditional withdrawals come from. */
  other_withdrawals_account: USTraditionalAccount;
  roth_conversion: number;
}

export interface USDrawdownYearInput {
  tax_year: 2026;
  state: string;
  filing_status: USFilingStatus;
  you: USDrawdownPerson;
  spouse: USDrawdownPerson | null;
  taxable_interest: number;
  tax_exempt_interest: number;
  dividends: number;
  taxable_balance: number;
  taxable_gain_share: number;
  cash_savings: number;
  monthly_rent?: number;
  monthly_mortgage?: number;
  property_tax?: number;
  home_insurance?: number;
  heating_or_cooling?: boolean;
  monthly_medical?: number;
  draw_source: USDrawSource;
  draw_owner: USDrawOwner;
  /** For a traditional draw, the kind of account it comes from. */
  draw_account: USTraditionalAccount;
  draw_amount: number;
}

export interface USCitation {
  id: string;
  source: string;
  title: string;
  url: string;
}

export interface USDrawdownFigure {
  amount: number;
  engine: string;
  citations: USCitation[];
}

export interface USDrawdownOutcome {
  draw: number;
  taxable_draw: number;
  federal_income_tax: number;
  state_income_tax: number;
  other_taxes: number;
  benefits: number;
  /** The benefits above by PolicyEngine-US program; every row lists the same programs. */
  benefits_by_program: Record<string, number>;
  taxable_social_security: number;
  medicare_income: number;
  later_medicare_surcharge: number;
  money_to_spend: number;
}

export interface USDrawdownSlice {
  draw_from: number;
  draw_to: number;
  kept: number;
  to_tax: number;
  to_benefits: number;
  social_security_taxed: number;
  /** The API located a tax or benefit changing all at once in this band; its rates spread the jump over the band's width. */
  jump: boolean;
}

export interface USDrawdownMarker {
  kind: USMarkerKind;
  draw: number;
  program: string | null;
  amount: number | null;
}

export interface USRequiredMinimum {
  person: USDrawOwner;
  age: number;
  balance: number;
  divisor: number;
  amount: number;
  /** Traditional withdrawals entered besides the draw. */
  other_withdrawals: number;
  /** The draw, if it comes from this person's traditional accounts, and their other withdrawals. */
  withdrawn: number;
  /** What this person converts to a Roth IRA in the year. */
  roth_conversion: number;
  /**
   * The part of that conversion the law counts as paying out what withdrawals
   * leave of the minimum, so it can't go into a Roth IRA.
   */
  conversion_as_minimum: number;
  /** What withdrawals and conversion_as_minimum leave of the minimum. */
  shortfall: number;
  /** 2026 is the first year a minimum is due (age 73): it can wait until April 1, 2027. */
  first_year: boolean;
  /** ISO date: the last day to take the 2026 minimum without an excise tax. */
  due_by: string;
  excise_tax_rate: number;
  /** Nothing in the first year, when a shortfall can still be taken by April 1, 2027. */
  excise_tax_on_shortfall: number;
}

export interface USMedicareSurcharge {
  premium_year: number;
  /**
   * Latest year of CMS's income lines and amounts PolicyEngine-US holds; before
   * premium_year, the API applies PolicyEngine-US's projections. Every released
   * API sends it. It is optional only for skew between deploys of this
   * calculator before its first release: an API built from an earlier commit of
   * its pull request sent rates_year instead, and the page then gives the
   * projection copy, though that API applied 2026's lines.
   */
  published_year?: number;
  people_on_medicare: number;
  lines: number[];
  at_chosen_draw: number;
  with_no_draw: number;
}

/** A figure in the year's ledger that a coverage result feeds. */
export type USNotedFigure = "snap" | "money_to_spend";

/**
 * A caveat on some of the household's coverage results: its state decides them
 * by rules PolicyEngine-US doesn't follow: California's for retirement savings
 * in payout, and the higher Medicare Savings Program limits of DC, Maine,
 * Massachusetts, New York and Washington.
 */
export interface USCoverageNote {
  /** The coverage results the caveat qualifies. */
  coverage: USCoverage[];
  /** The figures those results can also make wrong. */
  figures: USNotedFigure[];
  /** The caveat, word for word as the run's caveats give it. */
  caveat: string;
}

export interface USDrawdownYearResult {
  tax_year: number;
  state: string;
  filing_status: USFilingStatus;
  draw_source: USDrawSource;
  draw_owner: USDrawOwner;
  account_left: number;
  federal_income_tax: USDrawdownFigure;
  state_income_tax: USDrawdownFigure;
  other_taxes: USDrawdownFigure;
  benefits: USDrawdownFigure;
  snap_possible?: boolean;
  itemizes_state_tax?: boolean;
  mi_medicaid_asset_gap?: boolean;
  coverage_at_chosen_draw: Eligibility;
  coverage_with_no_draw: Eligibility;
  /** Absent from an older API, which reads as none. */
  coverage_notes?: USCoverageNote[];
  money_to_spend: number;
  at_chosen_draw: USDrawdownOutcome;
  with_no_draw: USDrawdownOutcome;
  next_1000: USDrawdownSlice | null;
  medicare_surcharge: USMedicareSurcharge;
  required_minimums: USRequiredMinimum[];
  sweep: USDrawdownOutcome[];
  bands: USDrawdownSlice[];
  markers: USDrawdownMarker[];
  assumptions: {
    taxable_gain_share_applied: number | null;
    savings_tested_on: string;
    retirement_accounts_count_for_ssi_tests: boolean;
    dividends_qualified: boolean;
    money_spent_evenly_through_year: boolean;
  };
}

export interface USDrawdownSource {
  name: string;
  url: string | null;
  version: string | null;
  notes: string | null;
}

interface USDrawdownEnvelope {
  outputs: { us_drawdown_year_result: USDrawdownYearResult };
  caveats: string[];
  citations: USCitation[];
  sources: USDrawdownSource[];
}

export interface USDrawdownRun {
  result: USDrawdownYearResult;
  caveats: string[];
  citations: USCitation[];
  sources: USDrawdownSource[];
}

export function buildUSDrawdownScenario(inputs: USDrawdownYearInput) {
  return {
    schema_version: "eggnest.scenario.v1",
    engine: "us_drawdown_year",
    country: "USA",
    inputs,
    tags: {},
  };
}

export async function runUSDrawdownYear(
  inputs: USDrawdownYearInput,
  signal?: AbortSignal,
): Promise<USDrawdownRun> {
  const envelope = await apiFetch<USDrawdownEnvelope>("/core/simulate", {
    method: "POST",
    body: buildUSDrawdownScenario(inputs),
    signal,
    timeoutMs: LONG_TIMEOUT_MS,
  });
  return {
    result: envelope.outputs.us_drawdown_year_result,
    caveats: envelope.caveats,
    citations: envelope.citations,
    sources: envelope.sources,
  };
}
