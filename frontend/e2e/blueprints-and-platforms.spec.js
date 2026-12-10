// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { test, expect } from '@playwright/test';
import { loginAsAdmin } from './helpers.js';

const DUMMY_KUBECONFIG = `apiVersion: v1
kind: Config
clusters:
- cluster:
    server: https://127.0.0.1:6443
  name: e2e-dummy
contexts:
- context:
    cluster: e2e-dummy
    user: e2e-dummy
  name: e2e-dummy
current-context: e2e-dummy
users:
- name: e2e-dummy
  user:
    token: e2e-dummy-token
`;

const EXPECTED_BLUEPRINTS = [
  'managed-postgresql',
  'sql-lakehouse',
  'analytical-warehouse',
  'analytical-warehouse-decoupled',
  'batch-orchestration',
  'data-engineering',
  'realtime-streaming',
];

const PLATFORM_ROUTES = [
  '/platform/pgsql',
  '/platform/hive-metastore',
  '/platform/trino',
  '/platform/superset',
  '/platform/airflow',
  '/platform/kafka',
  '/platform/nifi',
  '/platform/doris',
  '/platform/custom-app',
];

test.describe('Blueprints and Platform Services E2E', () => {
  test('lists all starter blueprints and renders Getting Started & Data Platforms UI', async ({ page, request }) => {
    await loginAsAdmin(page);
    const token = await page.evaluate(() => localStorage.getItem('citadel-token'));
    const headers = { Authorization: `Bearer ${token}` };

    const bpResp = await request.get('/api/v1/fleet/_blueprints', { headers });
    expect(bpResp.ok()).toBeTruthy();
    const bpBody = await bpResp.json();
    const bpIds = (bpBody.data || bpBody).map((bp) => bp.id);
    for (const expectedId of EXPECTED_BLUEPRINTS) {
      expect(bpIds).toContain(expectedId);
    }

    await page.goto('/getting-started');
    await expect(page).toHaveURL(/\/getting-started/);
    await expect(page.locator('body')).not.toBeEmpty();

    await page.goto('/data-platforms');
    await expect(page).toHaveURL(/\/data-platforms/);
    await expect(page.locator('body')).not.toBeEmpty();
  });

  test('provisions all 6 blueprints and custom_app, verifies DataPlatform UI, and cleans up', async ({ page, request }) => {
    await loginAsAdmin(page);
    const token = await page.evaluate(() => localStorage.getItem('citadel-token'));
    const headers = { Authorization: `Bearer ${token}` };
    const suffix = String(Date.now()).slice(-6);

    const clusterResp = await request.post('/api/v1/k8s_clusters', {
      headers,
      data: {
        name: `e2e-bp-cls-${suffix}`,
        title: `E2E BP Cluster ${suffix}`,
        type: 'remote',
        environment: 'testing',
        kubeconfig: DUMMY_KUBECONFIG,
      },
    });
    expect(clusterResp.ok()).toBeTruthy();
    const clusterId = (await clusterResp.json()).data.id;

    const projectResp = await request.post('/api/v1/projects', {
      headers,
      data: {
        name: `e2e-bp-prj-${suffix}`,
        title: `E2E BP Project ${suffix}`,
        description: 'Tier 2 blueprint provisioning E2E project',
        k8s_cluster_id: clusterId,
        ingress_domain: `bp-${suffix}.example.invalid`,
      },
    });
    expect(projectResp.ok()).toBeTruthy();
    const projectId = (await projectResp.json()).data.id;

    const s3Resp = await request.post('/api/v1/s3_storages', {
      headers,
      data: {
        name: `e2e-bp-s3-${suffix}`,
        title: `E2E BP S3 ${suffix}`,
        region: 'us-east-1',
        access_key: 'e2e-access-key',
        secret_key: 'e2e-secret-key',
        endpoint_url: 'http://seaweedfs:8333',
        verify_ssl: false,
      },
    });
    expect(s3Resp.ok()).toBeTruthy();
    const s3Id = (await s3Resp.json()).data.id;

    const gitResp = await request.post('/api/v1/git_repos', {
      headers,
      data: {
        name: `e2e-bp-git-${suffix}`,
        title: `E2E BP Git ${suffix}`,
        url: 'http://gitea:3000/e2e/dags.git',
      },
    });
    expect(gitResp.ok()).toBeTruthy();
    const gitId = (await gitResp.json()).data.id;

    const createdDataPlatforms = [];
    const createdServices = [];

    try {
      for (const blueprintId of EXPECTED_BLUEPRINTS) {
        const shortBp = blueprintId.split('-')[0].slice(0, 3);
        const provResp = await request.post('/api/v1/fleet/_provision-blueprint', {
          headers,
          data: {
            blueprint_id: blueprintId,
            project_id: projectId,
            name_prefix: `t2-${shortBp}-${suffix.slice(-4)}`,
            size_preset: 'dev',
            deploy_immediately: false,
            s3_storage_id: s3Id,
            git_repo_id: gitId,
          },
        });
        expect(provResp.ok()).toBeTruthy();
        const provBody = await provResp.json();
        const prov = provBody.data || provBody;
        expect(prov.data_platform_id).toBeTruthy();
        expect(prov.services.length).toBeGreaterThanOrEqual(1);
        createdDataPlatforms.push(prov.data_platform_id);
        for (const svc of prov.services) {
          createdServices.push(svc.route);
        }
      }

      // Also verify custom-app CRUD so all 9 platform service endpoints are exercised
      const customAppResp = await request.post('/api/v1/platform/custom-app', {
        headers,
        data: {
          project_id: projectId,
          name: `t2-custom-${suffix}`,
          title: `T2 Custom App ${suffix}`,
          container_url: 'nginx:alpine',
          http_port: 80,
          replicas: 1,
        },
      });
      expect(customAppResp.ok()).toBeTruthy();
      const customAppId = (await customAppResp.json()).data.id;
      createdServices.push(`/platform/custom-app/${customAppId}`);

      // Verify all 9 platform service listing endpoints respond 200
      for (const route of PLATFORM_ROUTES) {
        const listResp = await request.get(`/api/v1${route}`, { headers });
        expect(listResp.ok()).toBeTruthy();
      }

      // Verify DataPlatform detail view renders in the browser
      const firstDpId = createdDataPlatforms[0];
      await page.goto(`/data-platforms/${firstDpId}`);
      await expect(page).toHaveURL(new RegExp(`/data-platforms/${firstDpId}`));
      await expect(page.locator('body')).not.toBeEmpty();
    } finally {
      for (const route of [...createdServices].reverse()) {
        await request.delete(`/api/v1${route}`, { headers }).catch(() => {});
      }
      for (const dpId of createdDataPlatforms) {
        await request.delete(`/api/v1/data-platforms/${dpId}`, { headers }).catch(() => {});
      }
      await request.delete(`/api/v1/git_repos/${gitId}`, { headers }).catch(() => {});
      await request.delete(`/api/v1/s3_storages/${s3Id}`, { headers }).catch(() => {});
      await request.delete(`/api/v1/projects/${projectId}`, { headers }).catch(() => {});
      await request.delete(`/api/v1/k8s_clusters/${clusterId}`, { headers }).catch(() => {});
    }
  });
});
