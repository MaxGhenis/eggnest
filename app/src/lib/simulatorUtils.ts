/**
 * Shared utility functions for the simulator.
 */
import type { SimulationInput, SpouseInput, AnnuityInput, Holding, SimulationResult } from "./api";
import {
  NetworkError,
  TimeoutError,
  ValidationError,
  SimulationError,
  ApiError,
} from "./api";
import { DEFAULT_PARAMS, DEFAULT_SPOUSE, SS_MAX_CLAIMING_AGE, SS_MIN_CLAIMING_AGE, URL_PARAM_MAP, US_STATES } from "./constants";
import type { PortfolioMode, WithdrawalStrategy } from "../hooks/usePortfolio";

// ============================================
// Types
// ============================================

export interface SavedScenario {
  name: string;
  savedAt: string;
  inputs: Partial<SimulationInput>;
  spouse?: SpouseInput;
  annuity?: {
    monthly_payment: number;
    annuity_type: "life_with_guarantee" | "fixed_period" | "life_only";
    guarantee_years: number;
  };
  portfolioMode?: "simple" | "detailed";
  holdings?: Array<{
    account_type: string;
    fund: string;
    balance: number;
  }>;
  withdrawalStrategy?: "taxable_first" | "traditional_first" | "roth_first" | "pro_rata";
}

export interface AnnuityComparisonResult {
  simulation_result: SimulationResult;
  annuity_type: AnnuityInput["annuity_type"];
  /** Years within the plan that the annuity pays dead or alive. */
  annuity_guaranteed_years: number;
  /** Payments guaranteed within the plan's years, before tax. Null when there are none. */
  annuity_total_guaranteed: number | null;
  /** Median of what the annuity pays on each path, before tax. */
  annuity_median_total_paid: number;
  /** Share of paths where the portfolio's withdrawals after tax add up to more. */
  probability_simulation_beats_annuity: number;
  /** Median withdrawals after tax, without the annuity. */
  simulation_median_total_income: number;
  comparison_summary: string;
}

export interface Persona {
  id: string;
  name: string;
  description: string;
  params: SimulationInput;
  spouse?: SpouseInput;
}

export interface ErrorInfo {
  title: string;
  message: string;
  suggestion: string;
  field?: string;
  technical?: string;
}

// ============================================
// Example personas for quick-start
// ============================================

export const EXAMPLE_PERSONAS: Persona[] = [
  {
    id: "early-retiree",
    name: "Early retiree",
    description: "55-year-old leaving tech with $1.5M saved",
    params: {
      initial_capital: 1500000,
      annual_spending: 80000,
      home_value: 0,
      current_age: 55,
      max_age: 95,
      gender: "male",
      social_security_monthly: 2800,
      social_security_start_age: 67,
      pension_annual: 0,
      employment_income: 0,
      employment_growth_rate: 0.03,
      retirement_age: 65,
      state: "CA",
      filing_status: "single",
      has_spouse: false,
      has_annuity: false,
      n_simulations: 1000,
      include_mortality: true,
      expected_return: 0.07,
      return_volatility: 0.16,
      dividend_yield: 0.02,
      stock_allocation: 0.8,
    },
  },
  {
    id: "retiring-couple",
    name: "Retiring couple",
    description: "Both 62, $800K saved, ready to retire",
    params: {
      initial_capital: 800000,
      annual_spending: 70000,
      home_value: 0,
      current_age: 62,
      max_age: 95,
      gender: "male",
      social_security_monthly: 2400,
      social_security_start_age: 67,
      pension_annual: 0,
      employment_income: 0,
      employment_growth_rate: 0.03,
      retirement_age: 65,
      state: "TX",
      filing_status: "married_filing_jointly",
      has_spouse: true,
      has_annuity: false,
      n_simulations: 1000,
      include_mortality: true,
      expected_return: 0.07,
      return_volatility: 0.16,
      dividend_yield: 0.02,
      stock_allocation: 0.8,
    },
    spouse: {
      age: 60,
      gender: "female",
      social_security_monthly: 1800,
      social_security_start_age: 67,
      pension_annual: 0,
      employment_income: 0,
      employment_growth_rate: 0.03,
      retirement_age: 62,
    },
  },
  {
    id: "conservative-saver",
    name: "Conservative saver",
    description: "67-year-old with pension and modest savings",
    params: {
      initial_capital: 400000,
      annual_spending: 50000,
      home_value: 0,
      current_age: 67,
      max_age: 95,
      gender: "female",
      social_security_monthly: 2200,
      social_security_start_age: 67,
      pension_annual: 18000,
      employment_income: 0,
      employment_growth_rate: 0.03,
      retirement_age: 65,
      state: "FL",
      filing_status: "single",
      has_spouse: false,
      has_annuity: false,
      n_simulations: 1000,
      include_mortality: true,
      expected_return: 0.07,
      return_volatility: 0.16,
      dividend_yield: 0.02,
      stock_allocation: 0.8,
    },
  },
  {
    id: "high-earner",
    name: "High earner",
    description: "50-year-old still working, $2M saved",
    params: {
      initial_capital: 2000000,
      annual_spending: 120000,
      home_value: 0,
      current_age: 50,
      max_age: 95,
      gender: "male",
      social_security_monthly: 3500,
      social_security_start_age: 70,
      pension_annual: 0,
      employment_income: 300000,
      employment_growth_rate: 0.03,
      retirement_age: 60,
      state: "NY",
      filing_status: "married_filing_jointly",
      has_spouse: true,
      has_annuity: false,
      n_simulations: 1000,
      include_mortality: true,
      expected_return: 0.07,
      return_volatility: 0.16,
      dividend_yield: 0.02,
      stock_allocation: 0.8,
    },
    spouse: {
      age: 48,
      gender: "female",
      social_security_monthly: 2000,
      social_security_start_age: 67,
      pension_annual: 0,
      employment_income: 150000,
      employment_growth_rate: 0.03,
      retirement_age: 60,
    },
  },
];

