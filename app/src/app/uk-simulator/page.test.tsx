import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Neither the API nor the charts matter here: only the form's copy does.
vi.mock("../../lib/api-uk", () => ({
  runUKSimulation: vi.fn(() => new Promise(() => {})),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

import {
  runUKSimulation,
  type UKSimulationInput,
  type UKSimulationResult,
  type UKYearBreakdown,
} from "../../lib/api-uk";
import UKSimulatorPage from "./page";

/** The slider under a labelled field. */
function slider(label: string): HTMLElement {
  const field = screen.getByText(label).closest(".space-y-1");
  return field!.querySelector('input[type="range"]')!;
}

/** What the page last asked the API for, once its typing delay has passed. */
async function lastRequest(matching: (input: UKSimulationInput) => boolean) {
  const requests = () => vi.mocked(runUKSimulation).mock.calls.map(([input]) => input);
  await waitFor(() => expect(requests().some(matching)).toBe(true));
  return requests().filter(matching).at(-1)!;
}

const YEAR: UKYearBreakdown = {
  year_index: 0,
  age: 65,
  portfolio_start: 500_000,
  portfolio_end: 480_000,
  spending_target: 30_000,
  total_income: 30_000,
  withdrawal: 30_000,
  total_tax: 0,
  inflation_rate: 0.02,
  portfolio_return: 0.04,
  effective_tax_rate: 0,
  state_pension: 0,
  other_pension_income: 0,
  employment_income: 0,
  sipp_withdrawal: 0,
  isa_withdrawal: 0,
  gia_withdrawal: 30_000,
};
const PATHS = Object.fromEntries(["p5", "p25", "p50", "p75", "p95"].map((p) => [p, [1]]));
const RESULT: UKSimulationResult = {
  metadata: {},
  success_rate: 0.9,
  strict_horizon_success_rate: 0.8,
  sipp_locked_shortfall_rate: 0,
  median_final_value: 1,
  median_final_value_real: 1,
  percentiles: {},
  percentiles_real: {},
  percentile_paths: PATHS,
  tax_percentile_paths: PATHS,
  earnings_percentile_paths: PATHS,
  year_breakdown: [YEAR],
  initial_withdrawal_rate: 6,
  prob_10_year_failure: 0,
};

/** The page, once the API has answered with `result`. */
async function renderWith(result: UKSimulationResult) {
  vi.mocked(runUKSimulation).mockResolvedValue(result);
  render(<UKSimulatorPage />);
  await screen.findByText("90%");
}

describe("UK simulator page", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 23) });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.mocked(runUKSimulation).mockReset();
    vi.mocked(runUKSimulation).mockReturnValue(new Promise(() => {}));
  });

  it("says a 65-year-old can draw the SIPP now", () => {
    render(<UKSimulatorPage />);
    expect(screen.getByText("DC pension pot · you can draw it now")).toBeInTheDocument();
    expect(screen.queryByText(/You can’t draw your SIPP/)).not.toBeInTheDocument();
  });

  it("tells a 54-year-old how the year at 56 is paid for, and what birthday it assumes", () => {
    render(<UKSimulatorPage />);
    fireEvent.change(slider("Current age"), { target: { value: "54" } });
    fireEvent.change(slider("Retirement age"), { target: { value: "55" } });
    expect(
      screen.getByText(
        "You can’t start drawing your SIPP at 56, taking your birthday to be today, so at 55 we also draw whatever you’d lack then",
      ),
    ).toBeInTheDocument();
  });

  it("tells a 45-year-old who stops at 55 that the SIPP opens at 57", () => {
    render(<UKSimulatorPage />);
    fireEvent.change(slider("Current age"), { target: { value: "45" } });
    expect(
      screen.getByText("DC pension pot · you can draw it from age 57"),
    ).toBeInTheDocument();
    fireEvent.change(slider("Retirement age"), { target: { value: "55" } });
    expect(
      screen.getByText("You can’t draw your SIPP at 55 or 56, so you’ll need other money then"),
    ).toBeInTheDocument();
  });

  it("leaves the State Pension to start at the person's own State Pension age", async () => {
    render(<UKSimulatorPage />);
    // 65 on 23 December 2026: State Pension age is 67.
    expect(slider("State Pension claim age")).toHaveAttribute("min", "67");
    expect(slider("State Pension claim age")).toHaveValue("67");
    expect((await lastRequest(() => true)).state_pension_start_age).toBeUndefined();

    fireEvent.change(slider("Current age"), { target: { value: "40" } });
    expect(slider("State Pension claim age")).toHaveAttribute("min", "68");
    expect(screen.getByText(/Your State Pension age is 68/)).toBeInTheDocument();
  });

  it("asks for a later claim, and for State Pension age again when it's put back", async () => {
    render(<UKSimulatorPage />);
    fireEvent.change(slider("State Pension claim age"), { target: { value: "69" } });
    expect(screen.getByText(/Each year you wait past 67 adds about 5.8%/)).toBeInTheDocument();
    await lastRequest((input) => input.state_pension_start_age === 69);

    vi.mocked(runUKSimulation).mockClear();
    fireEvent.change(slider("State Pension claim age"), { target: { value: "67" } });
    expect((await lastRequest(() => true)).state_pension_start_age).toBeUndefined();
  });

  it("takes a State Pension above £15,000", () => {
    render(<UKSimulatorPage />);
    expect(slider("State Pension (annual)")).toHaveAttribute("max", "25000");
  });

  it("offers a claim at 70 only to someone who could still wait for it", async () => {
    render(<UKSimulatorPage />);
    fireEvent.click(screen.getByRole("button", { name: "Delay State Pension to 70" }));
    await lastRequest((input) => input.state_pension_start_age === 70);
    expect(
      screen.queryByRole("button", { name: "Delay State Pension to 70" }),
    ).not.toBeInTheDocument();
  });

  it("doesn't offer a claim at 70 to someone who is 72", () => {
    render(<UKSimulatorPage />);
    fireEvent.change(slider("Current age"), { target: { value: "72" } });
    expect(
      screen.queryByRole("button", { name: "Delay State Pension to 70" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/You’ve reached State Pension age/)).toBeInTheDocument();
  });

  it("moves the retirement age, not the person's age, to retire 2 years later", async () => {
    render(<UKSimulatorPage />);
    // Issue #85's example: 50, on £40,000, retiring at 65.
    fireEvent.change(slider("Current age"), { target: { value: "50" } });
    fireEvent.click(screen.getByRole("button", { name: /£0/ }));
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "40000" } });
    fireEvent.change(slider("Retirement age"), { target: { value: "65" } });
    await lastRequest(
      (input) => input.employment_income === 40_000 && input.retirement_age === 65,
    );

    fireEvent.click(screen.getByRole("button", { name: "Retire 2 years later" }));
    const request = await lastRequest(
      (input) => input.employment_income === 40_000 && input.retirement_age === 67,
    );
    expect(request.current_age).toBe(50);
  });

  it("offers later retirement only to someone with pay who can still retire later", () => {
    render(<UKSimulatorPage />);
    const button = () => screen.queryByRole("button", { name: "Retire 2 years later" });
    // The page starts with no pay.
    expect(button()).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /£0/ }));
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "40000" } });
    expect(button()).toBeInTheDocument();
    // 80 is the latest the simulator takes.
    fireEvent.change(slider("Retirement age"), { target: { value: "79" } });
    expect(button()).not.toBeInTheDocument();
    fireEvent.change(slider("Retirement age"), { target: { value: "78" } });
    expect(button()).toBeInTheDocument();
    // Already retired, whatever the pay says.
    fireEvent.change(slider("Current age"), { target: { value: "79" } });
    expect(button()).not.toBeInTheDocument();
  });

  it("lists what the engine leaves out, word for word", async () => {
    const caveats = ["We leave out one thing.", "We leave out another."];
    await renderWith({ ...RESULT, caveats });
    const list = screen.getByRole("region", { name: "What we leave out" });
    expect(within(list).getAllByRole("listitem").map((item) => item.textContent)).toEqual(
      caveats,
    );
  });

  it("shows no empty list when an older API sends none", async () => {
    await renderWith(RESULT);
    expect(screen.queryByText("What we leave out")).not.toBeInTheDocument();
  });

  it("asks for a pension in payment, and whether it rises", async () => {
    await renderWith(RESULT);
    fireEvent.change(slider("Other pensions already in payment (annual)"), {
      target: { value: "20000" },
    });
    const request = await lastRequest((input) => input.other_pension_income === 20_000);
    // Left out, the API raises it with prices, as the page shows.
    expect(request.other_pension_rises).toBeUndefined();
    expect(screen.getByText("Goes up each year as prices do")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Stays the same" }));
    await lastRequest((input) => input.other_pension_rises === false);
  });

  it("doesn't ask for one that an older API would ignore", async () => {
    await renderWith({
      ...RESULT,
      year_breakdown: [{ ...YEAR, other_pension_income: undefined }],
    });
    expect(screen.queryByText(/Other pensions already in payment/)).not.toBeInTheDocument();
  });

  it("says the pot is taken to be untouched, when there is one", () => {
    render(<UKSimulatorPage />);
    expect(screen.getByText(/We treat it as untouched/)).toBeInTheDocument();
    fireEvent.change(slider("SIPP / workplace pension"), { target: { value: "0" } });
    expect(screen.queryByText(/We treat it as untouched/)).not.toBeInTheDocument();
  });

  it("doesn't call the savings rate auto-enrolment", () => {
    render(<UKSimulatorPage />);
    expect(screen.queryByText(/auto-enrolment/)).not.toBeInTheDocument();
    expect(screen.getByText(/Leave out what your employer pays in/)).toBeInTheDocument();
  });

  it("explains the cap and the possible cost of earlier withdrawals", () => {
    render(<UKSimulatorPage />);
    expect(screen.getByText(/up to your lump sum allowance.*may pay more tax/i)).toBeInTheDocument();
  });
});
