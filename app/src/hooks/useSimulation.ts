import { useState, useCallback, useEffect, useRef } from "react";
import {
  runSimulationWithProgress,
  compareAnnuity,
  isSimulationResult,
  NetworkError,
  type SimulationInput,
  type SimulationResult,
  type YearProgressSummary,
  type SpouseInput,
  type AnnuityInput,
  type Holding,
} from "../lib/api";
import {
  buildUrlParams,
  buildFullParams,
  type AnnuityComparisonResult,
} from "../lib/simulatorUtils";
import { DEFAULT_SPOUSE } from "../lib/constants";
import type { PortfolioMode, WithdrawalStrategy } from "./usePortfolio";

export interface SimulationProgress {
  currentYear: number;
  totalYears: number;
  progress?: number;
  message?: string | null;
  yearSummary?: YearProgressSummary | null;
}

/** Everything on the form that a simulation is made from. */
export interface SimulationInputs {
  params: SimulationInput;
  spouse: SpouseInput;
  annuity: AnnuityInput;
  portfolioMode: PortfolioMode;
  holdings: Holding[];
  withdrawalStrategy: WithdrawalStrategy;
}

/** A finished run. Its parts are kept together, so none can be shown with another run's. */
interface FinishedRun {
  result: SimulationResult;
  annuityResult: AnnuityComparisonResult | null;
  inputs: SimulationInputs;
}

/** The same text for the same simulation, whatever order the fields come in. */
function inputsKey({ params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy }: SimulationInputs): string {
  return JSON.stringify(
    buildFullParams(params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy),
    (_, value: unknown) => value && typeof value === "object" && !Array.isArray(value)
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)))
      : value,
  );
}

export interface UseSimulationReturn {
  result: SimulationResult | null;
  annuityResult: AnnuityComparisonResult | null;
  /** The inputs that produced `result`. The form may have changed since. */
  inputs: SimulationInputs | null;
  isLoading: boolean;
  error: unknown;
  progress: SimulationProgress;
  selectedYearIndex: number | null;
  setSelectedYearIndex: React.Dispatch<React.SetStateAction<number | null>>;
  setError: React.Dispatch<React.SetStateAction<unknown>>;
  /** Stops a run made from other inputs than these, which are on the form now. */
  stopOutdatedRun: (current: SimulationInputs) => void;
  /** Both answer whether the run ended by itself, with a result or an error, and wasn't stopped. */
  handleSimulate: (
    params: SimulationInput,
    spouse: SpouseInput,
    annuity: AnnuityInput,
    portfolioMode: PortfolioMode,
    holdings: Holding[],
    withdrawalStrategy: WithdrawalStrategy,
  ) => Promise<boolean>;
  handleSimulateWithParams: (
    simParams: SimulationInput,
    simSpouse: SpouseInput | undefined,
    annuity: AnnuityInput,
    portfolioMode: PortfolioMode,
    holdings: Holding[],
    withdrawalStrategy: WithdrawalStrategy,
  ) => Promise<boolean>;
}

