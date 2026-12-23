import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SimulationResult } from "../../lib/api";
import { TaxSummary, YearBreakdownTable, YearDetailPanel } from "./ResultsPanel";

const result = {
  total_withdrawn_median: 900_000,
  total_taxes_median: 120_000,
} as SimulationResult;

describe("TaxSummary", () => {
  it("shows the median of each path's own withdrawals after tax", () => {
    render(<TaxSummary result={{ ...result, net_withdrawn_median: 770_000 }} state="CA" />);

    expect(screen.getByText("Withdrawals after tax").nextSibling).toHaveTextContent("$770K");
    // Not the difference of two medians, which can come from different paths.
    expect(screen.queryByText("$780K")).not.toBeInTheDocument();
    // Wage tax can make the two lines above differ from this one by more.
    expect(screen.getByText(/Wages and other income pay any tax/)).toBeInTheDocument();
  });

  it.each([undefined, null])("leaves the line out when the API gives %s", (value) => {
    render(<TaxSummary result={{ ...result, net_withdrawn_median: value }} state="CA" />);

    expect(screen.queryByText("Withdrawals after tax")).not.toBeInTheDocument();
    expect(screen.queryByText(/Wages and other income pay any tax/)).not.toBeInTheDocument();
    expect(screen.getByText("$120K")).toBeInTheDocument();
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
    expect(screen.getByText("Tax as a share of income plus withdrawals")).toBeInTheDocument();
  });

  it("says what the rate is a share of under the table", () => {
    render(<YearBreakdownTable result={{ ...result, year_breakdown: [year] }} />);

    expect(screen.getByText("Tax rate", { selector: "th" })).toBeInTheDocument();
    expect(screen.getByText("Tax rate is tax as a share of income plus withdrawals.")).toBeInTheDocument();
  });
});
