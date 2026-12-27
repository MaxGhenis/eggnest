"use client";

import { createContext, useContext, useEffect, useState, useCallback, type ReactNode } from "react";
import type { SimulationInput, SpouseInput, AnnuityInput } from "../lib/api";
import { useSimulation, type SimulationInputs, type UseSimulationReturn } from "../hooks/useSimulation";
import {
  DEFAULT_PARAMS,
  DEFAULT_SPOUSE,
  DEFAULT_ANNUITY,
} from "../lib/constants";
import { parseUrlParams, type Persona } from "../lib/simulatorUtils";
import { usePortfolioContext } from "./PortfolioContext";

interface SimulationContextValue {
  // Core state
  params: SimulationInput;
  setParams: React.Dispatch<React.SetStateAction<SimulationInput>>;
  updateParam: <K extends keyof SimulationInput>(key: K, value: SimulationInput[K]) => void;
  spouse: SpouseInput;
  setSpouse: React.Dispatch<React.SetStateAction<SpouseInput>>;
  annuity: AnnuityInput;
  setAnnuity: React.Dispatch<React.SetStateAction<AnnuityInput>>;

  // UI state
  showWizard: boolean;
  setShowWizard: React.Dispatch<React.SetStateAction<boolean>>;
  showPersonaPicker: boolean;
  setShowPersonaPicker: React.Dispatch<React.SetStateAction<boolean>>;
  isReceivingSS: boolean;
  setIsReceivingSS: React.Dispatch<React.SetStateAction<boolean>>;
  isSpouseReceivingSS: boolean;
  setIsSpouseReceivingSS: React.Dispatch<React.SetStateAction<boolean>>;

  // Simulation hook return
  simulation: UseSimulationReturn;

  // Actions
  handleSimulate: () => Promise<void>;
  loadPersona: (persona: Persona, runImmediately?: boolean) => void;
  runWhatIfScenario: (modifier: Partial<SimulationInput>) => void;
}

const SimulationContext = createContext<SimulationContextValue | null>(null);

export function useSimulationContext(): SimulationContextValue {
  const ctx = useContext(SimulationContext);
  if (!ctx) throw new Error("useSimulationContext must be used within SimulationProvider");
  return ctx;
}

export function SimulationProvider({ children }: { children: ReactNode }) {
  const {
    portfolioMode, setPortfolioMode, holdings, setHoldings, withdrawalStrategy, setWithdrawalStrategy,
  } = usePortfolioContext();
  const [urlData] = useState(() => parseUrlParams());
  const hasUrlParams = Object.keys(urlData.params).length > 0;

  const [params, setParams] = useState<SimulationInput>(() =>
    hasUrlParams ? { ...DEFAULT_PARAMS, ...urlData.params } : DEFAULT_PARAMS
  );
  const [spouse, setSpouse] = useState<SpouseInput>(() =>
    Object.keys(urlData.spouse).length > 0
      ? { ...DEFAULT_SPOUSE, ...urlData.spouse }
      : DEFAULT_SPOUSE
  );
  const [annuity, setAnnuity] = useState(DEFAULT_ANNUITY);

  const [showWizard, setShowWizard] = useState(true);
  const [showPersonaPicker, setShowPersonaPicker] = useState(!hasUrlParams);
  const [isReceivingSS, setIsReceivingSS] = useState(false);
  const [isSpouseReceivingSS, setIsSpouseReceivingSS] = useState(false);

  const simulation = useSimulation();

  // Whatever changed the form (a saved scenario, an example, an edit), the run
  // under way no longer answers it.
  const { stopOutdatedRun, run, inputs: shownInputs } = simulation;
  useEffect(() => {
    stopOutdatedRun({ params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy });
  }, [stopOutdatedRun, params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy]);

  /** Replaces the whole form, so nothing of an earlier plan is left in it. */
  const fillForm = useCallback((inputs: SimulationInputs) => {
    setParams(inputs.params);
    setSpouse(inputs.spouse);
    setAnnuity(inputs.annuity);
    setPortfolioMode(inputs.portfolioMode);
    setHoldings(inputs.holdings);
    setWithdrawalStrategy(inputs.withdrawalStrategy);
  }, [setPortfolioMode, setHoldings, setWithdrawalStrategy]);

  const runAndShow = useCallback(async (inputs: SimulationInputs) => {
    // After a stopped run the form stays: it holds what stopped it.
    if (await run(inputs)) setShowWizard(false);
  }, [run]);

  const updateParam = useCallback(<K extends keyof SimulationInput>(key: K, value: SimulationInput[K]) => {
    setParams((prev) => ({ ...prev, [key]: value }));
  }, []);

  const handleSimulate = useCallback(
    () => runAndShow({ params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy }),
    [runAndShow, params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy],
  );

  const loadPersona = useCallback((persona: Persona, runImmediately: boolean = false) => {
    const inputs: SimulationInputs = {
      params: persona.params,
      spouse: persona.spouse ?? DEFAULT_SPOUSE,
      annuity: DEFAULT_ANNUITY,
      portfolioMode: "simple",
      holdings: [],
      withdrawalStrategy: "taxable_first",
    };
    fillForm(inputs);
    setShowPersonaPicker(false);
    // Now, not later: a scenario loaded next must find a run to stop.
    if (runImmediately) void runAndShow(inputs);
  }, [fillForm, runAndShow]);

  const runWhatIfScenario = useCallback((modifier: Partial<SimulationInput>) => {
    // Offered only beside a result, as a change to the plan it shows.
    if (!shownInputs) return;
    fillForm({ ...shownInputs, params: { ...shownInputs.params, ...modifier } });
    setShowWizard(true);
  }, [shownInputs, fillForm]);

  return (
    <SimulationContext.Provider value={{
      params, setParams, updateParam,
      spouse, setSpouse,
      annuity, setAnnuity,
      showWizard, setShowWizard,
      showPersonaPicker, setShowPersonaPicker,
      isReceivingSS, setIsReceivingSS,
      isSpouseReceivingSS, setIsSpouseReceivingSS,
      simulation,
      handleSimulate, loadPersona, runWhatIfScenario,
    }}>
      {children}
    </SimulationContext.Provider>
  );
}
