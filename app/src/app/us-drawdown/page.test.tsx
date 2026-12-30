import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import recorded from "../../test/fixtures/us-drawdown-recorded.json";
import type {
  USCoverageNote,
  USDrawdownOutcome,
  USDrawdownPerson,
  USDrawdownRun,
  USDrawdownSlice,
  USDrawdownYearInput,
} from "../../lib/api-us-drawdown";
import { NetworkError, SimulationError, ValidationError } from "../../lib/api";
import { runUSDrawdownYear } from "../../lib/api-us-drawdown";
import { dollars, outcomeAt, taxesOf } from "../../lib/us-drawdown";
import USDrawdownPage from "./page";

vi.mock("../../lib/api-us-drawdown", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api-us-drawdown")>()),
  runUSDrawdownYear: vi.fn(),
}));

const runMock = vi.mocked(runUSDrawdownYear);

type Scenario = keyof typeof recorded;

const inputsOf = (name: Scenario) => recorded[name].inputs as unknown as USDrawdownYearInput;

/** A real-engine run the recorder saved for one scenario. */
function runOf(name: Scenario): USDrawdownRun {
  const { envelope } = recorded[name];
  return {
    result: envelope.outputs.us_drawdown_year_result as unknown as USDrawdownRun["result"],
    caveats: envelope.caveats,
    citations: envelope.citations as USDrawdownRun["citations"],
    sources: envelope.sources as USDrawdownRun["sources"],
  };
}

/** JSON with every object's keys in order, so equal figures always read the same. */
function sortedJSON(value: unknown): string {
  return JSON.stringify(value, (_key, entry) =>
    entry && typeof entry === "object" && !Array.isArray(entry)
      ? Object.fromEntries(Object.entries(entry).sort(([a], [b]) => a.localeCompare(b)))
      : entry,
  );
}

const withoutDraw = (inputs: USDrawdownYearInput) => sortedJSON({ ...inputs, draw_amount: 0 });

/**
 * The run the recorder saved for the same household, whatever the draw. Other
 * figures get the example's run, so a test that changes them sees the page dim.
 */
function runFor(inputs: USDrawdownYearInput): USDrawdownRun {
  const match = (Object.keys(recorded) as Scenario[]).find(
    (name) => withoutDraw(inputsOf(name)) === withoutDraw(inputs),
  );
  return runOf(match ?? "example");
}

/**
 * A stand-in for a run with a jump at the top of its sweep: the run with its
 * last interval marked as a jump, its rates read off that interval's rows.
 */
function withJumpAtTop(run: USDrawdownRun): USDrawdownRun {
  const { sweep, bands } = run.result;
  const [a, b]: USDrawdownOutcome[] = sweep.slice(-2);
  const width = b.draw - a.draw;
  const last = bands[bands.length - 1];
  const jump: USDrawdownSlice = {
    draw_from: a.draw,
    draw_to: b.draw,
    kept: (b.money_to_spend - a.money_to_spend) / width,
    to_tax: (taxesOf(b) - taxesOf(a)) / width,
    to_benefits: (a.benefits - b.benefits) / width,
    social_security_taxed: (b.taxable_social_security - a.taxable_social_security) / width,
    jump: true,
  };
  const before = last.draw_from < a.draw ? [{ ...last, draw_to: a.draw }] : [];
  return { ...run, result: { ...run.result, bands: [...bands.slice(0, -1), ...before, jump] } };
}

/** Each ledger line's amount in the chosen draw's column, a deduction below zero. */
function chosenColumn(table: HTMLElement): Map<string, number> {
  const column = new Map<string, number>();
  for (const row of table.querySelectorAll("tbody tr, tfoot tr")) {
    const label = row.querySelector("th")!.textContent!;
    const text = row.querySelectorAll("td")[1].textContent!;
    column.set(label, (text.startsWith("−") ? -1 : 1) * Number(text.replace(/[^0-9.]/g, "")));
  }
  return column;
}

/** The page's visible text, not the screen-reader announcement of the API's answer. */
const SHOWN = { ignore: "script, style, [role=status]" };

