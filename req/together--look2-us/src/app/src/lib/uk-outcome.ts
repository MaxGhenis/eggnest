/** Copy and figures for the UK simulator's outcome summary. */

import type { UKSimulationInput, UKSimulationResult } from "./api-uk";

export interface UKOutcomeMetric {
  label: string;
  value: string;
  detail: string;
}

export interface UKOutcomeSummary {
  headline: UKOutcomeMetric;
  metrics: UKOutcomeMetric[];
  /** Shown only when some paths run short while their SIPP is locked. */
  sippLockedNote: string | null;
}

/** Minimum Pension Age, Finance Act 2004 s.279(1): 55, and 57 from 6 April 2028. */
const MINIMUM_PENSION_AGE = 55;
const LATER_MINIMUM_PENSION_AGE = 57;
const MINIMUM_PENSION_AGE_RISES = new Date(2028, 3, 6);

/**
 * The ages from `currentAge` at which the simulator keeps the SIPP shut. Like
 * the API, it takes today as the birthday and draws on each birthday, so the
 * minimum age in force that day decides.
 */
export function sippShutAges(
  currentAge: number,
  today: Date,
  lastBirthday: Date = today,
): number[] {
  const shut: number[] = [];
  for (let age = currentAge; age < LATER_MINIMUM_PENSION_AGE; age++) {
    const drawn =
      age === currentAge
        ? today
        : new Date(
            lastBirthday.getFullYear() + age - currentAge,
            lastBirthday.getMonth(),
            lastBirthday.getDate(),
          );
    const minimum =
      drawn < MINIMUM_PENSION_AGE_RISES ? MINIMUM_PENSION_AGE : LATER_MINIMUM_PENSION_AGE;
    if (age < minimum) shut.push(age);
  }
  return shut;
}

/**
 * Says that the page takes today as the birthday, when the real one could
 * change the ages at which the SIPP is shut. The last birthday was at most a
 * year less a day ago, and an earlier one never shuts the SIPP for longer, so
 * comparing the two ends is enough.
 */
function birthdayNote(currentAge: number, today: Date): string {
  const earliest = new Date(today.getFullYear() - 1, today.getMonth(), today.getDate() + 1);
  const shut = sippShutAges(currentAge, today);
  return shut.join() === sippShutAges(currentAge, today, earliest).join()
    ? ""
    : ", taking your birthday to be today";
}

/** Whether the SIPP opens at 55, then shuts at 56 because the minimum age rises. */
function sippShutsAgain(currentAge: number, shut: number[]): boolean {
  return currentAge <= 55 && !shut.includes(55) && shut.includes(56);
}

/** When the SIPP can be drawn, for the hint under its balance. */
export function sippAccessHint(currentAge: number, today: Date): string {
  const shut = sippShutAges(currentAge, today);
  const birthday = birthdayNote(currentAge, today);
  if (shut.length === 0) return "you can draw it now";
  if (sippShutsAgain(currentAge, shut)) {
    const open = currentAge === 55 ? "now" : "at 55";
    return `you can draw it ${open} and from 57, but can’t start drawing it at 56${birthday}`;
  }
  return `you can draw it from age ${shut[shut.length - 1] + 1}${birthday}`;
}

/**
 * Warns, under the retirement age, that the SIPP is shut for some years after
 * it. The draw at 55 also covers whatever a shut year at 56 would lack, which is
 * nothing when other money pays for it.
 */
export function sippGapHint(
  currentAge: number,
  retirementAge: number,
  today: Date,
): string | undefined {
  const shut = sippShutAges(currentAge, today);
  const gap = shut.filter((age) => age >= retirementAge);
  if (gap.length === 0) return undefined;
  const birthday = birthdayNote(currentAge, today);
  if (sippShutsAgain(currentAge, shut)) {
    return `You can’t start drawing your SIPP at 56${birthday}, so at 55 we also draw whatever you’d lack then`;
  }
  const last = gap[gap.length - 1];
  const ages =
    gap.length === 1
      ? `at ${last}`
      : gap.length === 2
        ? `at ${gap[0]} or ${last}`
        : `from ${gap[0]} to ${last}`;
  return `You can’t draw your SIPP ${ages}${birthday}, so you’ll need other money then`;
}

export function formatGBP(value: number): string {
  if (Math.abs(value) >= 1_000_000) return `£${(value / 1_000_000).toFixed(1)}M`;
  if (Math.abs(value) >= 1_000) return `£${(value / 1_000).toFixed(0)}k`;
  return `£${Math.round(value)}`;
}

