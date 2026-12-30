import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Next's production build drops the space after a {value} when the text that
// follows it runs to the end of the line and holds an entity such as &apos;. The
// page then says "2.5%a year". Vitest compiles JSX another way, so rendering here can't show it.
const DROPPED_SPACE = /\} [^<>{}\n]*&#?\w+;[^<{}\n]*$/;

const source = join(process.cwd(), "src");
const files = readdirSync(source, { recursive: true, encoding: "utf8" })
  .filter((file) => file.endsWith(".tsx") && !file.endsWith(".test.tsx"));

describe("spaces after a value in page text", () => {
  it("recognizes the pattern the build gets wrong", () => {
    expect("rise {rate} a year. Pensions don&apos;t.").toMatch(DROPPED_SPACE);
    expect('rise {rate}{" "}a year. Pensions don&apos;t.').not.toMatch(DROPPED_SPACE);
  });

  it("finds it in no page file", () => {
    expect(files.length).toBeGreaterThan(20);
    const found = files.flatMap((file) =>
      readFileSync(join(source, file), "utf8")
        .split("\n")
        .flatMap((line, i) => (DROPPED_SPACE.test(line) ? [`${file}:${i + 1}`] : [])),
    );
    expect(found).toEqual([]);
  });
});
