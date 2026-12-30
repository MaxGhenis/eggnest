/**
 * Pure helpers for the one-year US drawdown page. The API calculates every
 * amount; these read amounts off its sweep and put them into words.
 */

import type {
  Eligibility,
  USCoverage,
  USCoverageNote,
  USDrawOwner,
  USDrawSource,
  USDrawdownMarker,
  USDrawdownOutcome,
  USDrawdownPerson,
  USDrawdownSlice,
  USDrawdownYearInput,
  USMedicareSurcharge,
  USRequiredMinimum,
  USTraditionalAccount,
} from "./api-us-drawdown";
import {
  drawLimitNote as drawLimitNoteIn,
  joined,
  ladderRangeIn,
  ladderRowsOf,
  moneyIn,
  pennies,
  rowAt,
  stepWords,
  sweepNoteIn,
  type MarkedSpan,
} from "./drawdown";

export { chartTop, drawStep, failureMessage, niceTicks } from "./drawdown";

const wholeDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

const exactDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function dollarsAndCents(value: number): string {
  return exactDollars.format(value || 0);
}

/** A result (dollars) and a draw, balance or limit (drawDollars), as moneyIn prints each. */
export const { result: dollars, draw: drawDollars } = moneyIn(
  (value) => wholeDollars.format(Math.round(value) || 0),
  dollarsAndCents,
);

/** An axis label: $900, $10k, $1.5M. */
export function compactDollars(value: number): string {
  const size = Math.abs(value);
  if (Math.round(size) === 0) return "$0";
  const sign = value < 0 ? "−" : "";
  if (size >= 1_000_000) return `${sign}$${+(size / 1_000_000).toFixed(1)}M`;
  if (size >= 1_000) return `${sign}$${+(size / 1_000).toFixed(1)}k`;
  return `${sign}$${Math.round(size)}`;
}

/**
 * The result at any draw, read along the straight line between sweep rows,
 * or, inside a band the API marks as a jump, on the nearer row's side of it
 * (rowAt). Either way its figures add up as the API's rows do.
 */
export function outcomeAt(
  sweep: USDrawdownOutcome[],
  draw: number,
  bands: readonly MarkedSpan[] = [],
): USDrawdownOutcome {
  return rowAt(sweep, draw, bands);
}

export function taxesOf(row: USDrawdownOutcome): number {
  return row.federal_income_tax + row.state_income_tax + row.other_taxes;
}

/** Where the dollars between two draw amounts go. */
export function sliceBetween(
  sweep: USDrawdownOutcome[],
  from: number,
  to: number,
  bands: readonly MarkedSpan[] = [],
): USDrawdownSlice | null {
  const a = outcomeAt(sweep, from, bands);
  const b = outcomeAt(sweep, to, bands);
  const width = b.draw - a.draw;
  if (width <= 0) return null;
  return {
    draw_from: a.draw,
    draw_to: b.draw,
    kept: (b.money_to_spend - a.money_to_spend) / width,
    to_tax: (taxesOf(b) - taxesOf(a)) / width,
    to_benefits: (a.benefits - b.benefits) / width,
    social_security_taxed: (b.taxable_social_security - a.taxable_social_security) / width,
    jump: false,
  };
}

export interface CentSplit {
  kept: number;
  tax: number;
  /** Cents of benefits lost; below zero when benefits rise. */
  lost: number;
}

/** A slice in whole cents that adds up to 100¢. */
export function splitCents(slice: USDrawdownSlice): CentSplit {
  const tax = Math.round(slice.to_tax * 100) || 0;
  const lost = Math.round(slice.to_benefits * 100) || 0;
  return { kept: 100 - tax - lost, tax, lost };
}

interface ProgramName {
  /** For a table row or a chart label. */
  label: string;
  /** For the middle of a sentence. */
  inline: string;
  plural?: boolean;
}

/** Names for the PolicyEngine-US programs a result can list. */
const PROGRAM_NAMES: Record<string, ProgramName> = {
  snap: { label: "SNAP", inline: "SNAP" },
  ssi: { label: "SSI", inline: "SSI" },
  commodity_supplemental_food_program: {
    label: "CSFP food boxes",
    inline: "CSFP food boxes",
    plural: true,
  },
  household_state_benefits: { label: "State benefits", inline: "state benefits", plural: true },
  tanf: { label: "TANF", inline: "TANF" },
  wic: { label: "WIC", inline: "WIC" },
  housing_assistance: { label: "Housing assistance", inline: "housing assistance" },
  acp: {
    label: "Affordable Connectivity Program",
    inline: "the Affordable Connectivity Program",
  },
  ebb: { label: "Emergency Broadband Benefit", inline: "the Emergency Broadband Benefit" },
  free_school_meals: { label: "Free school meals", inline: "free school meals", plural: true },
  reduced_price_school_meals: {
    label: "Reduced-price school meals",
    inline: "reduced-price school meals",
    plural: true,
  },
  ak_permanent_fund_dividend: {
    label: "Alaska Permanent Fund Dividend",
    inline: "the Alaska Permanent Fund Dividend",
  },
  income_tax_refundable_credits: {
    label: "Federal refundable credits",
    inline: "federal refundable credits",
    plural: true,
  },
  household_refundable_state_tax_credits: {
    label: "State refundable credits",
    inline: "state refundable credits",
    plural: true,
  },
  other_benefits: { label: "Other benefits", inline: "other benefits", plural: true },
  other_computed_income: {
    label: "Other income PolicyEngine-US computes",
    inline: "other income PolicyEngine-US computes",
  },
};

export function programName(program: string): ProgramName {
  const known = PROGRAM_NAMES[program];
  if (known) return known;
  const words = program.replace(/_/g, " ");
  return { label: words.charAt(0).toUpperCase() + words.slice(1), inline: words };
}

export const COVERAGE_NAMES: Record<USCoverage, string> = {
  csfp: "CSFP food box eligibility",
  medicaid: "Medicaid",
  msp: "Medicare Savings Program",
};

