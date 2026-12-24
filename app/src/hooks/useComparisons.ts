import { useState, useCallback, useMemo } from "react";
import {
  compareStates,
  compareSSTimings,
  compareAllocations,
  type SimulationInput,
  type SpouseInput,
  type AnnuityInput,
  type ComparisonOptionStatus,
  type Holding,
  type StateComparisonResult,
  type SSTimingComparisonResult,
  type AllocationComparisonResult,
} from "../lib/api";
import { NO_TAX_STATES } from "../lib/constants";
import { buildFullParams } from "../lib/simulatorUtils";
import { useComparisonRun, type ComparisonRunDetails } from "./useComparisonRun";
import type { PortfolioMode, WithdrawalStrategy } from "./usePortfolio";

const COMPARED_ALLOCATIONS = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0];

export interface UseComparisonsReturn {
  // Each result holds the rows finished so far while its comparison runs.

  // State comparison
  stateComparisonResult: StateComparisonResult | null;
  stateComparisonOptions: ComparisonOptionStatus[];
  stateComparisonError: string | null;
  stateComparisonRun: ComparisonRunDetails;
  isComparingStates: boolean;
  selectedCompareStates: string[];
  resetStateComparison: () => void;
  /** Compares the states given, or the no-income-tax states. */
  handleCompareStates: (statesToCompare?: string[]) => Promise<void>;
  toggleCompareState: (state: string) => void;

  // SS timing comparison
  ssTimingResult: SSTimingComparisonResult | null;
  ssTimingOptions: ComparisonOptionStatus[];
  ssTimingError: string | null;
  ssTimingRun: ComparisonRunDetails;
  isComparingSSTiming: boolean;
  birthYear: number;
  setBirthYear: React.Dispatch<React.SetStateAction<number>>;
  piaMonthly: number;
  setPiaMonthly: React.Dispatch<React.SetStateAction<number>>;
  resetSSTiming: () => void;
  handleCompareSSTimings: () => Promise<void>;

  // Allocation comparison
  allocationResult: AllocationComparisonResult | null;
  allocationOptions: ComparisonOptionStatus[];
  allocationError: string | null;
  allocationRun: ComparisonRunDetails;
  isComparingAllocations: boolean;
  /** The portfolio is a list of accounts, each with its own fund, so a mix would change nothing. */
  hasAccountList: boolean;
  resetAllocations: () => void;
  handleCompareAllocations: () => Promise<void>;
}

interface ComparisonDeps {
  params: SimulationInput;
  spouse: SpouseInput;
  annuity: AnnuityInput;
  portfolioMode: PortfolioMode;
  holdings: Holding[];
  withdrawalStrategy: WithdrawalStrategy;
  result: unknown;
}

const resultIdentityTokens = new WeakMap<object, number>();
let nextResultIdentityToken = 1;

function getResultIdentityToken(result: unknown): string {
  if (result === null || result === undefined) {
    return "none";
  }

  if (typeof result === "object" || typeof result === "function") {
    let token = resultIdentityTokens.get(result);
    if (token === undefined) {
      token = nextResultIdentityToken;
      nextResultIdentityToken += 1;
      resultIdentityTokens.set(result, token);
    }
    return `ref:${token}`;
  }

  return `value:${JSON.stringify(result)}`;
}

export function useComparisons(deps: ComparisonDeps): UseComparisonsReturn {
  const { params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy, result } = deps;

  const [pickedStates, setPickedStates] = useState<string[]>([]);
  // A state picked for an earlier plan can be this plan's own.
  const selectedCompareStates = useMemo(
    () => pickedStates.filter(s => s !== params.state), [pickedStates, params.state],
  );
  const [birthYear, setBirthYear] = useState<number>(1960);
  const [piaMonthly, setPiaMonthly] = useState<number>(2000);

  const getFullParams = useCallback(
    () => buildFullParams(params, params.has_spouse ? spouse : undefined, annuity, portfolioMode, holdings, withdrawalStrategy),
    [params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy],
  );

  const baseComparisonFingerprint = useMemo(
    () => JSON.stringify({
      params: getFullParams(),
      result: getResultIdentityToken(result),
    }),
    [getFullParams, result],
  );

  const ssTimingComparisonFingerprint = useMemo(() => JSON.stringify({
    base: baseComparisonFingerprint,
    birthYear,
    piaMonthly,
  }), [baseComparisonFingerprint, birthYear, piaMonthly]);

  const states = useComparisonRun<StateComparisonResult>(baseComparisonFingerprint);
  const ssTiming = useComparisonRun<SSTimingComparisonResult>(ssTimingComparisonFingerprint);
  const allocations = useComparisonRun<AllocationComparisonResult>(baseComparisonFingerprint);

  const { start: startStates } = states;
  const handleCompareStates = useCallback(async (statesToCompare?: string[]) => {
    if (!result) return;

    const compared = statesToCompare ??
      NO_TAX_STATES.filter(s => s !== params.state).slice(0, 5);

    await startStates((options) => compareStates(getFullParams(), compared, options));
  }, [result, params.state, getFullParams, startStates]);

  const toggleCompareState = useCallback((state: string) => {
    setPickedStates(
      selectedCompareStates.includes(state)
        ? selectedCompareStates.filter(s => s !== state)
        : selectedCompareStates.length < 5 ? [...selectedCompareStates, state] : selectedCompareStates
    );
  }, [selectedCompareStates]);

  const { start: startSSTiming } = ssTiming;
  const handleCompareSSTimings = useCallback(async () => {
    if (!result) return;
    await startSSTiming((options) =>
      compareSSTimings(getFullParams(), birthYear, piaMonthly, undefined, options));
  }, [result, birthYear, piaMonthly, getFullParams, startSSTiming]);

  const { start: startAllocations } = allocations;
  const hasAccountList = getFullParams().holdings !== undefined;
  const handleCompareAllocations = useCallback(async () => {
    if (!result || hasAccountList) return;
    await startAllocations((options) =>
      compareAllocations(getFullParams(), COMPARED_ALLOCATIONS, options));
  }, [result, hasAccountList, getFullParams, startAllocations]);

  return {
    stateComparisonResult: states.result,
    stateComparisonOptions: states.options,
    stateComparisonError: states.error,
    stateComparisonRun: states.details,
    isComparingStates: states.isRunning,
    selectedCompareStates,
    resetStateComparison: states.reset,
    handleCompareStates,
    toggleCompareState,

    ssTimingResult: ssTiming.result,
    ssTimingOptions: ssTiming.options,
    ssTimingError: ssTiming.error,
    ssTimingRun: ssTiming.details,
    isComparingSSTiming: ssTiming.isRunning,
    birthYear,
    setBirthYear,
    piaMonthly,
    setPiaMonthly,
    resetSSTiming: ssTiming.reset,
    handleCompareSSTimings,

    allocationResult: allocations.result,
    allocationOptions: allocations.options,
    allocationError: allocations.error,
    allocationRun: allocations.details,
    isComparingAllocations: allocations.isRunning,
    hasAccountList,
    resetAllocations: allocations.reset,
    handleCompareAllocations,
  };
}
