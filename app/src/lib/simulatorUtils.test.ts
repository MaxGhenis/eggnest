import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import {
  ApiError, NetworkError, SimulationError, TimeoutError, ValidationError,
  type Holding, type SimulationInput, type SpouseInput,
} from "./api";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE, URL_PARAM_MAP } from "./constants";
import {
  receivesSocialSecurity, startAgeIfNotReceiving, startAgeIfReceiving, withValidStartAge,
  ASSUMED_INFLATION, buildFullParams, buildUrlParams, formatCurrency, formatPercent, getErrorInfo,
  describeAnnuityPayments, describeRequiredWithdrawals, getSuccessRateInterpretation, getWithdrawalRateContext, parseUrlParams,
  fileJointlyWithSpouse, requiredWithdrawalStartAge, withParam,
} from "./simulatorUtils";

describe("filing status and spouse", () => {
  const joint = "married_filing_jointly";
  const couple: SimulationInput = { ...DEFAULT_PARAMS, has_spouse: true, filing_status: joint };

  it("adds the spouse with a joint return, and takes them away with any other", () => {
    expect(withParam(DEFAULT_PARAMS, "filing_status", joint)).toStrictEqual(couple);
    expect(withParam(couple, "filing_status", "single")).toStrictEqual(DEFAULT_PARAMS);
    expect(withParam(couple, "filing_status", "head_of_household")).toStrictEqual({
      ...DEFAULT_PARAMS, filing_status: "head_of_household",
    });
  });

  it("changes the filing status with the spouse", () => {
    expect(withParam(DEFAULT_PARAMS, "has_spouse", true)).toStrictEqual(couple);
    expect(withParam(couple, "has_spouse", false)).toStrictEqual(DEFAULT_PARAMS);
    const head: SimulationInput = { ...DEFAULT_PARAMS, filing_status: "head_of_household" };
    expect(withParam(head, "has_spouse", true)).toStrictEqual(couple);
    expect(withParam(head, "has_spouse", false)).toStrictEqual(head);
  });

  it("leaves both alone when another input changes", () => {
    expect(withParam(couple, "state", "TX")).toStrictEqual({ ...couple, state: "TX" });
    expect(withParam(DEFAULT_PARAMS, "state", "TX")).toStrictEqual({ ...DEFAULT_PARAMS, state: "TX" });
  });

  it.each(["single", "head_of_household"] as const)("files an older link with a spouse and %s jointly", (filing_status) => {
    expect(fileJointlyWithSpouse({ ...couple, filing_status })).toStrictEqual(couple);
  });

  it("leaves a joint return without a spouse for validation to ask about", () => {
    const params: SimulationInput = { ...DEFAULT_PARAMS, filing_status: joint };
    expect(fileJointlyWithSpouse(params)).toBe(params);
  });
});

