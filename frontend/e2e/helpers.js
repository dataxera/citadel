// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { expect } from '@playwright/test';

export const ADMIN_USER = process.env.E2E_ADMIN_USER || 'e2eadmin';
export const ADMIN_PASS = process.env.E2E_ADMIN_PASS || 'E2eSuperSecret!123';
export const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL || 'e2eadmin@example.com';

/**
 * Ensure the initial superadmin exists and return an authenticated session.
 */
export async function loginAsAdmin(page) {
  await page.goto('/login');

  const toggleLocalBtn = page.getByRole('button', { name: /sign in with username\/password/i });
  const usernameInput = page.locator('#login-username');
  await expect(usernameInput.or(toggleLocalBtn)).toBeVisible();

  if (await toggleLocalBtn.isVisible().catch(() => false)) {
    await toggleLocalBtn.click();
  }

  const isFirstUser = await page.locator('#first-user-setup-alert').isVisible().catch(() => false);
  await usernameInput.fill(ADMIN_USER);
  await page.locator('#login-password').fill(ADMIN_PASS);
  await page.locator('#local-login-form button[type="submit"]').click();

  if (isFirstUser) {
    await expect(page.locator('#first-user-register-form')).toBeVisible();
    await page.locator('#first-user-email').fill(ADMIN_EMAIL);
    await page.locator('#first-user-register-submit').click();
  }

  await page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 20_000 });

  const licenseDialog = page.getByRole('dialog', { name: /software license agreement/i });
  if (await licenseDialog.isVisible({ timeout: 3000 }).catch(() => false)) {
    await licenseDialog.getByRole('checkbox').check();
    await licenseDialog.getByRole('button', { name: /accept & continue/i }).click();
    await expect(licenseDialog).toBeHidden();
  }
}
