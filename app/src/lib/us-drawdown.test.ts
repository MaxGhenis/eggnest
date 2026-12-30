import fc from "fast-check";
import { describe, expect, it } from "vitest";
import recorded from "../test/fixtures/us-drawdown-recorded.json";
import type {
  USCoverage,
  USCoverageNote,
  USDrawdownMarker,
  USDrawdownOutcome,
  USDrawdownSlice,
  USDrawdownYearInput,
  USDrawdownYearResult,
  USMedicareSurcharge,
  USNotedFigure,
  USRequiredMinimum,
} from "./api-us-drawdown";
import {
  EXAMPLE_FORM,
  EXAMPLE_INPUTS,
  NEW_SPOUSE,
  benefitsMoving,
  cashIncome,
  chartTop,
  comparedWithNoDraw,
  compactDollars,
  coverageAt,
  coverageLost,
  describeAccountLeft,
  describeCoverageEnds,
  describeDollar,
  describeMedicare,
  describeNextStep,
  describeRequiredMinimum,
  describeShortfall,
  describeStep,
  dollars,
  dollarsAndCents,
  drawDollars,
  drawLimitNote,
  emptySourceMessage,
  headline,
  inputProblem,
  inputsFrom,
  isExamplePerson,
  ladderRange,
  ladderRows,
  markerLabel,
  markerLabels,
  noteMark,
  coverageName,
  coverageSubject,
  markedCoverageNotes,
  medicareSurchargeAt,
  PENSION_LABEL,
  STATES,
  governmentPensionHint,
  governmentPensionLabel,
  pensionHint,
  outcomeAt,
  programChanges,
  programName,
  requiredMinimumAt,
  sliceBetween,
  sourceBalance,
  splitCents,
  taxesOf,
  withDrawInBounds,
} from "./us-drawdown";

// Invariants these tests hold for every input:
// - outcomeAt returns a sweep row exactly at its draw and stays between the two
//   neighbouring rows elsewhere, benefits by program included; reading off the
//   line keeps the accounting and keeps the programs adding up to benefits.
// - Each dollar of draw goes somewhere: kept + tax + benefits lost = 1, and the
//   whole-cent split adds up to exactly 100¢.
// - The ladder covers the same draws as the API's bands, moves the same
//   dollars, keeps every jump on its own row and never shows two neighbours
//   that read the same.
// - Coverage only ever ends as the draw grows.
// - A coverage carries a mark exactly when one of the API's coverage notes
//   names it, and the chart's label for its end and the sentence saying where
//   it ends carry that mark too (indep-24 #1, #3). California's Medicaid is
//   Medi-Cal wherever the page names it.
// - Medicare's later surcharge at any draw is one the API gave at a row, never
//   a figure between two (A5): the premium is flat between income lines (42
//   USC 1395r(i)(3)(C)).
// - A required minimum's shortfall never goes below zero, and in whole cents
//   withdrawals, what a conversion counts toward the minimum and the shortfall
//   always reach it. A conversion counts only toward what withdrawals leave (26
//   CFR 1.408A-4 Q&A-6; A1). Its excise tax is 25% of the shortfall, except in
//   the first year, when it is nothing.
// - The page says withdrawals cover a minimum exactly when, in whole cents,
//   they do (A8).
// - The draw never exceeds what the chosen source holds, which for a traditional
//   draw is the balance less the owner's other withdrawals and Roth conversion,
//   and for a Roth draw the balance with that conversion (A7), as the API works
//   it out: in whole cents, so for any amounts in cents the
//   draw clamps to exactly the decimal left, and withdrawals and a conversion
//   that take exactly the balance raise no problem (indep-24 #5). Only a joint
//   return carries a spouse or draws from a spouse's account.
// Differential: the page reads amounts off the sweep, the API computes them
// directly; on recorded real-engine runs the two agree at the API's rows. The
// recorder also asked PolicyEngine-US for the year at draws between rows
// ("probes"), where the page reads a straight line (uk-page-10). There each
// figure is within 2.5 cents of the engine's, except benefits, which the
// engine gives in whole dollars, and other taxes, which move in whole-dollar
// steps over part of their range. Those steps get no band, so there the line
// misses by at most half the step between the two rows.
// Between the rows of a band the API marks as a jump, the engine's figures lie
// on one side's line and the page shows the nearer side's (us-page-2).

const INCOME = 24_000;

const money = fc.integer({ min: 0, max: 5_000_000 }).map((cents) => cents / 100);

/** Rows in draw order that satisfy the accounting identity the API guarantees. */
const sweepRows = fc
  .array(
    fc.record({
      gap: fc.integer({ min: 1, max: 20_000 }),
      federal: money,
      state: money,
      other: money,
      snap: money,
      ssi: money,
      taxed: money,
      medicare: money,
      surcharge: money,
    }),
    { minLength: 2, maxLength: 40 },
  )
  .map((rows): USDrawdownOutcome[] => {
    let draw = 0;
    return rows.map(({ gap, federal, state, other, snap, ssi, taxed, medicare, surcharge }, i) => {
      if (i > 0) draw += gap;
      const benefits = snap + ssi;
      return {
        draw,
        taxable_draw: draw,
        federal_income_tax: federal,
        state_income_tax: state,
        other_taxes: other,
        benefits,
        benefits_by_program: { snap, ssi },
        taxable_social_security: taxed,
        medicare_income: medicare,
        later_medicare_surcharge: surcharge,
        money_to_spend: INCOME + draw + benefits - federal - state - other,
      };
    });
  });

/** Draws come in whole cents: a slider step or a typed amount. */
const sweepAndDraw = sweepRows.chain((sweep) =>
  fc
    .integer({ min: 0, max: sweep[sweep.length - 1].draw * 100 })
    .map((cents) => ({ sweep, draw: cents / 100 })),
);

const NUMBERS: (keyof USDrawdownOutcome)[] = [
  "federal_income_tax",
  "state_income_tax",
  "other_taxes",
  "benefits",
  "taxable_social_security",
  "medicare_income",
  "later_medicare_surcharge",
  "money_to_spend",
];

function between(value: number, a: number, b: number) {
  return value >= Math.min(a, b) - 1e-9 && value <= Math.max(a, b) + 1e-9;
}

describe("outcomeAt", () => {
  it("returns the row exactly at every sweep point", () => {
    fc.assert(
      fc.property(sweepRows, (sweep) => {
        for (const row of sweep) expect(outcomeAt(sweep, row.draw)).toEqual(row);
      }),
    );
  });

  it("stays between the neighbouring rows, program by program", () => {
    fc.assert(
      fc.property(sweepAndDraw, ({ sweep, draw }) => {
        const row = outcomeAt(sweep, draw);
        const after = sweep.findIndex((candidate) => candidate.draw >= draw);
        const a = sweep[Math.max(after - 1, 0)];
        const b = sweep[after];
        for (const key of NUMBERS) {
          expect(between(row[key] as number, a[key] as number, b[key] as number)).toBe(true);
        }
        for (const program of Object.keys(a.benefits_by_program)) {
          expect(
            between(
              row.benefits_by_program[program],
              a.benefits_by_program[program],
              b.benefits_by_program[program],
            ),
          ).toBe(true);
        }
      }),
    );
  });

  it("keeps the accounting, and the programs adding up, between sweep points", () => {
    fc.assert(
      fc.property(sweepAndDraw, ({ sweep, draw }) => {
        const row = outcomeAt(sweep, draw);
        expect(row.money_to_spend).toBeCloseTo(INCOME + row.draw + row.benefits - taxesOf(row), 6);
        const programs = Object.values(row.benefits_by_program).reduce((a, b) => a + b, 0);
        expect(programs).toBeCloseTo(row.benefits, 6);
      }),
    );
  });

  it("never shares the program record of the row it starts from", () => {
    const sweep = fc.sample(sweepRows, { numRuns: 1, seed: 7 })[0];
    const middle = (sweep[0].draw + sweep[1].draw) / 2;
    const row = outcomeAt(sweep, middle);
    expect(row.benefits_by_program).not.toBe(sweep[0].benefits_by_program);
  });
});

describe("sliceBetween", () => {
  it("sends each dollar of draw somewhere", () => {
    fc.assert(
      fc.property(sweepAndDraw, fc.integer({ min: 1, max: 40_000 }), ({ sweep, draw }, step) => {
        const top = sweep[sweep.length - 1].draw;
        const slice = sliceBetween(sweep, draw, Math.min(draw + step, top));
        if (!slice) return;
        // A range can be a single cent wide, so allow for rounding in the division.
        expect(slice.kept + slice.to_tax + slice.to_benefits).toBeCloseTo(1, 6);
      }),
    );
  });

  it("returns nothing for an empty range", () => {
    const sweep = fc.sample(sweepRows, { numRuns: 1, seed: 3 })[0];
    expect(sliceBetween(sweep, 10, 10)).toBeNull();
  });
});

describe("splitCents", () => {
  it("always adds up to 100¢", () => {
    const share = fc.double({ min: -2, max: 3, noNaN: true });
    fc.assert(
      fc.property(share, share, (to_tax, to_benefits) => {
        const split = splitCents({
          draw_from: 0,
          draw_to: 1,
          kept: 1 - to_tax - to_benefits,
          to_tax,
          to_benefits,
          social_security_taxed: 0,
          jump: false,
        });
        expect(split.kept + split.tax + split.lost).toBe(100);
      }),
    );
  });

  it("never reports negative zero", () => {
    const split = splitCents(slice(0, 1, -0.001, -0.001));
    expect(Object.is(split.tax, -0)).toBe(false);
    expect(Object.is(split.lost, -0)).toBe(false);
  });
});

function slice(
  draw_from: number,
  draw_to: number,
  to_tax = 0,
  to_benefits = 0,
  social_security_taxed = 0,
  jump = false,
): USDrawdownSlice {
  return {
    draw_from,
    draw_to,
    kept: 1 - to_tax - to_benefits,
    to_tax,
    to_benefits,
    social_security_taxed,
    jump,
  };
}

