"use client";

import type { USDrawdownSlice, USDrawdownMarker, USDrawdownOutcome } from "../../lib/api-us-drawdown";
import {
  compactDollars,
  describeStep,
  dollars,
  drawDollars,
  markerLabel,
  medicareSurchargeAt,
  taxesOf,
} from "../../lib/us-drawdown";
import { DrawdownChart } from "../drawdown/DrawdownChart";

const LABELS = {
  reference: "If you kept every dollar",
  tax: "Extra tax",
  lost: "Benefits you lose",
  axis: "Amount you draw in 2026",
  slider: "Amount to draw",
};

/**
 * Money to spend at every draw. The horizontal axis doubles as the slider that
 * sets the draw, and dragging across the plot moves it too.
 */
export function DrawdownCurve({
  sweep,
  bands,
  draw,
  top,
  step,
  markers,
  label = markerLabel,
  onDraw,
}: {
  sweep: USDrawdownOutcome[];
  bands?: USDrawdownSlice[];
  draw: number;
  top: number;
  step: number;
  markers: USDrawdownMarker[];
  /** Each marker's label; the page passes one that knows the state and its coverage notes. */
  label?: (marker: USDrawdownMarker) => string;
  onDraw: (draw: number) => void;
}) {
  const surchargeAt = (draw: number) =>
    medicareSurchargeAt(sweep[0].later_medicare_surcharge, markers, draw);
  return (
    <DrawdownChart
      sweep={sweep}
      bands={bands}
      draw={draw}
      top={top}
      step={step}
      markers={markers.map((marker) => ({
        key: `${marker.kind}-${marker.program ?? ""}-${marker.draw}`,
        draw: marker.draw,
        label: label(marker),
      }))}
      onDraw={onDraw}
      taxAbove={(row, noDraw) => taxesOf(row) - taxesOf(noDraw)}
      lostAt={(row, noDraw) => noDraw.benefits - row.benefits}
      details={(row) => [
        `${dollars(taxesOf(row))} tax`,
        `${dollars(row.benefits)} benefits`,
        ...(Math.round(surchargeAt(row.draw)) > 0
          ? [`${dollars(surchargeAt(row.draw))} more for Medicare in 2028`]
          : []),
      ]}
      describeStep={describeStep}
      money={dollars}
      drawMoney={drawDollars}
      compact={compactDollars}
      labels={LABELS}
    />
  );
}
