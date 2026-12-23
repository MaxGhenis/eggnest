// The page before the change, when a comparison takes longer than the page waits (as on the server).
import { test, expect } from '@playwright/test';
test.use({ channel: 'chrome' });
test('a comparison ends after two minutes with no message', async ({ page }) => {
  test.setTimeout(5 * 60_000);
  const at = '2026-01-01T00:00:00Z';
  const flat = [5e5, 5e5];
  await page.route('**/health', (r) => r.fulfill({ json: { status: 'ok' } }));
  await page.route('**/simulate/jobs', (r) => r.fulfill({ json: {
    job_id: 'j', status: 'succeeded', current_year: 1, total_years: 1, progress: 1, created_at: at, updated_at: at,
    result: { success_rate: 1, median_final_value: 5e5, mean_final_value: 5e5, percentiles: { p5: 5e5, p25: 5e5, p50: 5e5, p75: 5e5, p95: 5e5 },
      median_depletion_age: null, median_depletion_year: null, total_withdrawn_median: 0, total_taxes_median: 0,
      percentile_paths: { p5: flat, p25: flat, p50: flat, p75: flat, p95: flat }, year_breakdown: [], initial_withdrawal_rate: 0, prob_10_year_failure: 0 } } }));
  await page.route('**/compare-states', () => { /* still calculating */ });
  await page.goto('/simulator?age=85&max=90');
  for (let i = 0; i < 5; i++) await page.getByRole('button', { name: 'Go to next step' }).click();
  await page.getByRole('button', { name: 'Run simulation' }).click();
  const button = page.getByRole('button', { name: /no-income-tax states/ });
  const start = Date.now();
  await button.click();
  await expect(button).toHaveCount(0);
  await expect(button).toBeVisible({ timeout: 4 * 60_000 });
  console.log(`the choices came back after ${Math.round((Date.now() - start) / 1000)} s`);
  await page.waitForTimeout(1000);
  const text = await page.locator('body').innerText();
  console.log('any message:', /timed out|too long|try again|error|unable/i.test(text), 'alerts:', await page.getByRole('alert').allInnerTexts());
  await page.screenshot({ path: `${process.env.OUT}/base.png`, fullPage: true });
});
