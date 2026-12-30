import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useComparisons } from "../../hooks/useComparisons";
import type { AnnuityInput, SimulationInput, SimulationResult, SpouseInput } from "../../lib/api";
import { ResultsPanel } from "./ResultsPanel";

// The comparison tools as the results page shows them, down to the requests
// they send. Only the server is a stand-in.

const params = {
  initial_capital: 500_000, annual_spending: 40_000, home_value: 0, current_age: 62, max_age: 90,
  gender: "male", social_security_monthly: 0, social_security_start_age: 67, pension_annual: 0,
  employment_income: 0, employment_growth_rate: 0.03, retirement_age: 65, state: "CA",
  filing_status: "single", has_spouse: false, has_annuity: false, n_simulations: 1000,
  include_mortality: true, expected_return: 0.07, return_volatility: 0.16, dividend_yield: 0.02,
  stock_allocation: 0.6,
} as SimulationInput;

const result = {
  success_rate: 0.9, median_final_value: 1, mean_final_value: 1, percentiles: {},
  median_depletion_age: null, median_depletion_year: null, total_withdrawn_median: 1,
  total_taxes_median: 1, percentile_paths: { p5: [], p25: [], p50: [], p75: [], p95: [] },
  year_breakdown: [], initial_withdrawal_rate: 4, prob_10_year_failure: 0,
} as SimulationResult;

const annuity = {} as AnnuityInput;
const simulation = {
  result, inputs: { params, annuity }, annuityResult: null, selectedYearIndex: null, setSelectedYearIndex: vi.fn(),
};
// The form is on another plan than the result, which nothing here may use.
const context = {
  params: { ...params, state: "NY", current_age: 30, max_age: 99 }, annuity: { guarantee_years: 99 }, simulation,
};

vi.mock("../../contexts/SimulationContext", () => ({ useSimulationContext: () => context }));
vi.mock("../../contexts/ScenarioContext", () => ({ useScenarioContext: () => ({}) }));
vi.mock("../../contexts/ComparisonContext", () => ({
  useComparisonContext: () => useComparisons({
    params, spouse: {} as SpouseInput, annuity, portfolioMode: "simple",
    holdings: [], withdrawalStrategy: "taxable_first", result,
  }),
}));

type Option = string | number;

interface Tool {
  heading: string;
  kind: string;
  start: string;
  path: string;
  options: Option[];
  row: (option: never) => object;
  extra: object;
}

const TOOLS: Record<string, Tool> = {
  states: {
    heading: "Compare states",
    start: "Compare to no-income-tax states",
    kind: "states",
    path: "/compare-states/jobs",
    options: ["CA", "FL", "TX"],
    row: (state: string) => ({
      state, success_rate: 0.9, median_final_value: 1, total_taxes_median: 1,
      total_withdrawn_median: 1, net_after_tax_median: 1,
    }),
    extra: { base_state: "CA", tax_savings_vs_base: {} },
  },
  ages: {
    heading: "Compare Social Security claiming ages",
    start: "Compare claiming ages",
    kind: "ss_timing",
    path: "/compare-ss-timing/jobs",
    options: [62, 67, 70],
    row: (age: number) => ({
      claiming_age: age, monthly_benefit: 2000, annual_benefit: 24_000, adjustment_factor: 1,
      success_rate: 0.9, median_final_value: 1, total_ss_income_median: 1, total_taxes_median: 1,
      breakeven_vs_62: null,
    }),
    extra: {
      birth_year: 1960, full_retirement_age: 67, pia_monthly: 2000,
      highest_success_claiming_age: 62, highest_lifetime_income_claiming_age: 62,
    },
  },
  mixes: {
    heading: "How does asset allocation affect your plan?",
    start: "Compare allocations",
    kind: "allocations",
    path: "/compare-allocations/jobs",
    options: [0, 0.6, 1],
    row: (stocks: number) => ({
      stock_allocation: stocks, bond_allocation: 1 - stocks, success_rate: 0.9, median_final_value: 1,
      percentile_5_final_value: 1, percentile_95_final_value: 1, volatility: 0.1, expected_return: 0.05,
    }),
    extra: { highest_success_allocation: 0, lowest_volatility_allocation: 0, comparison_summary: "Summary." },
  },
};

type OptionState = "queued" | "running" | "succeeded" | "failed";

