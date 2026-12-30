import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SimulationResult } from "../../lib/api";
import { TaxSummary } from "./ResultsPanel";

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
  });

  it.each([undefined, null])("leaves the line out when the API gives %s", (value) => {
    render(<TaxSummary result={{ ...result, net_withdrawn_median: value }} state="CA" />);

    expect(screen.queryByText("Withdrawals after tax")).not.toBeInTheDocument();
    expect(screen.getByText("$120K")).toBeInTheDocument();
  });
});
