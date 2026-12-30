"use client";

import { useEffect, useMemo } from "react";
import { IconArrowDown, IconArrowUp, IconPigMoney, IconClock, IconFileText, IconChartBar, IconShield, type Icon } from "@tabler/icons-react";
import dynamic from "next/dynamic";
import type { SimulationInput, SimulationResult } from "../../lib/api";
import { colors, chartColors } from "../../lib/design-tokens";
import {
  ASSUMED_INFLATION,
  benefitLimits, delayGain, earningsOverlap, earningsWarning, receivesSocialSecurity, withdrawalLimits,
  formatCurrency,
  formatPercent,
  getSuccessRateInterpretation,
} from "../../lib/simulatorUtils";
import { useSimulationContext } from "../../contexts/SimulationContext";
import { useComparisonContext } from "../../contexts/ComparisonContext";
import { useScenarioContext } from "../../contexts/ScenarioContext";
import {
  AnnuityComparison,
  StateComparison,
  SSTimingComparison,
  AllocationComparison,
} from "./ComparisonPanel";

// Dynamic import Plotly to avoid SSR issues
const Plot = dynamic(() => import("react-plotly.js"), { ssr: false });

interface ResultsPanelProps {
  onEditInputs: () => void;
  onWhatIf: (modifier: Partial<SimulationInput>) => void;
}

const sectionCls = "section-card";