/** Contiguous bands with phase-outs, changes of rate and the odd jump. */
const bandList = fc
  .array(
    fc.record({
      width: fc.integer({ min: 1, max: 50_000 }),
      to_tax: fc.oneof(
        fc.double({ min: -0.2, max: 0.6, noNaN: true }),
        fc.constantFrom(0, 0.12, 0.22),
      ),
      to_benefits: fc.oneof(
        fc.constantFrom(0, 0, 0.3, 1),
        fc.double({ min: -0.2, max: 1, noNaN: true }),
        fc.double({ min: 2, max: 400, noNaN: true }),
      ),
      taxed: fc.constantFrom(0, 0.5, 0.85),
      jump: fc.boolean(),
    }),
    { minLength: 1, maxLength: 30 },
  )
  .map((specs) => {
    let from = 0;
    return specs.map(({ width, to_tax, to_benefits, taxed, jump }) => {
      const band = slice(from, from + width, to_tax, to_benefits, taxed, jump);
      from += width;
      return band;
    });
  });

describe("ladderRows", () => {
  it("covers the same draws and moves the same dollars as the bands", () => {
    fc.assert(
      fc.property(bandList, (bands) => {
        const rows = ladderRows(bands);
        expect(rows[0].draw_from).toBe(bands[0].draw_from);
        expect(rows[rows.length - 1].draw_to).toBe(bands[bands.length - 1].draw_to);
        rows.slice(1).forEach((row, index) => expect(row.draw_from).toBe(rows[index].draw_to));
        const moved = (list: USDrawdownSlice[], key: keyof USDrawdownSlice) =>
          list.reduce(
            (sum, band) => sum + (band[key] as number) * (band.draw_to - band.draw_from),
            0,
          );
        const size = (list: USDrawdownSlice[], key: keyof USDrawdownSlice) =>
          list.reduce(
            (sum, band) => sum + Math.abs((band[key] as number) * (band.draw_to - band.draw_from)),
            0,
          );
        for (const key of ["kept", "to_tax", "to_benefits", "social_security_taxed"] as const) {
          const scale = Math.max(1, size(bands, key));
          expect(Math.abs(moved(rows, key) - moved(bands, key)) / scale).toBeLessThan(1e-9);
        }
        for (const row of rows) expect(row.kept + row.to_tax + row.to_benefits).toBeCloseTo(1, 9);
      }),
    );
  });

  it("keeps every jump on its own row and never repeats a neighbour", () => {
    fc.assert(
      fc.property(bandList, (bands) => {
        const rows = ladderRows(bands);
        expect(rows.filter((row) => row.step)).toHaveLength(bands.filter((b) => b.jump).length);
        rows.slice(1).forEach((row, index) => {
          const previous = rows[index];
          if (row.step || previous.step) return;
          const same =
            splitCents(row).tax === splitCents(previous).tax &&
            splitCents(row).lost === splitCents(previous).lost &&
            Math.round(row.social_security_taxed * 100) ===
              Math.round(previous.social_security_taxed * 100);
          expect(same).toBe(false);
        });
      }),
    );
  });

  it("shows a row as a jump exactly when the API located one there", () => {
    // us-page-7: a $30 tax jump located in a $41.67 slice moves under $1.05
    // a dollar, yet it is a jump.
    const located = slice(59_583.33, 59_625, 0.9799, 0, 0, true);
    const rows = ladderRows([slice(0, 59_583.33), located, slice(59_625, 80_000, 0.26)]);
    expect(rows.map((row) => row.step)).toEqual([false, true, false]);
    expect(ladderRange(rows, 1)).toBe("Between $59,583.33 and $59,625");
    // A fast rate the API didn't locate as a jump reads as a rate.
    expect(ladderRows([slice(0, 10, 0, 20.7)])[0].step).toBe(false);
  });
});

describe("coverageAt", () => {
  const markersArb = fc.array(
    fc.record({
      program: fc.constantFrom("medicaid", "msp"),
      draw: fc.integer({ min: 0, max: 100_000 }),
    }),
    { maxLength: 4 },
  );

  it("only ever ends coverage as the draw grows", () => {
    fc.assert(
      fc.property(
        markersArb,
        fc.boolean(),
        fc.boolean(),
        fc.integer({ min: 0, max: 100_000 }),
        fc.integer({ min: 0, max: 100_000 }),
        (ends, medicaid, msp, a, b) => {
          const markers: USDrawdownMarker[] = ends.map(({ program, draw }) => ({
            kind: "coverage_ends",
            draw,
            program,
            amount: null,
          }));
          const start = { medicaid, msp };
          const low = coverageAt(start, markers, Math.min(a, b));
          const high = coverageAt(start, markers, Math.max(a, b));
          for (const name of ["medicaid", "msp"] as const) {
            if (high[name]) expect(low[name]).toBe(true);
            if (!start[name]) expect(high[name]).toBe(false);
          }
        },
      ),
    );
  });

  it("ignores markers of other kinds", () => {
    const markers: USDrawdownMarker[] = [
      { kind: "benefit_ends", draw: 100, program: "snap", amount: null },
    ];
    expect(coverageAt({ medicaid: true, msp: true }, markers, 1_000)).toEqual({
      medicaid: true,
      msp: true,
    });
  });
});

function minimum(overrides: Partial<USRequiredMinimum> = {}): USRequiredMinimum {
  return {
    person: "you",
    age: 75,
    balance: 246_000,
    divisor: 24.6,
    amount: 10_000,
    other_withdrawals: 0,
    withdrawn: 0,
    roth_conversion: 0,
    conversion_as_minimum: 0,
    shortfall: 10_000,
    first_year: false,
    due_by: "2026-12-31",
    excise_tax_rate: 0.25,
    excise_tax_on_shortfall: 2_500,
    ...overrides,
  };
}

describe("requiredMinimumAt", () => {
  it("reaches the minimum to the cent, and says it's covered exactly when withdrawals reach it", () => {
    const cents = (max: number) => fc.integer({ min: 0, max });
    fc.assert(
      fc.property(
        fc.integer({ min: 1, max: 2_000_000 }),
        cents(1_000_000),
        cents(1_000_000),
        cents(1_000_000),
        fc.constantFrom<USDrawdownYearInput["draw_source"]>("traditional", "roth", "taxable", "cash"),
        fc.boolean(),
        (amount, other, conversion, draw, draw_source, first_year) => {
          const required = minimum({
            amount: fromCents(amount),
            other_withdrawals: fromCents(other),
            roth_conversion: fromCents(conversion),
            first_year,
            due_by: first_year ? "2027-04-01" : "2026-12-31",
          });
          const inputs = { ...EXAMPLE_INPUTS, draw_source, draw_amount: fromCents(draw) };
          const atDraw = requiredMinimumAt(required, inputs);
          // The rule in whole cents, by hand.
          const withdrawn = other + (draw_source === "traditional" ? draw : 0);
          const outstanding = Math.max(amount - withdrawn, 0);
          const shortfall = Math.max(amount - withdrawn - conversion, 0);
          expect(atDraw.withdrawn).toBe(fromCents(withdrawn));
          expect(atDraw.outstanding).toBe(fromCents(outstanding));
          expect(atDraw.shortfall).toBe(fromCents(shortfall));
          expect(Math.abs(atDraw.excise * 100 - (first_year ? 0 : shortfall / 4))).toBeLessThanOrEqual(0.5 + 1e-6);

          // The section's words, and the warning the page shows beside the headline.
          const words = [
            ...describeRequiredMinimum(required, atDraw, inputs),
            ...(atDraw.outstanding > 0 ? [describeShortfall(required, atDraw)] : []),
          ].join(" ");
          expect(/covers? it\./.test(words)).toBe(withdrawn >= amount);
          expect(words.includes("before you convert")).toBe(withdrawn < amount && conversion > 0);
          expect(words.includes("excise tax of")).toBe(shortfall > 0 && !first_year);
          expect(words).not.toContain("$0 short");
        },
      ),
      // A8's $0.40, and A1's conversions of $100,000 and $4,000.
      {
        examples: [
          [1_000_040, 0, 0, 1_000_000, "traditional", false],
          [1_000_000, 0, 10_000_000, 0, "traditional", false],
          [1_000_000, 0, 400_000, 0, "traditional", false],
          [1, 0, 0, 0, "roth", false],
        ],
      },
    );
  });

  it("counts what a conversion takes of the minimum as withdrawn, not as short", () => {
    // A1, the skeptic's figures: a $255,000 IRA and a $10,000 minimum with
    // nothing withdrawn. The first $10,000 out is the minimum, so a $100,000
    // conversion leaves nothing short. The page charged $2,500 of excise.
    const none = { ...EXAMPLE_INPUTS, draw_amount: 0 };
    expect(requiredMinimumAt(minimum({ roth_conversion: 100_000 }), none)).toEqual({
      withdrawn: 0,
      outstanding: 10_000,
      shortfall: 0,
      excise: 0,
    });
    expect(requiredMinimumAt(minimum({ roth_conversion: 4_000 }), none)).toEqual({
      withdrawn: 0,
      outstanding: 10_000,
      shortfall: 6_000,
      excise: 1_500,
    });
  });

  it("counts only a traditional draw from the person's own account", () => {
    const joint: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      filing_status: "married_filing_jointly",
      spouse: { ...NEW_SPOUSE, traditional_balance: 100_000 },
      draw_owner: "spouse",
      draw_amount: 4_000,
    };
    expect(requiredMinimumAt(minimum(), joint).withdrawn).toBe(0);
    expect(requiredMinimumAt(minimum({ person: "spouse" }), joint).withdrawn).toBe(4_000);
  });
});

