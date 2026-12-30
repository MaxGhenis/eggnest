import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AnnuityInput, SimulationInput } from "../../lib/api";
import { DEFAULT_ANNUITY, DEFAULT_PARAMS, DEFAULT_SPOUSE } from "../../lib/constants";
import { AboutYouStep, AnnuityStep, MoneyStep } from "./WizardSteps";

describe("Required withdrawals note", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 5, 15));
  });
  afterEach(() => vi.useRealTimers());

  function renderStep(params: Partial<SimulationInput>, spouseAge = DEFAULT_SPOUSE.age) {
    render(
      <MoneyStep params={{ ...DEFAULT_PARAMS, ...params }} updateParam={vi.fn()}
        spouse={{ ...DEFAULT_SPOUSE, age: spouseAge }}
        portfolioMode="detailed" setPortfolioMode={vi.fn()} holdings={[]} setHoldings={vi.fn()}
        withdrawalStrategy="taxable_first" setWithdrawalStrategy={vi.fn()} />,
    );
    return screen.getByText(/required withdrawals \(RMDs\)/);
  }

  it("gives the person's own starting age", () => {
    expect(renderStep({ current_age: 65 })).toHaveTextContent(
      "Yours start at age 75, for someone born in 1961 (this year minus your age).",
    );
    expect(screen.queryByText(/your spouse/)).not.toBeInTheDocument();
  });

  it("gives the spouse's too, when there is one", () => {
    const note = renderStep({ current_age: 65, has_spouse: true }, 67);
    expect(note).toHaveTextContent("Yours start at age 75");
    expect(note).toHaveTextContent("If your spouse outlives you, we switch to their age, and theirs start at 73.");
  });
});

describe("Annuity tax note", () => {
  function renderStep(has_annuity: boolean) {
    render(
      <AnnuityStep params={{ ...DEFAULT_PARAMS, has_annuity }} updateParam={vi.fn()}
        annuity={DEFAULT_ANNUITY} setAnnuity={vi.fn()} />,
    );
    return screen.queryByText(/We tax each payment in full/);
  }

  it("says what the annuity's tax assumes, beside its fields", () => {
    expect(renderStep(true)).toHaveTextContent("this overstates your tax");
  });

  it("stays hidden without an annuity", () => {
    expect(renderStep(false)).not.toBeInTheDocument();
  });
});

describe("Annuity years", () => {
  function years(annuity_type: AnnuityInput["annuity_type"]) {
    render(
      <AnnuityStep params={{ ...DEFAULT_PARAMS, has_annuity: true }} updateParam={vi.fn()}
        annuity={{ ...DEFAULT_ANNUITY, annuity_type }} setAnnuity={vi.fn()} />,
    );
    return screen.queryByText(/period \(years\)/)?.textContent;
  }

  it.each([
    ["life_with_guarantee", "Guarantee period (years)"],
    ["fixed_period", "Payment period (years)"],
    ["life_only", undefined],
  ] as const)("calls them what they are for %s", (type, label) => {
    expect(years(type)).toBe(label);
  });
});

describe("Filing status note", () => {
  function note(filing_status: SimulationInput["filing_status"]) {
    render(<AboutYouStep params={{ ...DEFAULT_PARAMS, filing_status }} updateParam={vi.fn()} />);
    return screen.queryByText(/After one of you dies, the other files as single from the next year/);
  }

  it("says how a couple's survivor files", () => {
    expect(note("married_filing_jointly")).toBeInTheDocument();
  });

  it("stays hidden for one person", () => {
    expect(note("head_of_household")).not.toBeInTheDocument();
  });
});

describe("First-year savings", () => {
  function show(params: Partial<SimulationInput>, detailed = false) {
    render(<MoneyStep params={{ ...DEFAULT_PARAMS, ...params }} updateParam={vi.fn()}
      spouse={DEFAULT_SPOUSE} portfolioMode={detailed ? "detailed" : "simple"}
      setPortfolioMode={vi.fn()} holdings={[]} setHoldings={vi.fn()}
      withdrawalStrategy="taxable_first" setWithdrawalStrategy={vi.fn()} />);
  }

  it("subtracts current benefits and pension for the conservative saver", () => {
    show({ current_age: 67, initial_capital: 400000, annual_spending: 50000,
      social_security_monthly: 2200, pension_annual: 18000 });
    expect(screen.getByText("1.4% withdrawal rate")).toBeInTheDocument();
  });

  it("explains how one total is taxed beside the field", () => {
    show({});
    expect(screen.getByText(/brokerage account.*401\(k\) or IRA.*By account type/)).toBeInTheDocument();
    expect(screen.getByText("12.0% withdrawal rate")).toBeInTheDocument();
  });

  it("leaves the warning out for account entry", () => {
    show({}, true);
    expect(screen.queryByText(/brokerage account/)).not.toBeInTheDocument();
  });
});