describe("simulator URL parameters", () => {
  const originalUrl = window.location.href;
  const originalState = window.history.state;
  const jointParams = { ...DEFAULT_PARAMS, has_spouse: true };

  afterEach(() => window.history.replaceState(originalState, "", originalUrl));

  function readQuery(query: string) {
    const url = new URL(originalUrl);
    url.search = query;
    window.history.replaceState(null, "", url);
    return parseUrlParams();
  }

  function expectRoundTrip(query: string, params: SimulationInput, spouse: SpouseInput) {
    const parsed = readQuery(query);
    expect({ ...DEFAULT_PARAMS, ...parsed.params }).toStrictEqual(params);
    expect({ ...DEFAULT_SPOUSE, ...parsed.spouse }).toStrictEqual(spouse);
  }

  it("omits every URL field that matches its shared default", () => {
    const single = buildUrlParams(DEFAULT_PARAMS, DEFAULT_SPOUSE);
    const joint = buildUrlParams(jointParams, DEFAULT_SPOUSE);
    expect(single).toBe("");
    expect(joint).toBe("spouse=1");
    expectRoundTrip(single, DEFAULT_PARAMS, DEFAULT_SPOUSE);
    expectRoundTrip(joint, jointParams, DEFAULT_SPOUSE);
  });

  it("round-trips a non-default value for every mapped key", () => {
    const params: SimulationInput = {
      ...jointParams, initial_capital: 825_000, annual_spending: 72_000,
      home_value: 350_000, current_age: 58, max_age: 99, gender: "female",
      social_security_monthly: 2_750, social_security_start_age: 68,
      pension_annual: 12_000, employment_income: 95_000, retirement_age: 63,
      state: "TX", filing_status: "married_filing_jointly", stock_allocation: 0.55,
    };
    const spouse: SpouseInput = {
      ...DEFAULT_SPOUSE, age: 55, gender: "male", social_security_monthly: 1_800,
      social_security_start_age: 70, pension_annual: 8_000, employment_income: 48_000,
      retirement_age: 62,
    };
    const query = buildUrlParams(params, spouse);
    const encoded = new URLSearchParams(query);
    expectRoundTrip(query, params, spouse);
    expect([...encoded.keys()].sort()).toEqual(Object.keys(URL_PARAM_MAP).sort());
    expect(Object.fromEntries(encoded)).toStrictEqual({
      cap: "825000", spend: "72000", home: "350000", age: "58", max: "99",
      gen: "female", state: "TX", status: "married_filing_jointly", ss: "2750",
      ssAge: "68", pension: "12000", emp: "95000", ret: "63", stocks: "55",
      spouse: "1", spAge: "55", spGen: "male", spSS: "1800", spSSAge: "70",
      spPension: "8000", spEmp: "48000", spRet: "62",
    });
  });

  it("shares spouse employment income under its own key", () => {
    const spouse = { ...DEFAULT_SPOUSE, employment_income: 48_000 };
    const encoded = new URLSearchParams(buildUrlParams(jointParams, spouse));
    expect(encoded.get("spEmp")).toBe("48000");
    expect(readQuery("?spouse=1&spEmp=48000").spouse).toStrictEqual({ employment_income: 48_000 });
  });

  it("round-trips explicit numeric zeroes", () => {
    const params: SimulationInput = {
      ...jointParams, initial_capital: 0, annual_spending: 0, home_value: 0,
      current_age: 0, max_age: 0, social_security_monthly: 0,
      social_security_start_age: 0, pension_annual: 0, employment_income: 0,
      retirement_age: 0, stock_allocation: 0,
    };
    const spouse: SpouseInput = {
      ...DEFAULT_SPOUSE, age: 0, social_security_monthly: 0, social_security_start_age: 0,
      pension_annual: 0, employment_income: 0, retirement_age: 0,
    };
    expectRoundTrip(buildUrlParams(params, spouse), params, spouse);
  });

  it("rounds a fractional stock allocation to a whole URL percentage", () => {
    const query = buildUrlParams({ ...DEFAULT_PARAMS, stock_allocation: 0.333 });
    expect(query).toBe("stocks=33");
    expect(readQuery(query).params).toStrictEqual({ stock_allocation: 0.33 });
  });

  it("preserves the spouse flag when spouse details are omitted", () => {
    const query = buildUrlParams(jointParams);
    expect(query).toBe("spouse=1");
    expectRoundTrip(query, jointParams, DEFAULT_SPOUSE);
  });

  it.each([
    "?age=abc", "?age=", "?spAge=abc", "?spAge=", "?age=%20&spAge=%20",
    "?age=Infinity&spAge=-Infinity&stocks=Infinity", "?stocks=150", "?stocks=-1",
    "?gen=other", "?spGen=other", "?state=ZZ", "?status=bogus", "?spEmp=-1", "?spouse=bogus",
  ])("ignores malformed values in %s", (query) => {
    expect(readQuery(query)).toStrictEqual({ params: {}, spouse: {} });
  });

  it("retains the last valid value for repeated keys and ignores unknown keys", () => {
    const query = "?age=55&age=56&age=abc&spAge=59&spAge=60&spAge=abc&unknown=2&__proto__=1";
    expect(readQuery(query)).toStrictEqual({ params: { current_age: 56 }, spouse: { age: 60 } });
  });

  it("retains the last valid value for repeated spouse flags", () => {
    expect(readQuery("?spouse=1&spouse=bogus").params).toStrictEqual({ has_spouse: true });
    expect(readQuery("?spouse=1&spouse=0").params).toStrictEqual({ has_spouse: false });
  });

  it("normalizes supported state codes and reads legacy spouse flags", () => {
    expect(readQuery("?state=tx&spouse=true")).toStrictEqual({
      params: { state: "TX", has_spouse: true }, spouse: {},
    });
    expect(readQuery("?spouse=false").params).toStrictEqual({ has_spouse: false });
  });
});

