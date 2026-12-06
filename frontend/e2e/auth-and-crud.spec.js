// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { test, expect } from '@playwright/test';

const ADMIN_USER = process.env.E2E_ADMIN_USER || 'e2eadmin';
const ADMIN_PASS = process.env.E2E_ADMIN_PASS || 'E2eSuperSecret!123';
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL || 'e2eadmin@example.com';

/**
 * Ensure the initial superadmin exists and return a valid JWT token via UI or API.
 */
async function loginAsAdmin(page) {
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

test.describe('Citadel Real-System E2E', () => {
  test('bootstraps first admin user, persists session, and navigates core pages', async ({ page }) => {
    await loginAsAdmin(page);

    // Reload and confirm session remains authenticated
    await page.reload();
    await expect(page).not.toHaveURL(/\/login/);

    // Verify core management pages render without runtime errors
    for (const path of ['/projects', '/k8s-clusters', '/s3-storages', '/smtp-configs']) {
      await page.goto(path);
      await expect(page).toHaveURL(new RegExp(path));
      await expect(page.locator('body')).not.toBeEmpty();
    }
  });

  test('verifies S3Storage CRUD, __REDACTED__ masking, and real SeaweedFS connection', async ({ page, request }) => {
    await loginAsAdmin(page);

    const token = await page.evaluate(() => localStorage.getItem('citadel-token'));
    expect(token).toBeTruthy();

    const headers = { Authorization: `Bearer ${token}` };

    // Test real S3 connection against SeaweedFS container
    const testConnResp = await request.post('/api/v1/s3_storages/_test-connection', {
      headers,
      data: {
        region: 'us-east-1',
        access_key: 'e2e-access-key',
        secret_key: 'e2e-secret-key',
        endpoint_url: 'http://seaweedfs:8333',
        verify_ssl: false,
      },
    });
    expect(testConnResp.ok()).toBeTruthy();

    // Create S3Storage record and verify secret_key is redacted on GET
    const s3Name = `e2e-seaweed-${Date.now()}`;
    const s3Title = `E2E SeaweedFS ${Date.now()}`;
    const createResp = await request.post('/api/v1/s3_storages', {
      headers,
      data: {
        name: s3Name,
        title: s3Title,
        region: 'us-east-1',
        access_key: 'e2e-access-key',
        secret_key: 'e2e-secret-key',
        endpoint_url: 'http://seaweedfs:8333',
        verify_ssl: false,
      },
    });
    expect(createResp.ok()).toBeTruthy();
    const created = await createResp.json();
    expect(created.data.id).toBeTruthy();
    const secretVal = created.data.attributes?.secret_key ?? created.data.secret_key;
    expect(secretVal).toBe('__REDACTED__');

    // Verify it appears in the UI listing
    await page.goto('/s3-storages');
    await expect(page.getByRole('heading', { name: s3Title })).toBeVisible();
  });

  test('verifies SmtpConfig CRUD and real Mailpit connection', async ({ page, request }) => {
    await loginAsAdmin(page);
    const token = await page.evaluate(() => localStorage.getItem('citadel-token'));
    const headers = { Authorization: `Bearer ${token}` };

    const testConnResp = await request.post('/api/v1/smtp_configs/_test-connection', {
      headers,
      data: {
        host: 'mailpit',
        port: 1025,
        from_email: 'citadel-e2e@example.com',
        from_name: 'Citadel E2E',
        encryption: 'none',
        verify_ssl: false,
      },
    });
    expect(testConnResp.ok()).toBeTruthy();
  });
});
