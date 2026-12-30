"use client";

import { useId, useMemo, useRef } from "react";
import type {
  ComparisonOptionStatus,
  SimulationInput,
  StateComparisonResult,
  SSTimingComparisonResult,
  AllocationComparisonResult,
} from "../../lib/api";
import type { AnnuityComparisonResult } from "../../lib/simulatorUtils";
import { describeAnnuityPayments, firstYears, formatCurrency, formatPercent } from "../../lib/simulatorUtils";
import { US_STATES, NO_TAX_STATES } from "../../lib/constants";
import type { ComparisonRunDetails } from "../../hooks/useComparisonRun";
import { LOST_CONTACT_MESSAGE } from "../../lib/api";
import { SS_TIMING_LABELS } from "../../lib/comparisonErrors";

/* Shared styles */
const sectionCls = "section-card";
const btnPrimary = "rounded-[var(--radius-md)] bg-gradient-golden px-5 py-2.5 text-sm font-semibold text-white shadow-[var(--shadow-sm)] transition-all hover:shadow-[var(--shadow-md)] hover:brightness-110 disabled:opacity-50";
const btnSecondary = "rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white px-5 py-2.5 text-sm font-medium text-[var(--color-text-muted)] transition-all hover:bg-[var(--color-gray-50)] hover:text-[var(--color-text)]";

/* ============================================ */
/* Progress, failures and errors                */
/* ============================================ */

/**
 * A panel's heading, and a wrapper for buttons that disappear when pressed.
 * The heading takes the keyboard focus, which would otherwise be lost.
 */
function useHeadingFocus() {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const focusHeadingAnd = (action: () => unknown) => () => {
    headingRef.current?.focus();
    void action();
  };
  return { headingRef, focusHeadingAnd };
}

const headingCls = "scroll-mt-24 text-lg font-semibold";

interface ComparisonStatusProps {
  isRunning: boolean;
  options: ComparisonOptionStatus[];
  error: string | null;
  run: ComparisonRunDetails;
  /** What is compared, as in "each state" and "2 of 3 states". */
  noun: string;
  formatOption: (option: ComparisonOptionStatus["option"]) => string;
  focusHeadingAnd: (action: () => unknown) => () => void;
}

function ComparisonStatus({
  isRunning, options, error, run, noun, formatOption, focusHeadingAnd,
}: ComparisonStatusProps) {
  const succeeded = options.filter(o => o.status === "succeeded").length;
  const failed = options.filter(o => o.status === "failed");
  const { runAgain } = run;
  // Until the server answers, the options are those of the run before.
  const percentage = options.length > 0 && !run.isStarting
    ? Math.round(100 * options.reduce((sum, o) => sum + o.progress, 0) / options.length)
    : 0;

  function runningMessage(): string {
    if (run.contactLost) {
      return "We've lost contact with the server. The comparison may still be running, so we'll keep checking.";
    }
    if (run.isStarting || options.length === 0) return "Asking the server to start the comparison.";
    if (options.every(o => o.status === "queued")) return "The comparison is waiting to start.";
    return `The comparison is running. ${countFinished()}.`;
  }

  function countFinished(): string {
    const finished = `${succeeded} of ${options.length} finished`;
    return failed.length > 0 ? `${finished}, ${failed.length} failed` : finished;
  }

  return (
    <>
      {/* The one live region. It stays on the page, because screen readers
          announce changes only in a region they already know. */}
      <div role="status" className="text-sm">
        {isRunning && <p className="mt-4 font-medium">{runningMessage()}</p>}
        {!isRunning && error && (
          <p className="mt-4 rounded-[var(--radius-md)] bg-[var(--color-danger-light)] p-3">
            <strong className="text-[var(--color-danger)]">
              {error === LOST_CONTACT_MESSAGE ? "We lost contact with this comparison." : "We couldn't finish this comparison."}
            </strong>{" "}
            {readableReason(error)}
          </p>
        )}
        {!isRunning && !error && options.length > 0 && (
          <p className="mt-4 font-medium">The comparison has ended. {countFinished()}.</p>
        )}
      </div>

      {isRunning && (
        <div className="mt-2 space-y-2 text-sm text-[var(--color-text-muted)]">
          <p>Each {noun} gets a full simulation. This takes a few minutes, and results appear as they finish.</p>
          <div
            className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--color-gray-200)]"
            role="progressbar"
            aria-label="Comparison progress"
            aria-valuenow={percentage}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className="h-full rounded-full bg-gradient-golden progress-fill-transition"
              style={{ width: `${percentage}%` }}
            />
          </div>
        </div>
      )}

      {/* When every option failed, the error already says why. */}
      {failed.length > 0 && !(error && failed.length === options.length) && (
        <div className="mt-4 rounded-[var(--radius-md)] bg-[var(--color-danger-light)] p-3 text-sm">
          <strong>These failed:</strong>
          <ul className="mt-1 list-disc pl-5">
            {failed.map(o => (
              <li key={o.option}>{formatOption(o.option)}: {readableReason(o.error)}</li>
            ))}
          </ul>
        </div>
      )}

      {runAgain && (
        <button className={`mt-4 ${btnPrimary}`} onClick={focusHeadingAnd(runAgain)}>Run again</button>
      )}
    </>
  );
}