describe("inputsFrom", () => {
  const formArb = fc.record({
    filing_status: fc.constantFrom("single", "married_filing_jointly"),
    draw_source: fc.constantFrom("traditional", "roth", "taxable", "cash"),
    draw_owner: fc.constantFrom("you", "spouse"),
    draw_amount: fc.integer({ min: 0, max: 2_000_000 }),
    you_traditional: fc.integer({ min: 0, max: 1_000_000 }),
    spouse_roth: fc.integer({ min: 0, max: 1_000_000 }),
    cash: fc.integer({ min: 0, max: 100_000 }),
  });

  it("never draws more than the source holds and carries a spouse only when filing jointly", () => {
    fc.assert(
      fc.property(formArb, (picked) => {
        const inputs = inputsFrom({
          ...EXAMPLE_FORM,
          filing_status: picked.filing_status as USDrawdownYearInput["filing_status"],
          draw_source: picked.draw_source as USDrawdownYearInput["draw_source"],
          draw_owner: picked.draw_owner as USDrawdownYearInput["draw_owner"],
          draw_amount: picked.draw_amount,
          you: { ...EXAMPLE_FORM.you, traditional_balance: picked.you_traditional },
          spouse: { ...NEW_SPOUSE, roth_balance: picked.spouse_roth },
          cash_savings: picked.cash,
        });
        const joint = inputs.filing_status === "married_filing_jointly";
        expect(inputs.draw_amount).toBeLessThanOrEqual(sourceBalance(inputs));
        expect(inputs.spouse === null).toBe(!joint);
        if (inputs.draw_owner === "spouse") {
          expect(joint).toBe(true);
          expect(["traditional", "roth"]).toContain(inputs.draw_source);
        }
      }),
    );
  });

  it("keeps a spouse's figures in the form through a switch to single and back", () => {
    const spouse = { ...NEW_SPOUSE, social_security: 18_000 };
    const form = { ...EXAMPLE_FORM, filing_status: "single" as const, spouse };
    expect(inputsFrom(form).spouse).toBeNull();
    expect(inputsFrom({ ...form, filing_status: "married_filing_jointly" }).spouse).toEqual(spouse);
  });
});

describe("withDrawInBounds", () => {
  it("stops the draw at the balance", () => {
    expect(withDrawInBounds({ ...EXAMPLE_INPUTS, draw_amount: 400_000 }).draw_amount).toBe(250_000);
    expect(withDrawInBounds(EXAMPLE_INPUTS)).toBe(EXAMPLE_INPUTS);
  });

  it("leaves room for the owner's other traditional withdrawals and Roth conversion, as the API does", () => {
    // $50,000 less $20,000 of other withdrawals and a $20,000 conversion
    // leaves $10,000 to draw (models_us_drawdown.source_balance).
    const inputs: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      you: {
        ...EXAMPLE_INPUTS.you,
        traditional_balance: 50_000,
        other_traditional_withdrawals: 20_000,
        roth_conversion: 20_000,
        roth_balance: 30_000,
      },
      draw_amount: 50_000,
    };
    expect(sourceBalance(inputs)).toBe(10_000);
    expect(withDrawInBounds(inputs).draw_amount).toBe(10_000);
    expect(describeAccountLeft({ ...inputs, draw_amount: 5_000 })).toBe(
      "$5,000 stays in your traditional IRAs and 401(k)s after your draw, other withdrawals and Roth conversions, before any growth.",
    );
  });

  it("puts a conversion in the Roth IRA the draw can come from, as the API does", () => {
    // A7, on the skeptic's figures: a $50,000 Roth balance and a $10,000
    // conversion, less a $5,000 draw, leave $55,000. The page and the API both
    // said $45,000. A conversion can come out the year it goes in (26 USC
    // 408A(d)(4)(B)).
    const inputs: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      draw_source: "roth",
      you: { ...EXAMPLE_INPUTS.you, roth_balance: 50_000, roth_conversion: 10_000 },
      draw_amount: 5_000,
    };
    expect(sourceBalance(inputs)).toBe(60_000);
    expect(describeAccountLeft(inputs)).toBe(
      "$55,000 stays in your Roth IRAs after your draw and Roth conversion, before any growth.",
    );
    expect(withDrawInBounds({ ...inputs, draw_amount: 70_000 }).draw_amount).toBe(60_000);
    expect(drawLimitNote(inputs, 70_000)).toBe(
      "You can draw up to $60,000 from your Roth IRAs with your Roth conversion, so we use $60,000.",
    );
    // A spouse's draw names the spouse's own conversion.
    const theirs: USDrawdownYearInput = {
      ...inputs,
      filing_status: "married_filing_jointly",
      draw_owner: "spouse",
      you: EXAMPLE_INPUTS.you,
      spouse: { ...NEW_SPOUSE, roth_balance: 50_000, roth_conversion: 10_000 },
    };
    expect(drawLimitNote(theirs, 70_000)).toBe(
      "You can draw up to $60,000 from your spouse’s Roth IRAs with their Roth conversion, so we use $60,000.",
    );
    // A spouse's conversion goes to the spouse's Roth IRA.
    const spouse = { ...NEW_SPOUSE, traditional_balance: 9_000, roth_conversion: 9_000 };
    expect(sourceBalance({ ...inputs, filing_status: "married_filing_jointly", spouse })).toBe(60_000);
  });

  it("names every account the balance covers, not the one the draw comes from", () => {
    // A7: the form asks for one balance across traditional IRAs and workplace
    // plans, and the page said all of it stayed "in your traditional IRA".
    const you = {
      ...EXAMPLE_INPUTS.you,
      traditional_balance: 200_000,
      other_traditional_withdrawals: 10_000,
      other_withdrawals_account: "workplace_plan" as const,
    };
    expect(describeAccountLeft({ ...EXAMPLE_INPUTS, you })).toBe(
      "$160,000 stays in your traditional IRAs and 401(k)s after your draw, other withdrawals and Roth conversions, before any growth.",
    );
    expect(describeAccountLeft({ ...EXAMPLE_INPUTS, draw_source: "cash", cash_savings: 40_000 })).toBe(
      "$10,000 stays in your cash savings after your draw, before any growth.",
    );
    expect(drawLimitNote(EXAMPLE_INPUTS, 400_000)).toBe(
      "You can draw up to $250,000 from your traditional IRAs and 401(k)s, so we use $250,000.",
    );
  });

  it("matches the API's source balance for any traditional figures, in whole cents", () => {
    // indep-24 #5: in floats, 1,000.30 - 100.10 is 900.1999999999999, which
    // the API refused as a draw, as it did 900.20. The page and the API
    // (models_us_drawdown.source_balance) now both take what is left in whole
    // cents, the float nearest that decimal, so the clamped draw is one the
    // API accepts (api/tests/test_drawdown_us.py,
    // test_whole_cent_amounts_fit_the_traditional_balance).
    const cents = fc.integer({ min: 0, max: 10_000_000_000 });
    fc.assert(
      fc.property(cents, cents, cents, (balance, other, conversion) => {
        const inputs: USDrawdownYearInput = {
          ...EXAMPLE_INPUTS,
          you: {
            ...EXAMPLE_INPUTS.you,
            traditional_balance: fromCents(balance),
            other_traditional_withdrawals: fromCents(other),
            roth_conversion: fromCents(conversion),
          },
          draw_amount: 100_000_000,
        };
        const left = fromCents(Math.max(balance - other - conversion, 0));
        expect(sourceBalance(inputs)).toBe(left);
        expect(withDrawInBounds(inputs).draw_amount).toBe(left);
      }),
      {
        examples: [
          [100_030, 10_010, 0],
          [1_000_030, 1_000_010, 20],
          [1_978_348, 1_039_002, 797_926],
        ],
      },
    );
  });

  it("clamps the reviewer's draw to the $900.20 left", () => {
    const inputs: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      you: { ...EXAMPLE_INPUTS.you, traditional_balance: 1_000.3, other_traditional_withdrawals: 100.1 },
      draw_amount: 1_000,
    };
    expect(sourceBalance(inputs)).toBe(900.2);
    expect(withDrawInBounds(inputs).draw_amount).toBe(900.2);
    expect(describeAccountLeft({ ...inputs, draw_amount: 900.2 })).toBe(
      "$0 stays in your traditional IRAs and 401(k)s after your draw, other withdrawals and Roth conversions, before any growth.",
    );
  });

  it.each([[0.3, 0], [0.7, 0.4]])("allows a cent-exact remaining draw from $%s", (balance, draw) => {
    const inputs = {
      ...EXAMPLE_INPUTS,
      you: {
        ...EXAMPLE_INPUTS.you,
        traditional_balance: balance,
        other_traditional_withdrawals: 0.1,
        roth_conversion: 0.2,
      },
      draw_amount: draw,
    };
    expect(inputProblem(inputs)).toBeNull();
    expect(sourceBalance(inputs)).toBe(draw);
    expect(withDrawInBounds(inputs)).toBe(inputs);
  });
});

/** The float a whole number of cents arrives as: the double nearest its decimal. */
function fromCents(count: number): number {
  return Number(`${Math.trunc(count / 100)}.${String(count % 100).padStart(2, "0")}`);
}

describe("chartTop", () => {
  it("contains the chosen draw, up to the top of the sweep", () => {
    const amount = fc.integer({ min: 0, max: 5_000_000 });
    fc.assert(
      fc.property(amount, amount, amount, (sweepTop, balance, rawDraw) => {
        const draw = Math.min(rawDraw, balance, sweepTop);
        const top = chartTop(sweepTop, balance, draw);
        expect(top).toBeLessThanOrEqual(sweepTop);
        expect(top).toBeGreaterThanOrEqual(draw);
      }),
    );
  });
});

type Recorded = {
  inputs: USDrawdownYearInput;
  envelope: {
    outputs: { us_drawdown_year_result: USDrawdownYearResult };
    caveats: string[];
  };
  probes: USDrawdownOutcome[];
};

const runs = Object.entries(recorded) as unknown as [string, Recorded][];
const resultOf = (name: keyof typeof recorded) =>
  (recorded[name] as unknown as Recorded).envelope.outputs.us_drawdown_year_result;

/**
 * The API works out a range's rates from the engine's own figures; the page
 * reads them off the sweep, which holds each amount to the cent. Across a
 * range the dollars moved can then differ by a cent for each rounded amount:
 * one for money to spend, benefits and taxable Social Security, three for tax.
 */
function expectSameDollars(read: USDrawdownSlice, api: USDrawdownSlice) {
  expect(read.draw_from).toBe(api.draw_from);
  expect(read.draw_to).toBe(api.draw_to);
  const width = api.draw_to - api.draw_from;
  const off = (key: "kept" | "to_tax" | "to_benefits" | "social_security_taxed") =>
    Math.abs(read[key] - api[key]) * width;
  expect(off("kept")).toBeLessThanOrEqual(0.010_001);
  expect(off("to_tax")).toBeLessThanOrEqual(0.030_001);
  expect(off("to_benefits")).toBeLessThanOrEqual(0.010_001);
  expect(off("social_security_taxed")).toBeLessThanOrEqual(0.010_001);
}

