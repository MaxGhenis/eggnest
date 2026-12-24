import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { it, vi } from "vitest";
import { runSimulationWithProgress } from "../../lib/api";
import { DEFAULT_PARAMS, DEFAULT_SPOUSE } from "../../lib/constants";
import { validateSimulationInput } from "../../lib/validation";
import { withValidStartAge } from "../../lib/simulatorUtils";
import SimulatorPage from "./page";
vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof import("../../lib/api")>()), runSimulationWithProgress: vi.fn(),
}));
vi.mock("next/dynamic", () => ({ default: () => function Chart() { return null; } }));
it.each(["?age=50&ssAge=55", "?age=50&ss=2000&ssAge=61.4", "?age=69&ssAge=68.5&spouse=1&spAge=69&spSSAge=66.5", "?age=60&max=90.5", "?age=60&emp=50000&ret=66.5", "?age=60&spouse=1&spAge=62.5", "?age=60.5"])("page %s", async (query) => {
  vi.mocked(runSimulationWithProgress).mockReset();
  vi.mocked(runSimulationWithProgress).mockImplementation(async function* () {});
  window.history.replaceState(null, "", `/simulator${query}`);
  render(<SimulatorPage />);
  let shown = "";
  while (screen.queryByRole("button", { name: "Go to next step" })) {
    const s = screen.queryByLabelText("Planned start age") as HTMLSelectElement | null;
    if (s) shown = `${s.selectedOptions[0]?.textContent}`;
    fireEvent.click(screen.getByRole("button", { name: "Go to next step" }));
  }
  const b = screen.queryByRole("button", { name: "Run simulation" });
  if (!b) { console.log("PROBE", query, "BLOCKED"); return; }
  fireEvent.click(b);
  await waitFor(() => { if (!vi.mocked(runSimulationWithProgress).mock.calls.length) throw new Error("none"); });
  const s = vi.mocked(runSimulationWithProgress).mock.calls[0][0];
  console.log("PROBE", query, "| select shows:", shown, "| sent", JSON.stringify({ age: s.current_age, max: s.max_age, ret: s.retirement_age, ss: s.social_security_start_age, sp: s.spouse && [s.spouse.age, s.spouse.social_security_start_age] }));
});
it("functions", () => {
  for (const a of [61.5, 61.4, 55.5]) console.log("PROBE withValid", a, withValidStartAge({ social_security_start_age: a }).social_security_start_age);
  const v = (o: object) => validateSimulationInput({ ...DEFAULT_PARAMS, ...o } as never).map((e) => e.field).join();
  console.log("PROBE validate max 90.5:", v({ max_age: 90.5 }), "| ret 66.5:", v({ retirement_age: 66.5 }), "| spouse 62.5:", v({ has_spouse: true, filing_status: "married_filing_jointly", spouse: { ...DEFAULT_SPOUSE, age: 62.5 } }), "| ss 55:", v({ social_security_start_age: 55 }));
});
