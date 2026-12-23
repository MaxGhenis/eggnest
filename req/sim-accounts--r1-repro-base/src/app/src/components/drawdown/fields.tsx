"use client";

import { useId, useState, type ReactNode } from "react";

export const INPUT_CLASS =
  "w-full rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-bg-card)] px-3 py-2 text-base";

/**
 * Reads an amount typed with or without a currency or percent sign or commas,
 * to the two decimals the field shows once it loses focus: half up on the
 * decimal typed, as the API rounds money (api/eggnest/money.py), so 0.125
 * reads as 0.13 on the page and in the API alike. Null when the text holds no
 * amount: nothing, words or a negative.
 */
export function amountIn(text: string): number | null {
  const digits = text.replace(/[£$%,\s]/g, "");
  const value = Number(digits);
  if (!digits || !Number.isFinite(value) || value < 0) return null;
  return Number(value.toLocaleString("en-US", { maximumFractionDigits: 2, useGrouping: false })) || 0;
}

/** The amount a field sends when it must send one: 0 where its text holds none. */
export function parseAmount(text: string): number {
  return amountIn(text) ?? 0;
}

/**
 * A share (0.3333) as the percent a field shows for it (33.33): to the two
 * decimals parseAmount keeps, so a field shows the share the page sends.
 */
export function percentOf(share: number): number {
  return Math.round(share * 10_000) / 100;
}

/** An amount as the field shows it once it loses focus. */
export function grouped(value: number): string {
  return value.toLocaleString("en-GB", { maximumFractionDigits: 2 });
}

/** The id of a field's hint, which the field names as its description. */
export function hintId(fieldId: string): string {
  return `${fieldId}-hint`;
}

/** The id of a note that a field's current value calls for. */
export function noteId(fieldId: string): string {
  return `${fieldId}-note`;
}

/** The ids a field names as its description: its hint, then any note. */
function describedBy(fieldId: string, hint?: string, note?: string | null): string | undefined {
  const ids = [...(hint ? [hintId(fieldId)] : []), ...(note ? [noteId(fieldId)] : [])];
  return ids.length ? ids.join(" ") : undefined;
}

export function Label({ htmlFor, text, hint }: { htmlFor: string; text: string; hint?: string }) {
  return (
    <>
      <label htmlFor={htmlFor} className="block font-medium">
        {text}
      </label>
      {hint && (
        <p id={hintId(htmlFor)} className="mb-1 text-sm text-[var(--color-text-muted)]">
          {hint}
        </p>
      )}
    </>
  );
}

export function NumberField({
  label,
  hint,
  note,
  value,
  prefix,
  suffix,
  onClear,
  onChange,
}: {
  label: string;
  hint?: string;
  /** Said under the field about the figure in it, such as a limit the page applies. */
  note?: string | null;
  /** Null for a figure left blank, in a field that takes onClear. */
  value: number | null;
  /** For a figure someone may leave out: called when the field holds no amount, so a typed 0 stays 0. */
  onClear?: () => void;
  prefix?: string;
  suffix?: string;
  onChange: (value: number) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <div>
      <Label htmlFor={id} text={label} hint={hint} />
      <div className="relative mt-1">
        {prefix && (
          <span
            aria-hidden="true"
            className="absolute inset-y-0 left-3 flex items-center text-[var(--color-text-muted)]"
          >
            {prefix}
          </span>
        )}
        <input
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          aria-describedby={describedBy(id, hint, note)}
          className={`${INPUT_CLASS} tabular-nums ${prefix ? "pl-7" : ""}`}
          value={draft ?? (value === null ? "" : grouped(value))}
          onFocus={() => setDraft(value === null || (value === 0 && !onClear) ? "" : String(value))}
          onChange={(event) => {
            const amount = amountIn(event.target.value);
            setDraft(event.target.value);
            if (amount === null && onClear) onClear();
            else onChange(amount ?? 0);
          }}
          onBlur={() => setDraft(null)}
        />
        {suffix && (
          <span
            aria-hidden="true"
            className="absolute inset-y-0 right-3 flex items-center text-[var(--color-text-muted)]"
          >
            {suffix}
          </span>
        )}
      </div>
      {note && (
        <p id={noteId(id)} className="mt-1 text-sm text-[var(--color-warning-text)]">
          {note}
        </p>
      )}
    </div>
  );
}

export function Choice<T extends string | number>({
  legend,
  hint,
  name,
  value,
  options,
  onChange,
}: {
  legend: string;
  hint?: string;
  name: string;
  value: T;
  options: { value: T; label: string; wide?: boolean }[];
  onChange: (value: T) => void;
}) {
  const id = useId();
  return (
    <fieldset aria-describedby={hint ? hintId(id) : undefined}>
      <legend className="font-medium">{legend}</legend>
      <div className="mt-1 grid grid-cols-2 gap-1.5">
        {options.map((option) => (
          <label
            key={String(option.value)}
            className={`cursor-pointer ${option.wide ? "col-span-2" : ""}`}
          >
            <input
              type="radio"
              className="peer sr-only"
              name={name}
              checked={option.value === value}
              onChange={() => onChange(option.value)}
            />
            <span className="block rounded-[var(--radius-sm)] border border-[var(--color-border-strong)] bg-[var(--color-bg-card)] px-3 py-2 text-center peer-checked:border-[var(--color-primary-dark)] peer-checked:bg-[var(--color-primary-dark)] peer-checked:text-white peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-[var(--color-focus-ring)]">
              {option.label}
            </span>
          </label>
        ))}
      </div>
      {hint && (
        <p id={hintId(id)} className="mt-1 text-sm text-[var(--color-text-muted)]">
          {hint}
        </p>
      )}
    </fieldset>
  );
}

export function Toggle({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input
        id={id}
        type="checkbox"
        className="mt-1 size-4 accent-[var(--color-primary-dark)]"
        checked={checked}
        aria-describedby={hint ? hintId(id) : undefined}
        onChange={(event) => onChange(event.target.checked)}
      />
      <div>
        <label htmlFor={id}>{label}</label>
        {hint && (
          <p id={hintId(id)} className="text-sm text-[var(--color-text-muted)]">
            {hint}
          </p>
        )}
      </div>
    </div>
  );
}

export function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-3">
      <legend className="mb-2 font-[var(--font-display)] text-xl">{title}</legend>
      {children}
    </fieldset>
  );
}
