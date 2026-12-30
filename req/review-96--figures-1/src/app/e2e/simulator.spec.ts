import { test, expect } from '@playwright/test';
import type { SimulationJobStatus } from '../src/lib/api';

test.describe('Simulator Wizard', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/simulator');
    // Dismiss the PersonaPicker by clicking "Start from scratch"
    await page.click('button:has-text("Start from scratch")');
    // Wait for wizard to appear
    await expect(page.locator('[role="form"][aria-label="Simulation setup wizard"]')).toBeVisible();
  });

  test('loads the simulator page', async ({ page }) => {
    // Check header elements
    await expect(page.locator('header')).toBeVisible();
    await expect(page.getByText('Financial simulator', { exact: false })).toBeVisible();

    // Check wizard is visible
    await expect(page.locator('[role="form"][aria-label="Simulation setup wizard"]')).toBeVisible();
  });

  test('displays wizard with progress indicators', async ({ page }) => {
    // Check all step indicators are present in the wizard nav
    const stepIndicators = page.locator('nav[aria-label="Wizard steps"] button');
    await expect(stepIndicators).toHaveCount(6);

    // First step should be current
    await expect(stepIndicators.first()).toHaveAttribute('aria-current', 'step');
  });

  test('navigates through wizard steps', async ({ page }) => {
    // Step 1: About you
    await expect(page.getByRole('heading', { level: 2, name: 'About you' })).toBeVisible();

    // Check default values are present
    const currentAgeInput = page.locator('input[type="number"]').first();
    await expect(currentAgeInput).toHaveValue('65');

    // Click Next
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Step 2: Your money
    await expect(page.getByRole('heading', { level: 2, name: 'Your money' })).toBeVisible();

    // Click Next
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Step 3: Income sources
    await expect(page.getByRole('heading', { level: 2, name: 'Income sources' })).toBeVisible();

    // Click Next
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Step 4: Spouse
    await expect(page.getByRole('heading', { level: 2, name: 'Spouse' })).toBeVisible();

    // Click Next
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Step 5: Annuity
    await expect(page.getByRole('heading', { level: 2, name: 'Annuity' })).toBeVisible();

    // Click Next
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Step 6: Review
    await expect(page.getByRole('heading', { level: 2, name: 'Review' })).toBeVisible();
  });

  test('can navigate back through steps', async ({ page }) => {
    // Go to step 2
    await page.getByRole('button', { name: 'Go to next step' }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'Your money' })).toBeVisible();

    // Go back to step 1
    await page.getByRole('button', { name: 'Go to previous step' }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'About you' })).toBeVisible();

    // Back button should be disabled on first step
    await expect(page.getByRole('button', { name: 'Go to previous step' })).toBeDisabled();
  });

  test('displays correct step counter', async ({ page }) => {
    await expect(page.getByText('1 / 6')).toBeVisible();

    await page.getByRole('button', { name: 'Go to next step' }).click();
    await expect(page.getByText('2 / 6')).toBeVisible();

    await page.getByRole('button', { name: 'Go to next step' }).click();
    await expect(page.getByText('3 / 6')).toBeVisible();
  });

  test('can click on step indicators to navigate', async ({ page }) => {
    // Go to step 2 first
    await page.getByRole('button', { name: 'Go to next step' }).click();

    // Click back to step 1 using indicator
    await page.getByRole('button', { name: /Step 1:.*completed/i }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'About you' })).toBeVisible();
  });

  test('updates portfolio value input', async ({ page }) => {
    // Go to "Your money" step
    await page.getByRole('button', { name: 'Go to next step' }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'Your money' })).toBeVisible();

    // Find portfolio input
    const portfolioInput = page.locator('input[type="number"]').first();
    await portfolioInput.clear();
    await portfolioInput.fill('750000');
    await expect(portfolioInput).toHaveValue('750000');
  });

  test('can enable spouse option', async ({ page }) => {
    // Navigate to Spouse step
    for (let i = 0; i < 3; i++) {
      await page.getByRole('button', { name: 'Go to next step' }).click();
    }

    await expect(page.getByRole('heading', { level: 2, name: 'Spouse' })).toBeVisible();

    // Check the checkbox
    const checkbox = page.locator('input[type="checkbox"]').first();
    await expect(checkbox).not.toBeChecked();

    await checkbox.check();
    await expect(checkbox).toBeChecked();

    // Spouse fields should now be visible
    await expect(page.getByText('Spouse age')).toBeVisible();
    await expect(page.getByText('Spouse monthly Social Security')).toBeVisible();
  });

  test('can enable annuity comparison option', async ({ page }) => {
    // Navigate to Annuity step
    for (let i = 0; i < 4; i++) {
      await page.getByRole('button', { name: 'Go to next step' }).click();
    }

    await expect(page.getByRole('heading', { level: 2, name: 'Annuity' })).toBeVisible();

    // Check the checkbox
    const checkbox = page.locator('input[type="checkbox"]').first();
    await expect(checkbox).not.toBeChecked();

    await checkbox.check();
    await expect(checkbox).toBeChecked();

    // Annuity fields should now be visible
    await expect(page.getByText('Monthly annuity payment')).toBeVisible();
    await expect(page.getByText('Annuity type')).toBeVisible();
  });

  test('review step shows summary of inputs', async ({ page }) => {
    // Navigate to Review step
    for (let i = 0; i < 5; i++) {
      await page.getByRole('button', { name: 'Go to next step' }).click();
    }

    await expect(page.getByRole('heading', { level: 2, name: 'Review' })).toBeVisible();

    // Check review content is visible
    const wizard = page.locator('[role="form"][aria-label="Simulation setup wizard"]');
    await expect(wizard).toContainText('65 to 95'); // Age range
    await expect(wizard).toContainText('CA'); // State
    await expect(wizard).toContainText('$500K'); // Portfolio
  });

  test('run simulation button is shown on review step', async ({ page }) => {
    // Navigate to Review step
    for (let i = 0; i < 5; i++) {
      await page.getByRole('button', { name: 'Go to next step' }).click();
    }

    await expect(page.getByRole('heading', { level: 2, name: 'Review' })).toBeVisible();

    // Button should say "Run simulation"
    await expect(page.getByRole('button', { name: 'Run simulation' })).toBeVisible();
  });

  test('state dropdown has all US states', async ({ page }) => {
    const stateSelect = page.locator('select').filter({ has: page.locator('option[value="CA"]') });
    await expect(stateSelect).toBeVisible();

    // Check default selection
    await expect(stateSelect).toHaveValue('CA');

    // Change to NY and verify
    await stateSelect.selectOption('NY');
    await expect(stateSelect).toHaveValue('NY');
  });

  test('filing status dropdown has correct options', async ({ page }) => {
    const filingSelect = page.locator('select').filter({ has: page.locator('option[value="single"]') });
    await expect(filingSelect).toBeVisible();

    // Check default is single
    await expect(filingSelect).toHaveValue('single');

    // Can change to married
    await filingSelect.selectOption('married_filing_jointly');
    await expect(filingSelect).toHaveValue('married_filing_jointly');
  });

  test('gender dropdown has male and female options', async ({ page }) => {
    const genderSelect = page.locator('select').filter({ has: page.locator('option[value="male"]') }).first();
    await expect(genderSelect).toBeVisible();

    // Default is male
    await expect(genderSelect).toHaveValue('male');

    // Can change to female
    await genderSelect.selectOption('female');
    await expect(genderSelect).toHaveValue('female');
  });
});

