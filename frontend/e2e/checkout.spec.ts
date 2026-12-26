import { expect, test } from '@playwright/test';
import { createMockState, installMockBackend } from './helpers';

test('adds item, handles high-value Stage-2 confirmation above ₹2,000, tracks and cancels order', async ({ page }, testInfo) => {
  const state = createMockState({
    id: 'u-checkout-1',
    kind: 'guest',
    name: 'Guest',
    city: 'Bengaluru',
    address: 'Bengaluru (Estimated city centre)',
    lat: 12.9716,
    lng: 77.5946,
    location_is_estimated: true,
    diet: 'veg',
    allergens: [],
    budget: 3000,
    profile_version: 1,
  });
  state.highValueNext = true;
  await installMockBackend(page, state);

  await page.goto('/');
  await page.getByRole('button', { name: 'Spicy', exact: true }).click();
  await page.getByTestId('add-dish-D0001').click();

  if (testInfo.project.name === 'mobile-chromium') {
    await expect(page.getByTestId('mobile-view-cart-btn')).toContainText('₹343');
    await page.getByTestId('mobile-view-cart-btn').click();
    await page.getByRole('dialog', { name: 'Cart drawer' }).getByTestId('review-order-btn').click();
  } else {
    await expect(page.getByTestId('cart-total')).toHaveText('₹343');
    await page.getByRole('complementary', { name: 'Cart sidebar' }).getByTestId('review-order-btn').click();
  }
  await expect(page.getByTestId('high-value-warning')).toBeVisible();

  await page.getByTestId('approve-preview-1').click();
  await expect(page.getByTestId('approve-preview-2')).toBeVisible();
  await expect(page.getByTestId('approve-preview-1')).toBeDisabled();

  await page.getByTestId('approve-preview-2').click();
  await expect(page.getByTestId('order-status-badge')).toHaveText('PLACED');

  await page.getByTestId('cancel-order-btn').click();
  await expect(page.getByTestId('order-status-badge')).toHaveText('CANCELLED');
});
