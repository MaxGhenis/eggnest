import { describe, expect, it } from "vitest";

import { contributionLimitNote } from "./uk-contributions";

describe("contributionLimitNote", () => {
  it("says nothing at or under the limits", () => {
    expect(contributionLimitNote(40_000, 0.08, 1)).toBeUndefined();
    // £60,000 into a pension and £20,000 into ISAs.
    expect(contributionLimitNote(160_000, 0.5, 0.75)).toBeUndefined();
  });

  it("names the annual allowance past £60,000", () => {
    // Issue #85's example: 60% of £200,000.
    expect(contributionLimitNote(200_000, 0.6, 1)).toBe(
      "You’d pay £120k a year into your pension. Past £60,000 you can owe a tax charge, which we leave out.",
    );
  });

  it("names the ISA limit past £20,000", () => {
    expect(contributionLimitNote(100_000, 0.5, 0)).toBe(
      "You’d pay £50k a year into ISAs. You can put in £20,000, and we don’t apply that limit.",
    );
  });
});
