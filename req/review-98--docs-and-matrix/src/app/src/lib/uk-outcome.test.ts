import { describe, expect, it } from "vitest";
import type { UKSimulationInput, UKSimulationResult, UKYearBreakdown } from "./api-uk";
import {
  formatShare,
  formatShare1,
  hasTenYearHorizon,
  scoresUnmetSpending,
  sippAccessHint,
  sippGapHint,
  sippShutAges,
  summarizeUKOutcome,
} from "./uk-outcome";

const input: UKSimulationInput = {
  current_age: 65,
  max_age: 90,
  isa_balance: 100_000,
  sipp_balance: 200_000,
  gia_balance: 50_000,
  annual_spending: 30_000,
};

function row(age: number, totalTax: number): UKYearBreakdown {
  return {
    year_index: age - 65,
    age,
    portfolio_start: 350_000,
    portfolio_end: 340_000,
    spending_target: 30_000,
    total_income: 30_000,
    withdrawal: 30_000,
    total_tax: totalTax,
    inflation_rate: 0.025,
    portfolio_return: 0.04,
    effective_tax_rate: 0.06,
    state_pension: 0,
    employment_income: 0,
    sipp_withdrawal: 10_000,
    isa_withdrawal: 20_000,
    gia_withdrawal: 0,
  };
}

function resultWithYears(years: number, overrides: Partial<UKSimulationResult> = {}) {
  const path = Array.from({ length: years }, () => 350_000);
  const bands = { p5: path, p25: path, p50: path, p75: path, p95: path };
  const result: UKSimulationResult = {
    metadata: {},
    success_rate: 0.91,
    strict_horizon_success_rate: 0.88,
    median_final_value: 250_000,
    median_final_value_real: 190_000,
    lifetime_tax_median: 57_000,
    percentiles: {},
    percentiles_real: {},
    percentile_paths: bands,
    tax_percentile_paths: bands,
    earnings_percentile_paths: bands,
    year_breakdown: Array.from({ length: years }, (_, i) => row(65 + i, 2_000)),
    initial_withdrawal_rate: 8.6,
    prob_10_year_failure: 0.043,
    sipp_locked_shortfall_rate: 0,
    ...overrides,
  };
  return result;
}

