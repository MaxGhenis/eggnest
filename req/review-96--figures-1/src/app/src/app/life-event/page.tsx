"use client";

import { useState, useCallback, useEffect } from "react";
import Image from "next/image";
import Link from "next/link";
import { IconBabyCarriage, IconHeartHandshake, IconTrendingUp, IconBeach, type Icon } from "@tabler/icons-react";
import {
  compareLifeEvent,
  apiFetch,
  calculateHousehold,
  type HouseholdInput,
  type PersonInput,
  type HouseholdResult,
  type LifeEventComparison,
} from "../../lib/api";
import {
  validateLifeEventInput,
  getFieldError,
  type ValidationError,
} from "../../lib/validation";
import { US_STATES } from "../../lib/constants";
import { benefitLabel, stateAndLocalTax } from "../../lib/household";
import { includePartner, scenarioInputs, type EventInput } from "../../lib/life-event";

interface LifeEventScenario {
  id: EventInput["id"];
  name: string;
  description: string;
  icon: Icon;
}

const LIFE_EVENT_SCENARIOS: LifeEventScenario[] = [
  {
    id: "having-child", name: "Having a child", description: "See how a new child affects your taxes and benefits", icon: IconBabyCarriage,
  },
  {
    id: "getting-married", name: "Getting married", description: "Compare two returns with one joint return", icon: IconHeartHandshake,
  },
  {
    id: "income-change", name: "Getting a raise", description: "See how higher income changes your taxes", icon: IconTrendingUp,
  },
  {
    id: "retirement", name: "Retiring", description: "Compare working vs retirement income", icon: IconBeach,
  },
];

function formatCurrencyLocal(value: number): string {
  const absValue = Math.abs(value);
  if (absValue >= 1_000_000) return `${value < 0 ? "-" : ""}$${(absValue / 1_000_000).toFixed(1)}M`;
  if (absValue >= 1_000) return `${value < 0 ? "-" : ""}$${(absValue / 1_000).toFixed(0)}K`;
  return `${value < 0 ? "-" : ""}$${absValue.toFixed(0)}`;
}

const ACCOUNTING_NOTE =
  "Net income is total income minus total taxes plus benefits. Taxes are after non-refundable credits and before refundable credits; refundable credits such as the EITC are counted once, under benefits. Health coverage is not included.";

