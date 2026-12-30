import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SimulationInput } from "../../lib/api";
import { runSimulationWithProgress } from "../../lib/api";
import * as api from "../../lib/api";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE, SCENARIOS_STORAGE_KEY } from "../../lib/constants";
import type { SavedScenario } from "../../lib/simulatorUtils";
import SimulatorPage from "./page";

vi.mock("next/dynamic", () => ({ default: () => function Chart() { return null; } }));

const BOX = "Already receiving Social Security";

/** Open the page at this link, past the examples. */
function open(query = "") {
  window.history.replaceState(null, "", `/simulator${query}`);
  render(<SimulatorPage />);
  const scratch = screen.queryByRole("button", { name: /Start from scratch/ });
  if (scratch) fireEvent.click(scratch);
}

function next(steps: number) {
  for (let i = 0; i < steps; i++) fireEvent.click(screen.getByRole("button", { name: "Go to next step" }));
}

/** Go on to the review step, run, and return what the API was sent. */
async function run(): Promise<SimulationInput> {
  while (screen.queryByRole("button", { name: "Go to next step" })) next(1);
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await waitFor(() => expect(runSimulationWithProgress).toHaveBeenCalled());
  return vi.mocked(runSimulationWithProgress).mock.calls[0][0];
}

describe("Social Security someone already receives", () => {
  beforeEach(() => {
    vi.spyOn(api, "runSimulationWithProgress").mockImplementation(async function* () {});
    localStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, "", "/");
  });
  it.each([62, 66, 69, 70, 75, 100])(
    "pays someone of %s from the first year, with a start age the API takes",
    async (age) => {
      open(`?age=${age}&max=110`);
      next(2);
      const box = screen.getByRole("checkbox", { name: BOX });
      if (!(box as HTMLInputElement).checked) fireEvent.click(box);
      expect(box).toBeChecked();
      expect(screen.queryByLabelText("Planned start age")).not.toBeInTheDocument();
      const sent = (await run()).social_security_start_age;
      // The simulator pays from the first year once they have reached this age.
      expect(sent).toBeLessThanOrEqual(age);
      expect(sent).toBeGreaterThanOrEqual(62);
      expect(sent).toBeLessThanOrEqual(70);
    },
  );

  it("does the same for a spouse", async () => {
    open("?age=75&spouse=1&spAge=74&spSSAge=70");
    next(3);
    const box = screen.getByRole("checkbox", { name: BOX });
    if (!(box as HTMLInputElement).checked) fireEvent.click(box);
    expect((await run()).spouse?.social_security_start_age).toBe(70);
  });

  it("goes back to a later start when the box is cleared", async () => {
    open("?age=68&ssAge=68");
    next(2);
    const box = screen.getByRole("checkbox", { name: BOX });
    expect(box).toBeChecked();
    fireEvent.click(box);
    expect(box).not.toBeChecked();
    // Only ages still to come: any other is paid from the first year.
    const select = screen.getByLabelText("Planned start age");
    expect([...select.querySelectorAll("option")].map((option) => option.value)).toEqual(["69", "70"]);
    expect((await run()).social_security_start_age).toBe(69);
  });

  it("can't be cleared from 70, when nobody can start later", () => {
    open("?age=70");
    next(2);
    expect(screen.getByRole("checkbox", { name: BOX })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: BOX })).toBeDisabled();
    expect(screen.getByText(/we pay this one from the first year/)).toBeInTheDocument();
  });

  it("opens a link that an older page made for someone over 70", async () => {
    open("?age=78&ssAge=78&spouse=1&spAge=76&spSSAge=76");
    const sent = await run();
    expect(sent.social_security_start_age).toBe(70);
    expect(sent.spouse?.social_security_start_age).toBe(70);
  });

  it("opens a scenario that an older page saved for someone over 70", async () => {
    localStorage.setItem(SCENARIOS_STORAGE_KEY, JSON.stringify([{
      name: "Mine", savedAt: "2026-01-01T00:00:00Z",
      inputs: { ...DEFAULT_PARAMS, current_age: 78, has_spouse: true, social_security_start_age: 78 },
      spouse: { ...DEFAULT_SPOUSE, age: 76, social_security_start_age: 76 },
    }]));
    open();
    fireEvent.click(screen.getByRole("button", { name: /^Mine/ }));
    const sent = await run();
    expect(sent.current_age).toBe(78);
    expect(sent.social_security_start_age).toBe(70);
    expect(sent.spouse?.social_security_start_age).toBe(70);
  });
});

