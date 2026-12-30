import type { HouseholdInput, HouseholdResult } from "./api";

export type EventInput =
  | { id: "having-child"; qualifies: boolean }
  | { id: "getting-married"; age: number; pay: number }
  | { id: "income-change"; percent: number }
  | { id: "retirement"; social: number; pension: number };

export function scenarioInputs(before: HouseholdInput, event: EventInput) {
  const after = { ...before, people: [...before.people] };
  let partner: HouseholdInput | undefined;
  const index = Math.max(0, before.people.findIndex(p => p.is_tax_unit_head));
  const head = before.people[index];
  const money = (value: number) => "$" + value.toLocaleString("en-US");
  let assumption: string;
  switch (event.id) {
    case "having-child":
      after.people.push({ age: 0, is_tax_unit_dependent: true });
      if (before.filing_status === "single" && event.qualifies) {
        after.filing_status = "head_of_household";
        assumption = "You claim the newborn as a dependent and qualify to file as head of household.";
      } else {
        assumption = "You claim the newborn as a dependent and keep your filing status.";
      }
      break;
    case "getting-married": {
      const person = { age: event.age, employment_income: event.pay };
      partner = { ...before, filing_status: "single", people: [{ ...person, is_tax_unit_head: true }] };
      after.people.push({ ...person, is_tax_unit_spouse: true });
      after.filing_status = "married_filing_jointly";
      assumption = `We add your return and your partner’s single return (age ${event.age}, ${money(event.pay)} in annual pay, same state) and compare them with one joint return.`;
      break;
    }
    case "income-change": {
      const wages = head.employment_income ?? 0;
      const raised = Math.round(wages * (100 + event.percent)) / 100;
      after.people[index] = { ...head, employment_income: raised };
      assumption = `Only your annual pay changes by ${event.percent}%, from ${money(wages)} to ${money(raised)}.`;
      break;
    }
    case "retirement":
      after.people[index] = { ...head, employment_income: 0, social_security: event.social, pension_income: event.pension };
      assumption = `At your current age, you replace your wages with ${money(event.social)} in Social Security and ${money(event.pension)} in taxable pension income for the full year.`;
      break;
  }
  return { before, after, partner, assumption };
}

function sumItems(first: Record<string, number> = {}, second: Record<string, number> = {}) {
  const result = { ...first };
  for (const [key, amount] of Object.entries(second)) result[key] = (result[key] ?? 0) + amount;
  return result;
}

export function includePartner(a: HouseholdResult, b: HouseholdResult, partnerEarnsMore: boolean): HouseholdResult {
  const income = a.total_income + b.total_income;
  const taxes = a.total_taxes + b.total_taxes;
  const citations = [...a.citations ?? [], ...b.citations ?? []];
  const outputs = { ...a.output_citations };
  for (const [key, sources] of Object.entries(b.output_citations ?? {})) {
    outputs[key] = [...outputs[key] ?? [], ...sources];
  }
  return {
    total_income: income,
    total_taxes: taxes,
    federal_income_tax: a.federal_income_tax + b.federal_income_tax,
    state_income_tax: a.state_income_tax + b.state_income_tax,
    other_taxes: (a.other_taxes ?? 0) + (b.other_taxes ?? 0),
    payroll_tax: a.payroll_tax + b.payroll_tax,
    total_benefits: a.total_benefits + b.total_benefits,
    net_income: a.net_income + b.net_income,
    benefits: sumItems(a.benefits, b.benefits),
    tax_breakdown: sumItems(a.tax_breakdown, b.tax_breakdown),
    refundable_tax_credits: (a.refundable_tax_credits ?? 0) + (b.refundable_tax_credits ?? 0),
    non_refundable_tax_credits: (a.non_refundable_tax_credits ?? 0) + (b.non_refundable_tax_credits ?? 0),
    non_refundable_credit_breakdown: sumItems(a.non_refundable_credit_breakdown, b.non_refundable_credit_breakdown),
    effective_tax_rate: income ? taxes / income : 0,
    marginal_tax_rate: partnerEarnsMore ? b.marginal_tax_rate : a.marginal_tax_rate,
    citations,
    output_citations: outputs,
  };
}