describe("formatting", () => {
  it.each([
    [999, "$999"], [999.5, "$1K"], [1000, "$1K"], [999499, "$999K"],
    [999500, "$1.0M"], [999999, "$1.0M"], [1000000, "$1.0M"],
    [-1500, "-$2K"], [-2500000, "-$2.5M"], [0, "$0"], [NaN, "—"],
  ])("formats %s as %s in compact currency", (value, expected) => {
    expect(formatCurrency(value)).toBe(expected);
  });

  it.each([[0, "0.0%"], [1, "100.0%"], [0.12345, "12.3%"], [-0.03456, "-3.5%"]])(
    "formats the fraction %s as %s", (value, expected) => {
      expect(formatPercent(value)).toBe(expected);
    },
  );
});

describe("getSuccessRateInterpretation", () => {
  const interpretations = {
    Excellent: ["Very high modeled likelihood of avoiding portfolio depletion under these assumptions.", "#16a34a"],
    Good: ["Strong modeled likelihood of avoiding portfolio depletion under these assumptions.", "#22c55e"],
    Adequate: ["Moderate modeled likelihood of avoiding portfolio depletion.", "#84cc16"],
    Marginal: ["The model shows a meaningful chance of portfolio depletion.", "#eab308"],
    Risky: ["The model shows a substantial chance of portfolio depletion.", "#f97316"],
    "High risk": ["More likely than not to run out of money under these assumptions.", "#ef4444"],
  } as const;

  it.each([
    [0.95, "Excellent", "Good"], [0.90, "Good", "Adequate"],
    [0.80, "Adequate", "Marginal"], [0.70, "Marginal", "Risky"], [0.50, "Risky", "High risk"],
  ] as const)("uses %s as the inclusive lower bound for %s", (threshold, at, below) => {
    const [atDescription, atColor] = interpretations[at];
    const [belowDescription, belowColor] = interpretations[below];
    expect(getSuccessRateInterpretation(threshold)).toEqual({ label: at, description: atDescription, color: atColor });
    expect(getSuccessRateInterpretation(threshold - 0.0001)).toEqual({
      label: below, description: belowDescription, color: belowColor,
    });
  });
});

describe("getWithdrawalRateContext", () => {
  const low = { warning: false, message: "Low relative to common historical withdrawal-rate benchmarks" };
  const near = { warning: false, message: "Near the classic 4% withdrawal-rate benchmark" };
  const above = { warning: true, message: "Above the classic 4% withdrawal-rate benchmark" };
  const high = { warning: true, message: "High relative to common historical withdrawal-rate benchmarks" };
  const veryHigh = { warning: true, message: "Very high relative to common historical withdrawal-rate benchmarks" };

  it.each([[3, low, near], [4, near, above], [5, above, high], [6, high, veryHigh]])(
    "uses %s as an inclusive upper bound", (threshold, atThreshold, aboveThreshold) => {
      expect(getWithdrawalRateContext(threshold - 0.0001)).toEqual(atThreshold);
      expect(getWithdrawalRateContext(threshold)).toEqual(atThreshold);
      expect(getWithdrawalRateContext(threshold + 0.0001)).toEqual(aboveThreshold);
    },
  );
});