const HEADLINE =
  "Draw $30,000 from your traditional IRA in 2026 and you’ll have $51,490 to spend.";
const BANNER = /These figures describe an example person/;

async function openPage() {
  render(<USDrawdownPage />);
  await screen.findByText(HEADLINE, SHOWN, { timeout: 3_000 });
}

function lastInputs(): USDrawdownYearInput {
  return runMock.mock.calls[runMock.mock.calls.length - 1][0];
}

/** Waits past the debounce so any request the page would send has gone. */
function debounceSettles() {
  return act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 450));
  });
}

function edit(field: HTMLElement, value: number | string) {
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value: String(value) } });
  fireEvent.blur(field);
}

const byLabel = (label: string) => screen.getByLabelText(label);

function enterIncome(group: string, person: USDrawdownPerson) {
  const scope = within(screen.getByRole("group", { name: group }));
  edit(scope.getByLabelText("Social Security"), person.social_security);
  edit(scope.getByLabelText("Pensions and annuities"), person.pension_income);
  edit(scope.getByLabelText("Government pensions"), person.government_pension_income);
  edit(scope.getByLabelText("Wages"), person.earnings);
}

/** Types a household into the form the way a reader would. */
function enter(inputs: USDrawdownYearInput) {
  const joint = inputs.spouse !== null;
  fireEvent.click(
    screen.getByRole("radio", { name: joint ? "Married, filing jointly" : "Single" }),
  );
  fireEvent.change(byLabel("State"), { target: { value: inputs.state } });
  edit(byLabel("Your birth year"), inputs.you.birth_year);
  enterIncome(
    joint ? "Your income in 2026, before you draw" : "Income in 2026, before you draw",
    inputs.you,
  );
  edit(byLabel("Taxable interest"), inputs.taxable_interest);
  edit(byLabel("Tax-exempt interest"), inputs.tax_exempt_interest);
  edit(byLabel("Dividends"), inputs.dividends);
  edit(
    byLabel(joint ? "Your traditional IRAs and 401(k)s" : "Traditional IRAs and 401(k)s"),
    inputs.you.traditional_balance,
  );
  edit(byLabel(joint ? "Your Roth IRAs" : "Roth IRAs"), inputs.you.roth_balance);
  edit(byLabel("Investments in taxable accounts"), inputs.taxable_balance);
  edit(byLabel("Cash and savings"), inputs.cash_savings);
  if (inputs.spouse) {
    edit(byLabel("Your spouse’s birth year"), inputs.spouse.birth_year);
    enterIncome("Your spouse’s income in 2026", inputs.spouse);
    edit(byLabel("Your spouse’s traditional IRAs and 401(k)s"), inputs.spouse.traditional_balance);
    edit(byLabel("Your spouse’s Roth IRAs"), inputs.spouse.roth_balance);
  }
  const sources = {
    traditional: "Traditional IRA or 401(k)",
    roth: "Roth IRA",
    taxable: "Investments",
    cash: "Cash",
  };
  fireEvent.click(screen.getByRole("radio", { name: sources[inputs.draw_source] }));
  edit(byLabel("Amount to draw in 2026"), inputs.draw_amount);
}

/** Enters a recorded household and waits for its run. */
async function openScenario(name: Scenario, headline: string) {
  await openPage();
  runMock.mockClear();
  enter(inputsOf(name));
  // The form sends exactly what the recorder sent, before any wording is checked.
  await waitFor(() => expect(runMock).toHaveBeenCalled());
  expect(lastInputs()).toEqual(inputsOf(name));
  await screen.findByText(headline, SHOWN);
}

/** A row's cells, found by its heading's accessible name (marks aside). */
function rowText(table: HTMLElement, name: string) {
  const row = within(table).getByRole("rowheader", { name }).closest("tr")!;
  return [...row.querySelectorAll("td")].map((cell) => cell.textContent).join("");
}

/** Stand-ins for the API's coverage notes; the page reads which results each names. */
const CALIFORNIA_NOTE: USCoverageNote = {
  coverage: ["medicaid", "msp"],
  figures: ["snap", "money_to_spend"],
  caveat: "California’s rules for retirement savings in payout (stand-in text).",
};
const MASSACHUSETTS_NOTE: USCoverageNote = {
  coverage: ["msp"],
  figures: [],
  caveat: "Massachusetts’s Medicare Savings Program limits (stand-in text).",
};

