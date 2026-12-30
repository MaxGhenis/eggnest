import { act, fireEvent, render, screen, cleanup, waitFor } from "@testing-library/react";
import { it, vi } from "vitest";
import fs from "node:fs";
import { runUKDrawdownYear } from "../../lib/api-uk-drawdown";
import * as lib from "../../lib/uk-drawdown";
import UKDrawdownPage from "./page";
vi.mock("../../lib/api-uk-drawdown", async (o) => ({ ...(await o<object>()), runUKDrawdownYear: vi.fn() }));
const runs = JSON.parse(fs.readFileSync(process.env.RUNS!, "utf8"));
for (const [name, r] of Object.entries<any>(runs)) {
  it(name, async () => {
    Object.assign(lib.EXAMPLE_INPUTS, r.inputs);
    const e = r.envelope;
    vi.mocked(runUKDrawdownYear).mockImplementation(async () => ({ result: e.outputs.uk_drawdown_year_result, caveats: e.caveats, sources: e.sources }) as any);
    const { container } = render(<UKDrawdownPage />);
    await waitFor(() => { if (!container.textContent!.includes("What we leave out")) throw new Error("not yet"); }, { timeout: 5000 });
    const top = container.querySelector('a[href="#your-figures"]')!.parentElement!;
    const ps = [...top.querySelectorAll("p")].map((p) => p.textContent!.replace(/\s+/g, " ").trim());
    const all = container.textContent!;
    fs.appendFileSync(process.env.OUT + "/page.txt", `\n=== ${name}\n` + ps.join("\n") + `\n[ladder note: ${all.includes("without Savings Credit.")}; next: ${/Draw another[^.]*\.[^.]*\./.exec(all)?.[0]}]\n`);
    cleanup();
  }, 20000);
}
