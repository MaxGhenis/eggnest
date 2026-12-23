import { test, expect } from '@playwright/test';
test.use({ channel: 'chrome' });
const out = process.env.OUT;
const cases = { default: '', phone: '', zero: '?cap=0&spend=30000&age=70&max=85', short: '?cap=100000&spend=60000&age=65&max=90' };
for (const [name, q] of Object.entries(cases))
  test(`us ${name}`, async ({ page }) => {
    test.setTimeout(14 * 60_000);
    await page.setViewportSize({ width: name === 'phone' ? 375 : 1280, height: 900 });
    await page.route(/\/simulate\/jobs$/, async (r) => { const b = r.request().postDataJSON(); b.n_simulations = 200; await r.continue({ postData: JSON.stringify(b) }); });
    await page.goto('/simulator' + q);
    for (let i = 0; i < 5; i++) await page.getByRole('button', { name: 'Go to next step' }).click();
    await page.getByRole('button', { name: 'Run simulation' }).click();
    await expect(page.getByText('Compare modeled taxes and outcomes across states')).toBeVisible({ timeout: 12 * 60_000 });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${out}/us-${name}.png`, fullPage: true });
    console.log(name, 'overflow', await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth));
    console.log((await page.locator('body').innerText()).split('\n').filter((l) => /rate|tax|success|withdraw/i.test(l)).slice(0, 40).join('\n   '));
  });
for (const w of [1280, 375])
  test(`drawdown ${w}`, async ({ page }) => {
    test.setTimeout(6 * 60_000);
    await page.setViewportSize({ width: w, height: 900 });
    await page.goto('/us-drawdown'); await page.waitForTimeout(45_000);
    await page.screenshot({ path: `${out}/dd-${w}.png`, fullPage: true });
    console.log('drawdown', w, 'overflow', await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth));
    console.log((await page.locator('body').innerText()).slice(0, 1800));
  });
