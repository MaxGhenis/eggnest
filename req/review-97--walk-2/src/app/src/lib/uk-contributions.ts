/** What the UK simulator says about paying into pensions and ISAs. */

import { formatGBP } from "./uk-outcome";

/** 2026/27: GOV.UK, "Tax on your private pension contributions: annual allowance". */
const PENSION_ANNUAL_ALLOWANCE = 60_000;
/** 2026/27: GOV.UK, "Individual Savings Accounts (ISAs)". */
const ISA_ALLOWANCE = 20_000;

/** Says when a year's saving goes past a limit that the simulator doesn't apply. */
export function contributionLimitNote(
  pay: number,
  savingsRate: number,
  sippShare: number,
): string | undefined {
  const saved = pay * savingsRate;
  const pension = saved * sippShare;
  const isa = saved - pension;
  const notes = [];
  if (pension > PENSION_ANNUAL_ALLOWANCE) {
    notes.push(
      `You’d pay ${formatGBP(pension)} a year into your pension. Past £60,000 you can owe a tax charge, which we leave out.`,
    );
  }
  if (isa > ISA_ALLOWANCE) {
    notes.push(
      `You’d pay ${formatGBP(isa)} a year into ISAs. You can put in £20,000, and we don’t apply that limit.`,
    );
  }
  return notes.length > 0 ? notes.join(" ") : undefined;
}