test('shows and edits spouse employment inputs from a shared link', async ({ page }) => {
  const timestamp = '2026-01-01T00:00:00Z';
  const job: SimulationJobStatus = {
    job_id: 'test-job', status: 'succeeded', current_year: 45, total_years: 45,
    progress: 100, created_at: timestamp, updated_at: timestamp,
    result: {
      success_rate: 1, median_final_value: 500000, mean_final_value: 500000,
      percentiles: { p5: 500000, p25: 500000, p50: 500000, p75: 500000, p95: 500000 },
      median_depletion_age: null, median_depletion_year: null,
      total_withdrawn_median: 0, total_taxes_median: 0,
      percentile_paths: { p5: [], p25: [], p50: [], p75: [], p95: [] },
      year_breakdown: [], initial_withdrawal_rate: 0, prob_10_year_failure: 0,
    },
  };
  await page.route('**/health', (route) => route.fulfill({ json: { status: 'ok' } }));
  await page.route('**/simulate/jobs', (route) => route.fulfill({ json: job }));

  await page.goto('/simulator?age=50&spouse=1&spAge=48&spEmp=150000&spRet=60');
  const next = page.getByRole('button', { name: 'Go to next step' });
  for (let i = 0; i < 3; i++) {
    await next.click();
  }

  const employmentIncome = page.getByRole('spinbutton', { name: 'Spouse annual employment income' });
  const retirementAge = page.getByRole('spinbutton', { name: 'Spouse retirement age' });
  await expect(employmentIncome).toHaveValue('150000');
  await expect(retirementAge).toHaveValue('60');
  await employmentIncome.fill('95000');
  await retirementAge.fill('61');

  await next.click();
  await next.click();
  await expect(page.getByRole('heading', { level: 2, name: 'Review' })).toBeVisible();
  await expect(page.getByText('Starting annual employment income', { exact: true })).toBeVisible();
  await expect(page.getByText('$95K', { exact: true })).toBeVisible();
  await expect(page.getByText('Retirement age', { exact: true })).toBeVisible();
  await expect(page.getByText('61', { exact: true })).toBeVisible();

  const jobRequest = page.waitForRequest((request) =>
    request.method() === 'POST' && new URL(request.url()).pathname === '/simulate/jobs',
  );
  await page.getByRole('button', { name: 'Run simulation' }).click();
  expect((await jobRequest).postDataJSON()).toMatchObject({
    spouse: { employment_income: 95000, retirement_age: 61 },
  });
  await expect(page).toHaveURL((url) =>
    url.searchParams.get('spEmp') === '95000' && url.searchParams.get('spRet') === '61',
  );
});