type SweepAndBands = Pick<USDrawdownYearResult, "sweep" | "bands">;

/**
 * How far a straight line across the gap below row `above` misses at `draw`,
 * when a rate changes inside that gap.
 *
 * A band's edge is the evaluated draw nearest its change of rate, so the change
 * can fall in the gap beside the edge. The amount then follows the line of the
 * rows before the gap until it meets the line of the rows after it. A jump next
 * to the gap leaves no such line on its side, so it gives no extra room.
 */
function bendAt(
  sweep: USDrawdownOutcome[],
  bands: SweepAndBands["bands"],
  above: number,
  draw: number,
  value: (row: USDrawdownOutcome) => number,
): number {
  const [previous, a, b, next] = [above - 2, above - 1, above, above + 1].map((i) => sweep[i]);
  if (!previous || !next) return 0;
  if (!bands.some((band) => band.draw_to === a.draw || band.draw_from === b.draw)) return 0;
  const jumps = (from: USDrawdownOutcome, to: USDrawdownOutcome) =>
    bands.some((band) => band.jump && band.draw_from <= from.draw && to.draw <= band.draw_to);
  if (jumps(previous, a) || jumps(b, next)) return 0;
  const rate = (from: USDrawdownOutcome, to: USDrawdownOutcome) =>
    (value(to) - value(from)) / (to.draw - from.draw);
  const [before, across, after] = [rate(previous, a), rate(a, b), rate(b, next)];
  // The two lines meet inside the gap only if its own rate is between theirs.
  if ((across - before) * (after - across) <= 0) return 0;
  const missBefore = Math.abs(across - before) * (draw - a.draw);
  const missAfter = Math.abs(after - across) * (b.draw - draw);
  return Math.min(missBefore, missAfter);
}

/** The amount at a draw on the line through two rows. */
function lineAt(
  x: USDrawdownOutcome,
  y: USDrawdownOutcome,
  draw: number,
  key: "money_to_spend" | "benefits",
): number {
  return x[key] + ((draw - x.draw) / (y.draw - x.draw)) * (y[key] - x[key]);
}

/** The page's figures at a draw between two rows are the engine's there. */
function expectEngineFigures({ sweep, bands }: SweepAndBands, probe: USDrawdownOutcome) {
  const above = sweep.findIndex((row) => row.draw > probe.draw);
  const [a, b] = [sweep[above - 1], sweep[above]];
  expect(a.draw).toBeLessThan(probe.draw);
  const page = outcomeAt(sweep, probe.draw, bands);
  expect(page.draw).toBe(probe.draw);
  const jump = bands.some(
    (band) => band.jump && band.draw_from <= a.draw && b.draw <= band.draw_to,
  );
  if (jump) {
    // Each side's line: the jump's row and the row beyond it.
    const before = (draw: number, key: "money_to_spend" | "benefits") =>
      lineAt(sweep[above - 2], a, draw, key);
    const after = (draw: number, key: "money_to_spend" | "benefits") =>
      lineAt(b, sweep[above + 1], draw, key);
    const nearer = probe.draw - a.draw <= b.draw - probe.draw ? before : after;
    for (const key of ["money_to_spend", "benefits"] as const) {
      expect(page[key]).toBeCloseTo(nearer(probe.draw, key), 6);
      const offSide = Math.min(
        Math.abs(probe[key] - before(probe.draw, key)),
        Math.abs(probe[key] - after(probe.draw, key)),
      );
      expect(offSide).toBeLessThanOrEqual(0.025);
    }
    return;
  }
  const off = (key: keyof USDrawdownOutcome) =>
    Math.abs((page[key] as number) - (probe[key] as number));
  const halfStep = (from: number, to: number) => Math.abs(to - from) / 2;
  const bend = (value: (row: USDrawdownOutcome) => number) =>
    bendAt(sweep, bands, above, probe.draw, value);
  // SNAP and use tax move in steps that are too small to be jumps. A step can
  // fall anywhere between two rows. The probes sit mid-gap, so these amounts,
  // and the money to spend that they feed, may miss by half of the move there.
  const benefitsStep = halfStep(a.benefits, b.benefits);
  const otherStep = halfStep(a.other_taxes, b.other_taxes);
  for (const key of [
    "taxable_draw",
    "federal_income_tax",
    "state_income_tax",
    "taxable_social_security",
    "medicare_income",
    "later_medicare_surcharge",
  ] as const) {
    expect(off(key), key).toBeLessThanOrEqual(0.025 + bend((row) => row[key]));
  }
  expect(off("other_taxes")).toBeLessThanOrEqual(0.025 + otherStep);
  expect(off("benefits")).toBeLessThanOrEqual(0.025 + benefitsStep);
  for (const [program, amount] of Object.entries(probe.benefits_by_program)) {
    const step = halfStep(a.benefits_by_program[program] ?? 0, b.benefits_by_program[program] ?? 0);
    expect(Math.abs((page.benefits_by_program[program] ?? 0) - amount), program).toBeLessThanOrEqual(
      0.025 + step,
    );
  }
  expect(off("money_to_spend")).toBeLessThanOrEqual(
    0.025 +
      benefitsStep +
      otherStep +
      bend((row) => row.federal_income_tax + row.state_income_tax),
  );
}

describe("recorded real-engine runs", () => {
  it("opens on the figures in the fixture's example", () => {
    expect(recorded.example.inputs).toEqual(EXAMPLE_INPUTS);
  });

  it.each(runs)("%s: the sweep keeps the accounting", (_name, { inputs, envelope }) => {
    const { sweep } = envelope.outputs.us_drawdown_year_result;
    const income = cashIncome(inputs);
    for (const row of sweep) {
      expect(
        Math.abs(row.money_to_spend - (income + row.draw + row.benefits - taxesOf(row))),
      ).toBeLessThanOrEqual(0.02);
      const programs = Object.values(row.benefits_by_program).reduce((a, b) => a + b, 0);
      expect(Math.abs(programs - row.benefits)).toBeLessThanOrEqual(1);
    }
  });

  it.each(runs)("%s: the page reads what the API computed", (_name, { inputs, envelope }) => {
    const result = envelope.outputs.us_drawdown_year_result;
    const chosen = result.at_chosen_draw;
    expect(outcomeAt(result.sweep, chosen.draw)).toEqual(chosen);
    expect(outcomeAt(result.sweep, 0)).toEqual(result.with_no_draw);

    const next = result.next_1000!;
    expectSameDollars(sliceBetween(result.sweep, next.draw_from, next.draw_to)!, next);

    expect(coverageAt(result.coverage_with_no_draw, result.markers, chosen.draw)).toEqual(
      result.coverage_at_chosen_draw,
    );

    for (const required of result.required_minimums) {
      const atDraw = requiredMinimumAt(required, inputs);
      expect(atDraw.withdrawn).toBeCloseTo(required.withdrawn, 2);
      expect(atDraw.shortfall).toBeCloseTo(required.shortfall, 2);
      expect(atDraw.excise).toBeCloseTo(required.excise_tax_on_shortfall, 2);
    }
  });

  it.each(runs)("%s: between rows, the page's figures are the engine's", (_name, { envelope, probes }) => {
    expect(probes.length).toBeGreaterThan(0);
    for (const probe of probes) {
      expectEngineFigures(envelope.outputs.us_drawdown_year_result, probe);
    }
  });

  it.each([
    // Probe either side of SNAP's last drop. CSFP now ends without a cash step.
    ["just past a drop in benefits", "low_income", 19921.88],
    ["just before a drop in benefits", "low_income", 19917.71],
    ["just before a change of rate", "example", 12994.79],
    ["just past a change of rate", "example", 40686.13],
    ["in the gap where the rate changes", "example", 40706.96],
  ] as const)("a $1 error %s fails", (_where, name, draw) => {
    const run = recorded[name] as unknown as Recorded;
    const result = run.envelope.outputs.us_drawdown_year_result;
    const probe = run.probes.find((row) => row.draw === draw)!;
    expectEngineFigures(result, probe);
    for (const key of [
      "money_to_spend",
      "taxable_draw",
      "federal_income_tax",
      "state_income_tax",
      "other_taxes",
      "benefits",
      "taxable_social_security",
      "medicare_income",
      "later_medicare_surcharge",
    ] as const) {
      for (const error of [1, -1]) {
        const wrong = { ...probe, [key]: probe[key] + error };
        expect(() => expectEngineFigures(result, wrong), `${key} ${error}`).toThrow();
      }
    }
  });

  it.each(runs)("%s: bands agree with the sweep", (_name, { envelope }) => {
    const { sweep, bands } = envelope.outputs.us_drawdown_year_result;
    for (const band of bands)
      expectSameDollars(sliceBetween(sweep, band.draw_from, band.draw_to)!, band);
    bands.slice(1).forEach((band, index) => {
      expect(band.draw_from).toBe(bands[index].draw_to);
    });
  });

  it("the example's ladder shows SNAP's two steps and its end", () => {
    const { bands, sweep } = resultOf("example");
    const steps = ladderRows(bands).filter((row) => row.step);
    expect(
      steps.map((row) =>
        describeStep(outcomeAt(sweep, row.draw_from), outcomeAt(sweep, row.draw_to)),
      ),
    ).toEqual(["SNAP falls by $216 all at once.", "SNAP ends, taking $75 all at once."]);
  });

  it("the low-income household loses SNAP and CSFP food boxes but keeps its coverage", () => {
    const { bands, sweep, markers } = resultOf("low_income");
    const steps = ladderRows(bands).filter((row) => row.step);
    expect(
      steps.map((row) =>
        describeStep(outcomeAt(sweep, row.draw_from), outcomeAt(sweep, row.draw_to)),
      ),
    ).toEqual([
      "SNAP falls by $216 all at once.",
      "SNAP ends, taking $75 all at once.",
    ]);
    // California waives SNAP's net income test for this household, so SNAP's
    // minimum allotment runs to its gross line: 200% of the poverty guideline
    // in force, $31,300 a year to September and $31,920 from October.
    // SSI's income rules, which the Medicare Savings Programs and Medi-Cal for
    // people 65 and older follow, leave an IRA withdrawal out of income.
    expect(markers.map(markerLabel)).toEqual(["CSFP food box eligibility ends", "SNAP ends"]);
    expect(describeCoverageEnds(markers)).toBe(
      "Eligibility for CSFP food boxes ends at a draw of about $11,942.",
    );
  });
});