describe("summarizeUKOutcome", () => {
  it("describes success as spending met in every living year", () => {
    const summary = summarizeUKOutcome(input, resultWithYears(26));
    expect(summary.headline).toEqual({
      label: "Spending covered",
      value: "91%",
      detail: "of simulated paths meet your spending in every year you're alive, to age 90",
    });
    expect(summary.headline.detail).not.toMatch(/depletion|last/i);
  });

  it("drops the mortality clause when mortality is off", () => {
    const summary = summarizeUKOutcome(
      { ...input, include_mortality: false },
      resultWithYears(26),
    );
    expect(summary.headline.detail).toBe(
      "of simulated paths meet your spending in every year to age 90",
    );
  });

  it("labels the other rates with the same shortfall definition", () => {
    const [tenYear, strict, firstYear, tax] = summarizeUKOutcome(
      input,
      resultWithYears(26),
    ).metrics;
    expect(tenYear).toEqual({
      label: "Shortfall within 10 years",
      value: "4.3%",
      detail: "Chance spending first falls short",
    });
    expect(strict).toEqual({
      label: "Covered to age 90",
      value: "88%",
      detail: "Ignoring mortality",
    });
    // The API's initial_withdrawal_rate is spending over the starting
    // portfolio, so it is labelled as that rather than as a withdrawal.
    expect(firstYear).toEqual({
      label: "Spending rate",
      value: "8.6%",
      detail: "Annual spending ÷ starting portfolio",
    });
    // Not 26 years x £2,000 of yearly median tax: different paths supply those.
    expect(tax).toEqual({
      label: "Lifetime tax",
      value: "£57k",
      detail: "Income tax & NI · median total while alive, in cash terms",
    });
  });

  it("adds up tax to the planning age when nobody dies early", () => {
    const { metrics } = summarizeUKOutcome({ ...input, include_mortality: false }, resultWithYears(26));
    expect(metrics.find((metric) => metric.label === "Lifetime tax")?.detail).toBe("Income tax & NI · median total to age 90, in cash terms");
  });

  it("shows no lifetime tax when an older API sends none", () => {
    const { metrics } = summarizeUKOutcome(input, resultWithYears(26, { lifetime_tax_median: undefined }));
    expect(metrics.find((metric) => metric.label === "Lifetime tax")?.value).toBe("—");
  });

  it("hides the ten-year figure when the horizon is ten years or shorter", () => {
    for (const years of [1, 2, 10]) {
      const result = resultWithYears(years);
      expect(hasTenYearHorizon(result)).toBe(false);
      const [tenYear] = summarizeUKOutcome(input, result).metrics;
      expect(tenYear.value).toBe("—");
      expect(tenYear.detail).toBe("Needs a horizon over 10 years");
    }
    expect(hasTenYearHorizon(resultWithYears(11))).toBe(true);
  });

  it("says when a SIPP that opens at 55 shuts again at 56", () => {
    const locked = resultWithYears(26, { sipp_locked_shortfall_rate: 0.12 });
    const noteAt = (age: number) =>
      summarizeUKOutcome({ ...input, current_age: age }, locked, new Date(2026, 11, 23))
        .sippLockedNote;
    // 55 on 23 December 2027 and 56 on 23 December 2028.
    expect(noteAt(54)).toMatch(
      /so you can draw it at 55 and from 57, but can't start drawing it at 56, taking your birthday to be today\. We treat each withdrawal as a new lump sum, so at 55 we also draw whatever you'd lack at 56, and hold it as cash\./,
    );
    // 55 on 23 December 2028, but before the rise with a birthday in January.
    expect(noteAt(53)).toMatch(/so you wait until 57, taking your birthday to be today\. A protected/);
    // 55 on 23 December 2036, after the rise.
    expect(noteAt(45)).not.toMatch(/at 56|birthday/);
  });

  it("notes SIPP-locked shortfalls only when there are some", () => {
    expect(summarizeUKOutcome(input, resultWithYears(26)).sippLockedNote).toBeNull();
    expect(
      summarizeUKOutcome(input, resultWithYears(26, { sipp_locked_shortfall_rate: 0 }))
        .sippLockedNote,
    ).toBeNull();
    expect(
      summarizeUKOutcome(input, resultWithYears(26, { sipp_locked_shortfall_rate: 0.12 }))
        .sippLockedNote,
    ).toBe(
      "12% of paths fall short before age 57 while money is still in the SIPP, which you can't draw yet. The minimum age rises from 55 to 57 on 6 April 2028. A protected pension age or ill health can open a pot sooner, but we don't cover that.",
    );
    // Small shares keep a decimal rather than rounding to 0%.
    expect(
      summarizeUKOutcome(input, resultWithYears(26, { sipp_locked_shortfall_rate: 0.004 }))
        .sippLockedNote,
    ).toMatch(/^0\.4% of paths/);
    // One path in 50,000 (the API's maximum) still reads as some paths.
    expect(
      summarizeUKOutcome(input, resultWithYears(26, { sipp_locked_shortfall_rate: 1 / 50_000 }))
        .sippLockedNote,
    ).toMatch(/^<0\.1% of paths/);
  });

  it("keeps the depletion wording for an API that predates unmet spending", () => {
    const result = resultWithYears(26);
    delete (result as Partial<UKSimulationResult>).sipp_locked_shortfall_rate;
    expect(scoresUnmetSpending(result)).toBe(false);
    const summary = summarizeUKOutcome(input, result);
    expect(summary.headline).toEqual({
      label: "Chance of lasting",
      value: "91%",
      detail: "of simulated paths avoid depletion before death or age 90",
    });
    expect(summary.metrics.map((metric) => metric.label)).toEqual([
      "10-year depletion",
      "Lasts to age 90",
      "Spending rate",
      "Lifetime tax",
    ]);
    expect(summary.sippLockedNote).toBeNull();
  });

  it("never rounds a failing path away", () => {
    const nearlyAll = summarizeUKOutcome(
      input,
      resultWithYears(26, { success_rate: 0.9975, strict_horizon_success_rate: 0.003 }),
    );
    expect(nearlyAll.headline.value).toBe(">99%");
    expect(nearlyAll.metrics[1].value).toBe("<1%");
    const rareShortfall = summarizeUKOutcome(
      input,
      resultWithYears(26, { prob_10_year_failure: 1 / 50_000 }),
    );
    expect(rareShortfall.metrics[0].value).toBe("<0.1%");
  });
});

