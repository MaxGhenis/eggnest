import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type {
  AllocationComparisonResult,
  ComparisonOptionStatus,
  SimulationInput,
  StateComparisonResult,
} from "../../lib/api";
import { LOST_CONTACT_MESSAGE } from "../../lib/api";
import type { ComparisonRunDetails } from "../../hooks/useComparisonRun";
import { AllocationComparison, StateComparison } from "./ComparisonPanel";

const settled: ComparisonRunDetails = { isStarting: false, contactLost: false, runAgain: null };

const stateRow = (state: string, taxes: number) => ({
  state,
  success_rate: 0.9,
  median_final_value: 1_000_000,
  total_taxes_median: taxes,
  total_withdrawn_median: 500_000,
  net_after_tax_median: 400_000,
});

function renderStates(props: {
  result?: StateComparisonResult;
  running?: boolean;
  options?: ComparisonOptionStatus[];
  error?: string;
  run?: Partial<ComparisonRunDetails>;
}) {
  return render(
    <StateComparison
      params={{ state: "CA" } as SimulationInput}
      stateComparisonResult={props.result ?? null}
      isComparingStates={props.running ?? false}
      selectedCompareStates={[]}
      options={props.options ?? []}
      error={props.error ?? null}
      run={{ ...settled, ...props.run }}
      onCompareStates={vi.fn()}
      onToggleCompareState={vi.fn()}
      onResetComparison={vi.fn()}
    />,
  );
}

describe("StateComparison", () => {
  it("shows progress and the states finished so far", () => {
    renderStates({
      running: true,
      options: [
        { option: "CA", status: "running", progress: 0.5 },
        { option: "TX", status: "succeeded", progress: 1 },
        { option: "FL", status: "queued", progress: 0 },
      ],
      result: { base_state: "CA", results: [stateRow("TX", 55_000)], tax_savings_vs_base: {} },
    });

    expect(screen.getByRole("status")).toHaveTextContent("1 of 3 finished");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
    // Texas has no savings to show until California, the current state, is in.
    const row = screen.getByRole("row", { name: /^TX/ });
    expect(within(row).getByText("\u2014")).toBeInTheDocument();
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Compare different states" })).not.toBeInTheDocument();
  });

  it("keeps the finished states and names the one that failed", () => {
    renderStates({
      options: [
        { option: "CA", status: "succeeded", progress: 1 },
        { option: "TX", status: "succeeded", progress: 1 },
        { option: "FL", status: "failed", progress: 1, error: "Internal error (KeyError); see server logs" },
      ],
      result: {
        base_state: "CA",
        results: [stateRow("CA", 90_000), stateRow("TX", 55_000)],
        tax_savings_vs_base: { CA: 0, TX: 35_000 },
      },
    });

    expect(screen.getAllByRole("row").slice(1).map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^TX.*\+\$35/),
      expect.stringMatching(/^CA \(current\)/),
    ]);
    const notice = screen.getByRole("listitem");
    expect(notice).toHaveTextContent("FL: Something went wrong on our side.");
    expect(notice).not.toHaveTextContent("KeyError");
  });

  it("keeps the failed states when it loses contact, and says the rest may still run", () => {
    const { unmount } = renderStates({
      error: LOST_CONTACT_MESSAGE,
      options: [
        { option: "CA", status: "succeeded", progress: 1 },
        { option: "TX", status: "running", progress: 0.4 },
        { option: "FL", status: "failed", progress: 1, error: "The calculation stopped." },
      ],
      result: { base_state: "CA", results: [stateRow("CA", 90_000)], tax_savings_vs_base: { CA: 0 } },
    });

    expect(screen.getByRole("listitem")).toHaveTextContent("FL: The calculation stopped.");
    const alert = screen.getByRole("status");
    expect(alert).toHaveTextContent("We lost contact with this comparison.");
    expect(alert).toHaveTextContent("may still be running");
    expect(alert).not.toHaveTextContent("couldn't finish");
    expect(screen.getByRole("row", { name: /^CA/ })).toBeInTheDocument();
    unmount();

    // When every state failed, one message gives the reason.
    renderStates({
      error: "The calculation stopped.",
      options: [{ option: "CA", status: "failed", progress: 1, error: "The calculation stopped." }],
    });
    expect(screen.getAllByText(/The calculation stopped/)).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent("We couldn't finish this comparison.");
  });

  it.each([
    ["is waiting to start", {}, ["queued", "queued"], "The comparison is waiting to start."],
    ["is running", {}, ["running", "queued"], "The comparison is running. 0 of 2 finished."],
    ["has a failure", {}, ["failed", "queued"], "The comparison is running. 0 of 2 finished, 1 failed."],
    ["has lost contact", { contactLost: true }, ["running", "queued"], /^We've lost contact.*keep checking\.$/],
    ["is being sent again", { isStarting: true }, ["failed", "succeeded"], "Asking the server to start the comparison."],
  ] as const)("says when it %s", (_, run, statuses, message) => {
    renderStates({
      running: true,
      run,
      options: statuses.map((status, i) => ({ option: ["CA", "TX"][i], status, progress: 0 })),
    });
    const text = screen.getByRole("status").textContent;
    if (typeof message === "string") expect(text).toBe(message);
    else expect(text).toMatch(message);
  });

  it("shows an error beside the choices, so the visitor can try again", () => {
    renderStates({ error: "Too many comparisons are running right now." });

    expect(screen.getByRole("status")).toHaveTextContent("Too many comparisons are running right now.");
    expect(screen.getByRole("button", { name: "Compare to no-income-tax states" })).toBeEnabled();
  });
});