describe("The annuity's years", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => window.history.replaceState(null, "", "/"));
  function setYears(type: string, years: string) {
    open();
    next(4);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: type } });
    const inputs = screen.getAllByRole("spinbutton");
    fireEvent.change(inputs[inputs.length - 1], { target: { value: years } });
    next(1);
  }

  it.each([
    ["fixed_period", "0", /Payment period must be a whole number of years from 1 to 30/],
    ["fixed_period", "", /Payment period must be a whole number of years from 1 to 30/],
    ["fixed_period", "31", /from 1 to 30/],
    ["life_with_guarantee", "-1", /Guarantee period must be a whole number of years from 0 to 30/],
  ])("doesn't send a %s annuity of '%s' years", (type, years, message) => {
    setYears(type, years);
    expect(screen.getByText(message)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fix validation errors to continue" })).toBeDisabled();
  });

  it.each([["fixed_period", "1"], ["life_with_guarantee", "0"]])("takes a %s annuity of %s years", (type, years) => {
    setYears(type, years);
    expect(screen.getByRole("button", { name: "Run simulation" })).toBeEnabled();
  });
});

// The whole simulator page. Only the server is a stand-in, and it answers each
// job with figures that tell which inputs the job was for.

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

/** The median final balance is $1,000 for each dollar spent, so it names the plan. */
function simulated(input: SimulationInput) {
  const path = Array(input.max_age - input.current_age + 1).fill(1);
  return {
    success_rate: 0.9, median_final_value: input.annual_spending * 1000, mean_final_value: 1,
    percentiles: { p5: 1, p25: 1, p50: 1, p75: 1, p95: 1 }, median_depletion_age: null, median_depletion_year: null,
    total_withdrawn_median: 1, total_taxes_median: 1, year_breakdown: [],
    percentile_paths: { p5: path, p25: path, p50: path, p75: path, p95: path },
    initial_withdrawal_rate: 4, prob_10_year_failure: 0,
  };
}

const scenario = (name: string, inputs: Partial<SimulationInput>, more: Partial<SavedScenario> = {}): SavedScenario =>
  ({ name, savedAt: "2026-01-01T00:00:00Z", inputs, portfolioMode: "simple", ...more });

const TEXAS = scenario("Texas plan", { ...DEFAULT_PARAMS, state: "TX", max_age: 90, annual_spending: 20_000 });
const NEW_YORK = scenario("New York plan", { ...DEFAULT_PARAMS, state: "NY", max_age: 85, annual_spending: 30_000 });

/** The kind of each comparison, and one of its options. */
const COMPARED: Record<string, [string, string | number]> = {
  "/compare-states/jobs": ["states", "CA"],
  "/compare-ss-timing/jobs": ["ss_timing", 62],
  "/compare-allocations/jobs": ["allocations", 0],
};

