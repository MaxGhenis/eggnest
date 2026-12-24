import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useComparisons } from "../hooks/useComparisons";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE } from "../lib/constants";
import { AllocationComparison, SSTimingComparison, StateComparison } from "../components/simulator/ComparisonPanel";

const simResult = {};
const NONE: never[] = [];
function Page({ params = DEFAULT_PARAMS }) {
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
    <AllocationComparison allocationResult={c.allocationResult} isComparingAllocations={c.isComparingAllocations} hasAccountList={c.hasAccountList}
      options={c.allocationOptions} error={c.allocationError} onCompare={c.handleCompareAllocations} onReset={c.resetAllocations} />
  </>;
}
const row = (state: string, t: number) => ({ state, success_rate: .9, median_final_value: 1, total_taxes_median: t, total_withdrawn_median: 1, net_after_tax_median: 1 });
const json = (v: unknown, code = 200) => new Response(JSON.stringify(v), { status: code });
const running = { job_id: "j", kind: "states", status: "running", progress: .3, error: null, created_at: "", updated_at: "",
  options: [{ option: "CA", status: "succeeded", progress: 1 }, { option: "NY", status: "running", progress: .1 }, { option: "TX", status: "running", progress: .1 }],
  result: { base_state: "CA", results: [row("CA", 5)], tax_savings_vs_base: { CA: 0 } } };
const bodies: { compare_states: string[] }[] = [];
let offlineFrom = Infinity, offlineTo = Infinity, polls: number[] = [];
let post: () => Response = () => json({ ...running, status: "queued", result: null, options: running.options.map(o => ({ ...o, status: "queued", progress: 0 })) }, 202);
const defaultPost = post;
beforeEach(() => {
  vi.useFakeTimers(); vi.setSystemTime(0); bodies.length = 0; polls = []; offlineFrom = offlineTo = Infinity; post = defaultPost;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (_u, o) => {
    if (Date.now() >= offlineFrom && Date.now() < offlineTo) throw new TypeError("Failed to fetch");
    if (o?.method === "POST") { bodies.push(JSON.parse(String(o.body))); return post(); }
    polls.push(Date.now()); return json(running);
  });
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });
const go = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const buttons = () => screen.getAllByRole("button").map(b => b.textContent).filter(t => (t ?? "").length > 2);
const press = (n: string) => act(async () => { fireEvent.click(screen.getByRole("button", { name: n })); });

it("A lost contact after partial rows, custom states", async () => {
  render(<Page />);
  await press("NY"); await press("TX"); await press("Compare 2 States");
  console.log("A focus after press:", document.activeElement?.tagName);
  await go(30_000);
  console.log("A polls before outage", polls.length);
  offlineFrom = Date.now(); offlineTo = offlineFrom + 9_000;
  await go(20_000);
  console.log("A alert:", screen.getByRole("alert").textContent);
  console.log("A buttons:", buttons());
  const before = polls.length; await go(120_000);
  console.log("A polls in the two minutes after the network came back:", polls.length - before);
  await press("Compare different states");
  console.log("A after reset:", buttons(), "alert:", screen.queryByRole("alert")?.textContent);
  await press("TX"); await press("NY"); await press("Compare 2 States");
  console.log("A bodies:", bodies.map(b => b.compare_states));
});
it("B birth year 196", async () => {
  post = () => json({ detail: [{ loc: ["body", "birth_year"], msg: "Input should be greater than or equal to 1900", type: "x" }] }, 422);
  render(<Page />);
  await press("Compare claiming ages");
  console.log("B alert:", screen.getByRole("alert").textContent);
});
it("C old API and double press and inputs change", async () => {
  post = () => json({ detail: "Not Found" }, 404);
  const { rerender } = render(<Page />);
  await press("Compare to no-income-tax states");
  console.log("C alert:", screen.getByRole("alert").textContent);
  post = defaultPost;
  await act(async () => { const b = screen.getByRole("button", { name: "Compare to no-income-tax states" }); fireEvent.click(b); fireEvent.click(b); });
  await go(10_000);
  console.log("C posts", bodies.length, "status:", screen.getByRole("status").textContent);
  rerender(<Page params={{ ...DEFAULT_PARAMS, annual_spending: 12345 }} />);
  await go(0);
  const n = polls.length; await go(30_000);
  console.log("C polls after inputs change", polls.length - n, "tables", screen.queryAllByRole("table").length);
});
it("D all queued", async () => {
  vi.mocked(globalThis.fetch).mockImplementation(async () => post());
  render(<Page />); await press("Compare to no-income-tax states"); await go(14 * 60_000);
  console.log("D after 14 min queued:", screen.getByRole("status").textContent);
});
it("E finish", async () => {
  post = () => json({ ...running, status: "succeeded" }, 202);
  render(<Page />); await press("Compare to no-income-tax states"); await go(1000);
  console.log("E live regions at the end:", screen.queryAllByRole("status").length, screen.queryAllByRole("alert").length, document.querySelectorAll("[aria-live]").length);
  expect(1).toBe(1);
});