// ============================================
// Formatting helpers
// ============================================

export function formatCurrency(value: number): string {
  if (!Number.isFinite(value)) return "—";

  const amount = Math.abs(value);
  const prefix = value < 0 ? "-$" : "$";
  // Promote values that round to 1,000 in the smaller unit.
  if (amount >= 999_500) {
    return `${prefix}${(amount / 1_000_000).toFixed(1)}M`;
  }
  if (amount >= 999.5) {
    return `${prefix}${(amount / 1_000).toFixed(0)}K`;
  }
  return `${prefix}${amount.toFixed(0)}`;
}

/**
 * The inflation the API assumes when a request names none, as the simulator's
 * don't (`inflation_rate` in api/eggnest/models.py).
 */
export const ASSUMED_INFLATION = 0.025;

export function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

// ============================================
// Interpretation helpers
// ============================================

export function getSuccessRateInterpretation(rate: number): { label: string; description: string; color: string } {
  if (rate >= 0.95) {
    return {
      label: "Excellent",
      description: "Very high modeled likelihood of avoiding portfolio depletion under these assumptions.",
      color: "#16a34a",
    };
  } else if (rate >= 0.90) {
    return {
      label: "Good",
      description: "Strong modeled likelihood of avoiding portfolio depletion under these assumptions.",
      color: "#22c55e",
    };
  } else if (rate >= 0.80) {
    return {
      label: "Adequate",
      description: "Moderate modeled likelihood of avoiding portfolio depletion.",
      color: "#84cc16",
    };
  } else if (rate >= 0.70) {
    return {
      label: "Marginal",
      description: "The model shows a meaningful chance of portfolio depletion.",
      color: "#eab308",
    };
  } else if (rate >= 0.50) {
    return {
      label: "Risky",
      description: "The model shows a substantial chance of portfolio depletion.",
      color: "#f97316",
    };
  } else {
    return {
      label: "High risk",
      description: "More likely than not to run out of money under these assumptions.",
      color: "#ef4444",
    };
  }
}

/**
 * The age at which someone's required withdrawals (RMDs) start: 73, or 75 for
 * people born in 1960 or later. The API's rmd.py applies this rule and cites
 * the law. Like the API, this takes birth year as the start year minus age.
 */
export function requiredWithdrawalStartAge(age: number, startYear = new Date().getFullYear()): number {
  return startYear - age >= 1960 ? 75 : 73;
}

/**
 * When required withdrawals start, for the people being simulated. Earlier law
 * set other ages for people born before 1951, so anyone already past the age
 * reads only that theirs have started.
 */
