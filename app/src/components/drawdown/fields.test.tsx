import { fireEvent, render, screen } from "@testing-library/react";
import fc from "fast-check";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { amountIn, grouped, NumberField, parseAmount, percentOf } from "./fields";

// Invariants these tests hold for every input:
// - A field works with the figure it shows: what parseAmount reads from any
//   typed amount is that amount to two decimals, half up on the decimal
//   typed, as the field prints it once it loses focus. The API rounds money
//   the same way (api/eggnest/money.py), so the page and the API use one
//   figure for an amount typed in fractions of a cent (api3, P2-a).
// - A figure someone may leave out keeps a typed 0 apart from a blank (U8).
// - A share shows as the percent it is to two decimals: for every percent
//   from 0 to 100 typed to two decimals, the share it sends (percent / 100)
//   shows as that percent again (indep-24 #6).

describe("parseAmount", () => {
  it.each([
    ["0.125", 0.13],
    ["1.005", 1.01],
    ["2.675", 2.68],
    ["£1,234.565", 1_234.57],
    ["$770.005", 770.01],
    ["4.125%", 4.13],
    ["0.004", 0],
    ["10,000", 10_000],
    ["-5", 0],
    ["", 0],
    ["abc", 0],
  ])("reads %s as %s", (text, value) => {
    expect(parseAmount(text)).toBe(value);
  });

  it("reads the amount the field then shows", () => {
    fc.assert(
      fc.property(fc.integer({ min: 0, max: 10_000_000_000 }), fc.integer({ min: 0, max: 5 }), (units, places) => {
        const text = (units / 10 ** places).toString();
        const value = parseAmount(text);
        // P3-c: the field's display of the amount as typed, not of the read.
        const shown = grouped(Number(text));
        expect(Number(shown.replace(/,/g, ""))).toBe(value);
        expect(Math.abs(value - Number(text))).toBeLessThanOrEqual(0.005 + 1e-9);
      }),
    );
  });
});

describe("amountIn", () => {
  it.each([
    ["0", 0],
    ["£0.00", 0],
    ["0.004", 0],
    ["75", 75],
    ["", null],
    ["£", null],
    ["abc", null],
    ["-5", null],
  ])("reads %s as %s", (text, amount) => {
    expect(amountIn(text)).toBe(amount);
  });
});

describe("percentOf", () => {
  it("shows every two-decimal share as the percent it was typed as", () => {
    for (let hundredths = 0; hundredths <= 10_000; hundredths++) {
      const typed = (hundredths / 100).toFixed(2);
      const percent = parseAmount(typed);
      expect(percentOf(percent / 100)).toBe(percent);
    }
  });

  it.each([
    [0.3333, 33.33],
    [0.0004, 0.04],
    [0.9999, 99.99],
    [0.5, 50],
    [1, 100],
    [0, 0],
  ])("shows %s as %s", (share, percent) => {
    expect(percentOf(share)).toBe(percent);
  });
});

describe("NumberField", () => {
  function Field({ onChange }: { onChange: (value: number) => void }) {
    const [value, setValue] = useState(0);
    return (
      <NumberField
        label="Amount to draw"
        prefix="£"
        value={value}
        onChange={(next) => {
          setValue(next);
          onChange(next);
        }}
      />
    );
  }

  it("passes on an amount in fractions of a penny as the penny it shows", () => {
    const onChange = vi.fn();
    render(<Field onChange={onChange} />);
    const field = screen.getByRole("textbox", { name: "Amount to draw" });
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: "770.005" } });
    expect(onChange).toHaveBeenLastCalledWith(770.01);
    fireEvent.blur(field);
    expect(field).toHaveValue("770.01");
  });

  it("keeps a typed 0 apart from a blank in a figure someone may leave out", () => {
    function Optional({ onValue }: { onValue: (value: number | null) => void }) {
      const [value, setValue] = useState<number | null>(null);
      const take = (next: number | null) => {
        setValue(next);
        onValue(next);
      };
      return <NumberField label="Rate" value={value} onClear={() => take(null)} onChange={take} />;
    }
    const onValue = vi.fn();
    render(<Optional onValue={onValue} />);
    const field = screen.getByRole("textbox", { name: "Rate" });
    expect(field).toHaveValue("");
    fireEvent.focus(field);
    for (const [text, value] of [["0", 0], ["", null], ["7", 7], ["abc", null], ["0", 0]] as const) {
      fireEvent.change(field, { target: { value: text } });
      expect(onValue).toHaveBeenLastCalledWith(value);
    }
    fireEvent.blur(field);
    expect(field).toHaveValue("0");
    fireEvent.focus(field);
    expect(field).toHaveValue("0");
  });
});
