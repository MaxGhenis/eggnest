import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Neither the API nor the charts matter here: only the form's copy does.
vi.mock("../../lib/api-uk", () => ({
  runUKSimulation: vi.fn(() => new Promise(() => {})),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

import UKSimulatorPage from "./page";

/** The slider under a labelled field. */
function slider(label: string): HTMLElement {
  const field = screen.getByText(label).closest(".space-y-1");
  return field!.querySelector('input[type="range"]')!;
}

describe("UK simulator page", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 23) });
  });
  afterEach(() => {
    vi.useRealTimers();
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
});