/** The API names unexpected errors for its logs; say something useful instead. */
function readableReason(reason: string | null | undefined): string {
  return !reason || /^Internal (server )?error/i.test(reason)
    ? "Something went wrong on our side. Please try again."
    : reason;
}

/* ============================================ */
/* Annuity comparison                           */
/* ============================================ */

export function AnnuityComparison({ annuityResult }: { annuityResult: AnnuityComparisonResult }) {
  const { annuity_type, annuity_guaranteed_years: years, annuity_total_guaranteed: guaranteed } = annuityResult;
  const labelCls = "text-xs font-medium text-[var(--color-text-light)] uppercase tracking-wider";
  const noteCls = "mt-1 text-xs text-[var(--color-text-muted)]";
  return (
    <div className={sectionCls}>
      <h3 className="text-lg font-semibold mb-4">Annuity comparison</h3>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-[var(--radius-md)] bg-[var(--color-gray-50)] p-4">
          <div className={labelCls}>Annuity median total</div>
          <div className="mt-1 text-xl font-bold text-[var(--color-text)]">{formatCurrency(annuityResult.annuity_median_total_paid)}</div>
          <div className={noteCls}>Median payments before tax</div>
        </div>
        <div className="rounded-[var(--radius-md)] bg-[var(--color-gray-50)] p-4">
          <div className={labelCls}>Portfolio median total</div>
          <div className="mt-1 text-xl font-bold text-[var(--color-text)]">{formatCurrency(annuityResult.simulation_median_total_income)}</div>
          <div className={noteCls}>Median withdrawals after tax, without the annuity</div>
        </div>
        <div className="rounded-[var(--radius-md)] bg-[var(--color-primary-50)] p-4 border border-[var(--color-primary-200)]">
          <div className={labelCls}>Portfolio pays more</div>
          <div className="mt-1 text-xl font-bold text-[var(--color-text)]">{formatPercent(annuityResult.probability_simulation_beats_annuity)}</div>
          <div className={noteCls}>Share of simulated paths</div>
        </div>
      </div>
      {guaranteed !== null && (
        <p className="mt-4 text-sm">
          <strong>Guaranteed total:</strong> {formatCurrency(guaranteed)} before tax, over the {firstYears(years)} of your plan
        </p>
      )}
      <p className="mt-4 text-sm text-[var(--color-text-muted)]">
        {describeAnnuityPayments(annuity_type, years)} Both sides face the same simulated markets and deaths, and stop at the end of your plan. The portfolio pays out only what your spending needs, so it can pay less and still have savings left. We leave out what the annuity costs, the tax on its payments, and those savings.
      </p>
      <div className="mt-4 rounded-[var(--radius-md)] bg-[var(--color-bg-alt)] p-3 text-sm">
        <strong>Modeled summary:</strong> {annuityResult.comparison_summary}
      </div>
    </div>
  );
}

/* ============================================ */
/* State comparison                             */
/* ============================================ */