/** A coverage's name in the household's state: California's Medicaid is Medi-Cal. */
export function coverageName(name: USCoverage, state: string): string {
  return name === "medicaid" && state === "CA" ? "Medi-Cal" : COVERAGE_NAMES[name];
}

const NOTE_MARKS = ["*", "†", "‡", "§"];

/** A coverage note from the API with the mark the page puts on what it qualifies. */
export interface MarkedCoverageNote extends USCoverageNote {
  mark: string;
  /** The id of its text on the page, which each row it marks names. */
  id: string;
}

/** The API's coverage notes, each with its mark, in the API's order. */
export function markedCoverageNotes(
  notes: readonly USCoverageNote[] | undefined,
): MarkedCoverageNote[] {
  return (notes ?? []).map((note, index) => ({
    ...note,
    mark: NOTE_MARKS[index] ?? String(index + 1),
    id: `coverage-note-${index}`,
  }));
}

/** The notes that qualify one row: a coverage, or a ledger line by its key in the API's result. */
export function notesOn(
  row: string,
  notes: readonly USCoverageNote[] | undefined,
): MarkedCoverageNote[] {
  return markedCoverageNotes(notes).filter(({ coverage, figures = [] }) =>
    [...coverage, ...figures].some((name) => name === row),
  );
}

/** The marks of the notes that qualify one row, or nothing. */
export function noteMark(row: string, notes: readonly USCoverageNote[] | undefined): string {
  return notesOn(row, notes)
    .map((note) => note.mark)
    .join("");
}

export interface ProgramChange {
  program: string;
  /** Dollars of the program lost; below zero when it rises. */
  lost: number;
}

/** Each program that changes between two outcomes by an amount worth showing, biggest loss first. */
export function programChanges(
  from: USDrawdownOutcome,
  to: USDrawdownOutcome,
  shows: (change: number) => boolean = (change) => pennies(change) !== 0,
): ProgramChange[] {
  const names = new Set([
    ...Object.keys(from.benefits_by_program),
    ...Object.keys(to.benefits_by_program),
  ]);
  return [...names]
    .map((program) => ({
      program,
      lost: (from.benefits_by_program[program] ?? 0) - (to.benefits_by_program[program] ?? 0),
    }))
    .filter((change) => shows(change.lost))
    .sort((a, b) => b.lost - a.lost);
}

/** The benefits that move across a range of draws, in words: one program by name. */
export function benefitsMoving(from: USDrawdownOutcome, to: USDrawdownOutcome): string {
  const width = to.draw - from.draw;
  const moving = Object.keys(from.benefits_by_program).filter(
    (program) =>
      width > 0 &&
      Math.abs((to.benefits_by_program[program] ?? 0) - from.benefits_by_program[program]) /
        width >=
        0.005,
  );
  if (moving.length === 1) return programName(moving[0]).inline;
  if (moving.length > 1) {
    return `benefits (${joined(moving.map((program) => programName(program).inline))})`;
  }
  return "benefits";
}

function cents(amount: number): string {
  return amount >= 100 ? dollarsAndCents(amount / 100) : `${amount}¢`;
}

/** What happens to each extra dollar of draw. */
export function describeDollar(slice: USDrawdownSlice, benefits = "benefits"): string {
  const { kept, tax, lost } = splitCents(slice);
  const costs = [
    ...(tax > 0 ? [`pay ${tax}¢ in tax`] : []),
    ...(lost > 0 ? [`lose ${lost}¢ of ${benefits}`] : []),
  ];
  const gains = [
    ...(tax < 0 ? [`pay ${-tax}¢ less in tax`] : []),
    ...(lost < 0 ? [`gain ${-lost}¢ of ${benefits}`] : []),
  ];
  let sentence: string;
  if (!costs.length && !gains.length) sentence = "You keep the whole dollar.";
  else if (kept <= 0) sentence = `You keep nothing: you ${joined([...costs, ...gains])}.`;
  else if (gains.length) {
    const keep = kept === 100 ? "the whole dollar" : cents(kept);
    sentence = `You keep ${keep}: you ${joined([...costs, ...gains])}.`;
  } else sentence = `You ${joined([`keep ${cents(kept)}`, ...costs])}.`;
  const taxed = Math.round(slice.social_security_taxed * 100);
  return taxed > 0
    ? `${sentence} Each dollar also makes ${cents(taxed)} more of your Social Security taxable.`
    : sentence;
}

/** Losses under one verb and gains under another: "lose $651 of CSFP food boxes and $369 of SNAP". */
function changeWords(
  changes: ProgramChange[],
  lose: string,
  gain: string,
  money: (value: number) => string = dollars,
): string[] {
  const amount = ({ program, lost }: ProgramChange) =>
    `${money(Math.abs(lost))} of ${programName(program).inline}`;
  const losses = changes.filter((change) => change.lost > 0).map(amount);
  const gains = changes.filter((change) => change.lost < 0).map(amount);
  return [
    ...(losses.length ? [`${lose} ${joined(losses)}`] : []),
    ...(gains.length ? [`${gain} ${joined(gains)}`] : []),
  ];
}

/** The next step of draw, in dollars. */
export function describeNextStep(
  slice: USDrawdownSlice,
  from: USDrawdownOutcome,
  to: USDrawdownOutcome,
): string {
  const width = slice.draw_to - slice.draw_from;
  const kept = slice.kept * width;
  const tax = slice.to_tax * width;
  const { money, shows } = stepWords(width, dollars, dollarsAndCents);
  const parts = [
    ...(shows(tax) && tax > 0 ? [`pay ${money(tax)} in tax`] : []),
    ...(shows(tax) && tax < 0 ? [`pay ${money(-tax)} less in tax`] : []),
    ...changeWords(programChanges(from, to, shows), "lose", "gain", money),
  ];
  const opening = `Draw another ${drawDollars(width)} and you`;
  let sentence: string;
  if (!parts.length) sentence = `${opening} keep all of it.`;
  else if (!shows(kept)) sentence = `${opening} keep nothing: you ${joined(parts)}.`;
  else if (kept < 0) {
    sentence = `${opening}’d have ${money(-kept)} less to spend: you ${joined(parts)}.`;
  } else sentence = `${opening} keep ${money(kept)}: you ${joined(parts)}.`;
  const taxed = slice.social_security_taxed * width;
  return shows(taxed) && taxed > 0
    ? `${sentence} It also makes ${money(taxed)} more of your Social Security taxable.`
    : sentence;
}