describe("AllocationComparison", () => {
  const result: AllocationComparisonResult = {
    results: [{
      stock_allocation: 0.6,
      bond_allocation: 0.4,
      success_rate: 0.9,
      median_final_value: 1,
      percentile_5_final_value: 1,
      percentile_95_final_value: 1,
      volatility: 0.1,
      expected_return: 0.06,
    }],
    highest_success_allocation: 0.6,
    lowest_volatility_allocation: 0.6,
    comparison_summary: "60% stocks has the highest modeled success rate.",
  };
  const show = (running: boolean, error: string | null = null, options: ComparisonOptionStatus[] = []) => render(
    <AllocationComparison allocationResult={result} isComparingAllocations={running} hasAccountList={false}
      options={options} error={error} run={settled} onCompare={vi.fn()} onReset={vi.fn()} />,
  );

  it("names a highest mix only when every mix has ended", () => {
    const { unmount } = show(true);
    expect(screen.getByText("60% / 40%")).toBeInTheDocument();
    expect(screen.queryByText(/highest/i)).not.toBeInTheDocument();
    unmount();

    const failed = show(false, "Unable to connect.");
    expect(screen.queryByText(/highest/i)).not.toBeInTheDocument();
    failed.unmount();

    show(false);
    expect(screen.getAllByText(/highest/i).length).toBeGreaterThan(0);
  });

  it("says that a highest mix covers only the mixes that finished", () => {
    show(false, null, [
      { option: 0.6, status: "succeeded", progress: 1 },
      { option: 0.8, status: "failed", progress: 1, error: "It stopped." },
    ]);

    expect(screen.getByText(/^Highest modeled success/)).toHaveTextContent(
      "Highest modeled success among the mixes that finished:",
    );
    expect(screen.getByText(/60% stocks has the highest/)).toHaveTextContent(/^Of the mixes that finished: /);
    expect(screen.getByRole("status")).toHaveTextContent("The comparison has ended. 1 of 2 finished, 1 failed.");
  });

  it("says why it can't compare mixes for a list of accounts, instead of the button", () => {
    render(<AllocationComparison allocationResult={null} isComparingAllocations={false} hasAccountList
      options={[]} error={null} run={settled} onCompare={vi.fn()} onReset={vi.fn()} />);

    expect(screen.getByText(/isn't available for a list of accounts.*its own fund/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
