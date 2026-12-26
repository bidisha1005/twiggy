import { expect, test } from '@playwright/test';
import { createMockState, installMockBackend } from './helpers';

const ARTIFACT_DIR = '/Users/sunny/.gemini/antigravity/brain/5a2c54ac-99b8-4c9c-9934-1439d077dbaa';

test('renders Welcome screen with personas, guest form, and zero horizontal overflow', async ({ page }, testInfo) => {
  const state = createMockState(null);
  await installMockBackend(page, state);

  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Order smarter, safer meals/i })).toBeVisible();
  await expect(page.getByTestId('persona-ananya')).toBeVisible();
  await expect(page.getByTestId('persona-rahul')).toBeVisible();
  await expect(page.getByTestId('persona-priya')).toBeVisible();

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(overflow).toBe(false);

  if (testInfo.project.name === 'desktop-chromium') {
    await page.screenshot({ path: `${ARTIFACT_DIR}/welcome-desktop.png`, fullPage: true });
  }
});

test('continues as guest with preferences and displays Estimated badge', async ({ page }) => {
  const state = createMockState(null);
  await installMockBackend(page, state);

  await page.goto('/');
  await page.getByLabel('City').selectOption('Pune');
  await page.getByLabel('Default budget (₹)').fill('650');
  await page.getByRole('button', { name: 'Peanut', exact: true }).click();
  await page.getByTestId('continue-guest-btn').click();

  await expect(page.getByRole('heading', { name: /What are you craving today/i })).toBeVisible();
  await expect(page.getByTestId('location-estimated-badge')).toHaveText('Estimated');
  await expect(page.getByText('₹650 budget')).toBeVisible();
});