describe("simulator page", () => {
  let jobs: Array<{ input: SimulationInput; polls: number }>;
  let comparisons: Array<{ path: string; body: { base_input: SimulationInput } }>;
  /** How a poll answers, instead of "running". */
  let poll: (job: number) => Response | Promise<Response>;
  let annuity: (signal: AbortSignal) => Promise<Response>;

  const running = (job: number) => json({
    job_id: `job-${job}`, status: "running", current_year: 1, total_years: 30, progress: 0.1, created_at: "", updated_at: "",
  });
  const succeeded = (job: number) => json({
    job_id: `job-${job}`, status: "succeeded", current_year: 30, total_years: 30, progress: 1, created_at: "", updated_at: "",
    result: simulated(jobs[job].input),
  });

  function open(saved: SavedScenario[] = [], search = "?age=65&cap=500001") {
    localStorage.setItem(SCENARIOS_STORAGE_KEY, JSON.stringify(saved));
    window.history.replaceState(null, "", `/simulator${search}`);
    render(<SimulatorPage />);
  }

  const load = (name: string) => fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${name}`) }));

  async function run() {
    for (let next; (next = screen.queryByRole("button", { name: "Go to next step" }));) fireEvent.click(next);
    fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    await wait(0);
  }

  /** What the results page shows of the plan behind the figures. */
  function expectResults({ state, max_age, annual_spending }: SimulationInput) {
    expect(screen.getByText(`50th pctl at age ${max_age}`).previousSibling)
      .toHaveTextContent(`$${(annual_spending / 1000).toFixed(1)}M`);
    expect(screen.getByText(new RegExp(`federal and ${state}\\b`))).toBeInTheDocument();
    // States other than the plan's own can be picked.
    expect(screen.queryByRole("button", { name: state })).not.toBeInTheDocument();
    // The plan's own spending, less and more 10%.
    expect(screen.getByText("Spend 10% less").nextSibling).toHaveTextContent(`$${Math.round(annual_spending * 0.9 / 1000)}K/yr`);
  }

  const expectForm = () => {
    expect(screen.getByRole("form", { name: "Simulation setup wizard" })).toBeInTheDocument();
    expect(screen.queryByText("Tax summary (median)")).not.toBeInTheDocument();
  };

  beforeEach(() => {
    vi.useFakeTimers();
    jobs = [];
    comparisons = [];
    poll = running;
    annuity = () => new Promise(() => {});
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, options) => {
      const path = new URL(String(url)).pathname;
      if (path === "/health") return json({ status: "healthy" });
      const body = options?.body ? JSON.parse(String(options.body)) : null;
      if (path === "/simulate/jobs") {
        jobs.push({ input: body, polls: 0 });
        return running(jobs.length - 1);
      }
      if (path === "/compare-annuity") {
        jobs.push({ input: body.simulation_input, polls: 0 });
        return annuity(options!.signal!);
      }
      if (path.startsWith("/compare-")) {
        comparisons.push({ path, body });
        const [kind, option] = COMPARED[path];
        return json({
          job_id: "comparison", kind, status: "running", progress: 0, result: null,
          options: [{ option, status: "running", progress: 0 }], created_at: "", updated_at: "",
        });
      }
      const job = Number(path.split("-").at(-1));
      if (path.startsWith("/simulate/jobs/")) {
        jobs[job].polls += 1;
        return poll(job);
      }
      return new Promise(() => {});
    });
  });

  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.restoreAllMocks();
    localStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  it.each([
    ["running", () => running(0)],
    ["reconnecting", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("stops a simulation that is %s when a saved scenario is loaded", async (_, answer) => {
    open([TEXAS]);
    await run();
    poll = answer;
    await wait(10_000);
    const { polls } = jobs[0];
    expect(polls).toBeGreaterThan(0);

    load("Texas plan");
    poll = succeeded;
    await wait(60_000);

    expectForm();
    expect(jobs[0].polls).toBe(polls);
    expect(jobs).toHaveLength(1);

    // The form is ready to run what was loaded.
    await run();
    await wait(5_000);
    expect(jobs[1].input).toMatchObject({ state: "TX", max_age: 90, annual_spending: 20_000 });
    expectResults(jobs[1].input);
  });

  it("does the same when there is an earlier result to fall back on", async () => {
    open([TEXAS, NEW_YORK]);
    poll = succeeded;
    await run();
    await wait(5_000);
    expectResults(jobs[0].input);

    fireEvent.click(screen.getByRole("button", { name: "Edit inputs" }));
    load("New York plan");
    poll = running;
    await run();
    await wait(5_000);
    load("Texas plan");
    await wait(60_000);
    expectForm();

    poll = succeeded;
    await run();
    await wait(5_000);
    expect(jobs).toHaveLength(3);
    expectResults(jobs[2].input);
    expect(jobs[2].input.state).toBe("TX");
    // A link copied here opens the plan on show.
    expect(new URLSearchParams(window.location.search).get("state")).toBe("TX");
  });

  it("goes on when the loaded scenario is the one that runs", async () => {
    const same = scenario("Same plan", Object.fromEntries(
      Object.entries({ ...DEFAULT_PARAMS, initial_capital: 500_001 }).reverse(),
    ));
    open([same]);
    await run();
    await wait(5_000);
    load("Same plan");
    poll = succeeded;
    await wait(5_000);
    expectResults(jobs[0].input);
  });

  it("stops an annuity comparison, and shows one with its own guarantee", async () => {
    const annuityPlan = (name: string, years: number) => scenario(
      name, { ...DEFAULT_PARAMS, has_annuity: true }, { annuity: { ...DEFAULT_ANNUITY, guarantee_years: years } },
    );
    open([annuityPlan("Ten years", 10), annuityPlan("Twenty years", 20)]);
    let signal: AbortSignal | undefined;
    let answer = () => {};
    annuity = (requestSignal) => new Promise((resolve) => {
      signal = requestSignal;
      const { input } = jobs.at(-1)!;
      answer = () => resolve(json({
        simulation_result: simulated(input), annuity_total_guaranteed: 1, probability_simulation_beats_annuity: 0.5,
        simulation_median_total_income: 1, comparison_summary: "Summary.",
        annuity_type: "life_with_guarantee", annuity_guaranteed_years: input.annuity!.guarantee_years,
        annuity_median_total_paid: 1,
      }));
    });
    load("Ten years");
    await run();
    // Only the annuity differs.
    load("Twenty years");
    await wait(0);
    expect(signal!.aborted).toBe(true);
    answer();
    await wait(1_000);
    expectForm();

    await run();
    answer();
    await wait(1_000);
    expect(jobs.at(-1)!.input.annuity).toMatchObject({ guarantee_years: 20 });
    expect(screen.getByRole("heading", { name: "Annuity comparison" })).toBeInTheDocument();
    expect(screen.getByText(/over (the first )?20 year/i)).toBeInTheDocument();
  });

  it("stops an example person's run for another plan", async () => {
    open([TEXAS], "");
    const first = screen.getAllByRole("button", { name: "Run simulation" })[0];
    fireEvent.click(first);
    await wait(5_000);
    load("Texas plan");
    poll = succeeded;
    await wait(60_000);
    expectForm();
    expect(jobs).toHaveLength(1);
  });

  it("runs a scenario, not the example, when it is loaded right after the example's button is pressed", async () => {
    const couple = { ...DEFAULT_SPOUSE, age: 41, social_security_monthly: 777 };
    open([scenario("Couple plan", { ...DEFAULT_PARAMS, has_spouse: true, state: "TX" }, { spouse: couple })], "");
    poll = succeeded;
    // No timer fires between these two.
    fireEvent.click(screen.getAllByRole("button", { name: "Run simulation" })[1]);
    load("Couple plan");
    await wait(60_000);
    expectForm();
    expect(jobs).toHaveLength(0);

    await run();
    await wait(5_000);
    expect(jobs[0].input).toMatchObject({ state: "TX", spouse: couple });
    expectResults(jobs[0].input);
    fireEvent.click(screen.getByText("Spend 10% less"));
    await run();
    await wait(5_000);
    expect(jobs[1].input).toEqual({
      ...jobs[0].input, annual_spending: Math.round(DEFAULT_PARAMS.annual_spending * 0.9),
    });
  });

  it("shows an example person's figures with their inputs", async () => {
    open([], "");
    poll = succeeded;
    fireEvent.click(screen.getAllByRole("button", { name: "Run simulation" })[1]);
    await wait(5_000);
    expect(jobs[0].input.has_spouse).toBe(true);
    expectResults(jobs[0].input);
  });

  it("shows a shared link's plan with its own figures", async () => {
    open([], "?state=OR&max=88&spend=70000");
    poll = succeeded;
    await run();
    await wait(5_000);
    expect(jobs[0].input).toMatchObject({ state: "OR", max_age: 88, annual_spending: 70_000 });
    expectResults(jobs[0].input);
  });

  it("shows no earlier figures after a What if, until it has run", async () => {
    open([TEXAS]);
    load("Texas plan");
    poll = succeeded;
    await run();
    await wait(5_000);
    fireEvent.click(screen.getByText("Spend 10% more"));
    expectForm();
    await run();
    await wait(5_000);
    expect(jobs[1].input).toEqual({ ...jobs[0].input, annual_spending: 22_000 });
    expectResults(jobs[1].input);
  });

  it("changes the accounts themselves when adding savings", async () => {
    open([scenario("Accounts", DEFAULT_PARAMS, {
      portfolioMode: "detailed", withdrawalStrategy: "pro_rata",
      holdings: [{ account_type: "taxable", fund: "vt", balance: 100_000 }],
    })]);
    load("Accounts");
    poll = succeeded;
    await run();
    await wait(5_000);
    expect(jobs[0].input.initial_capital).toBeUndefined();
    expect(screen.getByText("Spend 10% less")).toBeInTheDocument();
    expect(screen.queryByText("How does asset allocation affect your plan?")).not.toBeInTheDocument();
    const savings = screen.getByText("10% more savings");
    expect(savings.nextSibling).toHaveTextContent("$110K");
    fireEvent.click(savings);
    await run();
    expect(jobs[1].input).toEqual({
      ...jobs[0].input, holdings: [{ account_type: "taxable", fund: "vt", balance: 110_000 }],
    });
  });

  it.each([
    ["states", "Compare states", "Compare to no-income-tax states"],
    ["claiming ages", "Compare Social Security claiming ages", "Compare claiming ages"],
    ["mixes", "How does asset allocation affect your plan?", "Compare allocations"],
  ])("compares %s for the plan on show, and drops them with it", async (_, heading, start) => {
    open([TEXAS]);
    poll = succeeded;
    await run();
    await wait(5_000);
    const tool = () => within(screen.getByRole("heading", { name: heading }).parentElement!);
    fireEvent.click(tool().getByRole("button", { name: start }));
    await wait(0);
    expect(comparisons[0].body.base_input).toEqual(jobs[0].input);
    expect(tool().getByRole("progressbar")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Edit inputs" }));
    load("Texas plan");
    await run();
    await wait(5_000);
    expectResults(jobs[1].input);
    expect(tool().queryByRole("progressbar")).not.toBeInTheDocument();
    fireEvent.click(tool().getByRole("button", { name: start }));
    await wait(0);
    expect(comparisons[1].body.base_input).toEqual(jobs[1].input);
  });

  it("doesn't compare a plan's state with itself because it was picked before", async () => {
    open([TEXAS]);
    poll = succeeded;
    await run();
    await wait(5_000);
    fireEvent.click(screen.getByRole("button", { name: "TX" }));
    expect(screen.getByRole("button", { name: "Compare 1 State" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit inputs" }));
    load("Texas plan");
    await run();
    await wait(5_000);
    expect(screen.queryByRole("button", { name: /^Compare \d State/ })).not.toBeInTheDocument();
  });

  it("keeps the progress and says so when a maintenance page answers", async () => {
    open();
    await run();
    await wait(5_000);
    poll = () => json({ detail: "maintenance" });
    await wait(10 * 60_000);
    expect(screen.getByText(/We've lost contact with the server/)).toBeInTheDocument();
    poll = succeeded;
    await wait(5_000);
    expectResults(jobs[0].input);
    expect(jobs).toHaveLength(1);
  });
});
