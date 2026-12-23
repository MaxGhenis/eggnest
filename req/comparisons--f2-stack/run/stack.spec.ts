// The real page against the real API and engine (no Modal), with fewer paths so it fits a small machine.
import { test, expect } from '@playwright/test';
test.use({ channel: 'chrome' });
test('compares states, claiming ages and mixes', async ({ page }) => {
  test.setTimeout(40 * 60_000);
  const out = process.env.OUT;
  await page.route(/\/(simulate|compare-[a-z-]+)\/jobs$/, async (route) => {
    const body = route.request().postDataJSON();
    (body.base_input ?? body).n_simulations = 100;
    await route.continue({ postData: JSON.stringify(body) });
  });
  const start = Date.now();
  const log = (m: string) => console.log(`${Math.round((Date.now() - start) / 1000)} s ${m}`);
  await page.goto('/simulator?age=85&max=90');
  for (let i = 0; i < 5; i++) await page.getByRole('button', { name: 'Go to next step' }).click();
  await page.getByRole('button', { name: 'Run simulation' }).click();
  const states = page.locator('.section-card', { hasText: 'Compare modeled taxes and outcomes across states' });
  await expect(states).toBeVisible({ timeout: 15 * 60_000 });
  log('simulation shown');
  const run = async (card: typeof states, button: RegExp, name: string, n: number) => {
    await card.getByRole('button', { name: button }).click();
    await expect(card.getByRole('progressbar')).toBeVisible();
    log(`${name}: started`);
    await expect(card.locator('tbody tr').first()).toBeVisible({ timeout: 15 * 60_000 });
    log(`${name}: first row, "${await card.getByRole('status').first().innerText()}"`);
    await card.screenshot({ path: `${out}/${name}-partial.png` });
    await expect(card.getByRole('progressbar')).toHaveCount(0, { timeout: 15 * 60_000 });
    await expect(card.locator('tbody tr')).toHaveCount(n);
    log(`${name}: finished with ${n} rows`);
    await card.screenshot({ path: `${out}/${name}-done.png` });
  };
  await run(states, /no-income-tax states/, 'states', 6);
  await run(page.locator('.section-card', { hasText: 'How does asset allocation affect your plan?' }), /Compare allocations/, 'mixes', 6);
  const ages = page.locator('.section-card', { hasText: 'Compare Social Security claiming ages' });
  await run(ages, /Compare claiming ages/, 'ages', 9);
  // The service is replaced by an older one.
  await page.route(/\/compare-[a-z-]+\/jobs$/, (route) => route.fulfill({ status: 404, json: { detail: 'Not Found' } }));
  await states.getByRole('button', { name: 'Compare different states' }).click();
  await states.getByRole('button', { name: /no-income-tax states/ }).click();
  await expect(states.getByRole('alert')).toContainText('while we update the calculation service');
  await states.screenshot({ path: `${out}/states-older-api.png` });
});
