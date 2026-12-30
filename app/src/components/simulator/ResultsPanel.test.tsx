import { cleanup, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useComparisonContext } from "../../contexts/ComparisonContext";
import { useScenarioContext } from "../../contexts/ScenarioContext";
import { useSimulationContext } from "../../contexts/SimulationContext";
import type { SimulationResult } from "../../lib/api";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS } from "../../lib/constants";
import { balanceAxisRange, ResultsPanel, TaxSummary, YearBreakdownTable, YearDetailPanel } from "./ResultsPanel";

vi.mock("../../contexts/ComparisonContext", () => ({ useComparisonContext: vi.fn() }));
vi.mock("../../contexts/ScenarioContext", () => ({ useScenarioContext: vi.fn() }));
vi.mock("../../contexts/SimulationContext", () => ({ useSimulationContext: vi.fn() }));
// Leave out the Plotly chart, which these tests don't cover.
vi.mock("next/dynamic", () => ({ default: () => function Chart() { return null; } }));

const result = {
  total_withdrawn_median: 900_000,
  total_taxes_median: 120_000,
} as SimulationResult;

describe("Balance axis", () => {
  it("runs to $1,000 when there is nothing to plot", () => {
    expect(balanceAxisRange([0, 0, 0])).toEqual({ range: [0, 1_000] });
  });

  it("is left to Plotly when there is a balance", () => {
    expect(balanceAxisRange([500_000, 0])).toEqual({});
  });
});

describe("TaxSummary", () => {
  it("shows the median of each path's own withdrawals after tax", () => {
    render(<TaxSummary result={{ ...result, net_withdrawn_median: 770_000 }} state="CA" />);

    expect(screen.getByText("Withdrawals after tax").nextSibling).toHaveTextContent("$770K");
    // Not the difference of two medians, which can come from different paths.
    expect(screen.queryByText("$780K")).not.toBeInTheDocument();
    // Income can pay some of the tax, so the two lines above can differ from this one by more.
    expect(screen.getByText(/Income left over after spending pays each year.s tax first/)).toBeInTheDocument();
  });

  it.each([undefined, null])("leaves the line out when the API gives %s", (value) => {
    render(<TaxSummary result={{ ...result, net_withdrawn_median: value }} state="CA" />);

    expect(screen.queryByText("Withdrawals after tax")).not.toBeInTheDocument();
    expect(screen.queryByText(/Income left over after spending/)).not.toBeInTheDocument();
    expect(screen.getByText("$120K")).toBeInTheDocument();
  });

  it("says which withdrawals count as gains", () => {
    render(<TaxSummary result={result} state="CA" />);

    expect(screen.getByText(/from a taxable account, or from savings entered as one total, counts as a gain in full/)).toBeInTheDocument();
    // In Simple mode the savings can be in a 401(k), where a gain is too little.
    expect(screen.getByText(/overstates tax on an ordinary investment account, and can understate it on a 401\(k\) or IRA/)).toBeInTheDocument();
    expect(screen.getByText(/We don.t tax the extra withdrawal that pays the tax, which understates it/)).toBeInTheDocument();
  });

  it("shows what went back into the portfolio", () => {
    render(<TaxSummary result={{ ...result, total_reinvested_median: 45_000 }} state="CA" />);

    expect(screen.getByText("Reinvested").nextSibling).toHaveTextContent("$45K");
    expect(screen.getByText(/dividends and required withdrawals you didn/)).toBeInTheDocument();
  });

  it.each([undefined, null, 0])("leaves reinvestment out when the API gives %s", (value) => {
    render(<TaxSummary result={{ ...result, total_reinvested_median: value }} state="CA" />);

    expect(screen.queryByText("Reinvested")).not.toBeInTheDocument();
    expect(screen.queryByText(/dividends and required withdrawals you didn/)).not.toBeInTheDocument();
  });
});

describe("Yearly tax rate", () => {
  // $30,000 of Social Security and an $80,000 withdrawal, taxed $11,000.
  const year = {
    age: 65, year_index: 0, portfolio_start: 1_000_000, portfolio_end: 920_000, portfolio_return: 0,
    employment_income: 0, social_security: 30_000, pension: 0, dividends: 0, annuity: 0, total_income: 30_000,
    withdrawal: 80_000, federal_tax: 11_000, state_tax: 0, total_tax: 11_000, effective_tax_rate: 0.1, net_income: 99_000,
  };

  it("says what the rate is a share of in the year's details", () => {
    render(
      <YearDetailPanel year={year} selectedYearIndex={0} totalYears={1}
        onClose={() => {}} onPrevious={() => {}} onNext={() => {}} />,
    );

    expect(screen.getByText("Tax rate").nextSibling).toHaveTextContent("10.0%");
    expect(screen.getByText("Total tax as a share of income plus withdrawals")).toBeInTheDocument();
    expect(screen.getByText(/the lines may not add up to the totals or give the tax rate/)).toBeInTheDocument();
    expect(screen.getByText(/The return is the middle one across households still alive with savings at the start of the year\./)).toBeInTheDocument();
  });

  it.each([[6_000, 1], [0, 0], [undefined, 0]])("shows %s reinvested in the year's details only when there is some", (reinvested, shown) => {
    render(
      <YearDetailPanel year={{ ...year, reinvested }} selectedYearIndex={0} totalYears={1}
        onClose={() => {}} onPrevious={() => {}} onNext={() => {}} />,
    );

    expect(screen.queryAllByText("Reinvested")).toHaveLength(shown);
  });

  it.each([[7_650, 1], [0, 0], [null, 0], [undefined, 0]])("shows %s of payroll tax in the year's details only when there is some", (payroll_tax, shown) => {
    render(
      <YearDetailPanel year={{ ...year, payroll_tax }} selectedYearIndex={0} totalYears={1}
        onClose={() => {}} onPrevious={() => {}} onNext={() => {}} />,
    );

    const labels = screen.queryAllByText("Payroll tax");
    expect(labels).toHaveLength(shown);
    if (shown) expect(labels[0].nextSibling).toHaveTextContent("$8K");
  });

  it("says what the rate is a share of under the table", () => {
    render(<YearBreakdownTable result={{ ...result, year_breakdown: [year] }} />);

    expect(screen.getByText("Tax rate", { selector: "th" })).toBeInTheDocument();
    expect(screen.getByText(/plus payroll tax on wages\. Tax rate is that total as a share of income plus withdrawals\./)).toBeInTheDocument();
    expect(screen.getByText(/you can.t work out the rate from the others in its row/)).toBeInTheDocument();
  });
});

