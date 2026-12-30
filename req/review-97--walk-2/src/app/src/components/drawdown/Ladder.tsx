import type { ReactNode } from "react";
import { sameDraw } from "../../lib/drawdown";

/** The draw amounts where each extra unit of draw changes hands, lowest first. */
export function Ladder<Band extends { draw_from: number; draw_to: number; step: boolean }>({
  heading,
  legend,
  bands,
  draw,
  range,
  row,
  note = null,
}: {
  heading: string;
  legend: ReactNode;
  bands: readonly Band[];
  draw: number;
  range: (index: number) => string;
  row: (band: Band) => ReactNode;
  /** Said under the rows, such as where they stop. */
  note?: string | null;
}) {
  // A jump lands past its band's lower end, so a draw there still pays the rate
  // below it: £770 sits in "Up to £770", not on the jump at £770.01.
  const current = bands.findIndex(
    (band, index) =>
      index === bands.length - 1 ||
      draw < band.draw_to - 0.005 ||
      (bands[index + 1].step && sameDraw(draw, band.draw_to)),
  );

  return (
    <section aria-labelledby="ladder-heading">
      <h2 id="ladder-heading" className="font-[var(--font-display)] text-2xl">
        {heading}
      </h2>
      <div className="mt-3">{legend}</div>
      <ol className="mt-4">
        {bands.map((band, index) => (
          <li
            key={band.draw_from}
            aria-current={index === current ? "true" : undefined}
            className={`grid gap-x-6 gap-y-2 border-t border-[var(--color-border)] py-3 sm:grid-cols-[9.5rem_minmax(0,1fr)] ${
              index === current ? "font-medium" : ""
            }`}
          >
            <div className="tabular-nums">
              <div>{range(index)}</div>
              {index === current && (
                <div className="text-sm font-normal text-[var(--color-text-muted)]">
                  Your draw sits here
                </div>
              )}
            </div>
            <div>{row(band)}</div>
          </li>
        ))}
      </ol>
      {note && <p className="mt-2 text-[0.95rem] text-[var(--color-text-muted)]">{note}</p>}
    </section>
  );
}
