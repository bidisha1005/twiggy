import { expect, test } from '@playwright/test';
import { createMockState, installMockBackend } from './helpers';

const ARTIFACT_DIR = '/Users/sunny/.gemini/antigravity/brain/5a2c54ac-99b8-4c9c-9934-1439d077dbaa';

test('streams recommendations, caps initial cards at 3, expands tool trace, and preserves input on error', async ({ page }, testInfo) => {
  const state = createMockState({
    id: 'u-chat-1',
    kind: 'guest',
    name: 'Guest',
    city: 'Bengaluru',
    address: 'Bengaluru (Estimated city centre)',
    lat: 12.9716,
    lng: 77.5946,
    location_is_estimated: true,
    diet: 'veg',
    allergens: ['peanut'],
    budget: 800,
    profile_version: 1,
  });
  await installMockBackend(page, state);

  await page.goto('/');
  await expect(page.getByRole('heading', { name: /What are you craving today/i })).toBeVisible();

  await page.getByRole('button', { name: 'Spicy', exact: true }).click();
  await expect(page.getByTestId('dish-card-D0001')).toBeVisible();
  await expect(page.getByTestId('dish-card-D0021')).toBeVisible();
  await expect(page.getByTestId('dish-card-D0031')).not.toBeVisible();

  // Expand sanitized tool trace
  await page.getByTestId('tool-trace-toggle').click();
  await expect(page.getByText('search_restaurants')).toBeVisible();

  // Quick replies visible
  await expect(page.getByRole('button', { name: 'Cheaper' })).toBeVisible();

  if (testInfo.project.name === 'desktop-chromium') {
    await page.screenshot({ path: `${ARTIFACT_DIR}/genie-desktop.png`, fullPage: false });
  } else {
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    expect(overflow).toBe(false);
    await page.screenshot({ path: `${ARTIFACT_DIR}/genie-mobile-390.png`, fullPage: false });
  }

  // Preserves typed text on connection errors
  state.failNextChat = true;
  const composer = page.getByLabel('Message Twiggy Genie');
  await composer.fill('Keep this text on failure');
  await page.getByTestId('send-chat-btn').click();
  await expect(composer).toHaveValue('Keep this text on failure');
});