function outcome(
  draw: number,
  programs: Record<string, number>,
  federal = 0,
  overrides: Partial<USDrawdownOutcome> = {},
): USDrawdownOutcome {
  const benefits = Object.values(programs).reduce((a, b) => a + b, 0);
  return {
    draw,
    taxable_draw: draw,
    federal_income_tax: federal,
    state_income_tax: 0,
    other_taxes: 0,
    benefits,
    benefits_by_program: programs,
    taxable_social_security: 0,
    medicare_income: draw,
    later_medicare_surcharge: 0,
    money_to_spend: INCOME + draw + benefits - federal,
    ...overrides,
  };
}

describe("wording", () => {
  it("formats dollars", () => {
    expect(dollars(51_473.73)).toBe("$51,474");
    expect(dollars(0.52)).toBe("$0.52");
    expect(dollars(-0.4)).toBe("-$0.40");
    expect(dollars(-0.004)).toBe("$0");
    expect(drawDollars(9_803.92)).toBe("$9,803.92");
    expect(drawDollars(30_000)).toBe("$30,000");
    expect(dollarsAndCents(2_434.8)).toBe("$2,434.80");
    expect(compactDollars(900)).toBe("$900");
    expect(compactDollars(10_000)).toBe("$10k");
    expect(compactDollars(1_500_000)).toBe("$1.5M");
    expect(compactDollars(-5_000)).toBe("−$5k");
    expect(compactDollars(-0.2)).toBe("$0");
  });

  it("names programs, and humanizes one it doesn't know", () => {
    expect(programName("snap").label).toBe("SNAP");
    expect(programName("commodity_supplemental_food_program").plural).toBe(true);
    expect(programName("trump_dividend")).toEqual({
      label: "Trump dividend",
      inline: "trump dividend",
    });
  });

  it("describes where a dollar goes", () => {
    expect(describeDollar(slice(0, 1, 0, 0))).toBe("You keep the whole dollar.");
    expect(describeDollar(slice(0, 1, 0.26, 0, 0.85))).toBe(
      "You keep 74¢ and pay 26¢ in tax. Each dollar also makes 85¢ more of your Social Security taxable.",
    );
    expect(describeDollar(slice(0, 1, 0, 0.45), "SNAP")).toBe("You keep 55¢ and lose 45¢ of SNAP.");
    expect(describeDollar(slice(0, 1, 0.1, 1), "SSI")).toBe(
      "You keep nothing: you pay 10¢ in tax and lose 100¢ of SSI.",
    );
    expect(describeDollar(slice(0, 1, 0.1, -0.1), "SNAP")).toBe(
      "You keep the whole dollar: you pay 10¢ in tax and gain 10¢ of SNAP.",
    );
    expect(describeDollar(slice(0, 1, 0, -0.08))).toBe("You keep $1.08: you gain 8¢ of benefits.");
  });

  it("names the one program that moves across a range, or lists several", () => {
    const from = outcome(0, { snap: 1_000, commodity_supplemental_food_program: 651 });
    expect(
      benefitsMoving(from, outcome(1_000, { snap: 550, commodity_supplemental_food_program: 651 })),
    ).toBe("SNAP");
    expect(
      benefitsMoving(from, outcome(1_000, { snap: 550, commodity_supplemental_food_program: 0 })),
    ).toBe("benefits (SNAP and CSFP food boxes)");
    expect(benefitsMoving(from, from)).toBe("benefits");
  });

  it("describes the next step of draw, program by program", () => {
    const from = outcome(3_000, { snap: 369, commodity_supplemental_food_program: 651 });
    const to = outcome(4_000, { snap: 291, commodity_supplemental_food_program: 651 });
    const next = slice(3_000, 4_000, 0, 0.078);
    expect(describeNextStep(next, from, to)).toBe(
      "Draw another $1,000 and you keep $922: you lose $78 of SNAP.",
    );

    const cliff = outcome(4_000, { snap: 0, commodity_supplemental_food_program: 0 });
    expect(describeNextStep(slice(3_000, 4_000, 0, 1.02), from, cliff)).toBe(
      "Draw another $1,000 and you’d have $20 less to spend: you lose $651 of CSFP food boxes and $369 of SNAP.",
    );
    const mixed = outcome(4_000, { snap: 0, commodity_supplemental_food_program: 700 }, 50);
    expect(describeNextStep(slice(3_000, 4_000, 0.05, 0.32), from, mixed)).toBe(
      "Draw another $1,000 and you keep $630: you pay $50 in tax, lose $369 of SNAP and gain $49 of CSFP food boxes.",
    );
    expect(describeNextStep(slice(0, 1_000), outcome(0, {}), outcome(1_000, {}))).toBe(
      "Draw another $1,000 and you keep all of it.",
    );
    expect(
      describeNextStep(slice(0, 1_000, 0.263, 0, 0.85), outcome(0, {}), outcome(1_000, {}, 263)),
    ).toBe(
      "Draw another $1,000 and you keep $737: you pay $263 in tax. It also makes $850 more of your Social Security taxable.",
    );
  });

  it("describes the last dollars of an account to the cent", () => {
    // U7, on the skeptic's figures: at the top of the example's $250,000 the
    // next $1.01 pays 32% in federal income tax, 3.99% to North Carolina and
    // 0.07% more in other taxes, 36¢ in all.
    const { sweep, bands } = resultOf("example");
    const next = sliceBetween(sweep, 249_998.99, 250_000, bands)!;
    expect(
      describeNextStep(next, outcomeAt(sweep, 249_998.99, bands), outcomeAt(sweep, 250_000, bands)),
    ).toBe("Draw another $1.01 and you keep $0.65: you pay $0.36 in tax.");
  });

  it("describes a jump, and agrees with the plural", () => {
    const before = outcome(7_290, { snap: 291 });
    expect(describeStep(before, outcome(7_300, { snap: 75 }))).toBe(
      "SNAP falls by $216 all at once.",
    );
    expect(
      describeStep(
        outcome(11_940, { commodity_supplemental_food_program: 651 }),
        outcome(11_942, { commodity_supplemental_food_program: 0 }),
      ),
    ).toBe("CSFP food boxes end, taking $651 all at once.");
    // 40 cents left is not the end of a benefit (U4's rule).
    expect(describeStep(before, outcome(7_300, { snap: 0.4 }))).toBe("SNAP falls by $291 all at once.");
    expect(describeStep(outcome(0, {}), outcome(10, {}, 500))).toBe(
      "Your tax rises by $500 all at once.",
    );
  });

  it("writes the headline for each source and for no draw", () => {
    expect(headline("traditional", "you", 30_000, 51_473.73)).toBe(
      "Draw $30,000 from your traditional IRA in 2026 and you’ll have $51,474 to spend.",
    );
    expect(headline("traditional", "spouse", 30_000, 51_473.73, "workplace_plan")).toBe(
      "Draw $30,000 from your spouse’s 401(k) or other workplace plan in 2026 and you’ll have $51,474 to spend.",
    );
    expect(headline("roth", "spouse", 5_000, 30_000)).toBe(
      "Draw $5,000 from your spouse’s Roth IRA in 2026 and you’ll have $30,000 to spend.",
    );
    expect(headline("cash", "you", 0, 24_290)).toBe(
      "Draw nothing in 2026 and you’ll have $24,290 to spend.",
    );
  });

  it("compares a draw with drawing nothing", () => {
    const none = outcome(0, { snap: 291 });
    const chosen = outcome(30_000, { snap: 0 }, 2_525);
    expect(comparedWithNoDraw(chosen, none)).toBe(
      "You’d have $27,184 more to spend than if you drew nothing, after losing $291 of SNAP and paying $2,525 more in tax.",
    );
    expect(comparedWithNoDraw(none, none)).toBeNull();
    expect(comparedWithNoDraw(outcome(1_000, {}), outcome(0, {}))).toBe(
      "You’d have $1,000 more to spend than if you drew nothing.",
    );
  });

  it("lists program changes biggest loss first", () => {
    const changes = programChanges(
      outcome(0, { snap: 300, ssi: 100, tanf: 0 }),
      outcome(1, { snap: 0, ssi: 90, tanf: 50 }),
    );
    expect(changes.map((change) => change.program)).toEqual(["snap", "ssi", "tanf"]);
  });

  it("says where coverage ends and what a draw loses", () => {
    expect(describeCoverageEnds([])).toBeNull();
    expect(
      describeCoverageEnds([
        { kind: "coverage_ends", draw: 12_785.42, program: "medicaid", amount: null },
      ]),
    ).toBe("Medicaid ends at a draw of about $12,785.");
    expect(coverageLost({ medicaid: true, msp: true }, { medicaid: true, msp: false })).toEqual([
      "msp",
    ]);
  });

  // PolicyEngine-US 2.239.25 holds CMS's figures through 2027 and projects
  // 2028's lines.
  const SURCHARGE: USMedicareSurcharge = {
    premium_year: 2028,
    published_year: 2027,
    people_on_medicare: 1,
    lines: [115_001, 144_001, 180_001, 216_001, 511_000],
    at_chosen_draw: 0,
    with_no_draw: 0,
  };
  const PROJECTED =
    "We apply PolicyEngine-US’s projections of Medicare’s 2028 income lines and amounts. Medicare’s own figures can differ.";

  it("explains Medicare premiums below the first line", () => {
    const markers: USDrawdownMarker[] = [
      { kind: "medicare_surcharge_step", draw: 94_601, program: null, amount: 1_273.2 },
    ];
    expect(
      describeMedicare(outcome(30_000, {}, 0, { medicare_income: 41_300 }), SURCHARGE, markers),
    ).toEqual([
      "This draw puts your 2026 income for Medicare at $41,300: adjusted gross income plus tax-exempt interest.",
      "Your 2028 premiums rise once it reaches $115,001, which a draw of about $94,601 would do, adding $1,273 a year.",
      PROJECTED,
    ]);
  });

  it("explains Medicare premiums above a line, for a couple", () => {
    const couple = { ...SURCHARGE, people_on_medicare: 2, lines: [230_001, 290_001] };
    const row = outcome(165_000, {}, 0, {
      medicare_income: 240_250,
      later_medicare_surcharge: 2_546.4,
    });
    // The recorded couple's steps.
    const steps: USDrawdownMarker[] = [
      { kind: "medicare_surcharge_step", draw: 154_751, program: null, amount: 2_546.4 },
      { kind: "medicare_surcharge_step", draw: 214_751, program: null, amount: 3_852 },
    ];
    expect(describeMedicare(row, couple, steps)).toEqual([
      "This draw puts your 2026 income for Medicare at $240,250: adjusted gross income plus tax-exempt interest.",
      "That reaches the $230,001 income line, so your 2028 Part B and Part D premiums rise by $2,546 for the year between the two of you.",
      "Your 2028 premiums rise again once it reaches $290,001, which a draw of about $214,751 would do, adding $3,852 a year.",
      PROJECTED,
    ]);
  });

  it("gives the surcharge for the tier a draw sits in, never a point between two", () => {
    // A5: between the example's rows at $94,000 and $94,601 the page read a
    // surcharge off a straight line. At $94,600 income is $1 under the first
    // line and nothing is due; at $123,600, $1 under the second, the first
    // step's $1,272 is.
    const { sweep, bands, markers, medicare_surcharge } = resultOf("example");
    const at = (draw: number) => medicareSurchargeAt(medicare_surcharge.with_no_draw, markers, draw);
    expect(at(94_600)).toBe(0);
    expect(at(94_601)).toBe(1_272);
    expect(at(123_600)).toBe(1_272);
    expect(describeMedicare(outcomeAt(sweep, 123_600, bands), medicare_surcharge, markers)).toContain(
      "That reaches the $115,001 income line, so your 2028 Part B and Part D premiums rise by $1,272 for the year.",
    );
  });

  it.each(runs)("%s: gives the API's own surcharge at its rows, and one of them everywhere", (_name, run) => {
    const { sweep, markers, medicare_surcharge } = run.envelope.outputs.us_drawdown_year_result;
    const at = (draw: number) => medicareSurchargeAt(medicare_surcharge.with_no_draw, markers, draw);
    for (const row of sweep) expect(at(row.draw)).toBeCloseTo(row.later_medicare_surcharge, 6);
    const tiers = new Set(sweep.map((row) => row.later_medicare_surcharge.toFixed(2)));
    const top = Math.round(sweep[sweep.length - 1].draw * 100);
    fc.assert(
      fc.property(fc.integer({ min: 0, max: top }), (cents) => {
        expect(tiers.has(at(cents / 100).toFixed(2))).toBe(true);
      }),
    );
  });

  it("names Medicare’s own figures once PolicyEngine-US holds the premium year’s", () => {
    const published = { ...SURCHARGE, published_year: 2028 };
    const row = outcome(30_000, {}, 0, { medicare_income: 41_300 });
    expect(describeMedicare(row, published, []).at(-1)).toBe(
      "We apply Medicare’s 2028 income lines and amounts.",
    );
  });

  it("calls the figures projections when an older API sends no published_year", () => {
    // Only an API from an earlier commit of this calculator's pull request
    // leaves the field out (it sent rates_year); no released API does.
    const older = { ...SURCHARGE, published_year: undefined };
    const row = outcome(30_000, {}, 0, { medicare_income: 41_300 });
    expect(describeMedicare(row, older, []).at(-1)).toBe(PROJECTED);
  });

  it("explains a required minimum the draw covers and one it misses", () => {
    const covered = minimum({ amount: 9_803.92, balance: 250_000, divisor: 25.5, age: 74 });
    expect(
      describeRequiredMinimum(covered, requiredMinimumAt(covered, EXAMPLE_INPUTS), EXAMPLE_INPUTS),
    ).toEqual([
      "We estimate that you must take at least $9,803.92 from traditional IRAs in 2026, on top of any 2025 minimum you put off. We divide your $250,000 balance at the end of 2025 by 25.5, the IRS Uniform Lifetime Table’s factor for age 74, as if that whole balance sat in traditional IRAs.",
      "This draw covers it, if you didn’t put off any of your 2025 minimum.",
    ]);
    const roth = { ...EXAMPLE_INPUTS, draw_source: "roth" as const };
    expect(describeRequiredMinimum(covered, requiredMinimumAt(covered, roth), roth)[1]).toBe(
      "Taking nothing from traditional IRAs falls $9,803.92 short, so you’d owe an excise tax of $2,450.98 (25% of the shortfall).",
    );
    const spouse = minimum({ person: "spouse", other_withdrawals: 12_000 });
    expect(
      describeRequiredMinimum(spouse, requiredMinimumAt(spouse, EXAMPLE_INPUTS), EXAMPLE_INPUTS),
    ).toEqual([
      "We estimate that your spouse must take at least $10,000 from traditional IRAs in 2026. We divide their $246,000 balance at the end of 2025 by 24.6, the IRS Uniform Lifetime Table’s factor for age 75, as if that whole balance sat in traditional IRAs.",
      "Their other withdrawals cover it.",
    ]);
    const spouseShort = minimum({ person: "spouse", other_withdrawals: 2_000 });
    expect(
      describeRequiredMinimum(
        spouseShort,
        requiredMinimumAt(spouseShort, EXAMPLE_INPUTS),
        EXAMPLE_INPUTS,
      )[1],
    ).toBe(
      "Withdrawals of $2,000 fall $8,000 short, so your spouse would owe an excise tax of $2,000 (25% of the shortfall).",
    );
  });

  it("gives a first required minimum until April 1, 2027, with no excise tax", () => {
    // Born 1953: 73 in 2026, the first year a minimum is due (26 USC
    // 401(a)(9)(C); 26 CFR 54.4974-1(f)).
    const first = minimum({
      age: 73,
      divisor: 26.5,
      balance: 265_000,
      first_year: true,
      due_by: "2027-04-01",
      excise_tax_on_shortfall: 0,
    });
    const atDraw = requiredMinimumAt(first, { ...EXAMPLE_INPUTS, draw_amount: 2_000 });
    expect(atDraw).toEqual({ withdrawn: 2_000, outstanding: 8_000, shortfall: 8_000, excise: 0 });
    const words = describeRequiredMinimum(first, atDraw, { ...EXAMPLE_INPUTS, draw_amount: 2_000 });
    expect(words[0]).toBe(
      "We estimate that you must take at least $10,000 from traditional IRAs for 2026, by April 1, 2027. We divide your $265,000 balance at the end of 2025 by 26.5, the IRS Uniform Lifetime Table’s factor for age 73, as if that whole balance sat in traditional IRAs.",
    );
    expect(words[1]).toBe(
      "Withdrawals of $2,000 fall $8,000 short. It’s your first required minimum, so you can take the rest by April 1, 2027 and owe no excise tax. We count only what you take in 2026.",
    );
    expect(describeShortfall(first, atDraw)).toBe(
      "You’d fall $8,000 short of your first required minimum. You can take the rest by April 1, 2027 and owe no excise tax.",
    );
    expect(describeShortfall({ ...first, person: "spouse" }, atDraw)).toBe(
      "Your spouse would fall $8,000 short of their first required minimum. They can take the rest by April 1, 2027 and owe no excise tax.",
    );
  });

  it("warns of a shortfall in the words of whoever owns the account", () => {
    const short = { withdrawn: 0, outstanding: 9_803.92, shortfall: 9_803.92, excise: 2_450.98 };
    expect(describeShortfall(minimum(), short)).toBe(
      "You’d fall $9,803.92 short of your required minimum and owe an excise tax of $2,450.98, which we leave out of money to spend.",
    );
    expect(describeShortfall(minimum({ person: "spouse" }), short)).toBe(
      "Your spouse would fall $9,803.92 short of their required minimum and owe an excise tax of $2,450.98, which we leave out of money to spend.",
    );
  });

  it("names a shortfall of cents, and its excise tax", () => {
    // A8: $10,000 withdrawn against a minimum of $10,000.40 read "covers it".
    const required = minimum({ amount: 10_000.4 });
    const inputs = { ...EXAMPLE_INPUTS, draw_amount: 10_000 };
    const atDraw = requiredMinimumAt(required, inputs);
    expect(describeShortfall(required, atDraw)).toBe(
      "You’d fall $0.40 short of your required minimum and owe an excise tax of $0.10, which we leave out of money to spend.",
    );
    expect(describeRequiredMinimum(required, atDraw, inputs)[1]).toBe(
      "Withdrawals of $10,000 fall $0.40 short, so you’d owe an excise tax of $0.10 (25% of the shortfall).",
    );
  });

  it("asks for the minimum before a conversion, which can't include it", () => {
    // A1: money that is the year's minimum "is not eligible" to convert (26
    // CFR 1.408A-4 Q&A-6), so the warning says what to do first.
    const none = { ...EXAMPLE_INPUTS, draw_amount: 0 };
    const words = (overrides: Partial<USRequiredMinimum>) => {
      const required = minimum(overrides);
      return describeShortfall(required, requiredMinimumAt(required, none));
    };
    const first =
      "Withdraw $10,000 more from your traditional IRAs before you convert. The first money out each year counts as your required minimum, and a minimum can’t go into a Roth IRA.";
    expect(words({ roth_conversion: 100_000 })).toBe(first);
    expect(words({ roth_conversion: 4_000 })).toBe(
      `${first} Even counting the conversion, you’d fall $6,000 short of your required minimum and owe an excise tax of $1,500, which we leave out of money to spend.`,
    );
    expect(words({ roth_conversion: 4_000, first_year: true, due_by: "2027-04-01" })).toBe(
      `${first} Even counting the conversion, you’d fall $6,000 short of your first required minimum. You can wait until April 1, 2027 to take it only if you don’t convert in 2026.`,
    );
    expect(
      words({ person: "spouse", roth_conversion: 4_000, first_year: true, due_by: "2027-04-01" }),
    ).toMatch(/They can wait until April 1, 2027 to take it only if they don’t convert in 2026\.$/);
    expect(words({ person: "spouse", roth_conversion: 4_000, other_withdrawals: 3_000 })).toBe(
      "Withdraw $7,000 more from your spouse’s traditional IRAs before they convert. The first money out each year counts as their required minimum, and a minimum can’t go into a Roth IRA. Even counting the conversion, your spouse would fall $3,000 short of their required minimum and owe an excise tax of $750, which we leave out of money to spend.",
    );
    // The section below the ladder leaves the reason to the warning.
    const section = (overrides: Partial<USRequiredMinimum>) => {
      const required = minimum(overrides);
      return describeRequiredMinimum(required, requiredMinimumAt(required, none), none)[1];
    };
    expect(section({ roth_conversion: 100_000 })).toBe("Take the minimum before you convert.");
    expect(section({ roth_conversion: 4_000, other_withdrawals: 3_000 })).toBe(
      "Withdrawals of $3,000 leave $7,000 of the minimum to take before you convert.",
    );
    expect(section({ person: "spouse", roth_conversion: 4_000 })).toBe(
      "They need to take the minimum before they convert.",
    );
  });

  it("labels the chart's markers", () => {
    expect(markerLabel({ kind: "benefit_ends", draw: 1, program: "snap", amount: null })).toBe(
      "SNAP ends",
    );
    expect(markerLabel({ kind: "coverage_ends", draw: 1, program: "msp", amount: null })).toBe(
      "Medicare Savings Program ends",
    );
    expect(
      markerLabel({ kind: "medicare_surcharge_step", draw: 1, program: null, amount: 1_148.4 }),
    ).toBe("2028 Medicare premiums up $1,148");
    expect(
      markerLabel({ kind: "required_minimum_reached", draw: 1, program: null, amount: 9_804 }),
    ).toBe("Covers the required minimum");
  });

  it("names the ladder's ranges, a jump by the range the API places it in", () => {
    const rows = ladderRows([
      slice(0, 7_291.67),
      slice(7_291.67, 7_302.08, 0, 20.75, 0, true),
      slice(7_302.08, 9_000),
    ]);
    expect(rows.map((_row, index) => ladderRange(rows, index))).toEqual([
      "Up to $7,291.67",
      "Between $7,291.67 and $7,302.08",
      "$7,302.08 to $9,000",
    ]);
  });

  it("asks for a balance when the source holds nothing", () => {
    const joint: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      filing_status: "married_filing_jointly",
      spouse: NEW_SPOUSE,
      draw_source: "roth",
      draw_owner: "spouse",
      draw_amount: 0,
    };
    expect(emptySourceMessage(joint)).toBe(
      "Enter how much your spouse has in their Roth IRAs to see what you’d keep.",
    );
    expect(emptySourceMessage({ ...joint, draw_source: "traditional", draw_owner: "you" })).toBe(
      "Enter how much you have in your traditional IRAs and 401(k)s to see what you’d keep.",
    );
    expect(emptySourceMessage({ ...joint, draw_source: "cash", draw_owner: "you" })).toBe(
      "Enter how much you have in your cash savings to see what you’d keep.",
    );
  });

  it("says when other withdrawals take the whole traditional balance", () => {
    const spent: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      you: { ...EXAMPLE_INPUTS.you, other_traditional_withdrawals: 200_000, roth_conversion: 50_000 },
      draw_amount: 0,
    };
    expect(sourceBalance(spent)).toBe(0);
    expect(emptySourceMessage(spent)).toBe(
      "The other withdrawals and Roth conversions you entered take all of your traditional balance, so nothing is left to draw.",
    );
  });
});