export function ResultsPanel({ onEditInputs, onWhatIf }: ResultsPanelProps) {
  const { params, simulation, spouse, activeHoldings = [] } = useSimulationContext();
  const comparisons = useComparisonContext();
  const { setBirthYear, setPiaMonthly } = comparisons;
  useEffect(() => {
    setBirthYear?.(new Date().getFullYear() - params.current_age);
    setPiaMonthly?.(params.social_security_monthly);
  }, [params.current_age, params.social_security_monthly, setBirthYear, setPiaMonthly]);
  const limits = [...benefitLimits(params, spouse), ...withdrawalLimits(params, spouse, activeHoldings)];
  const years = params.max_age - params.current_age;
  const earningsTest = (params.social_security_monthly && earningsOverlap(params, params.current_age, years)) ||
    (params.has_spouse && spouse?.social_security_monthly && earningsOverlap(spouse, spouse.age, years));
  if (earningsTest) limits.push(earningsWarning);
  const scenarios = useScenarioContext();

  const result = simulation.result!;
  const hasTenYearHorizon = result.percentile_paths.p50.length > 10;
  // A share of nothing has no meaning; the API sends 0.
  const hasStartingPortfolio = result.percentile_paths.p50[0] !== 0;
  const { annuityResult, selectedYearIndex, setSelectedYearIndex } = simulation;

  const interpretation = useMemo(() => getSuccessRateInterpretation(result.success_rate), [result.success_rate]);
  const successColor = useMemo(() => {
    if (result.success_rate >= 0.9) return "#10b981";
    if (result.success_rate >= 0.75) return "#f59e0b";
    return "#ef4444";
  }, [result.success_rate]);
  // Guard against a degenerate result with missing path data so the panel
  // degrades to an empty chart instead of crashing the results view.
  const medianPath = useMemo(() => result.percentile_paths?.p50 ?? [], [result.percentile_paths]);
  const ages = useMemo(() => medianPath.map((_, i) => params.current_age + i), [medianPath, params.current_age]);

  return (
    <div className="space-y-6">
      {/* Actions row */}
      <div className="flex flex-wrap items-center gap-3">
        <button className="inline-flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white px-4 py-2.5 text-sm font-medium text-[var(--color-text-muted)] shadow-[var(--shadow-sm)] transition-all hover:bg-[var(--color-gray-50)] hover:text-[var(--color-text)] hover:shadow-[var(--shadow-md)]" onClick={onEditInputs}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4"><path d="M19 12H5M12 19l-7-7 7-7" /></svg>
          Edit inputs
        </button>
        <button className="inline-flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-white px-4 py-2.5 text-sm font-medium text-[var(--color-text-muted)] shadow-[var(--shadow-sm)] transition-all hover:bg-[var(--color-gray-50)] hover:text-[var(--color-text)] hover:shadow-[var(--shadow-md)]" onClick={scenarios.copyLinkToClipboard}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-4 w-4">
            <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
            <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
          </svg>
          {scenarios.linkCopied ? "Link copied!" : "Copy link"}
        </button>
      </div>

      {/* Success banner */}
      <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-border-light)] bg-[var(--color-bg-card)] shadow-[var(--shadow-sm)]">
        <div className="h-1.5" style={{ background: `linear-gradient(90deg, ${interpretation.color}, ${interpretation.color}88)` }} />
        <div className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-lg font-bold" style={{ color: interpretation.color }}>{interpretation.label}</span>
            <span className="rounded-full px-3 py-1 text-sm font-bold" style={{ color: interpretation.color, background: `${interpretation.color}12` }}>{formatPercent(result.success_rate)}</span>
          </div>
          <p className="mt-1.5 text-sm text-[var(--color-text-muted)]">{interpretation.description}</p>
        </div>
      </div>

      {/* Metrics grid */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="metric-card metric-card-primary" style={{ borderColor: successColor }}>
          <div className="text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--color-text-light)]">Success rate</div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums" style={{ color: successColor }}>{formatPercent(result.success_rate)}</div>
          <div className="mt-1 text-xs text-[var(--color-text-muted)]">Probability of not running out</div>
        </div>
        <div className="metric-card">
          <div className="text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--color-text-light)]">Withdrawal rate</div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-[var(--color-text)]">{hasStartingPortfolio ? `${result.initial_withdrawal_rate.toFixed(1)}%` : "—"}</div>
          <div className="mt-1 text-xs text-[var(--color-text-muted)]">{hasStartingPortfolio ? "From portfolio in year 1" : "No starting portfolio"}</div>
        </div>
        <div className="metric-card">
          <div className="text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--color-text-light)]">Median final</div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-[var(--color-text)]">{formatCurrency(result.median_final_value)}</div>
          <div className="mt-1 text-xs text-[var(--color-text-muted)]">50th pctl at age {params.max_age}</div>
        </div>
        <div className="metric-card">
          <div className="text-[0.65rem] font-semibold uppercase tracking-wider text-[var(--color-text-light)]">10-yr depletion risk</div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-[var(--color-text)]">{hasTenYearHorizon ? formatPercent(result.prob_10_year_failure) : "—"}</div>
          <div className="mt-1 text-xs text-[var(--color-text-muted)]">{hasTenYearHorizon ? "Depletion within 10 years" : "Requires a horizon of at least 10 years"}</div>
        </div>
      </div>

      <p className="text-xs text-[var(--color-text-muted)]">
        Spending and Social Security rise {formatPercent(ASSUMED_INFLATION)}{" "}a year with inflation. Pensions and annuity payments don&apos;t. Balances are in future dollars, so they buy less than the same amount today.
      </p>

      {/* Portfolio chart */}
      {limits.length > 0 && <section className={sectionCls}>
        <h3>What the simulator leaves out</h3>
        {limits.map(text => <p key={text} className="mt-2 text-sm">{text}</p>)}
      </section>}
      {medianPath.length > 0 && (
        <PortfolioChart result={result} ages={ages} selectedYearIndex={selectedYearIndex} setSelectedYearIndex={setSelectedYearIndex} />
      )}

      {/* Year detail */}
      {selectedYearIndex !== null && result.year_breakdown[selectedYearIndex] && (
        <YearDetailPanel year={result.year_breakdown[selectedYearIndex]} selectedYearIndex={selectedYearIndex}
          totalYears={result.year_breakdown.length} onClose={() => setSelectedYearIndex(null)}
          onPrevious={() => setSelectedYearIndex(Math.max(0, selectedYearIndex - 1))}
          onNext={() => setSelectedYearIndex(Math.min(result.year_breakdown.length - 1, selectedYearIndex + 1))} />
      )}

      <OutcomeDistribution result={result} />
      <TaxSummary result={result} state={params.state} />

      {result.year_breakdown.length > 0 && <YearBreakdownTable result={result} />}

      {annuityResult && <AnnuityComparison annuityResult={annuityResult} />}

      <StateComparison params={params} stateComparisonResult={comparisons.stateComparisonResult}
        isComparingStates={comparisons.isComparingStates} selectedCompareStates={comparisons.selectedCompareStates}
        onCompareStates={comparisons.handleCompareStates} onToggleCompareState={comparisons.toggleCompareState}
        onResetComparison={() => { comparisons.setStateComparisonResult(null); comparisons.setSelectedCompareStates([]); }} />

      {receivesSocialSecurity(params.current_age, params.social_security_start_age) ?
        <p>You can’t compare claiming ages once you receive Social Security.</p> : <>
      {!earningsTest && comparisons.piaMonthly > 0 && earningsOverlap(params, params.current_age, years, 62, comparisons.birthYear) && <p>{earningsWarning}</p>}
      <SSTimingComparison ssTimingResult={comparisons.ssTimingResult} isComparingSSTiming={comparisons.isComparingSSTiming}
        birthYear={comparisons.birthYear} setBirthYear={comparisons.setBirthYear} piaMonthly={comparisons.piaMonthly} setPiaMonthly={comparisons.setPiaMonthly}
        onCompare={comparisons.handleCompareSSTimings} onReset={() => comparisons.setSSTimingResult(null)} />
      </>}

      <AllocationComparison allocationResult={comparisons.allocationResult} isComparingAllocations={comparisons.isComparingAllocations}
        onCompare={comparisons.handleCompareAllocations} onReset={() => comparisons.setAllocationResult(null)} />

      {result.median_depletion_age && (
        <div className="flex gap-3 rounded-[var(--radius-md)] border border-[var(--color-warning)] bg-[var(--color-warning-light)] p-4 text-sm">
          <span className="mt-0.5 flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-full bg-[var(--color-warning-text)] text-xs font-bold text-white">!</span>
          <div>
            <strong>Depletion risk:</strong> In scenarios where the portfolio is depleted, the median depletion occurs at age {result.median_depletion_age}. Modeled alternatives to test include lower spending, later retirement, or higher guaranteed income.
          </div>
        </div>
      )}

      <WhatIfScenarios params={params} onWhatIf={onWhatIf} />
      <NextStepsCTA hasAnnuity={params.has_annuity} />
    </div>
  );
}

