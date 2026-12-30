import { render, fireEvent } from "@testing-library/react";
import { it } from "vitest";
import ThesisPage from "./page";
it("prints the matrix", () => {
  const { container } = render(<ThesisPage />);
  const row = [...container.querySelectorAll("span")].find((s) => /All \d+ competitors/.test(s.textContent ?? ""))!;
  console.log("MATRIX", row.textContent, [1,2,3,4].map((i) => row.parentElement!.children[[...row.parentElement!.children].indexOf(row) + i].textContent).join(" | "));
  for (const n of ["MaxiFi", "Pralana", "ProjectionLab", "cFIREsim"]) {
    const s = [...container.querySelectorAll("strong")].find((x) => x.textContent === n)!;
    fireEvent.click(s);
    console.log("CARD", s.closest(".rounded-\\[var\\(--radius-md\\)\\]")?.textContent);
  }
});