function formatPercentLocal(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

const fieldCls = "space-y-1.5";
const labelCls = "block text-sm font-medium text-[var(--color-text-muted)]";
const inputCls = "w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-white px-3 py-2.5 text-sm transition-colors focus:border-[var(--color-primary)] focus:outline-none";
const selectCls = inputCls;
const sectionCls = "section-card";

export default function LifeEventPage() {
  const [baseHousehold, setBaseHousehold] = useState<HouseholdInput>({
    state: "CA", filing_status: "single",
    people: [{ age: 35, employment_income: 75000, is_tax_unit_head: true }],
  });

  const [selectedScenario, setSelectedScenario] = useState<LifeEventScenario | null>(null);
  const [currentResult, setCurrentResult] = useState<HouseholdResult | null>(null);
  const [comparisonResult, setComparisonResult] = useState<LifeEventComparison | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSetup, setShowSetup] = useState(true);
  const [validationErrors, setValidationErrors] = useState<ValidationError[]>([]);
  const [touchedFields, setTouchedFields] = useState<Set<string>>(new Set());
  const [spouseAge, setSpouseAge] = useState("");
  const [spousePay, setSpousePay] = useState("");
  const [assumption, setAssumption] = useState("");
  const joint = baseHousehold.filing_status === "married_filing_jointly";
  const scenarios = LIFE_EVENT_SCENARIOS.filter(s => !joint || s.id !== "getting-married");
  const year = baseHousehold.year;
  const currentYear = new Date().getFullYear();

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<{ safe_defaults_used: { year: number } }>("/household/validate", {
      method: "POST", body: {}, signal: controller.signal,
    }).then(({ safe_defaults_used }) => {
      setBaseHousehold(base => ({ ...base, year: safe_defaults_used.year }));
    }).catch(() => {
      if (!controller.signal.aborted) setError("We couldn’t load the tax year. Please reload the page.");
    });
    return () => controller.abort();
  }, []);

  function household(): HouseholdInput {
    if (!joint) return baseHousehold;
    return { ...baseHousehold, people: [...baseHousehold.people, {
      age: Number(spouseAge), employment_income: Number(spousePay), is_tax_unit_spouse: true,
    }] };
  }

  const markTouched = useCallback((field: string) => {
    setTouchedFields((prev) => { const next = new Set(prev); next.add(field); return next; });
  }, []);

  const validateAndUpdate = useCallback((household: HouseholdInput) => {
    const errors = validateLifeEventInput(household);
    setValidationErrors(errors);
    return errors;
  }, []);

  const updateBasePerson = (field: keyof PersonInput, value: number | boolean) => {
    setCurrentResult(null);
    const updated = { ...baseHousehold, people: baseHousehold.people.map((p, i) => i === 0 ? { ...p, [field]: value } : p) };
    setBaseHousehold(updated);
    validateAndUpdate(updated);
  };

  const updateHouseholdField = (field: string, value: string) => {
    setCurrentResult(null);
    if (field === "filing_status") setSelectedScenario(null);
    const updated = { ...baseHousehold, [field]: value };
    setBaseHousehold(updated);
    validateAndUpdate(updated);
  };

  const hasErrors = validationErrors.length > 0 || !year;
  const fieldError = (field: string): string | undefined => {
    if (!touchedFields.has(field)) return undefined;
    return getFieldError(validationErrors, field);
  };

  const calculateCurrent = async () => {
    const errors = validateAndUpdate(baseHousehold);
    if (errors.length > 0) { setTouchedFields(new Set(errors.map((e) => e.field))); return; }
    setIsLoading(true); setError(null);
    try { const result = await calculateHousehold(household()); setCurrentResult(result); }
    catch (err) { setError(err instanceof Error ? err.message : "Calculation failed"); }
    finally { setIsLoading(false); }
  };

  const runScenario = async (event: EventInput) => {
    const errors = validateAndUpdate(baseHousehold);
    if (errors.length > 0) { setTouchedFields(new Set(errors.map((e) => e.field))); return; }
    setIsLoading(true); setError(null); setComparisonResult(null);
    try {
      const { before, after, partner, assumption } = scenarioInputs(household(), event);
      const result = await compareLifeEvent(before, after, selectedScenario?.name);
      if (partner) {
        const separate = await calculateHousehold(partner);
        const higher = (partner.people[0].employment_income ?? 0) > (before.people[0].employment_income ?? 0);
        result.before_result = includePartner(result.before_result, separate, higher);
        result.net_income_change = result.after_result.net_income - result.before_result.net_income;
        result.tax_change = result.after_result.total_taxes - result.before_result.total_taxes;
        result.benefit_change = result.after_result.total_benefits - result.before_result.total_benefits;
      }
      setAssumption(assumption);
      setComparisonResult(result); setShowSetup(false);
    }
    catch (err) { setError(err instanceof Error ? err.message : "Comparison failed"); }
    finally { setIsLoading(false); }
  };

  const renderSetup = () => (
    <div className="space-y-8">
      {/* Page hero */}
      <div className="text-center">
        <div className="mb-3 inline-block rounded-full border border-[var(--color-primary-200)] bg-[var(--color-primary-50)] px-4 py-1 text-xs font-semibold uppercase tracking-wider text-[var(--color-primary)]">
          PolicyEngine-powered
        </div>
        <h1 className="text-2xl font-semibold text-[var(--color-text)] md:text-3xl" style={{ letterSpacing: "-0.03em" }}>
          How will life changes
          <br />
          <span className="bg-gradient-golden bg-clip-text text-transparent">affect your taxes?</span>
        </h1>
      </div>

      <div className={sectionCls}>
        <h2 className="text-lg font-semibold">Your current situation {year && `· Tax year ${year}`}</h2>
        <p className="mt-1 text-sm text-[var(--color-text-muted)]">Tell us about yourself to see how life events affect your taxes</p>

        <form id="household" className="mt-6 space-y-5" onSubmit={(e) => { e.preventDefault(); calculateCurrent(); }}>
          <fieldset disabled={isLoading} className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className={fieldCls}>
              <label htmlFor="person-age" className={labelCls}>Your age</label>
              <input id="person-age" type="number" value={baseHousehold.people[0].age}
                onChange={(e) => updateBasePerson("age", Number(e.target.value))}
                onBlur={() => markTouched("people[0].age")} min={18} max={100} className={inputCls}
                aria-invalid={fieldError("people[0].age") ? "true" : undefined} />
              {fieldError("people[0].age") && <p className="text-xs text-[var(--color-danger-text)]" role="alert">{fieldError("people[0].age")}</p>}
            </div>
            <div className={fieldCls}>
              <label htmlFor="person-state" className={labelCls}>State</label>
              <select id="person-state" value={baseHousehold.state}
                onChange={(e) => updateHouseholdField("state", e.target.value)}
                onBlur={() => markTouched("state")} className={selectCls}>
                {US_STATES.map((st) => <option key={st} value={st}>{st}</option>)}
              </select>
              {fieldError("state") && <p className="text-xs text-[var(--color-danger-text)]" role="alert">{fieldError("state")}</p>}
            </div>
          </div>
          <div className={fieldCls}>
            <label htmlFor="person-income" className={labelCls}>Annual employment income</label>
            <div className="flex items-center rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-white focus-within:border-[var(--color-primary)]">
              <span className="pl-3 text-sm text-[var(--color-text-light)]" aria-hidden="true">$</span>
              <input id="person-income" type="number" value={baseHousehold.people[0].employment_income ?? 0}
                onChange={(e) => updateBasePerson("employment_income", Number(e.target.value))}
                onBlur={() => markTouched("people[0].employment_income")} min={0} step="0.01"
                className="w-full border-none bg-transparent px-2 py-2.5 text-sm focus:outline-none" />
            </div>
            {fieldError("people[0].employment_income") && <p className="text-xs text-[var(--color-danger-text)]" role="alert">{fieldError("people[0].employment_income")}</p>}
          </div>
          <div className={fieldCls}>
            <label htmlFor="filing-status" className={labelCls}>Filing status</label>
            <select id="filing-status" value={baseHousehold.filing_status}
              onChange={(e) => updateHouseholdField("filing_status", e.target.value)} className={selectCls}>
              <option value="single">Single</option>
              <option value="married_filing_jointly">Married filing jointly</option>
              <option value="head_of_household">Head of household</option>
            </select>
          </div>
          {joint && (
            <div className="grid gap-4 sm:grid-cols-2">
              <label className={labelCls}>Spouse’s age
                <input type="number" required min={18} max={100} className={inputCls} value={spouseAge}
                  onChange={e => { setSpouseAge(e.target.value); setCurrentResult(null); }} />
              </label>
              <label className={labelCls}>Spouse’s annual pay ($)
                <input type="number" required min={0} step="0.01" className={inputCls} value={spousePay}
                  onChange={e => { setSpousePay(e.target.value); setCurrentResult(null); }} />
              </label>
            </div>
          )}
          </fieldset>
          <button type="submit"
            className="w-full rounded-[var(--radius-md)] bg-gradient-golden py-3.5 text-sm font-semibold text-white shadow-[var(--shadow-sm)] transition-all hover:shadow-[var(--shadow-md)] hover:brightness-110 disabled:opacity-50"
            disabled={isLoading || hasErrors}>
            {isLoading ? "Calculating..." : "Calculate current taxes"}
          </button>
        </form>

        {currentResult && (
          <div className="mt-6">
            <div className="divider-fade mb-5" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-[var(--color-text-light)]">Your tax situation in {year}</h3>
            <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[
                { label: "Total income", value: formatCurrencyLocal(currentResult.total_income) },
                { label: "Total taxes", value: formatCurrencyLocal(currentResult.total_taxes) },
                { label: "Benefits", value: formatCurrencyLocal(currentResult.total_benefits) },
                { label: "Net income", value: formatCurrencyLocal(currentResult.net_income), highlight: true },
                { label: "Federal income tax", value: formatCurrencyLocal(currentResult.federal_income_tax) },
                { label: "State and local tax", value: formatCurrencyLocal(stateAndLocalTax(currentResult)) },
                { label: "Payroll tax", value: formatCurrencyLocal(currentResult.payroll_tax) },
                { label: "Effective tax rate", value: formatPercentLocal(currentResult.effective_tax_rate) },
              ].map(({ label, value, highlight }) => (
                <div key={label} className={`metric-card ${highlight ? "metric-card-primary bg-[var(--color-primary-50)]" : ""}`}>
                  <div className="text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--color-text-light)]">{label}</div>
                  <div className={`mt-1 text-lg font-bold tabular-nums ${highlight ? "text-[var(--color-primary)]" : "text-[var(--color-text)]"}`}>{value}</div>
                </div>
              ))}
            </div>
            <p className="mt-3 text-xs text-[var(--color-text-muted)]">{ACCOUNTING_NOTE}</p>
          </div>
        )}
      </div>

      <div className={sectionCls}>
        <h2 className="text-lg font-semibold">Explore life events</h2>
        <p className="mt-1 text-sm text-[var(--color-text-muted)]">See how major life changes affect your taxes and benefits</p>
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4" role="group" aria-label="Life event scenarios">
          {scenarios.map((scenario) => (
            <button key={scenario.id}
              className="flex flex-col items-center gap-2.5 rounded-[var(--radius-md)] border border-[var(--color-border-light)] bg-[var(--color-bg-card)] p-5 text-center transition-all hover:border-[var(--color-primary-200)] hover:shadow-[var(--shadow-md)] hover:-translate-y-0.5 disabled:opacity-50"
              onClick={() => setSelectedScenario(scenario)} disabled={isLoading || hasErrors}
              aria-pressed={selectedScenario?.id === scenario.id}
              aria-label={`${scenario.name}: ${scenario.description}`}>
              <span className="flex h-11 w-11 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--color-primary-50)] text-[var(--color-primary)]" aria-hidden="true"><scenario.icon size={24} stroke={1.75} /></span>
              <span className="text-sm font-semibold text-[var(--color-text)]">{scenario.name}</span>
              <span className="text-xs text-[var(--color-text-muted)]">{scenario.description}</span>
            </button>
          ))}
        </div>
        {selectedScenario && (
          <form key={selectedScenario.id} className="mt-5" onSubmit={e => {
            e.preventDefault();
            if (!(document.getElementById("household") as HTMLFormElement).reportValidity()) return;
            const data = new FormData(e.currentTarget);
            const id = selectedScenario.id;
            switch (id) {
              case "having-child": return runScenario({ id, qualifies: data.has("qualifies") });
              case "getting-married": return runScenario({ id, age: Number(data.get("age")), pay: Number(data.get("pay")) });
              case "income-change": return runScenario({ id, percent: Number(data.get("percent")) });
              case "retirement": return runScenario({ id, social: Number(data.get("social")), pension: Number(data.get("pension")) });
            }
          }}>
            <fieldset disabled={isLoading} className="grid gap-4 sm:grid-cols-2">
              <legend className="mb-3 font-semibold">{selectedScenario.name}</legend>
              {selectedScenario.id === "having-child" && baseHousehold.filing_status === "single" && (
                <label className="col-span-full text-sm">
                  <input type="checkbox" name="qualifies" /> I qualify to file as head of household with this child.
                </label>
              )}
              {selectedScenario.id === "getting-married" && <>
                <label className={labelCls}>Partner’s age
                  <input className={inputCls} name="age" type="number" required min={18} max={100} />
                </label>
                <label className={labelCls}>Partner’s annual pay ($)
                  <input className={inputCls} name="pay" type="number" required min={0} step="0.01" />
                </label>
              </>}
              {selectedScenario.id === "income-change" && (
                <label className={labelCls}>Raise (%)
                  <input className={inputCls} name="percent" type="number" required min={0} step="0.01" defaultValue={25} />
                </label>
              )}
              {selectedScenario.id === "retirement" && <>
                <label className={labelCls}>Annual Social Security ($)
                  <input className={inputCls} name="social" type="number" required min={0} step="0.01" />
                </label>
                <label className={labelCls}>Annual taxable pension ($)
                  <input className={inputCls} name="pension" type="number" required min={0} step="0.01" />
                </label>
              </>}
              <button type="submit" disabled={hasErrors} className="col-span-full rounded-[var(--radius-md)] bg-gradient-golden py-3 text-sm font-semibold text-white disabled:opacity-50">Compare</button>
            </fieldset>
          </form>
        )}
      </div>

      {error && (
        <div className="rounded-[var(--radius-md)] border border-[var(--color-danger)] bg-[var(--color-danger-light)] p-4 text-sm text-[var(--color-danger-text)]" role="alert">
          <strong>Error:</strong> {error}
        </div>
      )}
    </div>
  );

  const renderResults = () => {
    if (!comparisonResult || !selectedScenario) return null;
    const { before_result, after_result, net_income_change } = comparisonResult;
    const isBetterOff = net_income_change > 0;

    return (
      <div className="space-y-6">
        <button className="inline-flex items-center gap-2 text-sm font-medium text-[var(--color-text-muted)] transition-colors hover:text-[var(--color-text)]"
          onClick={() => setShowSetup(true)} aria-label="Back to setup">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4" aria-hidden="true"><path d="M19 12H5M12 19l-7-7 7-7" /></svg>
          Back to setup
        </button>

        <div className="text-center">
          <span className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-[var(--radius-md)] bg-[var(--color-primary-50)] text-[var(--color-primary)]" aria-hidden="true"><selectedScenario.icon size={30} stroke={1.75} /></span>
          <h2 className="text-2xl font-semibold">{selectedScenario.name} · Tax year {year}</h2>
          <p className="mt-1 text-sm text-[var(--color-text-muted)]">{assumption}</p>
        </div>

        {/* Impact banner */}
        <div className={`overflow-hidden rounded-[var(--radius-lg)] text-center ${isBetterOff ? "border border-[var(--color-success)]" : "border border-[var(--color-danger)]"}`}
          role="status">
          <div className="h-1" style={{ background: isBetterOff ? "var(--color-success)" : "var(--color-danger)" }} />
          <div className={`p-6 ${isBetterOff ? "bg-[var(--color-success-light)]" : "bg-[var(--color-danger-light)]"}`}>
            <div className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-muted)]">Net income impact</div>
            <div className={`mt-2 text-3xl font-bold tabular-nums ${isBetterOff ? "text-[var(--color-success-text)]" : "text-[var(--color-danger-text)]"}`}>
              {net_income_change >= 0 ? "+" : ""}{formatCurrencyLocal(net_income_change)}
              <span className="ml-1 text-base font-normal">{net_income_change === 0 ? " change" : isBetterOff ? " more" : " less"} per year</span>
            </div>
          </div>
        </div>

        {/* Comparison table */}
        <div className={sectionCls}>
          <div className="overflow-x-auto">
            <table className="w-full table-auto-style">
              <thead><tr><th>Category</th><th>Before</th><th>After</th><th>Change</th></tr></thead>
              <tbody>
                {[
                  { label: "Total income", before: before_result.total_income, after: after_result.total_income, positive: "more" as const },
                  { label: "Federal income tax", before: before_result.federal_income_tax, after: after_result.federal_income_tax, positive: "less" as const },
                  { label: "State and local tax", before: stateAndLocalTax(before_result), after: stateAndLocalTax(after_result), positive: "less" as const },
                  { label: "Payroll tax", before: before_result.payroll_tax, after: after_result.payroll_tax, positive: "less" as const },
                  { label: "Total taxes", before: before_result.total_taxes, after: after_result.total_taxes, positive: "less" as const, bold: true },
                  { label: "Total benefits", before: before_result.total_benefits, after: after_result.total_benefits, positive: "more" as const },
                  { label: "Net income", before: before_result.net_income, after: after_result.net_income, positive: "more" as const, bold: true },
                ].map(({ label, before, after, positive, bold }) => {
                  const change = after - before;
                  const isGood = positive === "more" ? change > 0 : change < 0;
                  return (
                    <tr key={label} className={bold ? "font-semibold !bg-[var(--color-gray-50)]" : ""}>
                      <td>{label}</td>
                      <td>{formatCurrencyLocal(before)}</td>
                      <td>{formatCurrencyLocal(after)}</td>
                      <td style={{ color: isGood ? "#10b981" : change !== 0 ? "#ef4444" : "inherit" }}>
                        {change >= 0 ? "+" : ""}{formatCurrencyLocal(change)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-[var(--color-text-muted)]">{ACCOUNTING_NOTE}</p>
        </div>

        {/* Benefits breakdown */}
        {(Object.keys(before_result.benefits).length > 0 || Object.keys(after_result.benefits).length > 0) && (
          <div className={sectionCls}>
            <h3 className="text-lg font-semibold mb-4">Benefits and refundable credits</h3>

            <div className="space-y-2">
              {Object.entries({ ...before_result.benefits, ...after_result.benefits })
                .filter(([key, v]) => v !== 0 || (before_result.benefits[key] || 0) !== 0)
                .map(([key]) => {
                  const beforeVal = before_result.benefits[key] || 0;
                  const afterVal = after_result.benefits[key] || 0;
                  const change = afterVal - beforeVal;
                  return (
                    <div key={key} className="flex items-center justify-between text-sm">
                      <span className="text-[var(--color-text-muted)]">{benefitLabel(key)}</span>
                      <div className="flex items-center gap-3">
                        <span>{formatCurrencyLocal(beforeVal)}</span>
                        <span className="text-[var(--color-text-light)]" aria-hidden="true">&rarr;</span>
                        <span>{formatCurrencyLocal(afterVal)}</span>
                        <span className={`font-medium ${change > 0 ? "text-[var(--color-success-text)]" : change < 0 ? "text-[var(--color-danger-text)]" : ""}`}>
                          {change >= 0 ? "+" : ""}{formatCurrencyLocal(change)}
                        </span>
                      </div>
                    </div>
                  );
                })}
            </div>
          </div>
        )}

        {/* Tax rates */}
        <div className={sectionCls}>
          <h3 className="text-lg font-semibold mb-4">Tax rates</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            {[
              { label: "Effective tax rate", description: "Total taxes as a share of total income", before: formatPercentLocal(before_result.effective_tax_rate), after: formatPercentLocal(after_result.effective_tax_rate) },
              { label: "Marginal tax rate", description: "Share of $1,000 more in wages lost to taxes and lower benefits", before: formatPercentLocal(before_result.marginal_tax_rate), after: formatPercentLocal(after_result.marginal_tax_rate) },
            ].map(({ label, description, before, after }) => (
              <div key={label} className="rounded-[var(--radius-md)] bg-[var(--color-gray-50)] p-4">
                <div className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-light)]">{label}</div>
                <div className="mt-1 text-xs text-[var(--color-text-muted)]">{description}</div>
                <div className="mt-2 flex items-center gap-3 text-lg font-bold tabular-nums">
                  <span>{before}</span>
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4 text-[var(--color-text-light)]" aria-hidden="true"><path d="M5 12h14M12 5l7 7-7 7" /></svg>
                  <span>{after}</span>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Try another */}
        <div className={sectionCls}>
          <h3 className="text-lg font-semibold mb-3">Try another scenario</h3>
          <div className="flex flex-wrap gap-3">
            {scenarios.filter(s => s.id !== selectedScenario.id).map((scenario) => (
              <button key={scenario.id}
                className="inline-flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border-light)] bg-white px-4 py-2.5 text-sm font-medium shadow-[var(--shadow-sm)] transition-all hover:border-[var(--color-primary-200)] hover:shadow-[var(--shadow-md)] hover:-translate-y-0.5 disabled:opacity-50"
                onClick={() => { setSelectedScenario(scenario); setShowSetup(true); }} disabled={isLoading}>
                <span className="flex h-6 w-6 items-center justify-center rounded bg-[var(--color-primary-50)] text-[var(--color-primary)]" aria-hidden="true"><scenario.icon size={14} stroke={1.75} /></span>
                <span>{scenario.name}</span>
              </button>
            ))}
          </div>
        </div>

        <p className="text-xs text-center text-[var(--color-text-light)]">
          Tax calculations powered by PolicyEngine-US. Results are estimates for educational purposes. Consult a tax professional for personalized advice.
        </p>
      </div>
    );
  };

  return (
    <div className="min-h-screen">
      <header className="header-glass sticky top-0 z-50 border-b border-[var(--color-border-light)]">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3 md:px-6">
          <Link href="/" className="flex items-center gap-2.5 transition-opacity hover:opacity-80" aria-label="Eggnest home">
            <Image src="/logo.svg" alt="Eggnest" width={140} height={28} className="h-7 w-auto" priority />
          </Link>
          <span className="hidden text-xs font-semibold uppercase tracking-widest text-[var(--color-text-muted)] sm:block">Tax & benefits calculator</span>
          <Link href="/simulator" className="rounded-full border border-[var(--color-primary-200)] bg-[var(--color-primary-50)] px-4 py-1.5 text-xs font-semibold text-[var(--color-primary)] transition-all hover:bg-[var(--color-primary)] hover:text-white hover:border-[var(--color-primary)]">
            Retirement simulator
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-4 py-10 md:px-6 md:py-12">
        {year && year < currentYear && (
          <p role="status" className="mb-4 text-center text-sm">PolicyEngine has no figures for {currentYear} yet, so we use {year}.</p>
        )}
        <div hidden={!showSetup}>{renderSetup()}</div>
        {!showSetup && renderResults()}
      </main>

      {isLoading && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/10 backdrop-blur-sm" role="status" aria-label="Calculating">
          <div className="flex flex-col items-center gap-3 rounded-[var(--radius-xl)] border border-[var(--color-border-light)] bg-white px-8 py-6 shadow-[var(--shadow-xl)]">
            <div className="h-8 w-8 animate-spin-slow rounded-full border-[3px] border-[var(--color-primary-200)] border-t-[var(--color-primary)]" aria-hidden="true" />
            <div className="text-center">
              <span className="text-sm font-semibold text-[var(--color-text)]">Calculating taxes...</span>
              <div className="mt-0.5 text-xs text-[var(--color-text-light)]">Powered by PolicyEngine</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