/* ============================================ */
/* Sub-components                               */
/* ============================================ */

/**
 * The balance axis. With nothing to show, Plotly picks $0 to $1 and labels
 * 80 cents "$800m", which reads as $800 million, so give it a $1,000 axis.
 */
export function balanceAxisRange(highest: number[]): { range?: [number, number] } {
  return Math.max(0, ...highest) < 1 ? { range: [0, 1_000] } : {};
}

function PortfolioChart({ result, ages, selectedYearIndex, setSelectedYearIndex }: {
  result: SimulationResult; ages: number[]; selectedYearIndex: number | null; setSelectedYearIndex: (index: number | null) => void;
}) {
  const chartData = useMemo(() => [
    { x: ages, y: result.percentile_paths.p95, type: "scatter" as const, mode: "lines" as const, line: { color: "rgba(217,119,6,0.4)", width: 1, dash: "dot" as const }, name: "95th percentile", legendgroup: "outer", hoverinfo: "skip" as const },
    { x: ages, y: result.percentile_paths.p5, type: "scatter" as const, mode: "lines" as const, fill: "tonexty" as const, fillcolor: "rgba(217,119,6,0.08)", line: { color: "rgba(217,119,6,0.4)", width: 1, dash: "dot" as const }, name: "5th percentile", legendgroup: "outer", hoverinfo: "skip" as const },
    { x: ages, y: result.percentile_paths.p75, type: "scatter" as const, mode: "lines" as const, line: { color: "rgba(217,119,6,0.6)", width: 1.5 }, name: "75th percentile", legendgroup: "inner", hoverinfo: "skip" as const },
    { x: ages, y: result.percentile_paths.p25, type: "scatter" as const, mode: "lines" as const, fill: "tonexty" as const, fillcolor: "rgba(217,119,6,0.15)", line: { color: "rgba(217,119,6,0.6)", width: 1.5 }, name: "25th percentile", legendgroup: "inner", hoverinfo: "skip" as const },
    { x: ages, y: result.percentile_paths.p50, type: "scatter" as const, mode: "lines" as const, line: { color: chartColors.primary, width: 3 }, name: "Median (50th)", hoverinfo: "skip" as const },
    {
      x: ages, y: result.percentile_paths.p50, type: "scatter" as const, mode: "markers" as const,
      marker: { size: 20, color: "transparent" }, showlegend: false,
      hovertemplate: ages.map((age, i) => {
        const p95 = result.percentile_paths.p95[i]; const p75 = result.percentile_paths.p75[i];
        const p50 = result.percentile_paths.p50[i]; const p25 = result.percentile_paths.p25[i];
        const p5 = result.percentile_paths.p5[i];
        return `<b>Age ${age}</b> (Year ${i + 1})<br><span style="color:#9a3412">95th:</span> ${formatCurrency(p95)}<br><span style="color:#c2410c">75th:</span> ${formatCurrency(p75)}<br><span style="color:#d97706"><b>Median:</b></span> <b>${formatCurrency(p50)}</b><br><span style="color:#c2410c">25th:</span> ${formatCurrency(p25)}<br><span style="color:#9a3412">5th:</span> ${formatCurrency(p5)}<extra></extra>`;
      }),
    },
  ], [ages, result.percentile_paths]);

  const layout = useMemo(() => ({
    autosize: true, height: 420, margin: { l: 80, r: 40, t: 40, b: 60 },
    font: { family: "DM Sans, system-ui, sans-serif", size: 12 },
    xaxis: { title: { text: "Age", font: { family: "DM Sans, system-ui, sans-serif", size: 14 } }, gridcolor: colors.gray200, tickfont: { family: "DM Sans, system-ui, sans-serif", size: 12 }, showgrid: true, zeroline: false },
    yaxis: { title: { text: "Portfolio value", font: { family: "DM Sans, system-ui, sans-serif", size: 14 } }, gridcolor: colors.gray200, tickformat: "$~s", tickfont: { family: "DM Sans, system-ui, sans-serif", size: 12 }, rangemode: "tozero" as const, ...balanceAxisRange(result.percentile_paths.p95), showgrid: true, zeroline: true, zerolinecolor: colors.gray300 },
    legend: { x: 0.5, y: 1.15, xanchor: "center" as const, orientation: "h" as const, font: { family: "DM Sans, system-ui, sans-serif", size: 11 }, bgcolor: "rgba(255,255,255,0.9)", bordercolor: colors.gray200, borderwidth: 1, itemclick: "toggle" as const, itemdoubleclick: "toggleothers" as const },
    paper_bgcolor: "transparent", plot_bgcolor: "transparent", hovermode: "x unified" as const,
    hoverlabel: { bgcolor: "white", bordercolor: colors.gray300, font: { family: "DM Sans, system-ui, sans-serif", size: 13, color: colors.gray800 }, align: "left" as const },
    shapes: selectedYearIndex !== null ? [{ type: "line" as const, x0: ages[selectedYearIndex], x1: ages[selectedYearIndex], y0: 0, y1: 1, yref: "paper" as const, line: { color: chartColors.primary, width: 2, dash: "dash" as const } }] : [],
  }), [ages, selectedYearIndex, result.percentile_paths]);

  return (
    <div className={sectionCls}>
      <div className="mb-4 flex items-baseline justify-between">
        <h3 className="text-lg font-semibold">Portfolio value over time</h3>
        <span className="text-xs text-[var(--color-text-light)]">Click chart for year details</span>
      </div>
      <div className="plotly-chart-wrapper -mx-2">
        <Plot data={chartData} layout={layout} config={{ responsive: true, displayModeBar: false, scrollZoom: false }} style={{ width: "100%" }}
          onClick={(event: { points?: Array<{ pointIndex?: number }> }) => {
            if (event.points && event.points.length > 0) {
              const pointIndex = event.points[0].pointIndex;
              if (typeof pointIndex === "number" && pointIndex < result.year_breakdown.length) setSelectedYearIndex(pointIndex);
            }
          }} />
      </div>
    </div>
  );
}

