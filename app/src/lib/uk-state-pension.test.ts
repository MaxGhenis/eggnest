import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { claimAgeHint, formatAge, statePensionAge, statePensionDate } from "./uk-state-pension";

interface Row {
  born_on_or_after: string | null;
  born_on_or_before: string | null;
  kind: "age" | "date";
  spa_date: string | null;
  spa_years: number | null;
  spa_months: number | null;
}

/** Pensions Act 1995 Sch 4 as enacted, row by row, from the API's tests. */
const TABLE: { rows: Row[]; overrides_para_1_7A: unknown } = JSON.parse(
  readFileSync(
    resolve(process.cwd(), "../api/tests/data/spa_schedule_explicit.json"),
    "utf-8",
  ),
);

const day = (iso: string) => {
  const [year, month, date] = iso.split("-").map(Number);
  return new Date(year, month - 1, date);
};
const iso = (date: Date) =>
  [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map((part) => String(part).padStart(2, "0"))
    .join("-");

describe("statePensionDate", () => {
  const rows = TABLE.rows.filter(
    (row) => row.born_on_or_after !== null && row.born_on_or_after >= "1954-10-06",
  );

  it("has the Act's rows to check against", () => {
    // Eleven cohorts between 66 and 67, twelve between 67 and 68, and three ages.
    expect(rows.length).toBeGreaterThanOrEqual(26);
  });

  it.each(rows.map((row) => [row.born_on_or_after!, row] as const))(
    "gives the Act's date for births from %s",
    (first, row) => {
      for (const born of [first, row.born_on_or_before ?? "1990-06-15"]) {
        const reached = iso(statePensionDate(day(born)));
        if (row.kind === "date") {
          expect(reached).toBe(row.spa_date);
        } else {
          const birth = day(born);
          expect(reached).toBe(
            iso(
              new Date(
                birth.getFullYear() + row.spa_years!,
                birth.getMonth() + (row.spa_months ?? 0),
                birth.getDate(),
              ),
            ),
          );
        }
      }
    },
  );

  it("lands on a month's last day where rule (7A) says so", () => {
    // Born 31 July 1960: 66 and 4 months is 30 November 2026.
    expect(iso(statePensionDate(new Date(1960, 6, 31)))).toBe("2026-11-30");
  });
});

describe("the claim age field's copy", () => {
  const today = new Date(2026, 11, 24);

  it.each([
    [40, "68"],
    [49, "67 and 8 months"],
    [65, "67"],
    [66, "66 and 9 months"],
    [72, "66"],
  ])("gives someone aged %i a State Pension age of %s", (age, expected) => {
    expect(formatAge(statePensionAge(age, today))).toBe(expected);
  });

  it("says when State Pension age is, what waiting adds, or that it has passed", () => {
    const at = (age: number, claim?: number) =>
      claimAgeHint(age, claim, statePensionAge(age, today));
    expect(at(65)).toBe(
      "Your State Pension age is 67, taking your birthday to be today. Nobody can claim sooner",
    );
    expect(at(65, 70)).toBe(
      "Each year you wait past 67 adds about 5.8% for life if the whole wait counts. We assume you received no benefit such as Pension Credit that would exclude days",
    );
    expect(at(72)).toContain("You’ve reached State Pension age");
    // Claimed two years ago: nothing to add.
    expect(at(72, 70)).toContain("You’ve reached State Pension age");
  });
});

it.each([
  ["07-31", "2026-11-30", 4],
  ["08-31", "2027-01-31", 5],
  ["12-31", "2027-09-30", 9],
] as const)("shows the date and age for 1960-%s", (birthday, reached, months) => {
  expect(iso(statePensionDate(day(`1960-${birthday}`)))).toBe(reached);
  expect(formatAge(statePensionAge(66, day(`2026-${birthday}`)))).toBe(
    `66 and ${months} months`,
  );
});

it("counts ten months for the January 1961 exception", () => {
  expect(iso(statePensionDate(day("1961-01-31")))).toBe("2027-11-30");
  expect(statePensionAge(66, day("2027-01-31"))).toEqual({ years: 66, months: 10 });
});
