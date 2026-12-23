import { test, expect, type Page } from '@playwright/test';
test.use({ channel: 'chrome' });
const out = process.env.OUT;
const wide = async (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const set = async (page: Page, label: string, v: string) => {
  // The label and its inputs share a wrapper; the number box is the text or number input, else the slider.
  const field = page.locator('label', { hasText: new RegExp(`^${label}$`) }).first().locator('xpath=../..');
  const box = field.locator('input:not([type=range])').first();
  const input = (await box.count()) ? box : field.locator('input[type=range]').first();
  await input.fill(v); await input.press('Tab');
};
for (const [age, w] of [[45, 1280], [53, 1280], [54, 1280], [54, 375], [60, 1280]] as const)
  test(`uk ${age} at ${w}`, async ({ page }) => {
    test.setTimeout(8 * 60_000);
    await page.setViewportSize({ width: w, height: 900 });
    await page.goto('/uk-simulator');
    await set(page, 'Current age', String(age));
    await set(page, 'Starting gross earnings', '50000');
    await set(page, 'Retirement age', String(Math.max(55, age + 1)));
    const outcome = page.getByRole('region', { name: 'Simulation outcome' });
    await page.waitForTimeout(1500);
    await expect(outcome).toHaveAttribute('aria-busy', 'false', { timeout: 5 * 60_000 });
    await page.screenshot({ path: `${out}/uk-${age}-${w}.png`, fullPage: true });
    const t = await page.locator('body').innerText();
    console.log(age, w, 'overflow', await wide(page), (await outcome.innerText()).split('\n').slice(0, 12).join(' | '));
    console.log(t.split('\n').filter((l) => /SIPP|pension at|birthday|5[5-7]/.test(l)).join('\n   '));
  });