export function describeRequiredWithdrawals(age: number, spouseAge?: number, startYear = new Date().getFullYear()): string {
  const start = requiredWithdrawalStartAge(age, startYear);
  const own = "We work out required withdrawals (RMDs) from traditional accounts. " + (
    age < start
      ? `Yours start at age ${start}, for someone born in ${startYear - age} (this year minus your age).`
      : "Yours have already started."
  );
  if (spouseAge === undefined) return own;
  const spouseStart = requiredWithdrawalStartAge(spouseAge, startYear);
  return `${own} If your spouse outlives you, we switch to their age, and theirs ${spouseAge < spouseStart ? `start at ${spouseStart}` : "have already started"}.`;
}

/**
 * Whether the simulator pays someone's Social Security from the first year: it
 * does once they have reached their start age, however long ago that was.
 */
export function receivesSocialSecurity(age: number, startAge: number): boolean {
  return startAge <= age;
}

// Only people under 70 can delay. Their birth years all earn 8% per year.
function fullAgeMonths(year: number): number {
  if (year <= 1942) return 65 * 12 + Math.max(0, year - 1937) * 2;
  return 66 * 12 + Math.min(6, Math.max(0, year - 1954)) * 2;
}

export function delayGain(age: number, start: number): number {
  const fra = fullAgeMonths(new Date().getFullYear() - age);
  const early = fra - start * 12;
  const current = early > 0
    ? 1 - Math.min(36, early) / 180 - Math.max(0, early - 36) / 240
    : 1 - early / 150;
  return Math.round(100 * ((1 + (70 * 12 - fra) / 150) / current - 1));
}

export const earningsWarning = "We skip the earnings test. If you work before full retirement age, Social Security may withhold some or all payments and raise your benefit later.";

export function earningsOverlap(person: SimulationInput | SpouseInput, age: number, years: number,
  start = person.social_security_start_age, birthYear = new Date().getFullYear() - age) {
  const first = Math.max(age, start);
  return first - age < years && person.employment_income > 0 && first < person.retirement_age && first * 12 < fullAgeMonths(birthYear);
}

export function benefitLimits(params: SimulationInput, spouse?: SpouseInput) {
  const limits: string[] = [];
  if (params.has_spouse && spouse && (params.social_security_monthly || spouse.social_security_monthly)) {
    const a = params.social_security_monthly;
    const b = spouse.social_security_monthly;
    if (Math.min(a, b) * 2 < Math.max(a, b) ||
        receivesSocialSecurity(params.current_age, params.social_security_start_age) ||
        receivesSocialSecurity(spouse.age, spouse.social_security_start_age)) {
      limits.push("We don't add a spousal benefit. It can bring the lower earner up to half the other person's benefit at full retirement age.");
    }
    if (params.include_mortality) {
      limits.push("A survivor gets the larger scheduled payment. We ignore age rules and the 82.5% floor. We wait for the planned start and may count credits after death.");
    }
  }
  return limits;
}

export function withdrawalLimits(params: SimulationInput, spouse: SpouseInput | undefined, holdings: Holding[]) {
  const first = Math.max(params.current_age, requiredWithdrawalStartAge(params.current_age));
  const limits: string[] = [];
  if (first >= params.max_age) return limits;
  const plan = holdings.some(h => h.account_type === "traditional_401k" && h.balance > 0);
  if (params.has_spouse && spouse && params.current_age - spouse.age > 10 &&
      (plan || holdings.some(h => h.account_type === "traditional_ira" && h.balance > 0))) {
    limits.push("We use the uniform table. If your spouse is more than 10 years younger and your sole beneficiary all year, the minimum is lower.");
  }
  if (plan && params.employment_income > 0 && params.retirement_age > first) {
    limits.push("We take required withdrawals even if your current employer’s 401(k) lets you wait until retirement because you own 5% or less.");
  }
  return limits;
}

/** A start age the API takes: a whole number from 62 to 70. */
function asStartAge(age: number): number {
  return Math.min(SS_MAX_CLAIMING_AGE, Math.max(SS_MIN_CLAIMING_AGE, Math.round(age)));
}

/** A start age that pays someone of 62 or older from the first year. An age being typed can have a fraction. */
export function startAgeIfReceiving(age: number): number {
  return asStartAge(Math.floor(age));
}

/** Where to begin for someone who isn't receiving yet: 67, or next year if that has passed. */
export function startAgeIfNotReceiving(age: number): number {
  return asStartAge(Math.max(DEFAULT_PARAMS.social_security_start_age, Math.floor(age) + 1));
}

