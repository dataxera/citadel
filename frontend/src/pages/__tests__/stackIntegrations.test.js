/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import { describe, it, expect } from 'vitest';
import {
    CORE_INTEGRATIONS_CONFIG,
    getActiveCoreIntegrations,
    clusterNeedsIntegrationSync,
} from '../k8s_clusters/coreIntegrations';
import {
    PROJECT_INTEGRATIONS_CONFIG,
    getActiveProjectIntegrations,
    projectNeedsIntegrationSync,
} from '../projects/projectIntegrations';

describe('stack-aware integration filtering', () => {
    it('filters core integrations by supported_cluster_integrations', () => {
        const legacyState = {
            status: 'online',
            argocd_installed: true,
            cert_manager_installed: true,
            cnpg_installed: true,
            envoy_gateway_installed: true,
            kafka_operator_installed: true,
            nifikop_installed: true,
            doris_operator_installed: true,
            fdb_operator_installed: false,
            kube_prometheus_stack_installed: true,
            supported_cluster_integrations: [
                'argocd',
                'cert_manager',
                'cnpg',
                'envoy_gateway',
                'kafka_operator',
                'nifikop',
                'doris_operator',
                'kube_prometheus_stack',
            ],
            integrations_status: {
                argocd: { status: 'online' },
                cert_manager: { status: 'online' },
                cnpg: { status: 'online' },
                envoy_gateway: { status: 'online' },
                kafka_operator: { status: 'online' },
                nifikop: { status: 'online' },
                doris_operator: { status: 'online' },
                fdb_operator: { status: 'offline' },
                kube_prometheus_stack: { status: 'online' },
            },
        };

        const active = getActiveCoreIntegrations(legacyState);
        expect(active.map((i) => i.key)).not.toContain('fdb_operator');
        expect(active).toHaveLength(8);
        expect(clusterNeedsIntegrationSync(legacyState)).toBe(false);

        const newerState = {
            ...legacyState,
            supported_cluster_integrations: [
                ...legacyState.supported_cluster_integrations,
                'fdb_operator',
            ],
        };
        expect(getActiveCoreIntegrations(newerState)).toHaveLength(CORE_INTEGRATIONS_CONFIG.length);
        expect(clusterNeedsIntegrationSync(newerState)).toBe(true);
    });

    it('filters project integrations by supported_project_integrations', () => {
        const project = { id: 1, k8s_cluster_id: 1, ingress_domain: 'apps.example.com' };
        const projectState = {
            cluster: { status: 'online' },
            supported_project_integrations: ['namespace', 'argocd_project'],
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                citadel_project_integrations: { status: 'offline' },
            },
        };

        const active = getActiveProjectIntegrations(projectState);
        expect(active.map((i) => i.key)).toEqual(['namespace', 'argocd_project']);
        expect(projectNeedsIntegrationSync(project, projectState)).toBe(false);

        const fallbackActive = getActiveProjectIntegrations({ cluster: { status: 'online' } });
        expect(fallbackActive).toHaveLength(PROJECT_INTEGRATIONS_CONFIG.length);
    });
});