describe("isExamplePerson", () => {
  it("treats choices about the draw as still the example", () => {
    expect(isExamplePerson(EXAMPLE_INPUTS)).toBe(true);
    expect(
      isExamplePerson({
        ...EXAMPLE_INPUTS,
        draw_source: "cash",
        draw_amount: 1_000,
        taxable_gain_share: 0.9,
      }),
    ).toBe(true);
  });

  it("stops once a figure about the person changes, whatever the key order", () => {
    expect(isExamplePerson({ ...EXAMPLE_INPUTS, state: "TX" })).toBe(false);
    expect(
      isExamplePerson({
        ...EXAMPLE_INPUTS,
        you: { ...EXAMPLE_INPUTS.you, social_security: 25_000 },
      }),
    ).toBe(false);
    const reordered = Object.fromEntries(Object.entries(EXAMPLE_INPUTS).reverse());
    expect(isExamplePerson(reordered as unknown as USDrawdownYearInput)).toBe(true);
  });
});

describe("inputProblem", () => {
  it("accepts the example", () => {
    expect(inputProblem(EXAMPLE_INPUTS)).toBeNull();
  });

  it("asks for a birth year that makes someone 65 to 120 by the end of 2026", () => {
    expect(
      inputProblem({ ...EXAMPLE_INPUTS, you: { ...EXAMPLE_INPUTS.you, birth_year: 1962 } }),
    ).toBe(
      "Enter your birth year, from 1906 to 1961. We cover people 65 or older by the end of 2026.",
    );
    expect(
      inputProblem({ ...EXAMPLE_INPUTS, you: { ...EXAMPLE_INPUTS.you, birth_year: 19 } }),
    ).not.toBeNull();
    expect(
      inputProblem({
        ...EXAMPLE_INPUTS,
        filing_status: "married_filing_jointly",
        spouse: { ...NEW_SPOUSE, birth_year: 1970 },
      }),
    ).toBe(
      "Enter your spouse’s birth year, from 1906 to 1961. We cover people 65 or older by the end of 2026.",
    );
    expect(
      inputProblem({ ...EXAMPLE_INPUTS, you: { ...EXAMPLE_INPUTS.you, birth_year: 1961 } }),
    ).toBeNull();
  });

  it("accepts the API's limits on amounts", () => {
    expect(inputProblem({ ...EXAMPLE_INPUTS, cash_savings: 100_000_001 })).toBe(
      "Enter amounts up to $100 million.",
    );
    expect(inputProblem({ ...EXAMPLE_INPUTS, cash_savings: 100_000_000 })).toBeNull();
  });

  // Pension, sale, share of it that is gain, and whether the year is refused.
  const HALF_CENT_GAINS = [
    [24_999_999.6, 13.5, 0.03, false], // 0.405 prints as 0.40499999999999997
    [24_999_999, 2.01, 0.5, true], // 1.005 rounds up to 1.01
    [24_999_999, 1.99, 0.5, false], // 0.995 rounds up to 1.00
    [25_000_000, 0.02, 0.2, false], // 0.004 rounds down to nothing
  ] as const;

  it("caps the year's income with the draw at $25 million, as the API does", () => {
    const tooMuch =
      "We can’t work out a year with more than $25 million of income, counting withdrawals, Roth conversions and the draw. Enter less.";
    const base: USDrawdownYearInput = {
      ...EXAMPLE_INPUTS,
      you: { ...NEW_SPOUSE, traditional_balance: 100_000_000, roth_balance: 100_000_000 },
      taxable_interest: 0,
      tax_exempt_interest: 0,
      dividends: 0,
      taxable_balance: 100_000_000,
      cash_savings: 100_000_000,
      taxable_gain_share: 0.5,
      draw_amount: 0,
    };
    const problem = (changes: Partial<USDrawdownYearInput>) => inputProblem({ ...base, ...changes });
    for (const draw_source of ["traditional", "roth"] as const) {
      expect(problem({ draw_source, draw_amount: 25_000_000 })).toBeNull();
      expect(problem({ draw_source, draw_amount: 25_000_000.01 })).toBe(tooMuch);
    }
    // A sale counts its gain, and a cash draw counts nothing.
    expect(problem({ draw_source: "taxable", draw_amount: 50_000_000 })).toBeNull();
    expect(problem({ draw_source: "taxable", draw_amount: 50_000_000.02 })).toBe(tooMuch);
    expect(problem({ draw_source: "cash", draw_amount: 100_000_000 })).toBeNull();
    // Gains that fall on half a cent round as in test_drawdown_us.py.
    for (const [pension_income, draw_amount, taxable_gain_share, refused] of HALF_CENT_GAINS) {
      const you = { ...base.you, pension_income };
      expect(problem({ you, draw_source: "taxable", draw_amount, taxable_gain_share })).toBe(
        refused ? tooMuch : null,
      );
    }
    for (const field of [
      "social_security",
      "pension_income",
      "government_pension_income",
      "earnings",
      "other_traditional_withdrawals",
      "roth_conversion",
    ] as const) {
      const you = { ...base.you, [field]: 24_999_999.99 };
      expect(problem({ you, dividends: 0.01 })).toBeNull();
      expect(problem({ you, dividends: 0.02 })).toBe(tooMuch);
    }
  });

  it("refuses withdrawals and conversions beyond the traditional balance, as the API does", () => {
    const you = {
      ...EXAMPLE_INPUTS.you,
      traditional_balance: 50_000,
      other_traditional_withdrawals: 30_000,
      roth_conversion: 20_000,
    };
    expect(inputProblem({ ...EXAMPLE_INPUTS, you, draw_amount: 0 })).toBeNull();
    expect(
      inputProblem({ ...EXAMPLE_INPUTS, you: { ...you, roth_conversion: 20_000.01 }, draw_amount: 0 }),
    ).toBe(
      "Your other traditional withdrawals and Roth conversion add up to more than your traditional balance. Enter a balance that covers them.",
    );
    expect(
      inputProblem({
        ...EXAMPLE_INPUTS,
        filing_status: "married_filing_jointly",
        spouse: { ...NEW_SPOUSE, other_traditional_withdrawals: 1 },
      }),
    ).toBe(
      "Your spouse’s other traditional withdrawals and Roth conversion add up to more than their traditional balance. Enter a balance that covers them.",
    );
  });

  it("accepts withdrawals and a conversion that take the whole balance, in whole cents as the API adds them", () => {
    // indep-24 #5: in floats 10,000.10 + 0.20 is 10,000.300000000001, so the
    // page said a $10,000.30 balance couldn't cover them.
    const tooMuch =
      "Your other traditional withdrawals and Roth conversion add up to more than your traditional balance. Enter a balance that covers them.";
    // Together with the example's income, within the $25 million limit.
    const cents = fc.integer({ min: 0, max: 1_200_000_000 });
    fc.assert(
      fc.property(cents, cents, fc.integer({ min: -1, max: 1 }), (other, conversion, spare) => {
        const balance = other + conversion + spare;
        fc.pre(balance >= 0);
        const you = {
          ...EXAMPLE_INPUTS.you,
          traditional_balance: fromCents(balance),
          other_traditional_withdrawals: fromCents(other),
          roth_conversion: fromCents(conversion),
        };
        expect(inputProblem({ ...EXAMPLE_INPUTS, you, draw_amount: 0 })).toBe(
          spare < 0 ? tooMuch : null,
        );
      }),
      { examples: [[1_000_010, 20, 0], [1_000_010, 20, -1]] },
    );
  });
});

