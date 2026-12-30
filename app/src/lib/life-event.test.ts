import { expect, it } from "vitest";
import type { HouseholdInput, HouseholdResult } from "./api";
import { scenarioInputs, includePartner } from "./life-event";

const head = { age: 35, employment_income: 0, is_tax_unit_head: true };
const spouse = { age: 33, employment_income: 60000, is_tax_unit_spouse: true };
const child = { age: 8, is_tax_unit_dependent: true };
const base: HouseholdInput = {
  year: 2026, state: "CA", filing_status: "married_filing_jointly",
  people: [head, spouse, child],
};

it("adds only a newborn to the whole joint household", () => {
  const { before, after } = scenarioInputs(base, { id: "having-child", qualifies: true });
  expect(before).toEqual(base);
  expect(after).toEqual({ ...base, people: [...base.people, { age: 0, is_tax_unit_dependent: true }] });
});

it("changes single status only if eligible and keeps an existing head of household", () => {
  for (const filing_status of ["single", "head_of_household", "married_filing_separately"] as const) {
    const household = { ...base, filing_status, people: [head, child] };
    for (const qualifies of [true, false]) {
      const { before, after } = scenarioInputs(household, { id: "having-child", qualifies });
      expect(before).toEqual(household);
      expect(after.filing_status).toBe(qualifies && filing_status === "single" ? "head_of_household" : filing_status);
    }
  }
});

it("keeps zero wages and changes only the earner for a raise or retirement", () => {
  expect(scenarioInputs(base, { id: "income-change", percent: 25 }).after).toEqual(base);
  const paid = { ...base, people: [{ ...head, employment_income: 100 }, spouse, child] };
  expect(scenarioInputs(paid, { id: "income-change", percent: 10 }).after.people[0].employment_income).toBe(110);
  expect(scenarioInputs(paid, { id: "retirement", social: 0, pension: 123 }).after.people)
    .toEqual([{ ...head, social_security: 0, pension_income: 123 }, spouse, child]);
});

it("keeps dependents on the original return and adds the same partner once", () => {
  const before = { ...base, filing_status: "head_of_household" as const, people: [head, child] };
  const inputs = scenarioInputs(before, { id: "getting-married", age: 45, pay: 0 });
  expect(inputs.before).toEqual(before);
  expect(inputs.partner).toEqual({ ...base, filing_status: "single", people: [{ ...head, age: 45 }] });
  expect(inputs.after).toEqual({ ...base, people: [head, child, { ...spouse, age: 45, employment_income: 0 }] });
});

it("adds separate returns including overlapping benefits and uses the higher earner's margin", () => {
  const first: HouseholdResult = { total_income: 100, total_taxes: 10, net_income: 92, total_benefits: 2,
    benefits: { snap: 2 }, marginal_tax_rate: 0.1, federal_income_tax: 5,
    state_income_tax: 2, payroll_tax: 3, effective_tax_rate: 0.1,
    tax_breakdown: {}, citations: [], output_citations: {} };
  const second = { ...first, total_income: 300, net_income: 292,
    effective_tax_rate: 10 / 300, marginal_tax_rate: 0.2 };
  expect(includePartner(first, second, true)).toMatchObject({
    total_income: 400, total_taxes: 20, federal_income_tax: 10, net_income: 384,
    benefits: { snap: 4 }, total_benefits: 4, effective_tax_rate: 0.05, marginal_tax_rate: 0.2,
  });
});