/**
 * What changes all at once across a jump. The API places a jump only to
 * within its band, so a change under 50 cents is likelier the rate across the
 * band than part of the jump.
 */
export function describeStep(from: USDrawdownOutcome, to: USDrawdownOutcome): string {
  const parts = programChanges(from, to, (change) => Math.round(change) !== 0).map(({ program, lost }) => {
    const name = programName(program);
    if (lost > 0 && pennies(to.benefits_by_program[program] ?? 0) === 0) {
      return `${name.label} ${name.plural ? "end" : "ends"}, taking ${dollars(lost)}`;
    }
    return lost > 0
      ? `${name.label} ${name.plural ? "fall" : "falls"} by ${dollars(lost)}`
      : `${name.label} ${name.plural ? "rise" : "rises"} by ${dollars(-lost)}`;
  });
  const tax = taxesOf(to) - taxesOf(from);
  if (Math.round(tax) > 0) parts.push(`your tax rises by ${dollars(tax)}`);
  if (Math.round(tax) < 0) parts.push(`your tax falls by ${dollars(-tax)}`);
  if (!parts.length) return "Your benefits change all at once here.";
  const sentence = joined(parts);
  return `${sentence.charAt(0).toUpperCase()}${sentence.slice(1)} all at once.`;
}

export interface LadderRow extends USDrawdownSlice {
  /** A jump the API located: a tax or benefit changes all at once inside this narrow range. */
  step: boolean;
}

function sameInCents(a: USDrawdownSlice, b: USDrawdownSlice): boolean {
  const x = splitCents(a);
  const y = splitCents(b);
  return (
    x.tax === y.tax &&
    x.lost === y.lost &&
    Math.round(a.social_security_taxed * 100) === Math.round(b.social_security_taxed * 100)
  );
}

/** The API's bands for the ladder: each jump the API located stands alone, and neighbours that read the same in whole cents join. */
export function ladderRows(bands: readonly USDrawdownSlice[]): LadderRow[] {
  return ladderRowsOf(bands, sameInCents);
}

/** A ladder row's draw amounts, in words. */
export function ladderRange(rows: readonly LadderRow[], index: number): string {
  return ladderRangeIn(drawDollars, rows, index);
}

export function sweepNote(sweepTop: number, balance: number): string | null {
  return sweepNoteIn(drawDollars, sweepTop, balance);
}

const SOURCE_NAMES: Record<
  USDrawSource,
  (whose: string, account: USTraditionalAccount) => string
> = {
  traditional: (whose, account) =>
    account === "workplace_plan"
      ? `${whose} 401(k) or other workplace plan`
      : `${whose} traditional IRA`,
  roth: (whose) => `${whose} Roth IRA`,
  taxable: () => "your investments",
  cash: () => "your cash savings",
};

export function sourceName(
  source: USDrawSource,
  owner: USDrawOwner,
  account: USTraditionalAccount = "ira",
): string {
  return SOURCE_NAMES[source](owner === "spouse" ? "your spouse’s" : "your", account);
}

export function headline(
  source: USDrawSource,
  owner: USDrawOwner,
  draw: number,
  moneyToSpend: number,
  account: USTraditionalAccount = "ira",
): string {
  return draw > 0
    ? `Draw ${drawDollars(draw)} from ${sourceName(source, owner, account)} in 2026 and you’ll have ${dollars(moneyToSpend)} to spend.`
    : `Draw nothing in 2026 and you’ll have ${dollars(moneyToSpend)} to spend.`;
}

/** How the chosen draw compares with leaving the money where it sits. */
export function comparedWithNoDraw(
  chosen: USDrawdownOutcome,
  none: USDrawdownOutcome,
): string | null {
  if (chosen.draw <= 0) return null;
  const gain = chosen.money_to_spend - none.money_to_spend;
  const tax = taxesOf(chosen) - taxesOf(none);
  const costs = [
    ...changeWords(programChanges(none, chosen), "losing", "gaining"),
    ...(pennies(tax) > 0 ? [`paying ${dollars(tax)} more in tax`] : []),
    ...(pennies(tax) < 0 ? [`paying ${dollars(-tax)} less in tax`] : []),
  ];
  const direction = gain >= 0 ? "more" : "less";
  const lead = `You’d have ${dollars(Math.abs(gain))} ${direction} to spend than if you drew nothing`;
  return costs.length ? `${lead}, after ${joined(costs)}.` : `${lead}.`;
}

/** Start with eligibility at zero and remove each program that has ended by this draw. */
export function coverageAt(
  withNoDraw: Eligibility,
  markers: readonly USDrawdownMarker[],
  draw: number,
): Eligibility {
  const coverage = { ...withNoDraw };
  for (const { kind, program, draw: end } of markers) {
    if (kind === "coverage_ends" && program && program in coverage && end <= draw) {
      coverage[program as USCoverage] = false;
    }
  }
  return coverage;
}

/** Each coverage as the subject of a sentence. */
export const COVERAGE_SUBJECTS: Record<USCoverage, string> = {
  csfp: "eligibility for CSFP food boxes",
  medicaid: "Medicaid",
  msp: "help from a Medicare Savings Program",
};

/** A coverage as the subject of a sentence, named as the household's state names it. */
export function coverageSubject(name: USCoverage, state: string): string {
  return name === "medicaid" ? coverageName(name, state) : COVERAGE_SUBJECTS[name];
}

/**
 * Where the household's eligibility ends, in words, each program named as
 * its state names it and carrying the mark of any note on it.
 */