/**
 * Links and saved scenarios can hold a start age that the API refuses. One over
 * 70 is what the page used to set for someone older who already received it, and
 * 70 pays the same person the same benefit. A part of a year goes to the nearest
 * whole one, one under 62 to 62, which the form's list shows for it, and one that
 * is missing to the page's default.
 */
export function withValidStartAge<T extends { social_security_start_age: number }>(person: T): T {
  const asked = person.social_security_start_age;
  const startAge = Number.isFinite(asked) ? asStartAge(asked) : DEFAULT_PARAMS.social_security_start_age;
  return startAge === person.social_security_start_age ? person : { ...person, social_security_start_age: startAge };
}

/** "first year" or "first 15 years" */
export function firstYears(years: number): string {
  return years === 1 ? "first year" : `first ${years} years`;
}

/** When an annuity pays, within the plan's years. "You" are the primary person. */
export function describeAnnuityPayments(type: AnnuityInput["annuity_type"], guaranteedYears: number): string {
  if (type === "fixed_period") {
    return `This annuity pays for the ${firstYears(guaranteedYears)} of your plan, whether or not you're alive.`;
  }
  if (guaranteedYears === 0) return "This annuity pays while you're alive, and guarantees nothing after that.";
  return `This annuity pays while you're alive. If you die in the ${firstYears(guaranteedYears)} of your plan, it still pays until that time is up, and we count those payments.`;
}

export function getWithdrawalRateContext(rate: number): { warning: boolean; message: string } {
  if (rate <= 3) {
    return { warning: false, message: "Low relative to common historical withdrawal-rate benchmarks" };
  } else if (rate <= 4) {
    return { warning: false, message: "Near the classic 4% withdrawal-rate benchmark" };
  } else if (rate <= 5) {
    return { warning: true, message: "Above the classic 4% withdrawal-rate benchmark" };
  } else if (rate <= 6) {
    return { warning: true, message: "High relative to common historical withdrawal-rate benchmarks" };
  } else {
    return { warning: true, message: "Very high relative to common historical withdrawal-rate benchmarks" };
  }
}

// ============================================
// Error helpers
// ============================================

export function getErrorInfo(error: unknown): ErrorInfo {
  // Handle typed API errors
  if (error instanceof NetworkError) {
    return {
      title: "Connection problem",
      message: "Unable to reach the simulation server.",
      suggestion: "Check your internet connection and try again. If the problem persists, the server may be temporarily unavailable.",
      technical: error.message,
    };
  }

  if (error instanceof TimeoutError) {
    return {
      title: "Request timed out",
      message: "The simulation took longer than expected to complete.",
      suggestion: "Try running the simulation again. For complex scenarios, consider reducing the number of simulations.",
      technical: error.message,
    };
  }

  if (error instanceof ValidationError) {
    const fieldHint = error.field
      ? `The issue is with "${error.field.replace(/_/g, " ")}". `
      : "";
    return {
      title: "Invalid input",
      message: error.message,
      suggestion: `${fieldHint}Please review your inputs and make sure all values are reasonable.`,
      field: error.field,
      technical: error.message,
    };
  }

  if (error instanceof SimulationError) {
    return {
      title: "Simulation error",
      message: "Something went wrong while running your simulation.",
      suggestion: "This is usually temporary. Please wait a moment and try again.",
      technical: error.message,
    };
  }

  if (error instanceof ApiError) {
    return {
      title: "Server error",
      message: error.message || "An unexpected error occurred.",
      suggestion: "Please try again. If the problem continues, try refreshing the page.",
      technical: error.statusCode ? `Status: ${error.statusCode}` : undefined,
    };
  }

  // Handle string errors (legacy)
  if (typeof error === "string") {
    const lowerError = error.toLowerCase();

    if (lowerError.includes("network") || lowerError.includes("fetch") || lowerError.includes("failed to fetch")) {
      return {
        title: "Connection problem",
        message: "We couldn't reach the simulation server.",
        suggestion: "Check your internet connection and try again.",
        technical: error,
      };
    }

    if (lowerError.includes("timeout") || lowerError.includes("timed out")) {
      return {
        title: "Request timed out",
        message: "The simulation took longer than expected.",
        suggestion: "Try running the simulation again.",
        technical: error,
      };
    }

    return {
      title: "Something went wrong",
      message: error,
      suggestion: "Please try again. If the problem continues, try refreshing the page.",
      technical: error,
    };
  }

  // Handle Error objects
  if (error instanceof Error) {
    return {
      title: "Something went wrong",
      message: error.message || "An unexpected error occurred.",
      suggestion: "Please try again. If the problem continues, try refreshing the page or adjusting your inputs.",
      technical: error.message,
    };
  }

  // Default fallback
  return {
    title: "Something went wrong",
    message: "We encountered an unexpected error while running your simulation.",
    suggestion: "Please try again. If the problem continues, try refreshing the page or adjusting your inputs.",
  };
}

