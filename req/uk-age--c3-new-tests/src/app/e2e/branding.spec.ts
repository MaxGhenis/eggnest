import { expect, test } from "@playwright/test";

test("homepage uses Eggnest branding in metadata and the logo", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveTitle("Eggnest - Know if your money will last");
  await expect(page.locator('meta[property="og:site_name"]')).toHaveAttribute(
    "content",
    "Eggnest",
  );
  await expect(page.getByRole("img", { name: "Eggnest", exact: true })).toBeVisible();
});