export function useSimulation(): UseSimulationReturn {
  const [finished, setFinished] = useState<FinishedRun | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [progress, setProgress] = useState<SimulationProgress>({ currentYear: 0, totalYears: 0 });
  const [selectedYearIndex, setSelectedYearIndex] = useState<number | null>(null);

  // Each run owns an AbortController; starting a new run cancels the previous
  // one so a slow earlier run can never overwrite a newer result, and
  // unmounting cancels whatever is in flight.
  const runRef = useRef<{ controller: AbortController; key: string } | null>(null);

  useEffect(() => {
    return () => runRef.current?.controller.abort();
  }, []);

  const beginRun = useCallback((inputs: SimulationInputs): AbortController => {
    runRef.current?.controller.abort();
    const controller = new AbortController();
    runRef.current = { controller, key: inputsKey(inputs) };
    return controller;
  }, []);

  const stopOutdatedRun = useCallback((current: SimulationInputs) => {
    const run = runRef.current;
    if (!run || run.key === inputsKey(current)) return;
    runRef.current = null;
    run.controller.abort();
    setIsLoading(false);
  }, []);

  /** Run the simulation (with annuity comparison when configured). */
  const executeRun = useCallback(async (
    fullParams: SimulationInput,
    inputs: SimulationInputs,
    controller: AbortController,
  ) => {
    const { signal } = controller;
    const { annuity } = inputs;
    const finish = (result: SimulationResult, annuityResult: AnnuityComparisonResult | null) => {
      if (!isSimulationResult(result)) {
        throw new NetworkError("We couldn't reach the calculation service. Please try again.");
      }
      setFinished({ result, annuityResult, inputs });
    };

    if (fullParams.has_annuity && annuity.monthly_payment > 0) {
      // Annuity comparison doesn't support streaming yet, use regular API
      const comparison = await compareAnnuity(
        fullParams,
        annuity.monthly_payment,
        annuity.guarantee_years,
        undefined,
        signal,
      );
      if (signal.aborted) return;
      finish(comparison.simulation_result, comparison);
      return;
    }

    for await (const event of runSimulationWithProgress(fullParams, undefined, signal)) {
      if (signal.aborted) return;
      if (event.type === "progress") {
        setProgress({
          currentYear: event.year,
          totalYears: event.total_years,
          progress: event.progress,
          message: event.message,
          yearSummary: event.year_summary,
        });
      } else if (event.type === "complete") {
        finish(event.result, null);
        return;
      }
    }
    // The connection closed before the end, without an error.
    if (!signal.aborted) throw new NetworkError("We lost contact with the server while your simulation was running.");
  }, []);

  /** Update the browser URL to reflect current simulation params (for sharing). */
  function updateUrlForSharing(params: SimulationInput, spouse: SpouseInput | undefined): void {
    const urlString = buildUrlParams(params, params.has_spouse ? spouse : undefined);
    const newUrl = urlString ? `${window.location.pathname}?${urlString}` : window.location.pathname;
    window.history.replaceState(null, "", newUrl);
  }

  const runSimulationFlow = useCallback(async (
    params: SimulationInput,
    spouse: SpouseInput | undefined,
    annuity: AnnuityInput,
    portfolioMode: PortfolioMode,
    holdings: Holding[],
    withdrawalStrategy: WithdrawalStrategy,
  ) => {
    const inputs: SimulationInputs = {
      params, spouse: spouse ?? DEFAULT_SPOUSE, annuity, portfolioMode, holdings, withdrawalStrategy,
    };
    const controller = beginRun(inputs);
    setIsLoading(true);
    setError(null);
    setProgress({ currentYear: 0, totalYears: params.max_age - params.current_age });

    try {
      const fullParams = buildFullParams(params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy);
      await executeRun(fullParams, inputs, controller);
      if (!controller.signal.aborted) {
        updateUrlForSharing(params, spouse);
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err);
        setFinished(null);
      }
    }
    if (controller.signal.aborted) return false;
    runRef.current = null;
    setIsLoading(false);
    return true;
  }, [beginRun, executeRun]);

  const handleSimulate = useCallback(async (
    params: SimulationInput,
    spouse: SpouseInput,
    annuity: AnnuityInput,
    portfolioMode: PortfolioMode,
    holdings: Holding[],
    withdrawalStrategy: WithdrawalStrategy,
  ) => {
    const resolvedSpouse = params.has_spouse ? spouse : undefined;
    return runSimulationFlow(params, resolvedSpouse, annuity, portfolioMode, holdings, withdrawalStrategy);
  }, [runSimulationFlow]);

  const handleSimulateWithParams = useCallback(async (
    simParams: SimulationInput,
    simSpouse: SpouseInput | undefined,
    annuity: AnnuityInput,
    portfolioMode: PortfolioMode,
    holdings: Holding[],
    withdrawalStrategy: WithdrawalStrategy,
  ) => {
    return runSimulationFlow(simParams, simSpouse, annuity, portfolioMode, holdings, withdrawalStrategy);
  }, [runSimulationFlow]);

  return {
    result: finished?.result ?? null,
    annuityResult: finished?.annuityResult ?? null,
    inputs: finished?.inputs ?? null,
    isLoading,
    error,
    progress,
    selectedYearIndex,
    setSelectedYearIndex,
    setError,
    stopOutdatedRun,
    handleSimulate,
    handleSimulateWithParams,
  };
}
