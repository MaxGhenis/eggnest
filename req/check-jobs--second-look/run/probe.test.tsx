import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useComparisons } from "../hooks/useComparisons";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE } from "../lib/constants";
import { SSTimingComparison, StateComparison } from "../components/simulator/ComparisonPanel";
const simResult = {}; const NONE: never[] = [];
function Page() {
  const params = DEFAULT_PARAMS;
  const c = useComparisons({ params, spouse: DEFAULT_SPOUSE, annuity: DEFAULT_ANNUITY,
    portfolioMode: "simple", holdings: NONE, withdrawalStrategy: "taxable_first", result: simResult });
  return <>
    <StateComparison params={params} stateComparisonResult={c.stateComparisonResult} isComparingStates={c.isComparingStates}
      selectedCompareStates={c.selectedCompareStates} options={c.stateComparisonOptions} error={c.stateComparisonError}
      onCompareStates={c.handleCompareStates} onToggleCompareState={c.toggleCompareState}
      onResetComparison={() => { c.resetStateComparison(); c.setSelectedCompareStates([]); }} />
    <SSTimingComparison ssTimingResult={c.ssTimingResult} isComparingSSTiming={c.isComparingSSTiming} birthYear={c.birthYear}
      setBirthYear={c.setBirthYear} piaMonthly={c.piaMonthly} setPiaMonthly={c.setPiaMonthly} options={c.ssTimingOptions}
      error={c.ssTimingError} onCompare={c.handleCompareSSTimings} onReset={c.resetSSTiming} />
  </>;
}
const row = (state: string) => ({ state, success_rate: .9, median_final_value: 1, total_taxes_median: 5, total_withdrawn_median: 1, net_after_tax_median: 1 });
const ssRow = { claiming_age: 62, monthly_benefit: 1400, annual_benefit: 16800, adjustment_factor: .7, success_rate: .9, median_final_value: 1, total_ss_income_median: 1, total_taxes_median: 1, breakeven_vs_62: null };
const json = (v: unknown) => new Response(JSON.stringify(v), { status: 200 });
// As the API does: one job per distinct body.
const ids = new Map<string, string>(); const posts: string[] = []; let polls: number[] = [];
let from = Infinity, to = Infinity, rows = true, mode: "fail" | "502" = "fail";
const answer = (id: string, ss: boolean) => json({ job_id: id, kind: "states", status: "running", progress: .3, created_at: "", updated_at: "", error: null,
  options: [{ option: ss ? 62 : "CA", status: "succeeded", progress: 1 }, { option: ss ? 63 : "NY", status: "running", progress: .1 }],
  result: !rows ? null : ss ? { birth_year: 1960, full_retirement_age: 67, pia_monthly: 2000, results: [ssRow], highest_success_claiming_age: 62, highest_lifetime_income_claiming_age: 62 }
    : { base_state: "CA", results: [row("CA")], tax_savings_vs_base: { CA: 0 } } });
beforeEach(() => {
  vi.useFakeTimers(); vi.setSystemTime(0); ids.clear(); posts.length = 0; polls = []; from = to = Infinity; rows = true; mode = "fail";
  vi.spyOn(globalThis, "fetch").mockImplementation(async (u, o) => {
    if (Date.now() >= from && Date.now() < to) { if (mode === "502") return new Response("", { status: 502 }); throw new TypeError("Failed to fetch"); }
    if (o?.method === "POST") { const k = String(u) + String(o.body); if (!ids.has(k)) ids.set(k, `${String(u).includes("ss") ? "ss" : "st"}${ids.size + 1}`); posts.push(ids.get(k)!); return answer(ids.get(k)!, ids.get(k)!.startsWith("ss")); }
    polls.push(Date.now()); return answer(String(u).split("/").pop()!, String(u).split("/").pop()!.startsWith("ss"));
  });
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });
const go = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const press = (n: string) => act(async () => { fireEvent.click(screen.getByRole("button", { name: n })); });
const has = (n: string) => screen.queryByRole("button", { name: n }) !== null;
const lose = async () => { await go(30_000); from = Date.now(); to = from + 9_000; await go(20_000); };

for (const [ms, m] of [[1_000, "fail"], [2_500, "fail"], [4_000, "fail"], [6_000, "fail"], [8_000, "fail"], [8_000, "502"]] as const)
  it(`outage ${ms} ${m}`, async () => {
    render(<Page />); await press("Compare to no-income-tax states"); await go(30_000);
    mode = m; from = Date.now(); to = from + ms; await go(ms + 10_000);
    const n = polls.length; await go(120_000);
    console.log(`OUTAGE ${ms} ms ${m}: polls in next 2 min ${polls.length - n}; alert: ${screen.queryByRole("alert")?.textContent?.slice(0, 40)}`);
  });
it("ways back", async () => {
  render(<Page />); await press("Compare to no-income-tax states"); await lose();
  console.log("NOTAX start form shown:", has("Compare to no-income-tax states"), "reset shown:", has("Compare different states"));
  await press("Compare different states"); await press("Compare to no-income-tax states"); console.log("NOTAX jobs posted:", posts.join());
});
it("custom same order, then reversed", async () => {
  render(<Page />); await press("NY"); await press("TX"); await press("Compare 2 States"); await lose();
  await press("Compare different states"); console.log("CUSTOM selection kept:", has("Compare 2 States"));
  await press("NY"); await press("TX"); await press("Compare 2 States"); console.log("CUSTOM same order jobs:", posts.join());
  await lose(); await press("Compare different states");
  await press("TX"); await press("NY"); await press("Compare 2 States"); console.log("CUSTOM then reversed jobs:", posts.join());
});
it("ss timing", async () => {
  render(<Page />); await act(async () => { fireEvent.change(screen.getByDisplayValue("2000"), { target: { value: "2345" } }); });
  await press("Compare claiming ages"); await lose();
  console.log("SS form shown:", has("Compare claiming ages")); await press("Change assumptions");
  console.log("SS benefit kept:", screen.queryByDisplayValue("2345") !== null); await press("Compare claiming ages"); console.log("SS jobs:", posts.join());
});
it("no rows yet", async () => {
  rows = false; render(<Page />); await press("NY"); await press("TX"); await press("Compare 2 States"); await lose();
  console.log("NOROWS button to rerun shown, selection kept:", has("Compare 2 States")); await press("Compare 2 States"); console.log("NOROWS jobs:", posts.join());
  expect(1).toBe(1);
});
