import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SimulationInput } from "../lib/api";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE } from "../lib/constants";
import { EXAMPLE_PERSONAS } from "../lib/simulatorUtils";
import { PortfolioProvider, usePortfolioContext } from "./PortfolioContext";
import { SimulationProvider, useSimulationContext } from "./SimulationContext";

// The form can differ from the plan on show in every one of its parts, so each
// test changes all of them at once, which no click on the page does.

/** As the page nests them. */
function Providers({ children }: { children: ReactNode }) {
  return <PortfolioProvider><WithPortfolio>{children}</WithPortfolio></PortfolioProvider>;
}
function WithPortfolio({ children }: { children: ReactNode }) {
  const { portfolioMode, holdings, withdrawalStrategy } = usePortfolioContext();
  const portfolio = { portfolioMode, holdings, withdrawalStrategy };
  return <SimulationProvider {...portfolio}>{children}</SimulationProvider>;
}

const accounts = (balance: number) => [{ account_type: "roth_ira" as const, fund: "bnd" as const, balance }];
const json = (value: unknown) => new Response(JSON.stringify(value));

describe("the simulator's form and the plan on show", () => {
  let sent: SimulationInput[];

  beforeEach(() => {
    sent = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, options) => {
      const path = new URL(String(url)).pathname;
      const body = options?.body ? JSON.parse(String(options.body)) : null;
      if (path === "/health") return json({ status: "healthy" });
      const result = {
        success_rate: 0.9, percentiles: {}, percentile_paths: { p50: [] }, year_breakdown: [],
      };
      sent.push(path === "/compare-annuity" ? body.simulation_input : body);
      return path === "/compare-annuity"
        ? json({ simulation_result: result })
        : json({ job_id: "job", status: "succeeded", current_year: 1, total_years: 1, progress: 1, result });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, "", "/");
  });

  const render = () => renderHook(
    () => ({ sim: useSimulationContext(), portfolio: usePortfolioContext() }), { wrapper: Providers },
  ).result;

  function fill(form: ReturnType<typeof render>, params: SimulationInput, age: number, balance: number) {
    act(() => {
      const { sim, portfolio } = form.current;
      sim.setParams(params);
      sim.setSpouse({ ...DEFAULT_SPOUSE, age });
      sim.setAnnuity({ ...DEFAULT_ANNUITY, guarantee_years: age });
      portfolio.setPortfolioMode("detailed");
      portfolio.setHoldings(accounts(balance));
      portfolio.setWithdrawalStrategy(balance > 1 ? "pro_rata" : "roth_first");
    });
  }

  it("goes back to the whole plan on show for a What if, and changes only what it says", async () => {
    const form = render();
    const plan = { ...DEFAULT_PARAMS, has_spouse: true, has_annuity: true };
    fill(form, plan, 50, 9_000);
    await act(() => form.current.sim.handleSimulate());
    fill(form, { ...plan, state: "NY" }, 70, 1);
    act(() => form.current.portfolio.setPortfolioMode("simple"));

    act(() => form.current.sim.runWhatIfScenario({ annual_spending: 12_345 }));
    await act(() => form.current.sim.handleSimulate());

    expect(sent[0]).toMatchObject({
      spouse: { age: 50 }, annuity: { guarantee_years: 50 }, holdings: accounts(9_000), withdrawal_strategy: "pro_rata",
    });
    expect(sent[1]).toEqual({ ...sent[0], annual_spending: 12_345 });
  });

  it("runs an example from its own inputs, whatever the form held", async () => {
    const form = render();
    fill(form, { ...DEFAULT_PARAMS, has_annuity: true }, 50, 9_000);
    const couple = EXAMPLE_PERSONAS.find(({ params }) => params.has_spouse)!;

    await act(async () => { form.current.sim.loadPersona(couple, true); });
    await vi.waitFor(() => expect(form.current.sim.simulation.inputs).not.toBeNull());

    expect(sent).toEqual([{ ...couple.params, spouse: couple.spouse }]);
    // The form holds the same plan.
    await act(() => form.current.sim.handleSimulate());
    expect(sent[1]).toEqual(sent[0]);
  });
});
