import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SimulationInput } from "../../lib/api";
import { runSimulationWithProgress } from "../../lib/api";
import { DEFAULT_PARAMS, DEFAULT_SPOUSE, SCENARIOS_STORAGE_KEY } from "../../lib/constants";
import SimulatorPage from "./page";

vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof import("../../lib/api")>()),
  runSimulationWithProgress: vi.fn(),
}));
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

beforeEach(() => {
  vi.mocked(runSimulationWithProgress).mockReset();
  vi.mocked(runSimulationWithProgress).mockImplementation(async function* () {});
  localStorage.clear();
});
afterEach(() => window.history.replaceState(null, "", "/"));

describe("Social Security someone already receives", () => {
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
