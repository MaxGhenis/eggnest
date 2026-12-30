import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import fc from "fast-check";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import {
  EXAMPLE_FORM,
  NEW_SPOUSE,
  PENSION_LABEL,
  governmentPensionHint,
  pensionHint,
  type USDrawdownForm,
} from "../../lib/us-drawdown";
import { grouped } from "../drawdown/fields";
import { DrawdownForm } from "./DrawdownForm";

// Invariants these tests hold for every input:
// - The gain-share field shows the share it sends: any percent typed to two
//   decimals sends that percent / 100 and shows that percent after blur and
//   on refocus (indep-24 #6; the field showed one decimal, 33.3 for 0.3333).

function renderForm(overrides: Partial<USDrawdownForm> = {}) {
  const onChange = vi.fn();
  const form = { ...EXAMPLE_FORM, ...overrides };
  render(<DrawdownForm form={form} onChange={onChange} />);
  return { onChange, form };
}

function type(field: HTMLElement, value: string) {
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value } });
}

const JOINT = { filing_status: "married_filing_jointly" } as const;

/** The form drawing from investments, holding what it is sent as the page does. */
function InvestmentsForm({ onChange }: { onChange: (update: Partial<USDrawdownForm>) => void }) {
  const [form, setForm] = useState<USDrawdownForm>({ ...EXAMPLE_FORM, draw_source: "taxable" });
  return (
    <DrawdownForm
      form={form}
      onChange={(update) => {
        setForm((current) => ({ ...current, ...update }));
        onChange(update);
      }}
    />
  );
}