interface StateComparisonProps {
  params: SimulationInput;
  stateComparisonResult: StateComparisonResult | null;
  isComparingStates: boolean;
  selectedCompareStates: string[];
  options: ComparisonOptionStatus[];
  error: string | null;
  run: ComparisonRunDetails;
  onCompareStates: (states?: string[]) => void;
  onToggleCompareState: (state: string) => void;
  onResetComparison: () => void;
}

export function StateComparison({
  params, stateComparisonResult, isComparingStates, selectedCompareStates, options, error, run,
  onCompareStates, onToggleCompareState, onResetComparison,
}: StateComparisonProps) {
  const { headingRef, focusHeadingAnd } = useHeadingFocus();
  const filteredStates = useMemo(() => US_STATES.filter(s => s !== params.state), [params.state]);
  // Empty until the current state finishes, as savings are measured from it.
  const savings = stateComparisonResult?.tax_savings_vs_base ?? {};

  return (
    <div className={sectionCls}>
      <h3 ref={headingRef} tabIndex={-1} className={headingCls}>Compare states</h3>

      <p className="mt-1 text-sm text-[var(--color-text-muted)]">Compare modeled taxes and outcomes across states.</p>

      {!stateComparisonResult && !isComparingStates && (
        <div className="mt-4 space-y-4">
          <button className={btnSecondary} onClick={focusHeadingAnd(() => onCompareStates())} disabled={isComparingStates}>
            Compare to no-income-tax states
          </button>
          <div className="text-center text-xs text-[var(--color-text-light)]">or select specific states</div>
          <div className="flex flex-wrap gap-1.5">
            {filteredStates.map(state => (
              <button key={state}
                className={`rounded-full px-2.5 py-1 text-xs font-medium transition-all ${
                  selectedCompareStates.includes(state)
                    ? "bg-[var(--color-primary)] text-white"
                    : NO_TAX_STATES.includes(state)
                      ? "bg-[var(--color-success-light)] text-[var(--color-success-text)] hover:bg-[var(--color-success-text)] hover:text-white"
                      : "bg-[var(--color-gray-100)] text-[var(--color-text-muted)] hover:bg-[var(--color-gray-200)]"
                }`}
                onClick={() => onToggleCompareState(state)}
                disabled={!selectedCompareStates.includes(state) && selectedCompareStates.length >= 5}>
                {state}
              </button>
            ))}
          </div>
          {selectedCompareStates.length > 0 && (
            <button className={btnPrimary} onClick={focusHeadingAnd(() => onCompareStates(selectedCompareStates))} disabled={isComparingStates}>
              Compare {selectedCompareStates.length} State{selectedCompareStates.length > 1 ? "s" : ""}
            </button>
          )}
        </div>
      )}

      <ComparisonStatus isRunning={isComparingStates} options={options} error={error} run={run}
        focusHeadingAnd={focusHeadingAnd} noun="state" formatOption={String} />

      {stateComparisonResult && (
        <div className="mt-4 space-y-4">
          <div className="overflow-x-auto">
            <table className="w-full table-auto-style">
              <thead>
                <tr>
                  <th>State</th><th>Total taxes</th><th>Tax savings</th><th>Success rate</th>
                </tr>
              </thead>
              <tbody>
                {[...stateComparisonResult.results]
                  .sort((a, b) => a.total_taxes_median - b.total_taxes_median)
                  .map((r) => (
                  <tr key={r.state} className={r.state === params.state ? "!bg-[var(--color-primary-50)]" : ""}>
                    <td className="font-medium">{r.state}{r.state === params.state && " (current)"}</td>
                    <td>{formatCurrency(r.total_taxes_median)}</td>
                    {savings[r.state] === undefined ? <td>{"\u2014"}</td> : (
                      <td style={{
                        color: savings[r.state] > 0 ? "#10b981" : savings[r.state] < 0 ? "#ef4444" : "inherit",
                        fontWeight: savings[r.state] !== 0 ? 600 : 400,
                      }}>
                        {savings[r.state] > 0 && "+"}{formatCurrency(savings[r.state])}
                      </td>
                    )}
                    <td>{formatPercent(r.success_rate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-[var(--color-text-muted)]">
            Tax savings show modeled lifetime tax differences compared to {params.state}. Positive values are lower modeled taxes than the current state. We work out the saving on each path and show the middle one, so it can differ from the gap between two states&apos; total taxes.
          </p>
          {!isComparingStates && (
            <button className={btnSecondary} onClick={focusHeadingAnd(onResetComparison)}>Compare different states</button>
          )}
        </div>
      )}
    </div>
  );
}

/* ============================================ */
/* SS timing comparison                         */
/* ============================================ */

function topRows<T extends { success_rate: number }>(rows: T[] = []) {
  const highest = Math.max(...rows.map(row => row.success_rate));
  return rows.filter(row => row.success_rate === highest);
}

interface SSTimingComparisonProps {
  ssTimingResult: SSTimingComparisonResult | null;
  isComparingSSTiming: boolean;
  birthYear: number;
  setBirthYear: (year: number) => void;
  piaMonthly: number;
  setPiaMonthly: (pia: number) => void;
  options: ComparisonOptionStatus[];
  error: string | null;
  run: ComparisonRunDetails;
  onCompare: () => void;
  onReset: () => void;
}

export function SSTimingComparison({
  ssTimingResult, isComparingSSTiming, birthYear, setBirthYear, piaMonthly, setPiaMonthly, options, error, run, onCompare, onReset,
}: SSTimingComparisonProps) {
  const { headingRef, focusHeadingAnd } = useHeadingFocus();
  const birthYearId = useId();
  const benefitId = useId();
  // Which age comes out highest is known only once every age has ended.
  const hasEnded = !isComparingSSTiming && !error;
  const amongFinished = options.some(o => o.status === "failed") ? " among the ages that finished" : "";
  const ages = topRows(ssTimingResult?.results).map(row => row.claiming_age);
  const highestSuccessAge = hasEnded && ages.length === 1 ? ages[0] : null;
  const fieldCls = "space-y-1.5";
  const labelCls = "block text-sm font-medium text-[var(--color-text-muted)]";
  const inputCls = "w-full rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white px-3 py-2.5 text-sm transition-colors focus:border-[var(--color-primary)] focus:outline-none";

  return (
    <div className={sectionCls}>
      <h3 ref={headingRef} tabIndex={-1} className={headingCls}>Compare Social Security claiming ages</h3>
      <p className="mt-1 text-sm text-[var(--color-text-muted)]">Compare how different claiming ages affect your lifetime benefits and portfolio.</p>

      {!ssTimingResult && !isComparingSSTiming && (
        <div className="mt-4 space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className={fieldCls}>
              <label htmlFor={birthYearId} className={labelCls}>{SS_TIMING_LABELS.birth_year}</label>
              <input id={birthYearId} type="number" value={birthYear} onChange={(e) => setBirthYear(Number(e.target.value))}
                min={1930} max={2000} className={inputCls} />
              <div className="text-xs text-[var(--color-text-light)]">Used to determine your full retirement age</div>
            </div>
            <div className={fieldCls}>
              <label htmlFor={benefitId} className={labelCls}>{SS_TIMING_LABELS.pia_monthly}</label>
              <div className="flex items-center rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white focus-within:border-[var(--color-primary)]">
                <span className="pl-3 text-sm text-[var(--color-text-light)]">$</span>
                <input id={benefitId} type="number" value={piaMonthly} onChange={(e) => setPiaMonthly(Number(e.target.value))}
                  min={0} max={10000} step={100}
                  className="w-full border-none bg-transparent px-2 py-2.5 text-sm focus:outline-none" />
              </div>
              <div className="text-xs text-[var(--color-text-light)]">Check ssa.gov/myaccount</div>
            </div>
          </div>
          <button className={btnPrimary} onClick={focusHeadingAnd(onCompare)} disabled={isComparingSSTiming || piaMonthly <= 0}>
            Compare claiming ages
          </button>
        </div>
      )}

      <ComparisonStatus isRunning={isComparingSSTiming} options={options} error={error} run={run}
        focusHeadingAnd={focusHeadingAnd} noun="claiming age" formatOption={(age) => `Age ${age}`} />

      {ssTimingResult && (
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap gap-4">
            <div className="rounded-[var(--radius-md)] bg-[var(--color-gray-50)] px-4 py-2 text-sm">
              <span className="text-[var(--color-text-muted)]">Full retirement age: </span>
              <span className="font-semibold">{Math.floor(ssTimingResult.full_retirement_age)} years
                {ssTimingResult.full_retirement_age % 1 > 0 && ` ${Math.round((ssTimingResult.full_retirement_age % 1) * 12)} months`}
              </span>
            </div>
            {hasEnded && (
              <div className="rounded-[var(--radius-md)] bg-[var(--color-success-light)] px-4 py-2 text-sm">
                <span className="text-[var(--color-text-muted)]">Highest modeled success{amongFinished}: </span>
                <span className="font-semibold text-[var(--color-success-text)]">
                  {ages.length > 1 ? `Ages ${ages.join(", ")} tie` : `Age ${highestSuccessAge}`}
                </span>
              </div>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full table-auto-style">
              <thead>
                <tr><th>Age</th><th>Monthly</th><th>Adj</th><th>Success</th><th>Lifetime SS</th><th>Break-even vs 62</th></tr>
              </thead>
              <tbody>
                {ssTimingResult.results.map((r) => (
                  <tr key={r.claiming_age}
                    className={r.claiming_age === highestSuccessAge ? "!bg-[var(--color-success-light)]" : r.claiming_age === Math.round(ssTimingResult.full_retirement_age) ? "!bg-[var(--color-primary-50)]" : ""}>
                    <td className="font-medium">
                      {r.claiming_age}
                      {r.claiming_age === Math.round(ssTimingResult.full_retirement_age) && <span className="ml-1 rounded bg-[var(--color-primary-100)] px-1.5 py-0.5 text-[0.6rem] font-bold text-[var(--color-primary)]">FRA</span>}
                      {r.claiming_age === highestSuccessAge && <span className="ml-1 rounded bg-[var(--color-success-text)] px-1.5 py-0.5 text-[0.6rem] font-bold text-white">Highest success</span>}
                    </td>
                    <td>${r.monthly_benefit.toLocaleString()}/mo</td>
                    <td style={{ color: r.adjustment_factor < 1 ? "#ef4444" : r.adjustment_factor > 1 ? "#10b981" : "inherit" }}>
                      {r.adjustment_factor < 1 ? `-${((1 - r.adjustment_factor) * 100).toFixed(0)}%` : r.adjustment_factor > 1 ? `+${((r.adjustment_factor - 1) * 100).toFixed(0)}%` : "\u2014"}
                    </td>
                    <td>{formatPercent(r.success_rate)}</td>
                    <td>{formatCurrency(r.total_ss_income_median)}</td>
                    <td>{r.breakeven_vs_62 ? `Age ${r.breakeven_vs_62}` : r.claiming_age === 62 ? "\u2014" : "N/A"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-[var(--color-text-muted)]">
            Early claiming permanently reduces your benefit. Delayed claiming (after FRA, up to 70) permanently increases it by 8% per year.
          </p>
          {!isComparingSSTiming && (
            <button className={btnSecondary} onClick={focusHeadingAnd(onReset)}>Change assumptions</button>
          )}
        </div>
      )}
    </div>
  );
}

/* ============================================ */
/* Allocation comparison                        */
/* ============================================ */

interface AllocationComparisonProps {
  allocationResult: AllocationComparisonResult | null;
  isComparingAllocations: boolean;
  /** Each account in a list has its own fund, so a mix would change nothing. */
  hasAccountList: boolean;
  options: ComparisonOptionStatus[];
  error: string | null;
  run: ComparisonRunDetails;
  onCompare: () => void;
  onReset: () => void;
}

export function AllocationComparison({
  allocationResult, isComparingAllocations, hasAccountList, options, error, run, onCompare, onReset,
}: AllocationComparisonProps) {
  const { headingRef, focusHeadingAnd } = useHeadingFocus();
  // Which mix comes out highest is known only once every mix has ended.
  const hasEnded = !isComparingAllocations && !error;
  const amongFinished = options.some(o => o.status === "failed") ? " among the mixes that finished" : "";
  const mixes = topRows(allocationResult?.results).map(row => row.stock_allocation);
  const highestSuccessMix = hasEnded && mixes.length === 1 ? mixes[0] : null;

  return (
    <div className={sectionCls}>
      <h3 ref={headingRef} tabIndex={-1} className={headingCls}>How does asset allocation affect your plan?</h3>
      <p className="mt-1 text-sm text-[var(--color-text-muted)]">Compare different stock/bond mixes under the same assumptions.</p>

      {hasAccountList && (
        <p className="mt-4 rounded-[var(--radius-md)] bg-[var(--color-bg-alt)] p-3 text-sm">
          This isn&apos;t available for a list of accounts, because each account already has its own fund. To compare mixes, edit your inputs and enter one portfolio total instead.
        </p>
      )}

      {!hasAccountList && !allocationResult && !isComparingAllocations && (
        <button className={`mt-4 ${btnPrimary}`} onClick={focusHeadingAnd(onCompare)}>
          Compare allocations
        </button>
      )}

      <ComparisonStatus isRunning={isComparingAllocations} options={options} error={error} run={run}
        focusHeadingAnd={focusHeadingAnd} noun="mix" formatOption={(stocks) => `${Math.round(Number(stocks) * 100)}% stocks`} />

      {allocationResult && (
        <div className="mt-4 space-y-4">
          {hasEnded && <div className="flex flex-wrap gap-4">
            <div className="rounded-[var(--radius-md)] bg-[var(--color-success-light)] px-4 py-2 text-sm">
              <span className="text-[var(--color-text-muted)]">Highest modeled success{amongFinished}: </span>
              <span className="font-semibold text-[var(--color-success-text)]">
                {mixes.length > 1
                  ? `Mixes with ${mixes.map(mix => Math.round(mix * 100) + "%").join(", ")} stocks tie`
                  : `${Math.round(mixes[0] * 100)}% stocks`}
              </span>
            </div>
            {allocationResult.lowest_volatility_allocation !== highestSuccessMix && (
              <div className="rounded-[var(--radius-md)] bg-[var(--color-primary-50)] px-4 py-2 text-sm">
                <span className="text-[var(--color-text-muted)]">Lowest modeled volatility{amongFinished}: </span>
                <span className="font-semibold text-[var(--color-primary)]">{Math.round(allocationResult.lowest_volatility_allocation * 100)}% Stocks</span>
              </div>
            )}
          </div>}
          <div className="overflow-x-auto">
            <table className="w-full table-auto-style">
              <thead>
                <tr><th>Allocation</th><th>Success</th><th>Median final</th><th>5th percentile</th><th>95th percentile</th><th>Volatility</th></tr>
              </thead>
              <tbody>
                {allocationResult.results.map((r) => (
                  <tr key={r.stock_allocation} className={r.stock_allocation === highestSuccessMix ? "!bg-[var(--color-success-light)]" : ""}>
                    <td className="font-medium">
                      {Math.round(r.stock_allocation * 100)}% / {Math.round(r.bond_allocation * 100)}%
                      {r.stock_allocation === highestSuccessMix && <span className="ml-1 rounded bg-[var(--color-success-text)] px-1.5 py-0.5 text-[0.6rem] font-bold text-white">Highest success</span>}
                    </td>
                    <td style={{
                      color: r.success_rate >= 0.9 ? "#10b981" : r.success_rate >= 0.8 ? "#84cc16" : r.success_rate >= 0.7 ? "#eab308" : "#ef4444"
                    }}>{formatPercent(r.success_rate)}</td>
                    <td>{formatCurrency(r.median_final_value)}</td>
                    <td style={{ color: r.percentile_5_final_value <= 0 ? "#ef4444" : "inherit" }}>{formatCurrency(r.percentile_5_final_value)}</td>
                    <td>{formatCurrency(r.percentile_95_final_value)}</td>
                    <td>{(r.volatility * 100).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hasEnded && (
            <p className="text-sm text-[var(--color-text-muted)]">
              {amongFinished && "Of the mixes that finished: "}{allocationResult.comparison_summary}
            </p>
          )}
          {!isComparingAllocations && (
            <button className={btnSecondary} onClick={focusHeadingAnd(onReset)}>Hide results</button>
          )}
        </div>
      )}
    </div>
  );
}