function DetailRow({ label, value, highlight }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className={`flex justify-between py-1 text-sm ${highlight ? "font-semibold border-t border-[var(--color-border)]" : ""}`}>
      <span className="text-[var(--color-text-muted)]">{label}</span>
      <span className="text-[var(--color-text)]">{value}</span>
    </div>
  );
}

export function YearDetailPanel({ year, selectedYearIndex, totalYears, onClose, onPrevious, onNext }: {
  year: SimulationResult["year_breakdown"][0]; selectedYearIndex: number; totalYears: number;
  onClose: () => void; onPrevious: () => void; onNext: () => void;
}) {
  return (
    <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--color-primary-200)] bg-[var(--color-bg-card)] shadow-[var(--shadow-md)]">
      <div className="border-b border-[var(--color-primary-100)] bg-[var(--color-primary-50)] px-6 py-3">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-semibold text-[var(--color-primary-dark)]">Age {year.age} details</h3>
          <button className="flex h-7 w-7 items-center justify-center rounded-full text-[var(--color-primary)] hover:bg-[var(--color-primary-100)]" onClick={onClose} aria-label="Close">&times;</button>
        </div>
      </div>
      <div className="p-6">
      <div className="grid gap-6 sm:grid-cols-3">
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-light)] mb-2">Portfolio</h4>
          <DetailRow label="Start of year" value={formatCurrency(year.portfolio_start)} />
          <DetailRow label="End of year" value={formatCurrency(year.portfolio_end)} />
          <DetailRow label="Return" value={`${(year.portfolio_return * 100).toFixed(1)}%`} />
        </div>
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-light)] mb-2">Income</h4>
          {year.employment_income > 0 && <DetailRow label="Employment" value={formatCurrency(year.employment_income)} />}
          {year.social_security > 0 && <DetailRow label="Social Security" value={formatCurrency(year.social_security)} />}
          {year.pension > 0 && <DetailRow label="Pension" value={formatCurrency(year.pension)} />}
          {year.dividends > 0 && <DetailRow label="Dividends" value={formatCurrency(year.dividends)} />}
          {year.annuity > 0 && <DetailRow label="Annuity" value={formatCurrency(year.annuity)} />}
          <DetailRow label="Total income" value={formatCurrency(year.total_income)} highlight />
        </div>
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[var(--color-text-light)] mb-2">Withdrawals & Taxes</h4>
          <DetailRow label="Withdrawal" value={formatCurrency(year.withdrawal)} />
          {!!year.reinvested && <DetailRow label="Reinvested" value={formatCurrency(year.reinvested)} />}
          <DetailRow label="Federal tax" value={formatCurrency(year.federal_tax)} />
          <DetailRow label="State tax" value={formatCurrency(year.state_tax)} />
          {!!year.payroll_tax && <DetailRow label="Payroll tax" value={formatCurrency(year.payroll_tax)} />}
          <DetailRow label="Total tax" value={formatCurrency(year.total_tax)} highlight />
          <DetailRow label="Tax rate" value={`${(year.effective_tax_rate * 100).toFixed(1)}%`} />
          <p className="mt-1 text-xs text-[var(--color-text-light)]">Total tax as a share of income plus withdrawals</p>
        </div>
      </div>
      <p className="mt-4 text-xs text-[var(--color-text-light)]">Each figure is the middle one across all paths, so the lines may not add up to the totals or give the tax rate. The return is the middle one across households still alive with savings at the start of the year.</p>
      <div className="mt-4 flex justify-between">
        <button className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white px-4 py-1.5 text-sm font-medium text-[var(--color-text-muted)] transition-all hover:bg-[var(--color-gray-50)] disabled:opacity-40" disabled={selectedYearIndex === 0} onClick={onPrevious}>
          &larr; Previous
        </button>
        <button className="rounded-[var(--radius-sm)] border border-[var(--color-border)] bg-white px-4 py-1.5 text-sm font-medium text-[var(--color-text-muted)] transition-all hover:bg-[var(--color-gray-50)] disabled:opacity-40" disabled={selectedYearIndex === totalYears - 1} onClick={onNext}>
          Next &rarr;
        </button>
      </div>
      </div>
    </div>
  );
}