describe("Withdrawal rate", () => {
  function renderPanel(balance: number, rate: number, params = DEFAULT_PARAMS) {
    const path = [balance, 0];
    const panelResult = {
      ...result,
      success_rate: 0,
      median_final_value: 0,
      percentiles: { p5: 0, p25: 0, p50: 0, p75: 0, p95: 0 },
      percentile_paths: { p5: path, p25: path, p50: path, p75: path, p95: path },
      initial_withdrawal_rate: rate,
      year_breakdown: [],
    };
    vi.mocked(useSimulationContext).mockReturnValue({
      params,
      annuity: DEFAULT_ANNUITY,
      simulation: { result: panelResult, annuityResult: null, selectedYearIndex: null, setSelectedYearIndex: vi.fn() },
    } as unknown as ReturnType<typeof useSimulationContext>);
    vi.mocked(useScenarioContext).mockReturnValue({ linkCopied: false } as ReturnType<typeof useScenarioContext>);
    vi.mocked(useComparisonContext).mockReturnValue({
      selectedCompareStates: [], birthYear: 1960, piaMonthly: 0,
    } as unknown as ReturnType<typeof useComparisonContext>);
    render(<ResultsPanel onEditInputs={() => {}} onWhatIf={() => {}} />);
    return screen.getByText("Withdrawal rate").nextSibling;
  }

  it("shows a dash when there is no starting portfolio", () => {
    expect(renderPanel(0, 0)).toHaveTextContent(/^—$/);
    expect(screen.getByText("No starting portfolio")).toBeInTheDocument();
    expect(screen.queryByText("From portfolio in year 1")).not.toBeInTheDocument();
  });

  it("offers 10% more savings only when there are some", () => {
    renderPanel(500_000, 4.2);
    expect(screen.getByText("10% more savings").nextSibling).toHaveTextContent("$550K");
    cleanup();
    renderPanel(0, 0, { ...DEFAULT_PARAMS, initial_capital: 0 });
    expect(screen.queryByText("10% more savings")).not.toBeInTheDocument();
    expect(screen.getByText("Spend 10% less")).toBeInTheDocument();
  });

  it.each([[0.01, 0, "0.0%"], [500_000, 4.2, "4.2%"]])("shows the rate for a balance of %s", (balance, rate, text) => {
    expect(renderPanel(balance, rate)).toHaveTextContent(text);
    expect(screen.getByText("From portfolio in year 1")).toBeInTheDocument();
    expect(screen.queryByText("No starting portfolio")).not.toBeInTheDocument();
  });

  it("labels frozen estates and tied zero outcomes", () => {
    renderPanel(500_000, 12);
    expect(screen.getByText(/at death or at age 95/i)).toBeInTheDocument();
    expect(screen.getAllByText("The money ran out")).toHaveLength(5);
  });

  it("counts ties at positive percentiles without mortality", () => {
    renderPanel(500_000, 12, { ...DEFAULT_PARAMS, include_mortality: false });
    const { simulation } = vi.mocked(useSimulationContext).mock.results.at(-1)!.value;
    cleanup();
    simulation.result.percentiles = { p5: 100, p25: 100, p50: 100, p75: 100, p95: 100 };
    render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
    expect(screen.getByText("At least 95% of outcomes are this or higher")).toBeInTheDocument();
    expect(screen.queryByText(/at death/i)).not.toBeInTheDocument();
  });
});

describe("Living households", () => {
  it.each([0.462, 0])("shows a share of %s in both views", (share_alive) => {
    const year = {
      age: 85, year_index: 0, share_alive, portfolio_start: 100, portfolio_end: 100,
      portfolio_return: 0, employment_income: 0, social_security: 12000, pension: 0,
      dividends: 0, annuity: 0, total_income: 12000, withdrawal: 0, federal_tax: 0,
      state_tax: 0, total_tax: 0, effective_tax_rate: 0, net_income: 12000,
    };
    render(<>
      <YearBreakdownTable result={{ ...result, year_breakdown: [year] }} />
      <YearDetailPanel year={year} selectedYearIndex={0} totalYears={1}
        onClose={vi.fn()} onPrevious={vi.fn()} onNext={vi.fn()} />
    </>);
    expect(screen.getAllByText(share_alive ? /46\.2%/ : /nobody alive/i)).toHaveLength(2);
    expect(screen.queryAllByText("$12K")).toHaveLength(share_alive ? 3 : 0);
    if (!share_alive) expect(screen.queryByText("$100")).not.toBeInTheDocument();
  });
});
