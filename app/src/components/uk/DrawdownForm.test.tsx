import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { UKDrawdownYearInput } from "../../lib/api-uk-drawdown";
import { EXAMPLE_INPUTS, LUMP_SUM_ALLOWANCE } from "../../lib/uk-drawdown";
import { DrawdownForm } from "./DrawdownForm";

function renderForm(overrides: Partial<UKDrawdownYearInput> = {}) {
  const onChange = vi.fn();
  render(<DrawdownForm inputs={{ ...EXAMPLE_INPUTS, ...overrides }} onChange={onChange} />);
  return onChange;
}

describe("DrawdownForm", () => {
  it("offers the four places to draw from, by name", () => {
    const onChange = renderForm();
    expect(screen.getByRole("radio", { name: "Pension pot" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "ISAs" }));
    expect(onChange).toHaveBeenCalledWith({ draw_source: "isa" });
  });

  it("asks how a pension draw comes out only for a pension draw", () => {
    renderForm({ draw_source: "cash" });
    expect(screen.queryByRole("radio", { name: "One-off" })).not.toBeInTheDocument();
    expect(screen.queryByText("Tax-free cash")).not.toBeInTheDocument();
  });

  it("explains how DWP treats each kind of withdrawal", () => {
    renderForm();
    expect(screen.getByText("DWP counts regular withdrawals as income.")).toBeInTheDocument();
    renderForm({ sipp_draw_pattern: "one_off" });
    expect(
      screen.getByText("DWP counts a one-off withdrawal as savings and values what’s left in your pot again."),
    ).toBeInTheDocument();
  });

  it("sends the tax-free share as a number", () => {
    const onChange = renderForm();
    fireEvent.click(screen.getByRole("radio", { name: "None" }));
    expect(onChange).toHaveBeenCalledWith({
      sipp_tax_free_fraction: 0,
      sipp_tax_free_cash_first: false,
    });
  });

  it("offers tax-free cash first only for a one-off draw", () => {
    renderForm();
    expect(screen.queryByRole("radio", { name: "Tax-free cash first" })).not.toBeInTheDocument();
    const onChange = renderForm({ sipp_draw_pattern: "one_off" });
    fireEvent.click(screen.getByRole("radio", { name: "Tax-free cash first" }));
    expect(onChange).toHaveBeenCalledWith({
      sipp_tax_free_fraction: 0.25,
      sipp_tax_free_cash_first: true,
    });
  });

  it("shows a regular draw a quarter tax free when cash first was chosen for a one-off", () => {
    renderForm({ sipp_draw_pattern: "regular", sipp_tax_free_cash_first: true });
    expect(screen.getByRole("radio", { name: "A quarter" })).toBeChecked();
  });

  it("asks for the State Pension's yearly rate and whether it's deferred", () => {
    const onChange = renderForm();
    expect(screen.getByLabelText("State Pension, yearly rate")).toBeInTheDocument();
    const deferred = screen.getByRole("checkbox", { name: "I’m putting off claiming it" });
    expect(deferred).toHaveAccessibleDescription(
      "Pension Credit still counts a State Pension you could claim.",
    );
    fireEvent.click(deferred);
    expect(onChange).toHaveBeenCalledWith({ state_pension_deferred: true });
  });

  it("asks for the last day of work only when there are earnings", () => {
    // U2: Pension Credit counts no earnings from a job that ended before
    // someone first qualifies (SI 2002/1792 Sch VI para 6).
    const label = "Last day of work, if before 6 April 2027";
    renderForm();
    expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    const onChange = renderForm({ employment_income: 4_800 });
    const field = screen.getByLabelText(label);
    expect(field).toHaveValue("");
    expect(field).toHaveAttribute("min", "2026-04-06");
    expect(field).toHaveAttribute("max", "2027-04-05");
    expect(field).toHaveAccessibleDescription(
      "Enter your earnings up to this day above. We spread them evenly from 6 April 2026, or over the whole tax year if you leave this blank.",
    );
    fireEvent.change(field, { target: { value: "2026-09-30" } });
    expect(onChange).toHaveBeenLastCalledWith({ employment_ends: "2026-09-30" });
  });

  it("clears the last day of work when the date is", () => {
    const onChange = renderForm({ employment_income: 4_800, employment_ends: "2026-09-30" });
    const field = screen.getByLabelText("Last day of work, if before 6 April 2027");
    expect(field).toHaveValue("2026-09-30");
    fireEvent.change(field, { target: { value: "" } });
    expect(onChange).toHaveBeenLastCalledWith({ employment_ends: null });
  });

  it("asks about deferral only when there is a State Pension", () => {
    renderForm({ state_pension: 0 });
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("reads amounts typed with pound signs and commas", () => {
    const onChange = renderForm();
    const field = screen.getByLabelText("Pension pots");
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: "£12,500" } });
    expect(onChange).toHaveBeenLastCalledWith({ sipp_balance: 12_500 });
  });

  it("treats anything that isn't a positive amount as nothing", () => {
    const onChange = renderForm();
    const field = screen.getByLabelText("Earnings from a job, before tax");
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: "abc" } });
    expect(onChange).toHaveBeenLastCalledWith({ employment_income: 0 });
    fireEvent.change(field, { target: { value: "-50" } });
    expect(onChange).toHaveBeenLastCalledWith({ employment_income: 0 });
  });

  it("shows grouped figures until someone edits them", () => {
    renderForm({ sipp_balance: 400_000 });
    const field = screen.getByLabelText("Pension pots") as HTMLInputElement;
    expect(field.value).toBe("400,000");
    fireEvent.focus(field);
    expect(field.value).toBe("400000");
    fireEvent.blur(field);
    expect(field.value).toBe("400,000");
  });

  it("uses the table unless a provider's figure is entered, 0 included", () => {
    // U8: the API takes 0 as a provider's figure (models_uk_drawdown.py,
    // annuity_income_per_1000) and reads the table only for null; the page
    // sent null for a typed 0.
    const onChange = renderForm();
    const field = screen.getByLabelText("Annuity income per £1,000 of pot");
    expect(field).toHaveValue("");
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: "0" } });
    expect(onChange).toHaveBeenLastCalledWith({ annuity_income_per_1000: 0 });
    fireEvent.change(field, { target: { value: "75" } });
    expect(onChange).toHaveBeenLastCalledWith({ annuity_income_per_1000: 75 });
    fireEvent.change(field, { target: { value: "" } });
    expect(onChange).toHaveBeenLastCalledWith({ annuity_income_per_1000: null });
  });

  it("caps the Lump Sum Allowance at the legal maximum", () => {
    const onChange = renderForm();
    const field = screen.getByLabelText("Lump Sum Allowance left");
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: "999999" } });
    expect(onChange).toHaveBeenLastCalledWith({ lump_sum_allowance_remaining: LUMP_SUM_ALLOWANCE });
  });

  it("leaves Scotland out and says why", () => {
    renderForm();
    const options = screen.getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["England", "Wales", "Northern Ireland"]);
    expect(screen.getByLabelText("Where you live")).toHaveAccessibleDescription(
      "The Scottish Parliament sets its own income tax rates, which we don’t cover.",
    );
  });
});