/** A recorded run with the result changed, for the household that recorded it. */
function mockChanged(name: Scenario, change: Partial<USDrawdownRun["result"]>) {
  const run = runOf(name);
  runMock.mockImplementation(async (inputs) =>
    withoutDraw(inputs) === withoutDraw(inputsOf(name))
      ? { ...run, result: { ...run.result, ...change } }
      : runFor(inputs),
  );
  return run;
}

const ledger = () =>
  screen.getByRole("table", { name: "Your 2026 with no draw and with your chosen draw" });
const coverage = () => screen.getByRole("table", { name: "Program eligibility" });

describe("USDrawdownPage", () => {
  beforeEach(() => {
    runMock.mockReset();
    runMock.mockImplementation(async (inputs) => runFor(inputs));
  });

  it("calculates the example and says it is one", async () => {
    await openPage();
    expect(runMock).toHaveBeenCalledTimes(1);
    expect(lastInputs()).toEqual(inputsOf("example"));
    expect(screen.getByText(BANNER)).toBeInTheDocument();
    expect(
      screen.getByText(
        "You’d have $27,199 more to spend than if you drew nothing, after losing $291 of SNAP and paying $2,510 more in tax.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your next $1,000" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Draw another $1,000 and you keep $738: you pay $262 in tax. It also makes $850 more of your Social Security taxable.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the year with no draw and with the chosen draw, program by program", async () => {
    await openPage();
    const table = ledger();
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((cell) => cell.textContent),
    ).toEqual(["Draw nothing", "Draw $30,000"]);
    expect(rowText(table, "Income before you draw")).toBe("$24,000$24,000");
    expect(rowText(table, "Money you draw")).toBe("$0$30,000");
    expect(rowText(table, "SNAP")).toBe("$291$0");
    expect(rowText(table, "Federal income tax")).toBe("$0−$1,810");
    expect(rowText(table, "State income tax")).toBe("$0−$688");
    expect(rowText(table, "Other taxes")).toBe("$0−$12");
    expect(rowText(table, "Money to spend")).toBe("$24,291$51,490");
    expect(
      screen.getByText(
        "$220,000 stays in your traditional IRAs and 401(k)s after your draw, before any growth.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Program eligibility" })).not.toBeInTheDocument();
  });

  it("keeps a benefit or tax under 50 cents in the ledger, and drops one of nothing", async () => {
    // The example's run with 40 cents of SNAP and 30 of other taxes at no
    // draw, and neither at the draw. Each figure prints "$0.40", so its row
    // can't be left out as nothing.
    const { sweep, with_no_draw: none, at_chosen_draw: chosen } = runOf("example").result;
    const bare = (row: USDrawdownOutcome, snap: number, other_taxes: number) => ({
      ...row,
      benefits_by_program: { snap, ssi: 0 },
      other_taxes,
    });
    mockChanged("example", {
      with_no_draw: bare(none, 0.4, 0.3),
      sweep: sweep.map((row) => (row.draw === chosen.draw ? bare(row, 0, 0) : row)),
    });
    await openPage();
    expect(rowText(ledger(), "SNAP")).toBe("$0.40$0");
    expect(rowText(ledger(), "Other taxes")).toBe("−$0.30$0");
    expect(within(ledger()).queryByRole("rowheader", { name: "SSI" })).not.toBeInTheDocument();
  });

  it("explains Medicare premiums and the required minimum", async () => {
    await openPage();
    expect(screen.getByRole("heading", { name: "Medicare premiums in 2028" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Your 2028 premiums rise once it reaches $115,001, which a draw of about $94,601 would do, adding $1,272 a year.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Required minimum distribution" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "We estimate that you must take at least $9,803.92 from traditional IRAs in 2026, on top of any 2025 minimum you put off. We divide your $250,000 balance at the end of 2025 by 25.5, the IRS Uniform Lifetime Table’s factor for age 74, as if that whole balance sat in traditional IRAs.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("This draw covers it, if you didn’t put off any of your 2025 minimum.")).toBeInTheDocument();
  });

  it("lists what it leaves out and links its sources", async () => {
    await openPage();
    expect(
      screen.getByText(
        "We count savings at their balances on January 1, 2026, for the whole year. So the savings tests for SSI, Medicaid and the Medicare Savings Programs treat what you withdraw as still in your accounts, while money to spend counts it as spent. SSI looks at your savings on the first of each month (20 CFR 416.1207(a)), so spending them down could qualify you in later months, which we don’t show.",
      ),
    ).toBeInTheDocument();
    const engine = runOf("example").sources.find((source) => source.name === "PolicyEngine US");
    expect(screen.getByRole("link", { name: "PolicyEngine-US" })).toHaveAttribute(
      "href",
      engine?.url ?? "",
    );
    expect(
      screen.getByText(new RegExp(`${engine?.version} calculates federal and state`)),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "IRS Uniform Lifetime Table" })).toBeInTheDocument();
    for (const name of ["Federal income tax", "Benefits", "Medicare premiums"]) {
      expect(screen.getByRole("heading", { name, level: 3 })).toBeInTheDocument();
    }
  });

  it("moves the result at once and asks the API only when the slider settles", async () => {
    await openPage();
    runMock.mockClear();
    const slider = screen.getByRole("slider", { name: "Amount to draw" });

    fireEvent.change(slider, { target: { value: "1000" } });
    fireEvent.change(slider, { target: { value: "8000" } });

    // $8,000 sits on the sweep, so the preview needs no new request.
    const atDraw = outcomeAt(runOf("example").result.sweep, 8_000);
    expect(
      screen.getByText(
        `Draw $8,000 from your traditional IRA in 2026 and you’ll have ${dollars(atDraw.money_to_spend)} to spend.`,
        SHOWN,
      ),
    ).toBeInTheDocument();
    expect(runMock).not.toHaveBeenCalled();

    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(1));
    expect(lastInputs().draw_amount).toBe(8_000);
  });

  it("keeps the example banner for a new draw and drops it for new figures", async () => {
    await openPage();
    fireEvent.change(screen.getByRole("slider", { name: "Amount to draw" }), {
      target: { value: "1000" },
    });
    fireEvent.click(screen.getByRole("radio", { name: "Cash" }));
    expect(screen.getByText(BANNER)).toBeInTheDocument();

    edit(byLabel("Social Security"), 25_000);
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
  });

  it("dims the old result while a changed figure recalculates", async () => {
    await openPage();
    edit(byLabel("Pensions and annuities"), 5_000);
    expect(document.querySelector("[aria-busy=true]")).not.toBeNull();
  });

  it("never draws more than the account holds", async () => {
    await openPage();
    runMock.mockClear();
    edit(byLabel("Amount to draw in 2026"), 400_000);
    await waitFor(() => expect(runMock).toHaveBeenCalled());
    expect(lastInputs().draw_amount).toBe(250_000);
  });

  it("says beside the draw field that the draw stops at the account", async () => {
    // us-page-4: the field kept $400,000 while the page worked out $250,000.
    await openPage();
    edit(byLabel("Amount to draw in 2026"), 400_000);
    const note = screen.getByText(
      "You can draw up to $250,000 from your traditional IRAs and 401(k)s, so we use $250,000.",
    );
    expect(byLabel("Amount to draw in 2026").getAttribute("aria-describedby")?.split(" ")).toContain(
      note.id,
    );
    edit(byLabel("Amount to draw in 2026"), 200_000);
    expect(screen.queryByText(/You can draw up to/)).not.toBeInTheDocument();
  });

  it("dims the result for a draw past the sweep's top until the API answers", async () => {
    // us-page-1: the couple's sweep stops at $250,000 of $2,000,000; a draw of
    // $600,000 showed the $250,000 row's figures, undimmed.
    await openScenario(
      "couple",
      "Draw $165,000 from your traditional IRA in 2026 and you’ll have $217,188 to spend.",
    );
    runMock.mockImplementation(() => new Promise(() => {}));
    edit(byLabel("Amount to draw in 2026"), 600_000);
    expect(
      screen.getByText(/^Draw \$600,000 from your traditional IRA/, SHOWN).closest("[aria-busy]"),
    ).toHaveAttribute("aria-busy", "true");
  });

  it("dims a draw between the rows of a jump until the API answers", async () => {
    // us-page-2: SNAP falls $216 somewhere between $7,291.67 and $7,302.08,
    // so the page can't know which side $7,300 is on.
    await openPage();
    runMock.mockImplementation(() => new Promise(() => {}));
    edit(byLabel("Amount to draw in 2026"), 7_300);
    expect(
      screen.getByText(/^Draw \$7,300 from your traditional IRA/, SHOWN).closest("[aria-busy]"),
    ).toHaveAttribute("aria-busy", "true");
    edit(byLabel("Amount to draw in 2026"), 8_000);
    expect(
      screen.getByText(/^Draw \$8,000 from your traditional IRA/, SHOWN).closest("[aria-busy]"),
    ).toHaveAttribute("aria-busy", "false");
  });

  it("adds up the year at a draw inside a jump at the sweep's top, and dims it", async () => {
    // page2: inside a jump on the sweep's last interval, a draw nearer the top
    // showed the top row's taxes and money to spend beside the new draw, so
    // the ledger no longer added up. No recorded run has a jump at either end:
    // this stand-in marks the example's last interval, $249,000 to $250,000,
    // as one.
    runMock.mockImplementation(async () => withJumpAtTop(runOf("example")));
    await openPage();
    runMock.mockImplementation(() => new Promise(() => {}));
    edit(byLabel("Amount to draw in 2026"), 249_900);
    const column = chosenColumn(ledger());
    expect(column.get("Money you draw")).toBe(249_900);
    const { "Money to spend": spend, ...lines } = Object.fromEntries(column);
    const sum = Object.values(lines).reduce((total, value) => total + value, 0);
    // Each line rounds to the dollar, so the sum can miss by a few dollars.
    expect(Math.abs(sum - spend)).toBeLessThanOrEqual(3);
    expect(ledger().closest("[aria-busy]")).toHaveAttribute("aria-busy", "true");
  });

  it("keeps the household's run in flight while only the draw moves", async () => {
    // us-page-3: each draw change aborted the run for a changed household.
    await openPage();
    runMock.mockClear();
    const aborted: number[] = [];
    let answer: (run: USDrawdownRun) => void = () => {};
    runMock.mockImplementation(
      (inputs, signal) =>
        new Promise((resolve) => {
          answer = resolve;
          signal?.addEventListener("abort", () => aborted.push(inputs.draw_amount));
        }),
    );
    edit(byLabel("Pensions and annuities"), 5_000);
    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(1));
    const slider = screen.getByRole("slider", { name: "Amount to draw" });
    fireEvent.change(slider, { target: { value: "20000" } });
    await debounceSettles();
    fireEvent.change(slider, { target: { value: "21000" } });
    await debounceSettles();
    expect(aborted).toEqual([]);
    expect(runMock).toHaveBeenCalledTimes(1);

    await act(async () => answer(runOf("example")));
    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(2));
    expect(lastInputs().draw_amount).toBe(21_000);
    expect(lastInputs().you.pension_income).toBe(5_000);
  });

  it("asks for a birth year it covers without calling the API", async () => {
    await openPage();
    runMock.mockClear();
    edit(byLabel("Your birth year"), 1965);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Enter your birth year, from 1906 to 1961. We cover people 65 or older by the end of 2026.",
    );
    await debounceSettles();
    expect(runMock).not.toHaveBeenCalled();

    edit(byLabel("Your birth year"), 1953);
    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(1));
    expect(lastInputs().you.birth_year).toBe(1953);
  });

  it("asks again for nothing it already has", async () => {
    await openPage();
    runMock.mockClear();
    edit(byLabel("Your birth year"), 1965);
    edit(byLabel("Your birth year"), 1952);
    await debounceSettles();
    expect(runMock).not.toHaveBeenCalled();
    expect(screen.getByText(HEADLINE, SHOWN)).toBeInTheDocument();
  });

  it("offers a retry when the API can't be reached, and shows it working", async () => {
    // us-page-8: the retry gave no sign it was running.
    runMock.mockRejectedValueOnce(new NetworkError("network down"));
    let answer: (run: USDrawdownRun) => void = () => {};
    render(<USDrawdownPage />);
    expect(await screen.findByRole("alert", undefined, { timeout: 3_000 })).toHaveTextContent(
      "We couldn’t reach the calculator. Check your connection and try again.",
    );
    runMock.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Working out your year");
    await act(async () => answer(runOf("example")));
    expect(await screen.findByText(HEADLINE, SHOWN)).toBeInTheDocument();
  });

  it("words a server error as one, not as a connection problem", async () => {
    // us-page-8: every failure said to check the connection.
    runMock.mockRejectedValueOnce(new SimulationError("engine failed", 500));
    render(<USDrawdownPage />);
    expect(await screen.findByRole("alert", undefined, { timeout: 3_000 })).toHaveTextContent(
      "The calculator couldn’t work out this year. Try again, or change a figure.",
    );
  });

  it("ignores the result of a superseded request", async () => {
    await openPage();
    const aborted: boolean[] = [];
    runMock.mockImplementation(
      (_inputs, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            aborted.push(true);
            reject(new DOMException("Aborted", "AbortError"));
          });
        }),
    );
    edit(byLabel("Wages"), 100);
    await waitFor(() => expect(runMock).toHaveBeenCalledTimes(2));
    edit(byLabel("Wages"), 200);
    await waitFor(() => expect(aborted).toEqual([true]));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("asks for a balance when the chosen account holds nothing", async () => {
    await openPage();
    fireEvent.click(screen.getByRole("radio", { name: "Roth IRA" }));
    expect(
      await screen.findByText("Enter how much you have in your Roth IRAs to see what you’d keep."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
  });

  it("links a phone reader from the result back to the form", async () => {
    await openPage();
    expect(screen.getByRole("link", { name: "Change your figures" })).toHaveAttribute(
      "href",
      "#your-figures",
    );
  });

  it("shows where a low-income household loses SNAP and CSFP food boxes but keeps its coverage", async () => {
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    expect(
      screen.getByText(
        "You’d have $1,653 more to spend than if you drew nothing, after losing $1,347 of SNAP.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Draw another $1,000 and you keep $901: you lose $99 of SNAP."),
    ).toBeInTheDocument();
    expect(rowText(ledger(), "SNAP")).toBe("$1,737$390");
    expect(within(ledger()).queryByText(/CSFP/)).not.toBeInTheDocument();
    expect(rowText(coverage(), "CSFP food box eligibility")).toBe("YesYes");
    // California calls Medicaid Medi-Cal.
    expect(rowText(coverage(), "Medi-Cal")).toBe("YesYes");
    expect(rowText(coverage(), "Medicare Savings Program")).toBe("YesYes");
    expect(screen.getByText("Eligibility for CSFP food boxes ends at a draw of about $11,942.")).toBeInTheDocument();
    expect(screen.getByText("CSFP food box eligibility ends")).toBeInTheDocument();
    expect(screen.queryByText(/taking \$651/)).not.toBeInTheDocument();
    expect(screen.queryByText(/You’d lose/)).not.toBeInTheDocument();

    // The Medicare Savings Programs and Medi-Cal for people 65 and older follow
    // SSI's income rules, which leave an IRA withdrawal out of income.
    fireEvent.change(screen.getByRole("slider", { name: "Amount to draw" }), {
      target: { value: "8000" },
    });
    expect(rowText(coverage(), "Medicare Savings Program")).toBe("YesYes");
    expect(screen.queryByText(/You’d lose/)).not.toBeInTheDocument();
  });

  it("marks where coverage ends and warns at a draw past it", async () => {
    // Made-up ends added to the recorded low-income run: PolicyEngine-US ends
    // this household's coverage at no draw in the sweep, but a household with
    // other income can lose it, and the page reads only these markers.
    // The household is in California with an IRA, so the API notes both
    // coverages (indep-24 #1), and every place the page names them carries the
    // note's mark.
    const run = runOf("low_income");
    const ends = [
      { kind: "coverage_ends" as const, program: "msp", draw: 7_393.75, amount: null },
      { kind: "coverage_ends" as const, program: "medicaid", draw: 12_785.42, amount: null },
    ];
    mockChanged("low_income", {
      markers: [...run.result.markers, ...ends].sort((a, b) => a.draw - b.draw),
      coverage_notes: [CALIFORNIA_NOTE],
    });
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    expect(
      screen.getByText(
        "Help from a Medicare Savings Program* ends at a draw of about $7,394, eligibility for CSFP food boxes at about $11,942 and Medi-Cal* at about $12,785.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Medi-Cal ends*")).toBeInTheDocument();
    expect(screen.getByText("Medicare Savings Program ends*")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("slider", { name: "Amount to draw" }), {
      target: { value: "8000" },
    });
    expect(rowText(coverage(), "Medicare Savings Program")).toBe("YesNo");
    expect(
      screen.getByText(
        "You’d lose help from a Medicare Savings Program* at this draw. We mark where coverage ends but leave its value out of money to spend; without a Medicare Savings Program you’d pay your own Part B premium.",
      ),
    ).toBeInTheDocument();
  });

  it("marks Medi-Cal and the Medicare Savings Program with California's note, even where both read No", async () => {
    // The reviewer's case for indep-24 #1: PolicyEngine-US finds no Medi-Cal
    // for a Californian whose IRA California would leave out. The rows stay,
    // marked, so the table states no unqualified No.
    const none = { medicaid: false, msp: false };
    mockChanged("low_income", {
      coverage_with_no_draw: none,
      coverage_at_chosen_draw: none,
      coverage_notes: [CALIFORNIA_NOTE],
    });
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    for (const name of ["Medi-Cal", "Medicare Savings Program"]) {
      const heading = within(coverage()).getByRole("rowheader", { name });
      expect(heading.textContent).toBe(`${name}*`);
      expect(heading).toHaveAccessibleDescription(CALIFORNIA_NOTE.caveat);
      expect(rowText(coverage(), name)).toBe("NoNo");
    }
    expect(screen.getByText(CALIFORNIA_NOTE.caveat, { selector: "p" }).textContent).toBe(
      `* ${CALIFORNIA_NOTE.caveat}`,
    );
  });

  it("gives a coverage note's caveat once, under the table it marks", async () => {
    // The API lists the caveat among its own too, word for word.
    const { result, caveats } = runOf("low_income");
    const [note] = result.coverage_notes ?? [];
    expect(caveats).toContain(note.caveat);
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    expect(document.body.textContent?.split(note.caveat)).toHaveLength(2);
    for (const caveat of caveats.filter((text) => text !== note.caveat)) {
      expect(screen.getByText(caveat, { selector: "li" })).toBeInTheDocument();
    }
  });

  it("marks SNAP and money to spend when California's note reaches them", async () => {
    // A4: a wrong Medicare Savings Program answer changes who pays the Part B
    // premium, and so SNAP's medical deduction and money to spend: $909 a year
    // for one person, beside figures the page didn't mark.
    mockChanged("low_income", { coverage_notes: [CALIFORNIA_NOTE] });
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    const headings = within(ledger()).getAllByRole("rowheader");
    expect(headings.filter((cell) => cell.textContent?.endsWith("*")).map((cell) => cell.textContent)).toEqual([
      "SNAP*",
      "Money to spend*",
    ]);
    for (const name of ["SNAP", "Money to spend"]) {
      expect(within(ledger()).getByRole("rowheader", { name })).toHaveAccessibleDescription(
        CALIFORNIA_NOTE.caveat,
      );
    }
  });

  it("marks no figure for a note that names none, or from an API that sends no figures", async () => {
    const older = { ...CALIFORNIA_NOTE, figures: undefined } as unknown as USCoverageNote;
    mockChanged("low_income", { coverage_notes: [older, MASSACHUSETTS_NOTE] });
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    for (const heading of within(ledger()).getAllByRole("rowheader")) {
      expect(heading.textContent).not.toMatch(/[*†]/);
      expect(heading).not.toHaveAttribute("aria-describedby");
    }
    expect(within(coverage()).getByRole("rowheader", { name: "Medicare Savings Program" }).textContent).toBe(
      "Medicare Savings Program*†",
    );
  });

  it("marks only the Medicare Savings Program with Massachusetts's note", async () => {
    // indep-24 #3: Massachusetts pays Medicare Savings Programs up to 225% of
    // the poverty level, PolicyEngine-US to 135%. Medicaid, false and unnoted,
    // keeps no row.
    const none = { medicaid: false, msp: false };
    mockChanged("low_income", {
      state: "MA",
      coverage_with_no_draw: none,
      coverage_at_chosen_draw: none,
      coverage_notes: [MASSACHUSETTS_NOTE],
    });
    await openScenario(
      "low_income",
      "Draw $3,000 from your traditional IRA in 2026 and you’ll have $15,389 to spend.",
    );
    const heading = within(coverage()).getByRole("rowheader", {
      name: "Medicare Savings Program",
    });
    expect(heading.textContent).toBe("Medicare Savings Program*");
    expect(heading).toHaveAccessibleDescription(MASSACHUSETTS_NOTE.caveat);
    expect(rowText(coverage(), "Medicare Savings Program")).toBe("NoNo");
    expect(within(coverage()).queryByRole("rowheader", { name: /^Medi(caid|-Cal)$/ })).toBeNull();
  });

  it("warns that a Roth draw leaves the required minimum unmet", async () => {
    await openScenario(
      "roth",
      "Draw $20,000 from your Roth IRA in 2026 and you’ll have $44,000 to spend.",
    );
    expect(
      screen.getByText(
        "You’d fall $9,803.92 short of your required minimum and owe an excise tax of $2,450.98, which we leave out of money to spend.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Taking nothing from traditional IRAs falls $9,803.92 short, so you’d owe an excise tax of $2,450.98 (25% of the shortfall).",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Draw another $1,000 and you keep all of it.")).toBeInTheDocument();
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
  });

  it("warns someone converting before their minimum, though nothing is short", async () => {
    // A1: the recorded example with a stand-in $100,000 conversion, which no
    // recorded run has. A conversion that covers the minimum leaves no
    // shortfall, and the page must still say to take the minimum first.
    const [required] = runOf("example").result.required_minimums;
    mockChanged("example", {
      required_minimums: [
        { ...required, roth_conversion: 100_000, conversion_as_minimum: 9_803.92 },
      ],
    });
    await openPage();
    expect(screen.queryByText(/before you convert/)).not.toBeInTheDocument();
    edit(byLabel("Amount to draw in 2026"), 1_000);
    expect(
      screen.getByText(
        "Withdraw $8,803.92 more from your traditional IRAs before you convert. The first money out each year counts as your required minimum, and a minimum can’t go into a Roth IRA.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Withdrawals of $1,000 leave $8,803.92 of the minimum to take before you convert.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/owe an excise tax/)).not.toBeInTheDocument();
  });

  it("shows the API's reason for refusing a household", async () => {
    // A1: the API refuses a conversion that would take the year's minimum.
    // The sentence is a stand-in for its message.
    runMock.mockRejectedValueOnce(
      new ValidationError("Value error, Enter a conversion of at most $245,000.00.", undefined, undefined, 422),
    );
    render(<USDrawdownPage />);
    expect(await screen.findByRole("alert", undefined, { timeout: 3_000 })).toHaveTextContent(
      "Enter a conversion of at most $245,000.00.",
    );
  });

  it("shows a couple's Medicare surcharge between the two of them", async () => {
    await openScenario(
      "couple",
      "Draw $165,000 from your traditional IRA in 2026 and you’ll have $217,188 to spend.",
    );
    expect(
      screen.getByText(
        "That reaches the $230,001 income line, so your 2028 Part B and Part D premiums rise by $2,544 for the year between the two of you.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/, after paying \$32,812 more in tax\.$/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Yours" })).toBeChecked();
    expect(screen.queryByRole("heading", { name: /Required minimum/ })).not.toBeInTheDocument();
  });
});