function OutcomeDistribution({ result }: { result: SimulationResult }) {
  return (
    <div className={sectionCls}>
      <h3 className="text-lg font-semibold mb-4">Outcome distribution</h3>
      <div className="overflow-x-auto">
        <table className="w-full table-auto-style">
          <thead><tr><th>Percentile</th><th>Final portfolio</th><th>Interpretation</th></tr></thead>
          <tbody>
            <tr><td>5th (conservative)</td><td>{formatCurrency(result.percentiles.p5)}</td><td className="text-[var(--color-text-muted)]">95% of outcomes exceed this</td></tr>
            <tr><td>25th</td><td>{formatCurrency(result.percentiles.p25)}</td><td className="text-[var(--color-text-muted)]">75% of outcomes are better</td></tr>
            <tr className="!bg-[var(--color-primary-50)] font-semibold"><td>50th (median)</td><td>{formatCurrency(result.percentiles.p50)}</td><td className="text-[var(--color-text-muted)]">The "typical" outcome</td></tr>
            <tr><td>75th</td><td>{formatCurrency(result.percentiles.p75)}</td><td className="text-[var(--color-text-muted)]">25% of outcomes are better</td></tr>
            <tr><td>95th (optimistic)</td><td>{formatCurrency(result.percentiles.p95)}</td><td className="text-[var(--color-text-muted)]">Only 5% exceed this</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function TaxSummary({ result, state }: { result: SimulationResult; state: string }) {
  return (
    <div className={sectionCls}>
      <h3 className="text-lg font-semibold mb-4">Tax summary (median)</h3>
      <div className="space-y-2">
        {[
          ["Total withdrawals", formatCurrency(result.total_withdrawn_median)],
          ...(result.total_reinvested_median
            ? [["Reinvested", formatCurrency(result.total_reinvested_median)]]
            : []),
          ["Total taxes paid", formatCurrency(result.total_taxes_median)],
          ...(result.net_withdrawn_median == null
            ? []
            : [["Withdrawals after tax", formatCurrency(result.net_withdrawn_median)]]),
        ].map(([label, value]) => (
          <div key={label} className="flex justify-between py-1.5 text-sm">
            <span className="text-[var(--color-text-muted)]">{label}</span>
            <span className="font-medium text-[var(--color-text)]">{value}</span>
          </div>
        ))}
      </div>
      {!!result.total_reinvested_median && (
        <p className="mt-3 text-xs text-[var(--color-text-light)]">
          Reinvested is dividends and required withdrawals you didn&apos;t need to spend, put back into the portfolio. Withdrawals after tax leaves out required withdrawals that were put back.
        </p>
      )}
      {result.net_withdrawn_median != null && (
        <p className="mt-3 text-xs text-[var(--color-text-light)]">
          Income left over after spending pays each year&apos;s tax first, then that year&apos;s withdrawals do. If the portfolio runs out, the rest of your income pays what&apos;s left of the tax.
        </p>
      )}
      <p className="mt-3 text-xs text-[var(--color-text-light)]">
        PolicyEngine-US works out federal and {state}{" "}income tax, and the payroll taxes taken from wages. All of a stock fund&apos;s dividends get the lower qualified rates, which understates tax a little. What you take to spend from a taxable account, or from savings entered as one total, counts as a gain in full. That overstates tax on an ordinary investment account, and can understate it on a 401(k) or IRA. We don&apos;t tax the extra withdrawal that pays the tax, which understates it.
      </p>
    </div>
  );
}

export function YearBreakdownTable({ result }: { result: SimulationResult }) {
  return (
    <div className={sectionCls}>
      <details>
        <summary className="cursor-pointer">
          <h3 className="inline text-lg font-semibold">Year-by-year breakdown (median)</h3>
          <span className="ml-2 text-xs text-[var(--color-text-light)]">Click to expand</span>
        </summary>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full table-auto-style">
            <thead><tr><th>Age</th><th>Start</th><th>Income</th><th>Withdrawal</th><th>Taxes</th><th>Tax rate</th><th>End</th></tr></thead>
            <tbody>
              {result.year_breakdown.map((year) => (
                <tr key={year.year_index}>
                  <td>{year.age}</td>
                  <td>{formatCurrency(year.portfolio_start)}</td>
                  <td title={`Employment: ${formatCurrency(year.employment_income)}, SS: ${formatCurrency(year.social_security)}`}>{formatCurrency(year.total_income)}</td>
                  <td>{formatCurrency(year.withdrawal)}</td>
                  <td>{formatCurrency(year.total_tax)}</td>
                  <td>{(year.effective_tax_rate * 100).toFixed(1)}%</td>
                  <td style={{ color: year.portfolio_end <= 0 ? "#ef4444" : "inherit", fontWeight: year.portfolio_end <= 0 ? 600 : 400 }}>{formatCurrency(year.portfolio_end)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-[var(--color-text-light)]">
          Taxes are federal and state income tax, plus payroll tax on wages. Tax rate is that total as a share of income plus withdrawals. Each figure is the middle one across all paths, so you can&apos;t work out the rate from the others in its row.
        </p>
      </details>
    </div>
  );
}

function ScenarioIcon({ icon: Component }: { icon: Icon }) {
  return <Component size={20} stroke={1.75} />;
}

function WhatIfScenarios({ params, onWhatIf }: { params: SimulationInput; onWhatIf: (mod: Partial<SimulationInput>) => void }) {
  return (
    <div className={sectionCls}>
      <h3 className="text-lg font-semibold">Explore scenarios</h3>
      <p className="mt-1 text-sm text-[var(--color-text-muted)]">See how changes affect your success rate</p>
      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          { label: "Spend 10% less", value: `${formatCurrency(Math.round(params.annual_spending * 0.9))}/yr`, icon: IconArrowDown, mod: { annual_spending: Math.round(params.annual_spending * 0.9) } },
          { label: "Spend 10% more", value: `${formatCurrency(Math.round(params.annual_spending * 1.1))}/yr`, icon: IconArrowUp, mod: { annual_spending: Math.round(params.annual_spending * 1.1) } },
          // 10% more than nothing is nothing.
          ...(params.initial_capital === 0 ? [] : [{ label: "10% more savings", value: formatCurrency(Math.round((params.initial_capital ?? 0) * 1.1)), icon: IconPigMoney, mod: { initial_capital: Math.round((params.initial_capital ?? 0) * 1.1) } }]),
          ...(params.social_security_monthly > 0 && params.current_age < params.social_security_start_age && params.social_security_start_age < 70
            ? [{ label: "Delay SS to 70", value: `+${delayGain(params.current_age, params.social_security_start_age)}% benefit`, icon: IconClock, mod: { social_security_start_age: 70 } }] : []),
        ].map(({ label, value, icon, mod }) => (
          <button key={label}
            className="flex flex-col items-center gap-2 rounded-[var(--radius-md)] border border-[var(--color-border-light)] bg-[var(--color-bg-card)] p-4 text-center transition-all hover:border-[var(--color-primary-200)] hover:shadow-[var(--shadow-md)] hover:-translate-y-0.5"
            onClick={() => onWhatIf(mod)}>
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-[var(--color-primary-50)] text-[var(--color-primary)]" aria-hidden="true"><ScenarioIcon icon={icon} /></span>
            <span className="text-sm font-medium text-[var(--color-text)]">{label}</span>
            <span className="text-xs font-semibold text-[var(--color-primary)]">{value}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function NextStepsCTA({ hasAnnuity }: { hasAnnuity: boolean }) {
  return (
    <div className={sectionCls}>
      <h3 className="text-lg font-semibold mb-4">Take the next step</h3>
      <div className="space-y-3">
        {[
          { href: "https://www.ssa.gov/prepare/plan-retirement", icon: IconFileText, title: "Social Security rules", desc: "Read the official claiming-age and benefit-adjustment documentation." },
          { href: "https://www.irs.gov/retirement-plans", icon: IconChartBar, title: "Retirement tax rules", desc: "Review IRS material on retirement plans and taxable distributions." },
          ...(hasAnnuity ? [{ href: "https://www.consumerfinance.gov/consumer-tools/retirement/before-you-claim/", icon: IconShield, title: "Retirement income resources", desc: "See public consumer education material before comparing income products." }] : []),
        ].map(({ href, icon, title, desc }) => (
          <a key={href} href={href} target="_blank" rel="noopener noreferrer"
            className="group flex items-center gap-4 rounded-[var(--radius-md)] border border-[var(--color-border-light)] bg-white p-4 transition-all hover:border-[var(--color-primary-200)] hover:shadow-[var(--shadow-md)]">
            <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--color-primary-50)] text-[var(--color-primary)] transition-colors group-hover:bg-[var(--color-primary-100)]" aria-hidden="true"><ScenarioIcon icon={icon} /></span>
            <div className="flex-1">
              <div className="font-semibold text-[var(--color-text)]">{title}</div>
              <div className="text-sm text-[var(--color-text-muted)]">{desc}</div>
            </div>
            <span className="text-[var(--color-text-light)] transition-transform group-hover:translate-x-0.5" aria-hidden="true">&rarr;</span>
          </a>
        ))}
      </div>
      <p className="mt-4 text-xs text-[var(--color-text-light)]">
        These are educational resources, not endorsements.
      </p>
    </div>
  );
}