describe("getErrorInfo", () => {
  it.each([
    ["NetworkError", new NetworkError("Connection reset"), {
      title: "Connection problem", message: "Unable to reach the simulation server.",
      suggestion: "Check your internet connection and try again. If the problem persists, the server may be temporarily unavailable.",
      technical: "Connection reset",
    }],
    ["TimeoutError", new TimeoutError("Deadline exceeded"), {
      title: "Request timed out", message: "The simulation took longer than expected to complete.",
      suggestion: "Try running the simulation again. For complex scenarios, consider reducing the number of simulations.",
      technical: "Deadline exceeded",
    }],
    ["ValidationError with a field", new ValidationError("Age is too high", "current_age"), {
      title: "Invalid input", message: "Age is too high", field: "current_age",
      suggestion: 'The issue is with "current age". Please review your inputs and make sure all values are reasonable.',
      technical: "Age is too high",
    }],
    ["ValidationError without a field", new ValidationError("Invalid range"), {
      title: "Invalid input", message: "Invalid range", field: undefined,
      suggestion: "Please review your inputs and make sure all values are reasonable.",
      technical: "Invalid range",
    }],
    ["SimulationError", new SimulationError("Model failed", 500), {
      title: "Simulation error", message: "Something went wrong while running your simulation.",
      suggestion: "This is usually temporary. Please wait a moment and try again.", technical: "Model failed",
    }],
    ["ApiError", new ApiError("Service unavailable", 503), {
      title: "Server error", message: "Service unavailable",
      suggestion: "Please try again. If the problem continues, try refreshing the page.", technical: "Status: 503",
    }],
    ["network string", "NETWORK connection lost", {
      title: "Connection problem", message: "We couldn't reach the simulation server.",
      suggestion: "Check your internet connection and try again.", technical: "NETWORK connection lost",
    }],
    ["timeout string", "Server TIMEOUT", {
      title: "Request timed out", message: "The simulation took longer than expected.",
      suggestion: "Try running the simulation again.", technical: "Server TIMEOUT",
    }],
    ["plain Error", new Error("Unexpected response"), {
      title: "Something went wrong", message: "Unexpected response",
      suggestion: "Please try again. If the problem continues, try refreshing the page or adjusting your inputs.",
      technical: "Unexpected response",
    }],
    ["undefined", undefined, {
      title: "Something went wrong", message: "We encountered an unexpected error while running your simulation.",
      suggestion: "Please try again. If the problem continues, try refreshing the page or adjusting your inputs.",
    }],
  ] as const)("provides the message and recovery suggestion for %s", (_name, error, expected) => {
    expect(getErrorInfo(error)).toStrictEqual(expected);
  });
});

describe("buildFullParams", () => {
  const holdings: Holding[] = [{ account_type: "roth_ira", fund: "vt", balance: 250_000 }];
  const spouse = { ...DEFAULT_SPOUSE, age: 60 };
  const annuity = { ...DEFAULT_ANNUITY, monthly_payment: 1_200 };

  describe.each(["simple", "detailed"] as const)("%s portfolio", (mode) => {
    it.each([[false, false], [true, false], [false, true], [true, true]])(
      "builds input with spouse %s and annuity %s", (has_spouse, has_annuity) => {
        const params = { ...DEFAULT_PARAMS, has_spouse, has_annuity };
        expect(buildFullParams(params, spouse, annuity, mode, holdings, "roth_first")).toStrictEqual({
          ...params,
          spouse: has_spouse ? spouse : undefined,
          annuity: has_annuity ? annuity : undefined,
          holdings: mode === "detailed" ? holdings : undefined,
          initial_capital: mode === "simple" ? DEFAULT_PARAMS.initial_capital : undefined,
          withdrawal_strategy: mode === "detailed" ? "roth_first" : undefined,
        });
      },
    );
  });

  // The form hides the years of a life-only annuity, and the API checks them.
  it.each([
    ["life_only", 0],
    ["life_with_guarantee", 31],
    ["fixed_period", 31],
  ] as const)("sends %s with %i years after 31 was typed", (annuity_type, sent) => {
    const typed = { ...annuity, annuity_type, guarantee_years: 31 };
    expect(buildFullParams({ ...DEFAULT_PARAMS, has_annuity: true }, undefined, typed, "simple", [], "roth_first").annuity).toEqual({ ...typed, guarantee_years: sent });
  });

  it("keeps simple capital when detailed holdings are empty", () => {
    expect(buildFullParams(DEFAULT_PARAMS, undefined, annuity, "detailed", [], "roth_first")).toStrictEqual({
      ...DEFAULT_PARAMS, spouse: undefined, annuity: undefined, holdings: undefined, withdrawal_strategy: undefined,
    });
  });
});

