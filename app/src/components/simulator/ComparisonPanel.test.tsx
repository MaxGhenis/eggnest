import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { AnnuityComparisonResult } from "../../lib/simulatorUtils";
import { AnnuityComparison } from "./ComparisonPanel";

it("says the portfolio's side leaves the annuity out", () => {
  const annuityResult = {
    annuity_total_guaranteed: 12_000,
    simulation_median_total_income: 20_000,
    probability_simulation_beats_annuity: 1,
    comparison_summary: "Summary",
  } as AnnuityComparisonResult;
  render(<AnnuityComparison annuityResult={annuityResult} guaranteeYears={1} />);

  const total = screen.getByText("Portfolio median total").parentElement;
  expect(total).toHaveTextContent("Median withdrawals after tax, without the annuity");
  expect(screen.getByText("Before tax, over 1 year guarantee period")).toBeInTheDocument();
});