describe("when the SIPP opens", () => {
  it("says it takes today as the birthday only when that could change the answer", () => {
    const today = new Date(2026, 11, 23);
    // Born 1 March 1973, so 53 today, and 55 on 1 March 2028, before the rise:
    // the page's 57 is wrong for them.
    expect(sippShutAges(53, today, new Date(2026, 2, 1))).toEqual([53, 54, 56]);
    expect(sippAccessHint(53, today)).toBe(
      "you can draw it from age 57, taking your birthday to be today",
    );
    // Born 1 February 1972: 56 on 1 February 2028, so no year is shut from 55.
    expect(sippShutAges(54, today, new Date(2026, 1, 1))).toEqual([54]);
    // Nobody aged 52 or 55 today can get a different answer.
    expect(sippAccessHint(52, today)).toBe("you can draw it from age 57");
    expect(sippAccessHint(55, today)).toBe("you can draw it now");
    // After the rise the birthday stops mattering.
    expect(sippAccessHint(55, new Date(2028, 3, 6))).toBe("you can draw it from age 57");
  });

  it("mentions the birthday exactly when some birthday would change the shut ages", () => {
    // Run dates two weeks apart, against every last birthday in the year before.
    for (let day = 0; day < 1000; day += 14) {
      const today = new Date(2026, 11, 23 + day);
      for (let age = 50; age <= 58; age++) {
        const assumed = sippShutAges(age, today).join();
        const matters = Array.from({ length: 365 }, (_, ago) =>
          sippShutAges(
            age,
            today,
            new Date(today.getFullYear(), today.getMonth(), today.getDate() - ago),
          ).join(),
        ).some((shut) => shut !== assumed);
        const says = sippAccessHint(age, today).includes("taking your birthday to be today");
        expect([age, today.toDateString(), says]).toEqual([age, today.toDateString(), matters]);
      }
    }
  });

  // Finance Act 2004 s.279(1): 55 before 6 April 2028, 57 from then. The same
  // cases as test_sipp_opens_at_the_minimum_age_in_force in the API's tests.
  it.each([
    // 55 on 5 April 2028, the last day that 55 is enough, then 56 after it.
    [54, new Date(2027, 3, 5), [54, 56], "you can draw it at 55 and from 57, but can’t start drawing it at 56"],
    [54, new Date(2027, 3, 6), [54, 55, 56], "you can draw it from age 57, taking your birthday to be today"],
    [55, new Date(2027, 3, 6), [56], "you can draw it now and from 57, but can’t start drawing it at 56, taking your birthday to be today"],
    [55, new Date(2027, 3, 5), [], "you can draw it now"],
    [56, new Date(2028, 3, 6), [56], "you can draw it from age 57"],
    [56, new Date(2028, 3, 5), [], "you can draw it now"],
    [57, new Date(2028, 3, 6), [], "you can draw it now"],
    [65, new Date(2026, 11, 23), [], "you can draw it now"],
  ])("at %i on %s", (age, today, shut, hint) => {
    expect(sippShutAges(age, today)).toEqual(shut);
    expect(sippAccessHint(age, today)).toBe(hint);
  });

  it("warns about the years between stopping work and drawing the SIPP", () => {
    const today = new Date(2026, 11, 23);
    expect(sippGapHint(45, 50, today)).toMatch(/^You can’t draw your SIPP from 50 to 56,/);
    expect(sippGapHint(45, 55, today)).toMatch(/^You can’t draw your SIPP at 55 or 56,/);
    expect(sippGapHint(45, 56, today)).toMatch(/^You can’t draw your SIPP at 56,/);
    expect(sippGapHint(45, 57, today)).toBeUndefined();
    // 55 before the rise: only the year at 56 is shut, and the draw at 55
    // covers it.
    expect(sippGapHint(54, 55, today)).toBe(
      "You can’t start drawing your SIPP at 56, taking your birthday to be today, so at 55 we also draw whatever you’d lack then",
    );
    expect(sippGapHint(65, 67, today)).toBeUndefined();
  });
});

describe("formatShare1", () => {
  it("keeps one decimal except at the extremes", () => {
    expect(formatShare1(0)).toBe("0.0%");
    expect(formatShare1(0.0004)).toBe("<0.1%");
    expect(formatShare1(0.0005)).toBe("0.1%");
    expect(formatShare1(0.043)).toBe("4.3%");
    expect(formatShare1(0.9994)).toBe("99.9%");
    expect(formatShare1(0.9995)).toBe(">99.9%");
    expect(formatShare1(1)).toBe("100.0%");
  });
});

describe("formatShare", () => {
  it("rounds to whole percentages except at the extremes", () => {
    expect(formatShare(0)).toBe("0%");
    expect(formatShare(0.004)).toBe("<1%");
    expect(formatShare(0.005)).toBe("1%");
    expect(formatShare(0.5)).toBe("50%");
    expect(formatShare(0.994)).toBe("99%");
    expect(formatShare(0.995)).toBe(">99%");
    expect(formatShare(1)).toBe("100%");
  });
});