test('requires a working spouse to retire after their current age', async ({ page }) => {
  await page.goto('/simulator?spouse=1&spAge=66');
  const next = page.getByRole('button', { name: 'Go to next step' });
  for (let i = 0; i < 3; i++) {
    await next.click();
  }

  await page.getByRole('spinbutton', { name: 'Spouse annual employment income' }).fill('65000');
  await next.click();
  await next.click();
  await expect(page.getByRole('alert', { name: 'Validation errors' })).toContainText(
    'Spouse retirement age must be greater than spouse age when employment income is positive',
  );
  await expect(page.getByRole('button', { name: 'Fix validation errors to continue' })).toBeDisabled();

  await page.getByRole('button', { name: 'Step 4: Spouse (completed)' }).click();
  await page.getByRole('spinbutton', { name: 'Spouse retirement age' }).fill('67');
  await next.click();
  await next.click();
  await expect(page.getByRole('button', { name: 'Run simulation' })).toBeEnabled();
});

test('keeps an invalid spouse retirement age editable when wages are cleared', async ({ page }) => {
  await page.goto('/simulator?spouse=1&spAge=60&spEmp=65000');
  const next = page.getByRole('button', { name: 'Go to next step' });
  for (let i = 0; i < 3; i++) {
    await next.click();
  }

  const retirementAge = page.getByRole('spinbutton', { name: 'Spouse retirement age' });
  await retirementAge.fill('0');
  await page.getByRole('spinbutton', { name: 'Spouse annual employment income' }).fill('0');
  await expect(retirementAge).toHaveValue('0');
  await next.click();
  await next.click();
  await expect(page.getByRole('alert', { name: 'Validation errors' })).toContainText(
    'Spouse retirement age must be a whole number from 18 to 100',
  );
  await expect(page.getByRole('button', { name: 'Fix validation errors to continue' })).toBeDisabled();

  await page.getByRole('button', { name: 'Step 4: Spouse (completed)' }).click();
  await retirementAge.fill('65');
  await expect(retirementAge).toBeHidden();
  await next.click();
  await next.click();
  await expect(page.getByRole('button', { name: 'Run simulation' })).toBeEnabled();
});
