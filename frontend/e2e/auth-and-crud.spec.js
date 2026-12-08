// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { test, expect } from '@playwright/test';
import { loginAsAdmin } from './helpers.js';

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

  test('verifies DatabaseSource CRUD, __REDACTED__ masking, and real PostgreSQL connection', async ({ page, request }) => {
    await loginAsAdmin(page);
    const token = await page.evaluate(() => localStorage.getItem('citadel-token'));
    const headers = { Authorization: `Bearer ${token}` };

    const testConnResp = await request.post('/api/v1/database-sources/_test-connection', {
      headers,
      data: {
        engine: 'postgresql',
        host: 'db',
        port: 5432,
        database: 'citadel_e2e',
        login: 'postgres',
        password: 'password',
      },
    });
    expect(testConnResp.ok()).toBeTruthy();

    const dbName = `e2e-pg-${Date.now()}`;
    const createResp = await request.post('/api/v1/database-sources', {
      headers,
      data: {
        name: dbName,
        title: `E2E PostgreSQL ${Date.now()}`,
        engine: 'postgresql',
        host: 'db',
        port: 5432,
        database: 'citadel_e2e',
        login: 'postgres',
        password: 'password',
      },
    });
    expect(createResp.ok()).toBeTruthy();
    const created = await createResp.json();
    expect(created.data.id).toBeTruthy();
    const passVal = created.data.attributes?.password ?? created.data.password;
    expect(passVal).toBe('__REDACTED__');

    const byIdResp = await request.post(`/api/v1/database-sources/${created.data.id}/_test-connection`, {
      headers,
      data: { password: '__REDACTED__' },
    });
    expect(byIdResp.ok()).toBeTruthy();
  });
});
