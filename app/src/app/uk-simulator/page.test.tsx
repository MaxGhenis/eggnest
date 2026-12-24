import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Neither the API nor the charts matter here: only the form's copy does.
vi.mock("../../lib/api-uk", () => ({
  runUKSimulation: vi.fn(() => new Promise(() => {})),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

import { runUKSimulation, type UKSimulationInput } from "../../lib/api-uk";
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

describe("UK simulator page", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 23) });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.mocked(runUKSimulation).mockClear();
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
});