describe("pension hints", () => {
  // indep-24 #4: New York exempts pensions from the federal government and from
  // New York and its local governments, but gives another state's pension only
  // the exclusion private pensions get (N.Y. Tax Law 612(c)(3), (3-a)), so a
  // California pension entered as a government pension understated New York tax
  // by $1,023. Missouri treats any state's government pension as its own (Mo.
  // Rev. Stat. 143.124).
  // A2: five more states' exemptions turn on something else, and PolicyEngine-US
  // gives the exemption to whatever the government field holds. On a $50,000
  // pension, the field the old hint named made state tax wrong by about $741 (a
  // FERS annuity in Minnesota) to $1,817 (a private defined benefit pension in
  // Alabama). Each state's law is beside STATE_PENSIONS in us-drawdown.ts.
  it("asks for the federal government's and the state's own pensions as government pensions", () => {
    expect(governmentPensionHint("NJ")).toBe(
      "Pensions from the federal government, or from New Jersey and its local governments, which some states tax differently from private pensions. Enter another state’s government pension under Pensions and annuities.",
    );
    expect(pensionHint("NJ")).toBe(
      "The taxable part of private pensions and annuities, and of pensions from other states’ governments.",
    );
    expect(governmentPensionHint("DC")).toBe(
      "Pensions from the federal government or the District of Columbia, which some states tax differently from private pensions. Enter a state government’s pension under Pensions and annuities.",
    );
    expect(pensionHint("DC")).toBe(
      "The taxable part of private pensions and annuities, and of pensions from state governments.",
    );
  });

  it("asks for DC and territory pensions as government pensions in New York", () => {
    // N.Y. Tax Law 612(c)(3)(ii).
    expect(governmentPensionHint("NY")).toBe(
      "Pensions from the federal government, the District of Columbia or a US territory, or from New York and its local governments. New York doesn’t tax them. Enter another state’s government pension under Pensions and annuities.",
    );
  });

  it("asks for any government's pension as a government pension in Missouri", () => {
    expect(governmentPensionHint("MO")).toBe(
      "Pensions from the federal government or from any state or local government. Missouri taxes another state’s government pension as it does its own.",
    );
  });

  it("asks for any employer's defined benefit pension in Alabama, under that name", () => {
    expect(governmentPensionLabel("AL")).toBe("Defined benefit pensions");
    expect(governmentPensionHint("AL")).toBe(
      "Any defined benefit pension, from a government or a private employer. Alabama doesn’t tax them.",
    );
    expect(pensionHint("AL")).toBe(
      "The taxable part of your pensions and annuities, except those you enter under Defined benefit pensions.",
    );
  });

  it.each([
    [
      "NE",
      "Only a federal CSRS annuity or military retired pay. Enter FERS, state and local pensions under Pensions and annuities.",
    ],
    [
      "ID",
      "Only a CSRS or older Foreign Service annuity, military retired pay, a pension from Idaho’s firefighters’ fund or a closed city police fund, or a retired Idaho city police officer’s PERSI pension for work outside Social Security. Idaho says PERSI’s Base Plan doesn’t qualify. Enter FERS, other PERSI and all other pensions under Pensions and annuities.",
    ],
    [
      "MN",
      "Only military retired pay, or a pension from government work that didn’t pay into Social Security or from a state that exempts Minnesota’s pensions. Minnesota doesn’t tax military retired pay unless you claim its credit for past military service, but we apply its limit for public pensions, so the tax we show can be too high. Enter FERS and other pensions under Pensions and annuities.",
    ],
  ])("keeps a FERS annuity out of %s's government pensions", (state, hint) => {
    expect(governmentPensionLabel(state)).toBe("Government pensions");
    expect(governmentPensionHint(state)).toBe(hint);
    expect(hint).toMatch(/Enter FERS.* under Pensions and annuities\.$/);
  });

  it("takes other states' pensions that Massachusetts exempts too", () => {
    expect(governmentPensionHint("MA")).toBe(
      "Pensions from the federal government, from Massachusetts and its local governments, or from another state that has no income tax or doesn’t tax Massachusetts’s public pensions. Enter other states’ pensions under Pensions and annuities.",
    );
  });

  it("names the state and sends other states' pensions to the ordinary field everywhere else", () => {
    expect(PENSION_LABEL).toBe("Pensions and annuities");
    const ownRules = ["AL", "ID", "MA", "MN", "MO", "NE", "NY"];
    for (const { code, name } of STATES) {
      const hint = governmentPensionHint(code);
      const ordinary = pensionHint(code);
      if (ownRules.includes(code)) {
        // The two fields split pensions by what the first asks for.
        expect(ordinary).toBe(
          `The taxable part of your pensions and annuities, except those you enter under ${governmentPensionLabel(code)}.`,
        );
        continue;
      }
      expect(governmentPensionLabel(code)).toBe("Government pensions");
      expect(hint).toContain(
        code === "DC" ? "the District of Columbia" : `${name} and its local governments`,
      );
      expect(hint).toContain(`pension under ${PENSION_LABEL}.`);
      expect(ordinary).toContain("governments.");
    }
  });
});