describe("assumed inflation", () => {
  it("is the API's own default, which simulator requests leave in place", () => {
    const models = readFileSync("../api/eggnest/models.py", "utf8");
    const defaults = [...models.matchAll(/inflation_rate: float = Field\(\s*default=([\d.]+)/g)];

    expect(defaults.map((match) => Number(match[1]))).toEqual([ASSUMED_INFLATION]);
    expect(DEFAULT_PARAMS).not.toHaveProperty("inflation_rate");
  });
});

describe("a start age from a link or a saved scenario", () => {
  it.each([[85, 70], [70, 70], [68.5, 69], [66.4, 66], [62, 62], [70.4, 70], [55, 62], [61.5, 62], [NaN, 67]])("%d becomes %d", (typed, startAge) => {
    expect(withValidStartAge({ social_security_start_age: typed })).toEqual({ social_security_start_age: startAge });
  });

  it("is the default for a spouse saved without one", () => {
    const saved = { ...DEFAULT_SPOUSE, social_security_start_age: undefined } as unknown as typeof DEFAULT_SPOUSE;
    expect(withValidStartAge(saved)).toEqual({ ...DEFAULT_SPOUSE, social_security_start_age: 67 });
  });

  it("is whole in the request, whatever the form holds", () => {
    const sent = buildFullParams(
      { ...DEFAULT_PARAMS, has_spouse: true, social_security_start_age: 65.5 },
      { ...DEFAULT_SPOUSE, social_security_start_age: 55 }, DEFAULT_ANNUITY, "simple", [], "taxable_first",
    );
    expect([sent.social_security_start_age, sent.spouse?.social_security_start_age]).toEqual([66, 62]);
  });

  // The box works from the age, which can have a fraction while it's typed.
  it.each([[65.5, 65, 67], [67.5, 67, 68], [69.5, 69, 70], [62, 62, 67], [85, 70, 70]])("at %d is %d with the box ticked, and %d without", (age, ticked, cleared) => {
    expect(startAgeIfReceiving(age)).toBe(ticked);
    expect(receivesSocialSecurity(age, ticked)).toBe(true);
    expect(startAgeIfNotReceiving(age)).toBe(cleared);
  });
});

describe("savings of $0", () => {
  it("reach the API as 0, not as missing", () => {
    const sent = buildFullParams({ ...DEFAULT_PARAMS, initial_capital: 0 }, undefined, DEFAULT_ANNUITY, "simple", [], "taxable_first");
    expect(sent.initial_capital).toBe(0);
  });
});

describe("when an annuity pays", () => {
  it.each([
    ["life_only", 0, "This annuity pays while you're alive, and guarantees nothing after that."],
    ["life_with_guarantee", 0, "This annuity pays while you're alive, and guarantees nothing after that."],
    ["life_with_guarantee", 15, "This annuity pays while you're alive. If you die in the first 15 years of your plan, it still pays until that time is up, and we count those payments."],
    ["fixed_period", 1, "This annuity pays for the first year of your plan, whether or not you're alive."],
  ] as const)("%s with %i guaranteed", (type, years, text) => {
    expect(describeAnnuityPayments(type, years)).toBe(text);
  });
});

describe("required withdrawals", () => {
  // Born in 1958 and 1959: 73. Born in 1960 and 1961: 75.
  it.each([[68, 73], [67, 73], [66, 75], [65, 75]])("aged %i in 2026 start at %i", (age, start) => {
    expect(requiredWithdrawalStartAge(age, 2026)).toBe(start);
  });

  it("depends on the start year as well as the age", () => {
    expect(requiredWithdrawalStartAge(66, 2025)).toBe(73);
    expect(requiredWithdrawalStartAge(66, 2026)).toBe(75);
  });

  it("uses the past tense for people already at their age", () => {
    expect(describeRequiredWithdrawals(73, 72, 2026)).toContain("Yours have already started.");
    expect(describeRequiredWithdrawals(73, 72, 2026)).toContain("theirs start at 73.");
  });

  // Born in 1946 and 1950, whose ages earlier law set.
  it("gives no age for anyone past it", () => {
    expect(describeRequiredWithdrawals(80, 76, 2026)).toBe(
      "We work out required withdrawals (RMDs) from traditional accounts. Yours have already started. " +
      "If your spouse outlives you, we switch to their age, and theirs have already started.",
    );
  });
});

it("sends the benefit basis separately for each person", () => {
  const sent = buildFullParams(
    { ...DEFAULT_PARAMS, has_spouse: true },
    { ...DEFAULT_SPOUSE, age: 68 }, DEFAULT_ANNUITY, "simple", [], "roth_first",
  );
  expect(sent.social_security_basis).toBe("fra");
  expect(sent.spouse?.social_security_basis).toBe("paid");
});
