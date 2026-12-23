import { it } from "vitest";
import { writeFileSync } from "node:fs";
import { sippAccessHint, sippGapHint, sippShutAges } from "./uk-outcome";
it("dumps", () => {
  const out: Record<string, number[]> = {}, hints: Record<string, string> = {};
  for (let d = new Date(2026, 11, 1); d <= new Date(2030, 5, 1); d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) {
    const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const now = new Date(d.getFullYear(), d.getMonth(), d.getDate(), 23, 30);
    for (let age = 50; age < 60; age++) out[`${k}|${age}`] = sippShutAges(age, now);
    if (d.getDate() === 5 || d.getDate() === 6 || k === "2026-12-23")
      for (let age = 50; age < 60; age++)
        hints[`${k}|${age}`] = [sippAccessHint(age, now), ...[age + 1, age + 2].map((r) => sippGapHint(age, r, now) ?? "-")].join(" || ");
  }
  writeFileSync(process.env.OUT + "/rule-ts.json", JSON.stringify(out));
  writeFileSync(process.env.OUT + "/hints.json", JSON.stringify(hints, null, 1));
});
