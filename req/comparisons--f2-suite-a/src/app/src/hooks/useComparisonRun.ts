import { useCallback, useEffect, useRef, useState } from "react";
import type { ComparisonOptionStatus, ComparisonRequestOptions } from "../lib/api";

interface RunState<TResult> {
  fingerprint: string;
  signal: AbortSignal;
  result: TResult | null;
  options: ComparisonOptionStatus[];
  isRunning: boolean;
  error: string | null;
}

export interface ComparisonRun<TResult> {
  /** The options finished so far while running, and all of them after. */
  result: TResult | null;
  options: ComparisonOptionStatus[];
  isRunning: boolean;
  error: string | null;
  start: (
    compare: (options: ComparisonRequestOptions<TResult>) => Promise<TResult>
  ) => Promise<void>;
  reset: () => void;
}

/**
 * One comparison's progress, rows and error. The run belongs to the inputs in
 * `fingerprint`: when they change, polling stops and its rows disappear.
 */
export function useComparisonRun<TResult>(fingerprint: string): ComparisonRun<TResult> {
  const [run, setRun] = useState<RunState<TResult> | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const reset = useCallback(() => {
    controllerRef.current?.abort();
    setRun(null);
  }, []);

  useEffect(() => () => controllerRef.current?.abort(), [fingerprint]);

  const start = useCallback<ComparisonRun<TResult>["start"]>(async (compare) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const { signal } = controller;
    // Without this, going back to these inputs would show a run nobody polls.
    signal.addEventListener("abort", () => {
      setRun((previous) => previous?.signal === signal && previous.isRunning ? null : previous);
    });

    const update = (changes: Partial<RunState<TResult>>) => {
      // A cancelled run must not write over the one that replaced it.
      if (!signal.aborted) {
        setRun((previous) => previous && { ...previous, ...changes });
      }
    };

    setRun({ fingerprint, signal, result: null, options: [], isRunning: true, error: null });
    try {
      const result = await compare({
        signal,
        onUpdate: (status) => update({ result: status.result ?? null, options: status.options }),
      });
      update({ result, isRunning: false });
    } catch (error) {
      update({
        error: error instanceof Error ? error.message : "The comparison failed. Please try again.",
        isRunning: false,
      });
    }
  }, [fingerprint]);

  const current = run?.fingerprint === fingerprint ? run : null;
  return {
    result: current?.result ?? null,
    options: current?.options ?? [],
    isRunning: current?.isRunning ?? false,
    error: current?.error ?? null,
    start,
    reset,
  };
}