export function describeCoverageEnds(
  markers: readonly USDrawdownMarker[],
  state = "",
  notes?: readonly USCoverageNote[],
): string | null {
  const ends = markers.filter(
    (marker) =>
      marker.kind === "coverage_ends" && marker.program && marker.program in COVERAGE_SUBJECTS,
  );
  if (!ends.length) return null;
  const sentence = joined(
    ends.map((marker, index) => {
      const program = marker.program as USCoverage;
      const subject = `${coverageSubject(program, state)}${noteMark(program, notes)}`;
      return index === 0
        ? `${subject} ends at a draw of about ${dollars(marker.draw)}`
        : `${subject} at about ${dollars(marker.draw)}`;
    }),
  );
  return `${sentence.charAt(0).toUpperCase()}${sentence.slice(1)}.`;
}

/** Coverage the household has with no draw and loses at this one. */
export function coverageLost(
  withNoDraw: Eligibility,
  atDraw: Eligibility,
): USCoverage[] {
  return (Object.keys(withNoDraw) as USCoverage[]).filter(
    (name) => withNoDraw[name] && !atDraw[name],
  );
}

export interface RequiredMinimumAtDraw {
  withdrawn: number;
  /** What withdrawals leave of the minimum, before any conversion counts toward it. */
  outstanding: number;
  shortfall: number;
  excise: number;
}

/**
 * A required minimum against the draw on the page, which can be newer than the
 * API's, in whole cents. The first money out of a traditional IRA each year is
 * the minimum, even money on its way to a Roth IRA (26 CFR 1.408A-4 Q&A-6), so
 * a conversion counts toward what withdrawals leave.
 */