function job(tool: Tool, status: string, states: OptionState[]) {
  const done = tool.options.filter((_, i) => states[i] === "succeeded");
  return {
    job_id: "job", kind: tool.kind, status, progress: 0,
    options: tool.options.map((option, i) => ({
      option, status: states[i], progress: states[i] === "succeeded" || states[i] === "failed" ? 1 : 0,
      error: states[i] === "failed" ? "It stopped." : null,
    })),
    result: done.length ? { ...tool.extra, results: done.map((option) => tool.row(option as never)) } : null,
    error: status === "failed" ? "It stopped." : null,
    created_at: "", updated_at: "",
  };
}

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const offline = () => Promise.reject(new TypeError("Failed to fetch"));

const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

/** One tool's section of the page. */
function section(tool: Tool) {
  const heading = screen.getByRole("heading", { name: tool.heading });
  return { heading, view: within(heading.parentElement!) };
}

describe("comparison tools on the results page", () => {
  /** Every POST, as its path and exact body. */
  let posts: string[];
  let submit: () => Response | Promise<Response>;
  let poll: () => Response | Promise<Response>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(0);
    posts = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, options) => {
      if (options?.method !== "POST") return poll();
      posts.push(`${new URL(String(url)).pathname} ${options.body}`);
      return submit();
    });
  });

  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const endings: Array<[string, (tool: Tool) => void, RegExp, number]> = [
    ["contact was lost for good", (tool) => {
      let polls = 0;
      submit = () => json(job(tool, "queued", ["queued", "queued", "queued"]), 202);
      poll = () => ++polls === 1 ? json(job(tool, "running", ["succeeded", "failed", "running"])) : offline();
    }, /We lost contact.*may still be running/, 36 * 60_000],
    ["one option failed", (tool) => {
      submit = () => json(job(tool, "partial", ["succeeded", "failed", "succeeded"]), 202);
    }, /has ended. 2 of 3 finished, 1 failed/, 0],
    ["every option failed", (tool) => {
      submit = () => json(job(tool, "failed", ["failed", "failed", "failed"]), 202);
    }, /couldn't finish.*It stopped/, 0],
    ["it expired", (tool) => {
      submit = () => json(job(tool, "running", ["succeeded", "running", "running"]), 202);
      poll = () => json({ detail: "Comparison job not found" }, 404);
    }, /no longer available/, 5_000],
    ["a limit refused it", () => {
      submit = () => json({ detail: "You already have 4 comparisons running." }, 429);
    }, /already have 4/, 0],
    ["the server failed to start it", () => {
      submit = () => json({ detail: "The calculation couldn't start. Please try again." }, 503);
    }, /couldn't start/, 5_000],
    ["the start never reached the server", () => { submit = offline; }, /Unable to connect/, 5_000],
  ];

  describe.each(Object.keys(TOOLS))("%s", (name) => {
    const tool = TOOLS[name];

    it.each(endings)("sends the same request again after %s", async (_, arrange, message, ms) => {
      arrange(tool);
      render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
      const { heading, view } = section(tool);
      const region = view.getByRole("status");
      fireEvent.click(view.getByRole("button", { name: tool.start }));
      expect(heading).toHaveFocus();
      await wait(ms);

      // Told in the region that was there from the start.
      expect(region).toBeInTheDocument();
      expect(region.textContent).toMatch(message);
      expect(view.getAllByRole("status")).toEqual([region]);
      expect(view.queryByRole("alert")).not.toBeInTheDocument();
      const first = posts[0];
      const rowsBefore = view.queryAllByRole("row").length;

      // The rows so far stay until the server answers, even if it doesn't.
      submit = offline;
      posts = [];
      fireEvent.click(view.getByRole("button", { name: "Run again" }));
      expect(heading).toHaveFocus();
      expect(view.queryByRole("button", { name: "Run again" })).not.toBeInTheDocument();
      expect(view.queryAllByRole("row")).toHaveLength(rowsBefore);
      await wait(5_000);
      expect(view.queryAllByRole("row")).toHaveLength(rowsBefore);

      submit = () => json(job(tool, "succeeded", ["succeeded", "succeeded", "succeeded"]), 202);
      fireEvent.click(view.getByRole("button", { name: "Run again" }));
      await wait(0);
      expect(posts[0].startsWith(tool.path)).toBe(true);
      expect(new Set(posts)).toEqual(new Set([first]));
      expect(view.getAllByRole("row")).toHaveLength(4);
      expect(region).toHaveTextContent("The comparison has ended. 3 of 3 finished.");
      expect(view.queryByRole("button", { name: "Run again" })).not.toBeInTheDocument();
    });

    it("says that contact is lost only while it is, and keeps the rows and failures", async () => {
      submit = () => json(job(tool, "queued", ["queued", "queued", "queued"]), 202);
      const running = () => json(job(tool, "running", ["succeeded", "failed", "running"]));
      poll = running;
      render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
      const { view } = section(tool);
      fireEvent.click(view.getByRole("button", { name: tool.start }));
      await wait(0);
      expect(view.getByRole("status")).toHaveTextContent("waiting to start");
      await wait(5_000);
      expect(view.getByRole("status")).toHaveTextContent("running. 1 of 3 finished, 1 failed");

      poll = offline;
      await wait(20 * 60_000);
      expect(view.getByRole("status")).toHaveTextContent(/lost contact.*keep checking/);
      expect(view.getAllByRole("row")).toHaveLength(2);
      expect(view.getByRole("listitem")).toHaveTextContent("It stopped.");

      // Nor does an answer without substance take anything back.
      poll = () => json({ job_id: "job", status: "failed", options: [] });
      await wait(20_000);
      expect(view.getByRole("status")).toHaveTextContent(/lost contact.*keep checking/);
      expect(view.getAllByRole("row")).toHaveLength(2);
      expect(view.getByRole("listitem")).toHaveTextContent("It stopped.");

      poll = running;
      await wait(4_000);
      expect(view.getByRole("status")).not.toHaveTextContent("lost contact");
      poll = () => json(job(tool, "partial", ["succeeded", "failed", "succeeded"]));
      await wait(4_000);
      expect(view.getAllByRole("row")).toHaveLength(3);
      expect(posts).toHaveLength(1);
    });
  });

  it("names a refused birth year or benefit as the form does, and doesn't offer to repeat it", async () => {
    render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
    const { view } = section(TOOLS.ages);
    for (const [label, field, msg, message] of [
      ["Your birth year", "birth_year", "Input should be greater than or equal to 1900",
        "Your birth year should be at least 1900."],
      ["Estimated benefit at FRA (PIA)", "pia_monthly", "Input should be less than or equal to 10000",
        "Estimated benefit at FRA (PIA) should be at most 10000."],
      ["Estimated benefit at FRA (PIA)", "pia_monthly", "Input should be greater than or equal to 0.02",
        "Estimated benefit at FRA (PIA) should be at least 0.02."],
    ]) {
      expect(view.getByLabelText(label)).toBeInTheDocument();
      submit = () => json({ detail: [{ type: "x", loc: ["body", field], msg }] }, 422);
      fireEvent.click(view.getByRole("button", { name: "Compare claiming ages" }));
      await wait(0);
      expect(view.getByRole("status")).toHaveTextContent(message);
      expect(view.queryByRole("button", { name: "Run again" })).not.toBeInTheDocument();
    }
  });

  it("keeps the picked states for another comparison", async () => {
    submit = () => json(job(TOOLS.states, "succeeded", ["succeeded", "succeeded", "succeeded"]), 202);
    render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
    const { heading, view } = section(TOOLS.states);
    fireEvent.click(view.getByRole("button", { name: "OR" }));
    fireEvent.click(view.getByRole("button", { name: "TX" }));
    fireEvent.click(view.getByRole("button", { name: "Compare 2 States" }));
    await wait(0);

    fireEvent.click(view.getByRole("button", { name: "Compare different states" }));
    expect(heading).toHaveFocus();
    fireEvent.click(view.getByRole("button", { name: "Compare 2 States" }));
    await wait(0);
    expect(posts).toHaveLength(2);
    expect(posts[1]).toBe(posts[0]);
    expect(posts[0]).toContain('"compare_states":["OR","TX"]');
  });

  it("says that the highest age covers only the ages that finished", async () => {
    submit = () => json(job(TOOLS.ages, "partial", ["succeeded", "failed", "succeeded"]), 202);
    render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
    const { view } = section(TOOLS.ages);
    fireEvent.click(view.getByRole("button", { name: "Compare claiming ages" }));
    await wait(0);
    expect(view.getByText(/^Highest modeled success/)).toHaveTextContent(
      "Highest modeled success among the ages that finished:",
    );
  });

  it.each(["ages", "mixes"])("names tied %s without a winner badge", async (kind) => {
    const tool = TOOLS[kind];
    submit = () => json(job(tool, "succeeded", ["succeeded", "succeeded", "succeeded"]), 202);
    render(<ResultsPanel onEditInputs={vi.fn()} onWhatIf={vi.fn()} />);
    const { view } = section(tool);
    fireEvent.click(view.getByRole("button", { name: tool.start }));
    await wait(0);
    expect(view.queryByText("Highest success")).not.toBeInTheDocument();
    expect(view.getByText(/tie/i)).toHaveTextContent(kind === "ages" ? /62.*67.*70/ : /0%.*60%.*100%/);
  });
});
