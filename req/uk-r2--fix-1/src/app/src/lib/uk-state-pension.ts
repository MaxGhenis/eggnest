/** State Pension age, for the UK simulator's claim-age field. */

export interface AgeInMonths {
  years: number;
  /** Months past `years`. */
  months: number;
}

/** Whole monthly cohorts, each from the 6th of a month to the 5th of the next. */
function cohortsSince(year: number, month: number, birth: Date): number {
  const months = (birth.getFullYear() - year) * 12 + birth.getMonth() - month;
  return birth.getDate() < 6 ? months - 1 : months;
}

/**
 * The day someone reaches State Pension age: Pensions Act 1995 Sch 4 Part I para 1,
 * for births from 6 October 1954. Anyone born earlier reached it by October 2020, so
 * only that it has passed matters here. `api/eggnest/state_pension_age.py` decides
 * what the simulator pays; the tests check both against the Act's tables.
 */
export function statePensionDate(birth: Date): Date {
  const at = (years: number, months = 0) => {
    const reached = new Date(birth.getFullYear() + years, birth.getMonth() + months, 1);
    const lastDay = new Date(reached.getFullYear(), reached.getMonth() + 1, 0).getDate();
    reached.setDate(Math.min(birth.getDate(), lastDay));
    return reached;
  };
  // From 6 April 1960, a month more for each monthly cohort, up to 67.
  const to67 = cohortsSince(1960, 3, birth);
  if (to67 < 0) return at(66);
  // Rule (7A): the 31st of July, August or December 1960 lands on a month's last day.
  if (to67 < 11) return at(66, to67 + 1);
  // From 6 April 1977, a date two months later for each cohort, up to 68.
  const to68 = cohortsSince(1977, 3, birth);
  if (to68 < 0) return at(67);
  if (to68 < 12) return new Date(2044, 4 + 2 * to68, 6);
  return at(68);
}

/** The day someone aged `currentAge` was born if, like the API, we take today as
 *  their birthday. */
export function assumedBirthDate(currentAge: number, today: Date): Date {
  const year = today.getFullYear() - currentAge;
  const lastDay = new Date(year, today.getMonth() + 1, 0).getDate();
  return new Date(year, today.getMonth(), Math.min(today.getDate(), lastDay));
}

/** State Pension age for someone aged `currentAge`, taking today as the birthday. */
export function statePensionAge(currentAge: number, today: Date): AgeInMonths {
  const birth = assumedBirthDate(currentAge, today);
  const reached = statePensionDate(birth);
  const lastDay = new Date(reached.getFullYear(), reached.getMonth() + 1, 0).getDate();
  const months =
    (reached.getFullYear() - birth.getFullYear()) * 12 +
    reached.getMonth() -
    birth.getMonth() -
    (reached.getDate() < Math.min(birth.getDate(), lastDay) ? 1 : 0);
  return { years: Math.floor(months / 12), months: months % 12 };
}

/** "67", or "66 and 9 months". */
export function formatAge({ years, months }: AgeInMonths): string {
  if (months === 0) return `${years}`;
  return `${years} and ${months} month${months === 1 ? "" : "s"}`;
}

/** What to say under the claim age. */
export function claimAgeHint(
  currentAge: number,
  claimAge: number | undefined,
  spa: AgeInMonths,
): string {
  const waits = claimAge !== undefined && claimAge > spa.years;
  if (waits && claimAge >= currentAge) {
    return `Each year you wait past ${formatAge(spa)} adds about 5.8% for life if the whole wait counts. We assume you received no benefit such as Pension Credit that would exclude days`;
  }
  if (currentAge > spa.years || (currentAge === spa.years && spa.months === 0)) {
    return "You’ve reached State Pension age, so we pay the amount above from today. If you haven’t claimed yet, pick the age when you will";
  }
  return `Your State Pension age is ${formatAge(spa)}, taking your birthday to be today. Nobody can claim sooner`;
}
