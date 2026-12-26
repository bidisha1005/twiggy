import { expect, test } from '@playwright/test';
import { createMockState, installMockBackend } from './helpers';

test('isolates two browser contexts with separate personas and clears session on logout', async ({ browser }) => {
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  const stateA = createMockState(null);
  const stateB = createMockState(null);
  await installMockBackend(pageA, stateA);
  await installMockBackend(pageB, stateB);

  await pageA.goto('/');
  await pageA.getByTestId('persona-ananya').click();
  await expect(pageA.getByText('Signed in as Ananya')).toBeVisible();

  await pageB.goto('/');
  await pageB.getByTestId('persona-rahul').click();
  await expect(pageB.getByText('Signed in as Rahul')).toBeVisible();
  await expect(pageB.getByText(/cannot recommend prawn curry/i)).toBeVisible();

  // Refresh preserves session in context A
  await pageA.reload();
  await expect(pageA.getByText('Signed in as Ananya')).toBeVisible();

  // Logout clears context A only
  await pageA.getByTestId('logout-btn').click();
  await expect(pageA.getByRole('heading', { name: /Order smarter, safer meals/i })).toBeVisible();
  await expect(pageB.getByText('Signed in as Rahul')).toBeVisible();

  await ctxA.close();
  await ctxB.close();
});