export function requiredMinimumAt(
  minimum: USRequiredMinimum,
  inputs: USDrawdownYearInput,
): RequiredMinimumAtDraw {
  const drawsHere = inputs.draw_source === "traditional" && inputs.draw_owner === minimum.person;
  const withdrawn = pennies(minimum.other_withdrawals) + (drawsHere ? pennies(inputs.draw_amount) : 0);
  const outstanding = Math.max(pennies(minimum.amount) - withdrawn, 0);
  const shortfall = Math.max(outstanding - pennies(minimum.roth_conversion), 0);
  // A first-year shortfall can still be taken by April 1, 2027 (26 CFR 54.4974-1(f)).
  const excise = minimum.first_year ? 0 : Math.round(shortfall * minimum.excise_tax_rate);
  return {
    withdrawn: withdrawn / 100,
    outstanding: outstanding / 100,
    shortfall: shortfall / 100,
    excise: excise / 100,
  };
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** An ISO date in words: 2027-04-01 is April 1, 2027. */
function dateInWords(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  return `${MONTHS[month - 1]} ${day}, ${year}`;
}

/**
 * A required minimum in words, for the person it falls on. The API's caveats
 * say which accounts can meet it, and describeShortfall what falling short
 * means, so this says neither.
 */
export function describeRequiredMinimum(
  minimum: USRequiredMinimum,
  atDraw: RequiredMinimumAtDraw,
  inputs: USDrawdownYearInput,
): string[] {
  const spouse = minimum.person === "spouse";
  // Turned 73 in 2025, so 2025's minimum could wait until April 1, 2026.
  const second = minimum.age === 74;
  const when = minimum.first_year
    ? `for 2026, by ${dateInWords(minimum.due_by)}`
    : second
      ? `in 2026, on top of any 2025 minimum ${spouse ? "they" : "you"} put off`
      : "in 2026";
  const opening =
    `We estimate that ${spouse ? "your spouse" : "you"} must take at least ${drawDollars(minimum.amount)} from ` +
    `traditional IRAs ${when}. We divide ${spouse ? "their" : "your"} ` +
    `${drawDollars(minimum.balance)} balance at the end of 2025 by ${minimum.divisor}, ` +
    `the IRS Uniform Lifetime Table’s factor for age ${minimum.age}, as if that whole ` +
    "balance sat in traditional IRAs.";
  if (atDraw.outstanding === 0) {
    const fromDraw =
      inputs.draw_source === "traditional" &&
      inputs.draw_owner === minimum.person &&
      inputs.draw_amount > 0;
    const others = `${spouse ? "their" : "your"} other withdrawals`;
    const it = second ? `it, if ${spouse ? "they" : "you"} didn’t put off any of ${spouse ? "their" : "your"} 2025 minimum` : "it";
    const cover =
      fromDraw && minimum.other_withdrawals > 0
        ? `This draw and ${others} cover ${it}.`
        : fromDraw
          ? `This draw covers ${it}.`
          : `${others.charAt(0).toUpperCase()}${others.slice(1)} cover ${it}.`;
    return [opening, cover];
  }
  if (convertsMinimum(atDraw)) {
    const convert = `before ${spouse ? "they" : "you"} convert`;
    return [
      opening,
      atDraw.withdrawn > 0
        ? `Withdrawals of ${drawDollars(atDraw.withdrawn)} leave ${drawDollars(atDraw.outstanding)} of the minimum to take ${convert}.`
        : `${spouse ? "They need to take" : "Take"} the minimum ${convert}.`,
    ];
  }
  const taking =
    atDraw.withdrawn > 0
      ? `Withdrawals of ${drawDollars(atDraw.withdrawn)} fall`
      : "Taking nothing from traditional IRAs falls";
  if (minimum.first_year) {
    return [
      opening,
      `${taking} ${drawDollars(atDraw.shortfall)} short. It’s ${spouse ? "their" : "your"} first ` +
        `required minimum, so ${spouse ? "they" : "you"} can take the rest by ` +
        `${dateInWords(minimum.due_by)} and owe no excise tax. We count only what ` +
        `${spouse ? "they take" : "you take"} in 2026.`,
    ];
  }
  return [
    opening,
    `${taking} ${drawDollars(atDraw.shortfall)} short, so ${spouse ? "your spouse would" : "you’d"} ` +
      `owe an excise tax of ${drawDollars(atDraw.excise)} ` +
      `(${Math.round(minimum.excise_tax_rate * 100)}% of the shortfall).`,
  ];
}

/** Whether money meant for a Roth conversion is the year's minimum, which can't be converted. */
function convertsMinimum(atDraw: RequiredMinimumAtDraw): boolean {
  return atDraw.outstanding > atDraw.shortfall;
}

/** The warning beside the headline when withdrawals leave some of a required minimum. */
export function describeShortfall(
  minimum: USRequiredMinimum,
  atDraw: RequiredMinimumAtDraw,
): string {
  const spouse = minimum.person === "spouse";
  const whose = spouse ? "their" : "your";
  const first = convertsMinimum(atDraw)
    ? `Withdraw ${drawDollars(atDraw.outstanding)} more from ${spouse ? "your spouse’s" : "your"} ` +
      `traditional IRAs before ${spouse ? "they" : "you"} convert. The first money out each year ` +
      `counts as ${whose} required minimum, and a minimum can’t go into a Roth IRA.`
    : "";
  if (atDraw.shortfall === 0) return first;
  const who = first
    ? `${first} Even counting the conversion, ${spouse ? "your spouse would" : "you’d"}`
    : spouse
      ? "Your spouse would"
      : "You’d";
  const short = `${who} fall ${drawDollars(atDraw.shortfall)} short of ${whose}`;
  // Nothing converts until the year's minimum is out, even the first year's,
  // which can otherwise wait (26 CFR 1.408A-4 Q&A-6(b)).
  if (first && minimum.first_year) {
    return `${short} first required minimum. ${spouse ? "They" : "You"} can wait until ${dateInWords(minimum.due_by)} to take it only if ${spouse ? "they" : "you"} don’t convert in 2026.`;
  }
  return minimum.first_year
    ? `${short} first required minimum. ${spouse ? "They" : "You"} can take the rest by ${dateInWords(minimum.due_by)} and owe no excise tax.`
    : `${short} required minimum and owe an excise tax of ${drawDollars(atDraw.excise)}, which we leave out of money to spend.`;
}

/**
 * What Medicare adds two years on at a draw: the amount with no draw, plus
 * each step the API places at or below it, as coverageAt reads coverage. The
 * premium is flat between income lines (42 USC 1395r(i)(3)(C)), so a straight
 * line between two of the API's rows would give an amount Medicare never charges.
 */
export function medicareSurchargeAt(
  withNoDraw: number,
  markers: readonly USDrawdownMarker[],
  draw: number,
): number {
  return markers.reduce(
    (sum, { kind, draw: step, amount }) =>
      kind === "medicare_surcharge_step" && step <= draw + 0.005 ? sum + (amount ?? 0) : sum,
    withNoDraw,
  );
}

/** Medicare's income-related premiums two years on, in words. */
export function describeMedicare(
  row: USDrawdownOutcome,
  surcharge: USMedicareSurcharge,
  markers: readonly USDrawdownMarker[],
): string[] {
  const income = row.medicare_income;
  const year = surcharge.premium_year;
  const passed = surcharge.lines.filter((line) => income >= line);
  const nextLine = surcharge.lines.find((line) => income < line) ?? null;
  const nextStep =
    markers.find((marker) => marker.kind === "medicare_surcharge_step" && marker.draw > row.draw) ??
    null;
  const added = medicareSurchargeAt(surcharge.with_no_draw, markers, row.draw);
  const shared = surcharge.people_on_medicare > 1 ? " between the two of you" : "";
  const sentences = [
    row.draw > 0
      ? `This draw puts your 2026 income for Medicare at ${dollars(income)}: adjusted gross income plus tax-exempt interest.`
      : `With no draw, your 2026 income for Medicare comes to ${dollars(income)}: adjusted gross income plus tax-exempt interest.`,
  ];
  if (Math.round(added) > 0 && passed.length) {
    sentences.push(
      `That reaches the ${dollars(passed[passed.length - 1])} income line, so your ${year} Part B and Part D premiums rise by ${dollars(added)} for the year${shared}.`,
    );
  }
  if (nextLine !== null) {
    const again = passed.length ? "again " : "";
    const where = nextStep
      ? `, which a draw of about ${dollars(nextStep.draw)} would do, adding ${dollars(nextStep.amount ?? 0)} a year`
      : "";
    sentences.push(
      `Your ${year} premiums rise ${again}once it reaches ${dollars(nextLine)}${where}.`,
    );
  }
  // Medicare's own figures only once the API says PolicyEngine-US holds them;
  // a response without published_year gets the projection copy.
  sentences.push(
    (surcharge.published_year ?? 0) >= year
      ? `We apply Medicare’s ${year} income lines and amounts.`
      : `We apply PolicyEngine-US’s projections of Medicare’s ${year} income lines and amounts. Medicare’s own figures can differ.`,
  );
  return sentences;
}

const NOBODY: Omit<USDrawdownPerson, "birth_year"> = {
  social_security: 0,
  pension_income: 0,
  government_pension_income: 0,
  earnings: 0,
  traditional_balance: 0,
  roth_balance: 0,
  other_traditional_withdrawals: 0,
  other_withdrawals_account: "ira",
  roth_conversion: 0,
};

/** The figures the page opens with, for anyone to replace. */
export const EXAMPLE_INPUTS: USDrawdownYearInput = {
  tax_year: 2026,
  state: "NC",
  filing_status: "single",
  you: { ...NOBODY, birth_year: 1952, social_security: 24_000, traditional_balance: 250_000 },
  spouse: null,
  taxable_interest: 0,
  tax_exempt_interest: 0,
  dividends: 0,
  taxable_balance: 0,
  taxable_gain_share: 0.5,
  cash_savings: 15_000,
  draw_source: "traditional",
  draw_owner: "you",
  draw_account: "ira",
  draw_amount: 30_000,
};

/** A spouse's figures before anyone enters them. */
export const NEW_SPOUSE: USDrawdownPerson = { ...NOBODY, birth_year: 1955 };

/** What the form holds. A spouse's figures survive a switch to filing single and back. */
export interface USDrawdownForm extends Omit<USDrawdownYearInput, "spouse"> {
  spouse: USDrawdownPerson;
}

export const EXAMPLE_FORM: USDrawdownForm = { ...EXAMPLE_INPUTS, spouse: NEW_SPOUSE };

/**
 * What the chosen source holds for the draw, as the API's source_balance
 * works it out: the balance at the start of 2026, less, for a traditional
 * draw, the owner's other traditional withdrawals and Roth conversion, or
 * with that conversion for a Roth draw, since it can come out the same year
 * (26 USC 408A(d)(4)(B)). Sums go through whole cents, as in the API
 * (api/eggnest/money.py cents), so a draw clamped to what is left is one the
 * API accepts: in floats, 1,000.30 - 100.10 is 900.1999999999999.
 */
export function sourceBalance(inputs: USDrawdownYearInput): number {
  if (inputs.draw_source === "taxable") return inputs.taxable_balance;
  if (inputs.draw_source === "cash") return inputs.cash_savings;
  const owner = inputs.draw_owner === "spouse" ? inputs.spouse : inputs.you;
  if (!owner) return 0;
  if (inputs.draw_source === "roth") {
    return (pennies(owner.roth_balance) + pennies(owner.roth_conversion)) / 100;
  }
  const left =
    pennies(owner.traditional_balance) -
    pennies(owner.other_traditional_withdrawals) -
    pennies(owner.roth_conversion);
  return Math.max(left, 0) / 100;
}

/** Whether other traditional withdrawals or a Roth conversion come out of the draw's account. */
function sharesTraditionalAccount(inputs: USDrawdownYearInput): boolean {
  if (inputs.draw_source !== "traditional") return false;
  const owner = inputs.draw_owner === "spouse" ? inputs.spouse : inputs.you;
  return !!owner && owner.other_traditional_withdrawals + owner.roth_conversion > 0;
}

/**
 * The source as the balance fields count it. The form asks for one balance for
 * all of a person's traditional IRAs and workplace plans, and one for their Roth
 * IRAs, so no sentence about a balance may name one account.
 */
function balanceName(inputs: USDrawdownYearInput, spouses = "your spouse’s"): string {
  const whose = inputs.draw_owner === "spouse" ? spouses : "your";
  if (inputs.draw_source === "traditional") return `${whose} traditional IRAs and 401(k)s`;
  if (inputs.draw_source === "roth") return `${whose} Roth IRAs`;
  return sourceName(inputs.draw_source, inputs.draw_owner);
}

/** Whether a Roth conversion lands in the Roth IRAs the draw comes from. */
function convertsIntoSource(inputs: USDrawdownYearInput): boolean {
  if (inputs.draw_source !== "roth") return false;
  const owner = inputs.draw_owner === "spouse" ? inputs.spouse : inputs.you;
  return !!owner && owner.roth_conversion > 0;
}

/** What stays in the source once the year's draw is out, with the owner's other withdrawals and conversion counted. */
export function describeAccountLeft(inputs: USDrawdownYearInput): string {
  const left = drawDollars(sourceBalance(inputs) - inputs.draw_amount);
  const after = sharesTraditionalAccount(inputs)
    ? "after your draw, other withdrawals and Roth conversions"
    : convertsIntoSource(inputs)
      ? "after your draw and Roth conversion"
      : "after your draw";
  return `${left} stays in ${balanceName(inputs)} ${after}, before any growth.`;
}

/**
 * What the draw field says when it holds more than the source can pay: its
 * balance, less any other withdrawals and conversion from the same account.
 */
export function drawLimitNote(inputs: USDrawdownYearInput, typed: number): string | null {
  const after = sharesTraditionalAccount(inputs)
    ? " after other withdrawals and Roth conversions"
    : convertsIntoSource(inputs)
      ? ` with ${inputs.draw_owner === "spouse" ? "their" : "your"} Roth conversion`
      : "";
  return drawLimitNoteIn(drawDollars, typed, sourceBalance(inputs), `${balanceName(inputs)}${after}`);
}

/** Keeps the draw inside what the chosen source holds. */
export function withDrawInBounds(inputs: USDrawdownYearInput): USDrawdownYearInput {
  const balance = sourceBalance(inputs);
  return inputs.draw_amount > balance ? { ...inputs, draw_amount: balance } : inputs;
}

/** The inputs the API takes, from what the form holds. */
export function inputsFrom(form: USDrawdownForm): USDrawdownYearInput {
  const joint = form.filing_status === "married_filing_jointly";
  const ownsAccount = form.draw_source === "traditional" || form.draw_source === "roth";
  return withDrawInBounds({
    ...form,
    spouse: joint ? form.spouse : null,
    draw_owner: joint && ownsAccount ? form.draw_owner : "you",
  });
}

/** JSON with every object's keys in order, so equal figures always read the same. */
function sortedJSON(value: unknown): string {
  return JSON.stringify(value, (_key, entry) =>
    entry && typeof entry === "object" && !Array.isArray(entry)
      ? Object.fromEntries(Object.entries(entry).sort(([a], [b]) => a.localeCompare(b)))
      : entry,
  );
}

/** True until someone changes a figure about themselves; choices about the draw don't count. */
export function isExamplePerson(inputs: USDrawdownYearInput): boolean {
  const aboutThePerson = (figures: USDrawdownYearInput) =>
    sortedJSON({
      ...figures,
      draw_amount: 0,
      draw_source: "traditional",
      draw_owner: "you",
      draw_account: "ira",
      taxable_gain_share: 0,
    });
  return aboutThePerson(inputs) === aboutThePerson(EXAMPLE_INPUTS);
}

/** Money the household receives in 2026 before any draw. */
export function cashIncome(inputs: USDrawdownYearInput): number {
  const people = inputs.spouse ? [inputs.you, inputs.spouse] : [inputs.you];
  return (
    people.reduce(
      (sum, person) =>
        sum +
        person.social_security +
        person.pension_income +
        person.government_pension_income +
        person.earnings +
        person.other_traditional_withdrawals,
      0,
    ) +
    inputs.taxable_interest +
    inputs.tax_exempt_interest +
    inputs.dividends
  );
}

/** 120 at the end of 2026. */
export const OLDEST_BIRTH_YEAR = 1906;
/** 65 at the end of 2026, the youngest the calculator covers. */
export const YOUNGEST_BIRTH_YEAR = 1961;
const LARGEST_AMOUNT = 100_000_000;
/** The API's limit on a year's income with the draw (models.py MAX_ANNUAL_AMOUNT). */
const LARGEST_INCOME = 25_000_000;

/**
 * Whole cents as the API rounds them (money.py): half a cent up, on the decimal
 * the number prints as. `pennies` multiplies first, so it can round the product
 * of a sale and its gain the other way.
 */
function centsAsApi(value: number): number {
  if (value < 0.001) return 0; // Such a number can print as 1e-7.
  const [dollars, decimals = ""] = String(value).split(".");
  const cents = Number(dollars) * 100 + Number(`${decimals}00`.slice(0, 2));
  return cents + (Number(decimals[2] ?? 0) >= 5 ? 1 : 0);
}

/**
 * The year's income as the API's limit counts it, in whole cents: all of a
 * retirement account's draw, the gain on a sale, none of a cash draw
 * (models_us_drawdown.py _income_cents).
 */
function incomePennies(inputs: USDrawdownYearInput): number {
  const { draw_source: source, draw_amount: draw } = inputs;
  const counted =
    source === "cash" ? 0 : source === "taxable" ? draw * inputs.taxable_gain_share : draw;
  const people = inputs.spouse ? [inputs.you, inputs.spouse] : [inputs.you];
  return [
    inputs.taxable_interest,
    inputs.tax_exempt_interest,
    inputs.dividends,
    counted,
    ...people.flatMap((person) => [
      person.social_security,
      person.pension_income,
      person.government_pension_income,
      person.earnings,
      person.other_traditional_withdrawals,
      person.roth_conversion,
    ]),
  ].reduce((sum, amount) => sum + centsAsApi(amount), 0);
}

/** What stops the calculation running, in words someone can act on. */
export function inputProblem(inputs: USDrawdownYearInput): string | null {
  const people: [string, USDrawdownPerson][] = [["your", inputs.you]];
  if (inputs.spouse) people.push(["your spouse’s", inputs.spouse]);
  for (const [whose, person] of people) {
    const year = person.birth_year;
    if (!Number.isInteger(year) || year < OLDEST_BIRTH_YEAR || year > YOUNGEST_BIRTH_YEAR) {
      return `Enter ${whose} birth year, from ${OLDEST_BIRTH_YEAR} to ${YOUNGEST_BIRTH_YEAR}. We cover people 65 or older by the end of 2026.`;
    }
  }
  const amounts = [
    ...people.flatMap(([, person]) => [
      person.social_security,
      person.pension_income,
      person.government_pension_income,
      person.earnings,
      person.traditional_balance,
      person.roth_balance,
      person.other_traditional_withdrawals,
      person.roth_conversion,
    ]),
    inputs.taxable_interest,
    inputs.tax_exempt_interest,
    inputs.dividends,
    inputs.taxable_balance,
    inputs.cash_savings,
    inputs.monthly_rent ?? 0,
    inputs.monthly_mortgage ?? 0,
    inputs.property_tax ?? 0,
    inputs.home_insurance ?? 0,
    inputs.monthly_medical ?? 0,
  ];
  if (amounts.some((amount) => amount > LARGEST_AMOUNT)) return "Enter amounts up to $100 million.";
  // Withdrawals and conversions come out of the traditional balance; the API
  // refuses more than it holds, adding in whole cents as here.
  for (const [whose, person] of people) {
    const taken = pennies(person.other_traditional_withdrawals) + pennies(person.roth_conversion);
    if (taken > pennies(person.traditional_balance)) {
      return `${whose === "your" ? "Your" : "Your spouse’s"} other traditional withdrawals and Roth conversion add up to more than ${whose === "your" ? "your" : "their"} traditional balance. Enter a balance that covers them.`;
    }
  }
  if (incomePennies(inputs) > pennies(LARGEST_INCOME)) {
    return "We can’t work out a year with more than $25 million of income, counting withdrawals, Roth conversions and the draw. Enter less.";
  }
  return null;
}

/** What to do when the chosen source holds nothing to draw. */
export function emptySourceMessage(inputs: USDrawdownYearInput): string {
  const spouses = inputs.draw_owner === "spouse";
  const account = spouses ? inputs.spouse : inputs.you;
  if (sharesTraditionalAccount(inputs) && account && account.traditional_balance > 0) {
    const whose = spouses ? "your spouse’s" : "your";
    return `The other withdrawals and Roth conversions you entered take all of ${whose} traditional balance, so nothing is left to draw.`;
  }
  const holds = spouses ? "your spouse has" : "you have";
  return `Enter how much ${holds} in ${balanceName(inputs, "their")} to see what you’d keep.`;
}

/**
 * The chart's marker labels for a household: a coverage's end is named as the
 * household's state names it and carries the mark of any note on that coverage.
 */
export function markerLabels(
  state = "",
  notes?: readonly USCoverageNote[],
): (marker: USDrawdownMarker) => string {
  return (marker) => labelOf(marker, state, notes);
}

/** Labels for the chart's markers, for no state in particular and no notes. */
export const markerLabel = markerLabels();

function labelOf(
  marker: USDrawdownMarker,
  state: string,
  notes: readonly USCoverageNote[] | undefined,
): string {
  switch (marker.kind) {
    case "benefit_ends": {
      const name = programName(marker.program ?? "benefits");
      return `${name.label} ${name.plural ? "end" : "ends"}`;
    }
    case "coverage_ends": {
      const program = marker.program as USCoverage;
      if (!(program in COVERAGE_NAMES)) return "Coverage ends";
      return `${coverageName(program, state)} ends${noteMark(program, notes)}`;
    }
    case "medicare_surcharge_step":
      return `2028 Medicare premiums up ${dollars(marker.amount ?? 0)}`;
    case "required_minimum_reached":
      return "Covers the required minimum";
  }
}

/** The label of the form's ordinary pension field, which the other's hint names. */
export const PENSION_LABEL = "Pensions and annuities";

/**
 * What the government pension field takes in states whose exemption isn't for
 * federal pensions and the state's own. PolicyEngine-US exempts what this field
 * holds, up to any limit, and taxes the ordinary field (except in Alabama), so
 * each hint asks for the pensions the state's law exempts:
 * - Alabama: defined benefit plans, private ones too (Ala. Admin. Code
 *   810-3-19-.04(1)). PolicyEngine-US exempts the ordinary field as well, which
 *   the API's caveat says.
 * - Idaho: Idaho Code 63-3022A(1). FERS doesn't qualify, nor a
 *   PERSI pension except a police officer's (subsection (1)(a)(iii)(2), (3)).
 * - Massachusetts: M.G.L. c. 62 s. 2(a)(2)(E), and DOR's page on out-of-state
 *   government pensions.
 * - Minnesota: Minn. Stat. 290.0132 subds. 21 and 34(c).
 * - Missouri: any government's (Mo. Rev. Stat. 143.124).
 * - Nebraska: Neb. Rev. Stat. 77-2716(15), (20).
 * - New York: Tax Law 612(c)(3)(i), (ii).
 */
const STATE_PENSIONS: Record<string, { label?: string; hint: string }> = {
  AL: {
    label: "Defined benefit pensions",
    hint: "Any defined benefit pension, from a government or a private employer. Alabama doesn’t tax them.",
  },
  ID: {
    hint: `Only a CSRS or older Foreign Service annuity, military retired pay, a pension from Idaho’s firefighters’ fund or a closed city police fund, or a retired Idaho city police officer’s PERSI pension for work outside Social Security. Idaho says PERSI’s Base Plan doesn’t qualify. Enter FERS, other PERSI and all other pensions under ${PENSION_LABEL}.`,
  },
  MA: {
    hint: `Pensions from the federal government, from Massachusetts and its local governments, or from another state that has no income tax or doesn’t tax Massachusetts’s public pensions. Enter other states’ pensions under ${PENSION_LABEL}.`,
  },
  MN: {
    hint: `Only military retired pay, or a pension from government work that didn’t pay into Social Security or from a state that exempts Minnesota’s pensions. Minnesota doesn’t tax military retired pay unless you claim its credit for past military service, but we apply its limit for public pensions, so the tax we show can be too high. Enter FERS and other pensions under ${PENSION_LABEL}.`,
  },
  MO: {
    hint: "Pensions from the federal government or from any state or local government. Missouri taxes another state’s government pension as it does its own.",
  },
  NE: {
    hint: `Only a federal CSRS annuity or military retired pay. Enter FERS, state and local pensions under ${PENSION_LABEL}.`,
  },
  NY: {
    hint: `Pensions from the federal government, the District of Columbia or a US territory, or from New York and its local governments. New York doesn’t tax them. Enter another state’s government pension under ${PENSION_LABEL}.`,
  },
};

/** The label of the form's other pension field, in the household's state. */
export function governmentPensionLabel(state: string): string {
  return STATE_PENSIONS[state]?.label ?? "Government pensions";
}

function stateName(code: string): string {
  return STATES.find((state) => state.code === code)?.name ?? code;
}

/**
 * Which pensions the government pension field takes, in the household's state.
 * Most states that favor government pensions favor the federal government's and
 * their own.
 */
export function governmentPensionHint(state: string): string {
  if (STATE_PENSIONS[state]) return STATE_PENSIONS[state].hint;
  const taxed = "which some states tax differently from private pensions.";
  if (state === "DC") {
    return `Pensions from the federal government or the District of Columbia, ${taxed} Enter a state government’s pension under ${PENSION_LABEL}.`;
  }
  return `Pensions from the federal government, or from ${stateName(state)} and its local governments, ${taxed} Enter another state’s government pension under ${PENSION_LABEL}.`;
}

/** What the ordinary pension field takes, in the household's state. */
export function pensionHint(state: string): string {
  if (STATE_PENSIONS[state]) {
    return `The taxable part of your pensions and annuities, except those you enter under ${governmentPensionLabel(state)}.`;
  }
  const others = state === "DC" ? "state governments" : "other states’ governments";
  return `The taxable part of private pensions and annuities, and of pensions from ${others}.`;
}

/** The 50 states and DC, by name. */
export const STATES: { code: string; name: string }[] = [
  ["AL", "Alabama"],
  ["AK", "Alaska"],
  ["AZ", "Arizona"],
  ["AR", "Arkansas"],
  ["CA", "California"],
  ["CO", "Colorado"],
  ["CT", "Connecticut"],
  ["DE", "Delaware"],
  ["DC", "District of Columbia"],
  ["FL", "Florida"],
  ["GA", "Georgia"],
  ["HI", "Hawaii"],
  ["ID", "Idaho"],
  ["IL", "Illinois"],
  ["IN", "Indiana"],
  ["IA", "Iowa"],
  ["KS", "Kansas"],
  ["KY", "Kentucky"],
  ["LA", "Louisiana"],
  ["ME", "Maine"],
  ["MD", "Maryland"],
  ["MA", "Massachusetts"],
  ["MI", "Michigan"],
  ["MN", "Minnesota"],
  ["MS", "Mississippi"],
  ["MO", "Missouri"],
  ["MT", "Montana"],
  ["NE", "Nebraska"],
  ["NV", "Nevada"],
  ["NH", "New Hampshire"],
  ["NJ", "New Jersey"],
  ["NM", "New Mexico"],
  ["NY", "New York"],
  ["NC", "North Carolina"],
  ["ND", "North Dakota"],
  ["OH", "Ohio"],
  ["OK", "Oklahoma"],
  ["OR", "Oregon"],
  ["PA", "Pennsylvania"],
  ["RI", "Rhode Island"],
  ["SC", "South Carolina"],
  ["SD", "South Dakota"],
  ["TN", "Tennessee"],
  ["TX", "Texas"],
  ["UT", "Utah"],
  ["VT", "Vermont"],
  ["VA", "Virginia"],
  ["WA", "Washington"],
  ["WV", "West Virginia"],
  ["WI", "Wisconsin"],
  ["WY", "Wyoming"],
].map(([code, name]) => ({ code, name }));