describe("DrawdownForm", () => {
  it("offers the four places to draw from, by name", () => {
    const { onChange } = renderForm();
    expect(screen.getByRole("radio", { name: "Traditional IRA or 401(k)" })).toBeChecked();
    for (const name of ["Roth IRA", "Investments", "Cash"]) {
      expect(screen.getByRole("radio", { name })).not.toBeChecked();
    }
    fireEvent.click(screen.getByRole("radio", { name: "Roth IRA" }));
    expect(onChange).toHaveBeenCalledWith({ draw_source: "roth" });
  });

  it("asks whose account only for a couple drawing from an IRA", () => {
    renderForm();
    expect(screen.queryByRole("group", { name: "Whose account" })).not.toBeInTheDocument();
    const { onChange } = renderForm(JOINT);
    fireEvent.click(screen.getByRole("radio", { name: "Your spouse’s" }));
    expect(onChange).toHaveBeenCalledWith({ draw_owner: "spouse" });
  });

  it("asks what kind of account a traditional draw comes from", () => {
    const { onChange } = renderForm();
    const kind = screen.getByRole("group", { name: "Kind of account" });
    expect(within(kind).getByRole("radio", { name: "IRA" })).toBeChecked();
    fireEvent.click(within(kind).getByRole("radio", { name: "Workplace plan" }));
    expect(onChange).toHaveBeenCalledWith({ draw_account: "workplace_plan" });
  });

  it("skips the kind of account for a Roth draw", () => {
    renderForm({ draw_source: "roth" });
    expect(screen.queryByRole("group", { name: "Kind of account" })).not.toBeInTheDocument();
  });

  it("asks where other traditional withdrawals come from once there are some", () => {
    renderForm();
    expect(
      screen.queryByRole("group", { name: "Other withdrawals come from" }),
    ).not.toBeInTheDocument();
    const { onChange } = renderForm({
      you: { ...EXAMPLE_FORM.you, other_traditional_withdrawals: 5_000 },
    });
    const from = screen.getByRole("group", { name: "Other withdrawals come from" });
    fireEvent.click(within(from).getByRole("radio", { name: "Workplace plan" }));
    expect(onChange).toHaveBeenCalledWith({
      you: {
        ...EXAMPLE_FORM.you,
        other_traditional_withdrawals: 5_000,
        other_withdrawals_account: "workplace_plan",
      },
    });
  });

  it("skips whose account for investments and cash, which the couple holds together", () => {
    renderForm({ ...JOINT, draw_source: "cash" });
    expect(screen.queryByRole("group", { name: "Whose account" })).not.toBeInTheDocument();
  });

  it("asks for the gain on a sale only for investments, and sends it as a share", () => {
    renderForm();
    expect(screen.queryByLabelText("Gain as a share of each sale")).not.toBeInTheDocument();
    const { onChange } = renderForm({ draw_source: "taxable" });
    const field = screen.getByLabelText("Gain as a share of each sale") as HTMLInputElement;
    expect(field.value).toBe("50");
    type(field, "75");
    expect(onChange).toHaveBeenLastCalledWith({ taxable_gain_share: 0.75 });
    type(field, "75%");
    expect(onChange).toHaveBeenLastCalledWith({ taxable_gain_share: 0.75 });
    type(field, "150");
    expect(onChange).toHaveBeenLastCalledWith({ taxable_gain_share: 1 });
  });

  it("shows the gain share it sends, to the two decimals it reads", () => {
    // indep-24 #6: typing 33.33 sent 0.3333 but showed 33.3 after blur and on
    // refocus; 0.04 showed 0 and 99.99 showed 100.
    fc.assert(
      fc.property(fc.integer({ min: 0, max: 10_000 }), fc.boolean(), (hundredths, sign) => {
        const percent = hundredths / 100;
        const onChange = vi.fn();
        const { unmount } = render(<InvestmentsForm onChange={onChange} />);
        const field = screen.getByLabelText("Gain as a share of each sale") as HTMLInputElement;
        type(field, `${percent}${sign ? "%" : ""}`);
        const share = onChange.mock.lastCall?.[0].taxable_gain_share;
        expect(Math.abs(share * 100 - percent)).toBeLessThan(1e-9);
        fireEvent.blur(field);
        expect(field.value).toBe(grouped(percent));
        fireEvent.focus(field);
        expect(field.value).toBe(percent ? String(percent) : "");
        unmount();
      }),
      {
        numRuns: 60,
        examples: [
          [3_333, false],
          [4, false],
          [9_999, true],
          [725, false],
          [1_234, true],
        ],
      },
    );
  });

  it("shows a share typed past two decimals as the two it keeps", () => {
    const onChange = vi.fn();
    render(<InvestmentsForm onChange={onChange} />);
    const field = screen.getByLabelText("Gain as a share of each sale") as HTMLInputElement;
    type(field, "12.345");
    expect(onChange).toHaveBeenLastCalledWith({ taxable_gain_share: 12.35 / 100 });
    fireEvent.blur(field);
    expect(field.value).toBe("12.35");
  });

  it("lists the 50 states and DC and sends the state's code", () => {
    const { onChange } = renderForm();
    const state = screen.getByLabelText("State") as HTMLSelectElement;
    expect(within(state).getAllByRole("option")).toHaveLength(51);
    expect(state.value).toBe("NC");
    expect(within(state).getByRole("option", { name: "North Carolina" })).toHaveProperty(
      "selected",
      true,
    );
    fireEvent.change(state, { target: { value: "TX" } });
    expect(onChange).toHaveBeenCalledWith({ state: "TX" });
  });

  it("reads a birth year as digits only", () => {
    const { onChange, form } = renderForm();
    const field = screen.getByLabelText("Your birth year");
    expect(field).toHaveAttribute("maxLength", "4");
    fireEvent.change(field, { target: { value: "19a5" } });
    expect(onChange).toHaveBeenLastCalledWith({ you: { ...form.you, birth_year: 195 } });
    fireEvent.change(field, { target: { value: "" } });
    expect(onChange).toHaveBeenLastCalledWith({ you: { ...form.you, birth_year: 0 } });
  });

  it("asks for a spouse's figures only when filing jointly", () => {
    renderForm();
    expect(screen.queryByLabelText("Your spouse’s birth year")).not.toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Income in 2026, before you draw" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Traditional IRAs and 401(k)s")).toBeInTheDocument();

    renderForm(JOINT);
    expect(screen.getByLabelText("Your spouse’s birth year")).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Your income in 2026, before you draw" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Your spouse’s income in 2026" })).toBeInTheDocument();
    expect(screen.getByLabelText("Your traditional IRAs and 401(k)s")).toBeInTheDocument();
    expect(screen.getByLabelText("Your spouse’s Roth IRAs")).toBeInTheDocument();
  });

  it("changes one of a spouse's figures and keeps the rest", () => {
    const spouse = { ...NEW_SPOUSE, social_security: 18_000 };
    const { onChange } = renderForm({ ...JOINT, spouse });
    const income = within(screen.getByRole("group", { name: "Your spouse’s income in 2026" }));
    type(income.getByLabelText("Pensions and annuities"), "6000");
    expect(onChange).toHaveBeenLastCalledWith({ spouse: { ...spouse, pension_income: 6_000 } });
  });

  it("reads amounts typed with dollar signs and commas", () => {
    const { onChange } = renderForm();
    type(screen.getByLabelText("Cash and savings"), "$12,500");
    expect(onChange).toHaveBeenLastCalledWith({ cash_savings: 12_500 });
  });

  it("keeps other withdrawals and Roth conversions behind a summary", () => {
    renderForm();
    const details = screen.getByText("Other withdrawals and Roth conversions").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(details as HTMLElement).getByLabelText("Roth conversions")).toBeInTheDocument();
  });

  it("reads each hint to a screen reader with its field", () => {
    renderForm();
    expect(screen.getByLabelText("Tax-exempt interest")).toHaveAccessibleDescription(
      "Such as from municipal bonds. It can make more of your Social Security taxable and raise what you pay for Medicare.",
    );
    expect(screen.getByLabelText("Your birth year")).toHaveAccessibleDescription(
      "We cover people 65 or older by the end of 2026.",
    );
    expect(screen.getByLabelText("Wages")).toHaveAccessibleDescription(
      "From an employer. We don’t work out self-employment tax.",
    );
  });

  it("promises a required minimum only when withdrawals come from IRAs", () => {
    // A11: the API leaves the minimum out once a workplace plan is chosen,
    // even at a draw of $0 (models_us_drawdown.uses_workplace_plan), while
    // both hints said we figure it from the whole balance.
    renderForm();
    expect(screen.getByLabelText("Traditional IRAs and 401(k)s")).toHaveAccessibleDescription(
      "The balance on December 31, 2025. We figure the 2026 required minimum from it, unless you choose a workplace plan for a withdrawal. If part of this is an IRA you inherited, that part can owe a yearly minimum of its own at any age, which we don’t work out, unless it was your spouse’s and you’ve made it your own.",
    );
    expect(screen.getByLabelText("Other traditional withdrawals")).toHaveAccessibleDescription(
      "Withdrawals from traditional IRAs and workplace plans in 2026 besides the draw above. Those from IRAs count toward the required minimum. If you were 70½ or older when your IRA sent money straight to a charity, leave that money out, up to the law’s yearly limit. Any balance we show left in these accounts is then too high and, if a minimum is due, the shortfall and excise tax can be too.",
    );
  });

  it("says which government pensions go where for the state chosen", () => {
    // indep-24 #4: the hint invited any state's government pension, which New
    // York exempts only for its own and the federal government's.
    const { onChange } = renderForm({ ...JOINT, state: "NY" });
    for (const name of ["Your income in 2026, before you draw", "Your spouse’s income in 2026"]) {
      const income = within(screen.getByRole("group", { name }));
      expect(income.getByLabelText("Government pensions")).toHaveAccessibleDescription(
        governmentPensionHint("NY"),
      );
      expect(income.getByLabelText(PENSION_LABEL)).toHaveAccessibleDescription(pensionHint("NY"));
    }
    type(screen.getAllByLabelText("Government pensions")[0], "50000");
    expect(onChange).toHaveBeenLastCalledWith({
      you: { ...EXAMPLE_FORM.you, government_pension_income: 50_000 },
    });
    cleanup();
    renderForm({ state: "MO" });
    expect(screen.getByLabelText("Government pensions")).toHaveAccessibleDescription(
      governmentPensionHint("MO"),
    );
    expect(screen.getByLabelText(PENSION_LABEL)).toHaveAccessibleDescription(pensionHint("MO"));
    // Alabama exempts a private defined benefit pension too, so the field that
    // takes it can't be called "Government pensions" (A2).
    cleanup();
    renderForm({ state: "AL" });
    expect(screen.queryByLabelText("Government pensions")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Defined benefit pensions")).toHaveAccessibleDescription(
      governmentPensionHint("AL"),
    );
  });

  it("gives the form the id the page's jump link targets", () => {
    renderForm();
    expect(document.getElementById("your-figures")?.tagName).toBe("FORM");
  });
});

it("opens optional household costs and distinguishes wages from self-employment", () => {
  const { onChange } = renderForm();
  const summary = screen.getByText("Housing and medical costs");
  expect(summary.closest("details")).not.toHaveAttribute("open");
  fireEvent.click(summary);
  type(screen.getByLabelText("Monthly rent"), "800");
  expect(onChange).toHaveBeenLastCalledWith({ monthly_rent: 800 });
  fireEvent.click(screen.getByRole("checkbox", { name: /heating or cooling/ }));
  expect(onChange).toHaveBeenLastCalledWith({ heating_or_cooling: true });
  expect(screen.getByLabelText("Wages")).toHaveAccessibleDescription(/self-employment/);
});