// ============================================
// URL parameter helpers
// ============================================

export function parseUrlParams(): { params: Partial<SimulationInput>; spouse: Partial<SpouseInput> } {
  if (typeof window === "undefined") return { params: {}, spouse: {} };
  const urlParams = new URLSearchParams(window.location.search);
  const params: Partial<SimulationInput> = {};
  const spouse: Partial<SpouseInput> = {};

  for (const [shortKey, value] of urlParams.entries()) {
    if (!Object.hasOwn(URL_PARAM_MAP, shortKey)) continue;
    const key = shortKey as keyof typeof URL_PARAM_MAP;

    if (key === "gen" || key === "spGen") {
      if (value !== "male" && value !== "female") continue;
      if (key === "gen") params.gender = value;
      else spouse.gender = value;
    } else if (key === "state") {
      const state = value.toUpperCase();
      if (US_STATES.some((code) => code === state)) params.state = state;
    } else if (key === "status") {
      if (value === "single" || value === "married_filing_jointly" || value === "head_of_household") {
        params.filing_status = value;
      }
    } else if (key === "spouse") {
      if (value === "1" || value === "true") params.has_spouse = true;
      else if (value === "0" || value === "false") params.has_spouse = false;
    } else {
      const numValue = Number(value);
      if (value.trim() === "" || !Number.isFinite(numValue)) continue;

      switch (key) {
        case "spAge": spouse.age = numValue; break;
        case "spSS": spouse.social_security_monthly = numValue; break;
        case "spSSAge": spouse.social_security_start_age = numValue; break;
        case "spPension": spouse.pension_annual = numValue; break;
        case "spEmp":
          if (numValue >= 0) spouse.employment_income = numValue;
          break;
        case "spRet": spouse.retirement_age = numValue; break;
        case "stocks":
          if (numValue >= 0 && numValue <= 100) params.stock_allocation = numValue / 100;
          break;
        default:
          params[URL_PARAM_MAP[key]] = numValue;
      }
    }
  }

  return { params, spouse };
}

export function buildUrlParams(params: SimulationInput, spouse?: SpouseInput): string {
  const urlParams = new URLSearchParams();

  // Only include non-default values
  if (params.initial_capital !== undefined && params.initial_capital !== DEFAULT_PARAMS.initial_capital) {
    urlParams.set("cap", String(params.initial_capital));
  }
  if (params.annual_spending !== DEFAULT_PARAMS.annual_spending) {
    urlParams.set("spend", String(params.annual_spending));
  }
  if (params.home_value !== DEFAULT_PARAMS.home_value) {
    urlParams.set("home", String(params.home_value));
  }
  if (params.current_age !== DEFAULT_PARAMS.current_age) {
    urlParams.set("age", String(params.current_age));
  }
  if (params.max_age !== DEFAULT_PARAMS.max_age) {
    urlParams.set("max", String(params.max_age));
  }
  if (params.gender !== DEFAULT_PARAMS.gender) {
    urlParams.set("gen", params.gender);
  }
  if (params.state !== DEFAULT_PARAMS.state) {
    urlParams.set("state", params.state);
  }
  if (params.filing_status !== DEFAULT_PARAMS.filing_status) {
    urlParams.set("status", params.filing_status);
  }
  if (params.social_security_monthly !== DEFAULT_PARAMS.social_security_monthly) {
    urlParams.set("ss", String(params.social_security_monthly));
  }
  if (params.social_security_start_age !== DEFAULT_PARAMS.social_security_start_age) {
    urlParams.set("ssAge", String(params.social_security_start_age));
  }
  if (params.pension_annual !== DEFAULT_PARAMS.pension_annual) {
    urlParams.set("pension", String(params.pension_annual));
  }
  if (params.employment_income !== DEFAULT_PARAMS.employment_income) {
    urlParams.set("emp", String(params.employment_income));
  }
  if (params.retirement_age !== DEFAULT_PARAMS.retirement_age) {
    urlParams.set("ret", String(params.retirement_age));
  }
  if (params.stock_allocation !== DEFAULT_PARAMS.stock_allocation) {
    urlParams.set("stocks", String(Math.round(params.stock_allocation * 100)));
  }

  // Spouse params
  if (params.has_spouse !== DEFAULT_PARAMS.has_spouse) {
    urlParams.set("spouse", params.has_spouse ? "1" : "0");
  }
  if (params.has_spouse && spouse) {
    if (spouse.age !== DEFAULT_SPOUSE.age) urlParams.set("spAge", String(spouse.age));
    if (spouse.gender !== DEFAULT_SPOUSE.gender) urlParams.set("spGen", spouse.gender);
    if (spouse.social_security_monthly !== DEFAULT_SPOUSE.social_security_monthly) {
      urlParams.set("spSS", String(spouse.social_security_monthly));
    }
    if (spouse.social_security_start_age !== DEFAULT_SPOUSE.social_security_start_age) {
      urlParams.set("spSSAge", String(spouse.social_security_start_age));
    }
    if (spouse.pension_annual !== DEFAULT_SPOUSE.pension_annual) {
      urlParams.set("spPension", String(spouse.pension_annual));
    }
    if (spouse.employment_income !== DEFAULT_SPOUSE.employment_income) {
      urlParams.set("spEmp", String(spouse.employment_income));
    }
    if (spouse.retirement_age !== DEFAULT_SPOUSE.retirement_age) urlParams.set("spRet", String(spouse.retirement_age));
  }

  return urlParams.toString();
}