export function formatPct(value: number): string {
  return `${(value * 100).toFixed(0)}%`;
}

/** A share of paths as a whole percentage that never rounds a non-zero
 *  share to "0%" or a share short of all paths to "100%". */
export function formatShare(value: number): string {
  if (value > 0 && value < 0.005) return "<1%";
  if (value < 1 && value >= 0.995) return ">99%";
  return formatPct(value);
}

export function formatPct1(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

/** formatShare to one decimal: a non-zero share never reads "0.0%" and a
 *  share short of all paths never reads "100.0%". */
export function formatShare1(value: number): string {
  if (value > 0 && value < 0.0005) return "<0.1%";
  if (value < 1 && value >= 0.9995) return ">99.9%";
  return formatPct1(value);
}

/** A ten-year measure needs more than ten simulated years to mean anything. */
export function hasTenYearHorizon(result: UKSimulationResult): boolean {
  return (result.percentile_paths?.p50?.length ?? 0) > 10;
}

/**
 * Whether the API scores success by unmet spending. APIs from before that
 * change score it by the portfolio running out and do not report
 * sipp_locked_shortfall_rate; their rates keep the depletion wording, so
 * the copy is right whichever is deployed first.
 */
export function scoresUnmetSpending(result: UKSimulationResult): boolean {
  return result.sipp_locked_shortfall_rate !== undefined;
}

export function summarizeUKOutcome(
  input: UKSimulationInput,
  result: UKSimulationResult,
  today: Date = new Date(),
): UKOutcomeSummary {
  const withMortality = input.include_mortality ?? true;
  const tenYear = hasTenYearHorizon(result);
  const lifetimeTax = result.year_breakdown.reduce((sum, row) => sum + row.total_tax, 0);
  const locked = result.sipp_locked_shortfall_rate ?? 0;
  const shutsAgain = sippShutsAgain(
    input.current_age,
    sippShutAges(input.current_age, today),
  );
  const birthday = birthdayNote(input.current_age, today);
  const unmet = scoresUnmetSpending(result);

  return {
    headline: unmet
      ? {
          label: "Spending covered",
          value: formatShare(result.success_rate),
          detail: withMortality
            ? `of simulated paths meet your spending in every year you're alive, to age ${input.max_age}`
            : `of simulated paths meet your spending in every year to age ${input.max_age}`,
        }
      : {
          label: "Chance of lasting",
          value: formatShare(result.success_rate),
          detail: withMortality
            ? `of simulated paths avoid depletion before death or age ${input.max_age}`
            : `of simulated paths last through age ${input.max_age}`,
        },
    metrics: [
      {
        label: unmet ? "Shortfall within 10 years" : "10-year depletion",
        value: tenYear ? formatShare1(result.prob_10_year_failure) : "—",
        detail: tenYear
          ? unmet
            ? "Chance spending first falls short"
            : "Chance of running out"
          : "Needs a horizon over 10 years",
      },
      {
        label: unmet ? `Covered to age ${input.max_age}` : `Lasts to age ${input.max_age}`,
        value: formatShare(result.strict_horizon_success_rate),
        detail: "Ignoring mortality",
      },
      {
        label: "Spending rate",
        value: `${result.initial_withdrawal_rate.toFixed(1)}%`,
        detail: "Annual spending ÷ starting portfolio",
      },
      {
        label: "Lifetime tax",
        value: formatGBP(lifetimeTax),
        detail: `Income tax & NI · sum of yearly medians to age ${input.max_age}, in cash terms`,
      },
    ],
    sippLockedNote:
      locked > 0
        ? `${locked < 0.1 ? formatShare1(locked) : formatShare(locked)} of paths fall short ` +
          `before age ${LATER_MINIMUM_PENSION_AGE} while money is still in the SIPP, which you can't draw yet. ` +
          `The minimum age rises from 55 to 57 on 6 April 2028` +
          (shutsAgain
            ? `, so you can draw it at 55 and from 57, but can't start drawing it at 56${birthday}. ` +
              `We treat each withdrawal as a new lump sum, so at 55 we also draw whatever you'd lack at 56, and hold it as cash. `
            : birthday
              ? `, so you wait until 57${birthday}. `
              : `. `) +
          `A protected pension age or ill health can open a pot sooner, but we don't cover that.`
        : null,
  };
}
