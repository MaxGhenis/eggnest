import { StrictMode, type ReactNode } from "react";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useComparisonRun } from "./useComparisonRun";
import { compareStates, type SimulationInput, type StateComparisonResult } from "../lib/api";
const input = { state: "CA" } as SimulationInput;
const res = (...s: string[]) => ({ base_state: "CA", results: s.map((state) => ({ state })), tax_savings_vs_base: {} }) as unknown as StateComparisonResult;
const st = (status: string, id: string, result: unknown = null) => ({ job_id: id, status, progress: 0, options: [{ option: "TX", status: "running", progress: 0.2 }], result });
const json = (v: unknown, code = 200) => new Response(JSON.stringify(v), { status: code, headers: { "Content-Type": "application/json" } });
const strict = ({ children }: { children: ReactNode }) => <StrictMode>{children}</StrictMode>;
let polls: string[] = []; let answer: (id: string) => Response | Promise<Response>;
beforeEach(() => {
  vi.useFakeTimers(); polls = []; let n = 0;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, o) => {
    if (o?.method === "POST") return json(st("queued", `j${++n}`), 202);
    const id = String(url).split("/").pop()!; polls.push(id); return answer(id);
  });
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const hook = () => renderHook(({ f }) => useComparisonRun<StateComparisonResult>(f), { initialProps: { f: "a" }, wrapper: strict });

it("strict mode: runs, then finishes", async () => {
  answer = () => json(st("succeeded", "j1", res("CA", "TX")));
  const { result } = hook();
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(0); expect(result.current.isRunning).toBe(true); expect(result.current.options).toHaveLength(1);
  await tick(3000); expect(result.current.isRunning).toBe(false); expect(result.current.result?.results).toHaveLength(2);
});
it("keeps rows and shows an error when polling drops for good, and can be reset and run again", async () => {
  let k = 0; answer = () => (++k === 1 ? json(st("running", "j1", res("CA"))) : Promise.reject(new TypeError("Failed to fetch")));
  const { result } = hook();
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(20000);
  expect(result.current.error).toMatch(/Unable to connect/); expect(result.current.result?.results).toHaveLength(1); expect(k).toBe(4);
  act(() => result.current.reset()); expect(result.current.error).toBeNull(); expect(result.current.result).toBeNull();
  answer = () => json(st("succeeded", "j2", res("CA", "TX")));
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(3000); expect(result.current.result?.results).toHaveLength(2);
});
it("inputs change away and back, twice, then unmount: one poller at most", async () => {
  answer = (id) => json(st("running", id));
  const { result, rerender, unmount } = hook();
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(5000); rerender({ f: "b" }); expect(result.current.isRunning).toBe(false);
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(5000); polls = []; await tick(20000); expect(new Set(polls)).toEqual(new Set(["j2"]));
  rerender({ f: "a" }); await tick(0); expect(result.current.isRunning).toBe(false); expect(result.current.error).toBeNull();
  unmount(); polls = []; await tick(20000); expect(polls).toEqual([]);
});
it("a 500 while polling ends the run with a message", async () => {
  answer = () => json({ detail: "Internal Server Error" }, 500);
  const { result } = hook();
  act(() => { void result.current.start((o) => compareStates(input, ["TX"], o)); });
  await tick(5000); expect(result.current.isRunning).toBe(false); expect(result.current.error).toBeTruthy();
});
