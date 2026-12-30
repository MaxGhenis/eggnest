"use client";

import { createContext, useContext, type ReactNode } from "react";
import { useComparisons, type UseComparisonsReturn } from "../hooks/useComparisons";
import { useSimulationContext } from "./SimulationContext";
import { usePortfolioContext } from "./PortfolioContext";

const ComparisonContext = createContext<UseComparisonsReturn | null>(null);

export function useComparisonContext(): UseComparisonsReturn {
  const ctx = useContext(ComparisonContext);
  if (!ctx) throw new Error("useComparisonContext must be used within ComparisonProvider");
  return ctx;
}

export function ComparisonProvider({ children }: { children: ReactNode }) {
  const { params, spouse, annuity, simulation } = useSimulationContext();
  const { portfolioMode, holdings, withdrawalStrategy } = usePortfolioContext();
  const form = { params, spouse, annuity, portfolioMode, holdings, withdrawalStrategy };

  // The tools compare the plan on the results page, whatever the form says
  // now. Before there is a result, they do nothing.
  const comparisons = useComparisons({ ...(simulation.inputs ?? form), result: simulation.result });

  return (
    <ComparisonContext.Provider value={comparisons}>
      {children}
    </ComparisonContext.Provider>
  );
}