// ============================================
// Simulation parameter helpers
// ============================================

/**
 * Change one input. A spouse and a joint return go together, so changing
 * either changes the other.
 */
export function withParam<K extends keyof SimulationInput>(
  params: SimulationInput,
  key: K,
  value: SimulationInput[K],
): SimulationInput {
  const next = { ...params, [key]: value };
  if (key === "filing_status") {
    next.has_spouse = next.filing_status === "married_filing_jointly";
  } else if (key === "has_spouse" && !next.has_spouse) {
    if (next.filing_status === "married_filing_jointly") next.filing_status = "single";
  }
  return fileJointlyWithSpouse(next);
}

/**
 * Someone with a spouse files jointly, as the API assumes. Older links and saved
 * scenarios can say otherwise. One that files jointly without a spouse is left
 * alone, for validateFilingStatus to ask about.
 */
export function fileJointlyWithSpouse(params: SimulationInput): SimulationInput {
  return params.has_spouse ? { ...params, filing_status: "married_filing_jointly" } : params;
}

/**
 * A life-only annuity has no guarantee, so the form hides its years. What was
 * typed there before must not reach the API, which checks it all the same.
 */
function annuityToSend(annuity: AnnuityInput): AnnuityInput {
  return annuity.annuity_type === "life_only" ? { ...annuity, guarantee_years: 0 } : annuity;
}

/**
 * Build the full simulation parameters object from the UI state,
 * merging in spouse, annuity, holdings, and withdrawal strategy as needed.
 *
 * Used by both useSimulation and useComparisons hooks to avoid duplication.
 */
export function buildFullParams(
  params: SimulationInput,
  spouse: SpouseInput | undefined,
  annuity: AnnuityInput,
  portfolioMode: PortfolioMode,
  holdings: Holding[],
  withdrawalStrategy: WithdrawalStrategy,
): SimulationInput {
  const hasDetailedHoldings = portfolioMode === "detailed" && holdings.length > 0;
  function benefit<T extends SimulationInput | SpouseInput>(person: T, age: number) {
    const valid = withValidStartAge(person);
    const social_security_basis = receivesSocialSecurity(age, valid.social_security_start_age) ? "paid" : "fra";
    return { ...valid, social_security_basis };
  }
  return {
    ...benefit(params, params.current_age),
    spouse: params.has_spouse && spouse ? benefit(spouse, spouse.age) : undefined,
    annuity: params.has_annuity ? annuityToSend(annuity) : undefined,
    holdings: hasDetailedHoldings ? holdings : undefined,
    initial_capital: hasDetailedHoldings ? undefined : params.initial_capital,
    withdrawal_strategy: hasDetailedHoldings ? withdrawalStrategy : undefined,
  };
}
