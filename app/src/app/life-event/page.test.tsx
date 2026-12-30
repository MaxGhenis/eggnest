import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { compareLifeEvent } from "../../lib/api";
import LifeEventPage from "./page";

vi.mock("../../lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({ safe_defaults_used: { year: 2026 } }),
  calculateHousehold: vi.fn(),
  compareLifeEvent: vi.fn().mockRejectedValue(new Error("Request recorded")),
}));

it("sends the available year and both spouses for a child comparison by keyboard", async () => {
  const user = userEvent.setup();
  vi.spyOn(Date.prototype, "getFullYear").mockReturnValue(2027);
  try {
    render(<LifeEventPage />);
    await screen.findByText(/2027.*2026/);
    await user.selectOptions(screen.getByLabelText("Filing status"), "married_filing_jointly");
    await user.type(screen.getByLabelText("Spouse’s age"), "40");
    await user.type(screen.getByLabelText("Spouse’s annual pay ($)"), "0");
    screen.getByRole("button", { name: /Having a child/ }).focus();
    await user.keyboard("{Enter}");
    await user.click(screen.getByRole("button", { name: "Compare" }));
    const [before, after] = vi.mocked(compareLifeEvent).mock.calls[0];
    expect(before.year).toBe(2026);
    expect(before.people[1]).toEqual({ age: 40, employment_income: 0, is_tax_unit_spouse: true });
    expect(after).toEqual({ ...before, people: [...before.people, { age: 0, is_tax_unit_dependent: true }] });
  } finally {
    vi.restoreAllMocks();
  }
});