describe("coverage notes", () => {
  // The API's notes on coverage results a state decides by its own rules:
  // California's for retirement savings in payout (ACWDL 02-51; IL 26-03) and
  // Massachusetts's Medicare Savings Program limits (130 CMR 519.010-519.011).
  // The page reads which results each note names, never the caveat's words.
  const CALIFORNIA: USCoverageNote = {
    coverage: ["medicaid", "msp"],
    figures: ["snap", "money_to_spend"],
    caveat: "California’s rules for retirement savings in payout (stand-in text).",
  };
  const MASSACHUSETTS: USCoverageNote = {
    coverage: ["msp"],
    figures: [],
    caveat: "Massachusetts’s Medicare Savings Program limits (stand-in text).",
  };
  const end = (program: USCoverage): USDrawdownMarker => ({
    kind: "coverage_ends",
    draw: 12_785.42,
    program,
    amount: null,
  });

  it("calls Medicaid Medi-Cal in California, and nowhere else", () => {
    expect(coverageName("medicaid", "CA")).toBe("Medi-Cal");
    expect(coverageSubject("medicaid", "CA")).toBe("Medi-Cal");
    expect(coverageName("medicaid", "NY")).toBe("Medicaid");
    expect(coverageName("msp", "CA")).toBe("Medicare Savings Program");
    expect(coverageSubject("msp", "CA")).toBe("help from a Medicare Savings Program");
  });

  it("marks the coverage a note names, on the chart and in words", () => {
    expect(markedCoverageNotes(undefined)).toEqual([]);
    expect(noteMark("medicaid", undefined)).toBe("");
    expect(markerLabels("CA", [CALIFORNIA])(end("medicaid"))).toBe("Medi-Cal ends*");
    expect(markerLabels("CA", [CALIFORNIA])(end("msp"))).toBe("Medicare Savings Program ends*");
    expect(markerLabels("CA")(end("medicaid"))).toBe("Medi-Cal ends");
    expect(markerLabel(end("medicaid"))).toBe("Medicaid ends");
    expect(markerLabels("MA", [MASSACHUSETTS])(end("medicaid"))).toBe("Medicaid ends");
    expect(markerLabels("MA", [MASSACHUSETTS])(end("msp"))).toBe("Medicare Savings Program ends*");
    expect(
      describeCoverageEnds(
        [{ ...end("msp"), draw: 7_393.75 }, end("medicaid")],
        "CA",
        [CALIFORNIA],
      ),
    ).toBe(
      "Help from a Medicare Savings Program* ends at a draw of about $7,394 and Medi-Cal* at about $12,785.",
    );
  });

  it("marks a coverage or a figure exactly when a note names it, each note with its own mark", () => {
    const names: USCoverage[] = ["medicaid", "msp"];
    const figures: USNotedFigure[] = ["snap", "money_to_spend"];
    const note = fc.record({
      coverage: fc.subarray(names, { minLength: 1 }),
      figures: fc.subarray(figures),
      caveat: fc.string({ minLength: 1 }),
    });
    fc.assert(
      fc.property(
        fc.array(note, { maxLength: 4 }),
        fc.constantFrom("CA", "MA", "NY", "TX"),
        (notes, state) => {
          const marked = markedCoverageNotes(notes);
          expect(new Set(marked.map((n) => n.mark)).size).toBe(notes.length);
          for (const name of names) {
            const mark = noteMark(name, notes);
            const naming = marked.filter((n) => n.coverage.includes(name));
            expect(mark).toBe(naming.map((n) => n.mark).join(""));
            expect(mark === "").toBe(naming.length === 0);
            const label = markerLabels(state, notes)(end(name));
            expect(label).toBe(`${coverageName(name, state)} ends${mark}`);
          }
          for (const figure of figures) {
            const naming = marked.filter((n) => n.figures.includes(figure));
            expect(noteMark(figure, notes)).toBe(naming.map((n) => n.mark).join(""));
          }
          expect(noteMark("federal_income_tax", notes)).toBe("");
        },
      ),
    );
  });
});
