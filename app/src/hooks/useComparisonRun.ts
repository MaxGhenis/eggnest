import { useCallback, useEffect, useRef, useState } from "react";
import type { ComparisonOptionStatus, ComparisonRequestOptions } from "../lib/api";
import { canTryAgain, comparisonErrorMessage } from "../lib/comparisonErrors";

type Compare<TResult> = (options: ComparisonRequestOptions<TResult>) => Promise<TResult>;

interface RunState<TResult> {
  fingerprint: string;
  signal: AbortSignal;
  /** Sends the request this run is for. */
  compare: Compare<TResult>;
  result: TResult | null;
  options: ComparisonOptionStatus[];
  isRunning: boolean;
  isStarting: boolean;
  contactLost: boolean;
  error: string | null;
  canRunAgain: boolean;
}

/** How a comparison stands, beside its rows, options and error. */
export interface ComparisonRunDetails {
  /** The server hasn't answered yet, so any rows and options are from the run before. */
  isStarting: boolean;
  /** The last read of a running comparison failed. Reading goes on. */
  contactLost: boolean;
  /** Sends exactly the same request again, or null when that can't help. */
  runAgain: (() => Promise<void>) | null;
}

export interface ComparisonRun<TResult> {
  /** The options finished so far while running, and all of them after. */
  result: TResult | null;
  options: ComparisonOptionStatus[];
  isRunning: boolean;
  error: string | null;
  details: ComparisonRunDetails;
  start: (compare: Compare<TResult>) => Promise<void>;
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

  const launch = useCallback(async (
    compare: Compare<TResult>,
    // Rows to show until the server answers, so that a failed try loses none.
    shown: Pick<RunState<TResult>, "result" | "options">,
  ) => {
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
    const ended = { isRunning: false, isStarting: false, contactLost: false };

    setRun({
      ...shown, fingerprint, signal, compare,
      isRunning: true, isStarting: true, contactLost: false, error: null, canRunAgain: false,
    });
    try {
      const result = await compare({
        signal,
        onUpdate: (status) => update({
          result: status.result ?? null,
          options: status.options,
          isStarting: false,
        }),
        onContact: (inContact) => update({ contactLost: !inContact }),
      });
      update({ ...ended, result });
    } catch (error) {
      update({ ...ended, error: comparisonErrorMessage(error), canRunAgain: canTryAgain(error) });
    }
  }, [fingerprint]);

  const start = useCallback(
    (compare: Compare<TResult>) => launch(compare, { result: null, options: [] }),
    [launch],
  );

  const current = run?.fingerprint === fingerprint ? run : null;
  const someFailed = current?.options.some((option) => option.status === "failed") ?? false;
  const mayRunAgain = current && !current.isRunning &&
    (current.error ? current.canRunAgain : someFailed);

  return {
    result: current?.result ?? null,
    options: current?.options ?? [],
    isRunning: current?.isRunning ?? false,
    error: current?.error ?? null,
    details: {
      isStarting: current?.isStarting ?? false,
      contactLost: current?.contactLost ?? false,
      runAgain: mayRunAgain
        ? () => launch(current.compare, { result: current.result, options: current.options })
        : null,
    },
    start,
    reset,
  };
}
