import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AnnuityComparisonResult } from "../../lib/simulatorUtils";
import { AnnuityComparison } from "./ComparisonPanel";

function renderComparison(result: Partial<AnnuityComparisonResult>) {
  const { container } = render(<AnnuityComparison annuityResult={{
    annuity_type: "life_only",
    annuity_guaranteed_years: 0,
    annuity_total_guaranteed: null,
    annuity_median_total_paid: 684_000,
    simulation_median_total_income: 20_000,
    probability_simulation_beats_annuity: 0.3,
    comparison_summary: "Summary",
    ...result,
  } as AnnuityComparisonResult} />);
  return container;
}

describe("Annuity comparison", () => {
  it("says what each side counts", () => {
    renderComparison({});
    const annuity = screen.getByText("Annuity median total").parentElement;
    expect(annuity).toHaveTextContent("$684K");
    expect(annuity).toHaveTextContent("Median payments before tax");
    const portfolio = screen.getByText("Portfolio median total").parentElement;
    expect(portfolio).toHaveTextContent("Median withdrawals after tax, without the annuity");
    expect(screen.getByText(/so it can pay less and still have savings left/)).toBeInTheDocument();
    expect(screen.getByText("Portfolio pays more").parentElement).toHaveTextContent("Share of simulated paths");
  });

  it("shows no guaranteed total for a life-only annuity", () => {
    const panel = renderComparison({});
    expect(panel).not.toHaveTextContent("Guaranteed total");
    expect(panel).toHaveTextContent("pays while you're alive, and guarantees nothing after that");
  });

  it.each([
    ["life_with_guarantee", 15, 540_000, "$540K before tax, over the first 15 years of your plan"],
    ["fixed_period", 1, 36_000, "$36K before tax, over the first year of your plan"],
  ] as const)("shows a %s annuity's guaranteed total as its own figure", (annuity_type, years, total, text) => {
    const panel = renderComparison({ annuity_type, annuity_guaranteed_years: years, annuity_total_guaranteed: total });
    expect(panel).toHaveTextContent(`Guaranteed total: ${text}`);
  });
});
