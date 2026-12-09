// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import HomePage from '../HomePage';
import apiClient from '../../services/api';

const mockNavigate = vi.fn();
let mockOutletContext = { selectedProject: null, projects: [] };

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
        useOutletContext: () => mockOutletContext,
    };
});

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
    },
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { id: 1, username: 'admin', is_superadmin: true },
    }),
}));

const HEALTHY_OVERVIEW = {
    summary: {
        health: 'healthy',
        clusters_online: 1,
        clusters_total: 1,
        nodes_ready: 3,
        nodes_total: 3,
        cpu_total: 16,
        cpu_allocated: 4.5,
        ram_total: 64,
        ram_allocated: 20,
        alerts_critical: 0,
        alerts_warning: 0,
        alerts_total: 0,
        alertmanager_available: true,
        services_total: 2,
        services_online: 2,
        services_pending: 0,
        services_error: 0,
        services_offline: 0,
        projects_total: 1,
        projects_needing_sync: 0,
        actions_required_count: 0,
    },
    actions_required: [],
    clusters: [
        {
            id: 1,
            name: 'prod-cluster',
            title: 'Prod Cluster',
            type: 'remote',
            status: 'online',
            k8s_version: 'v1.31.2',
            ready_nodes: 3,
            total_nodes: 3,
            cpu_total: 16,
            cpu_allocated: 4.5,
            ram_total: 64,
            ram_allocated: 20,
            pv_count: 2,
            pv_bound: 2,
            storage_total_gib: 150,
            storage_used_gib: 45,
            projects_count: 1,
            services_total: 2,
            services_online: 2,
            services_degraded: 0,
            alerts_total: 0,
            alerts_critical: 0,
            alerts_warning: 0,
            integrations_installed: 8,
            integrations_total: 8,
            kube_prometheus_stack_installed: true,
            stack_name: 'citadel-0.1.0',
            needs_sync: false,
            sync_in_progress: false,
        },
    ],
    alerts: [],
    platforms: [
        { key: 'pgsql', label: 'CloudNative PG', route: '/platform/pgsql', total: 2, online: 2, pending: 0, error: 0, offline: 0 },
    ],
};

describe('HomePage Fleet Overview', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockOutletContext = { selectedProject: null, projects: [] };
    });

    it('renders healthy fleet overview with KPIs, operational banner, and cluster card without platform matrix', async () => {
        apiClient.get.mockResolvedValueOnce({ data: { data: HEALTHY_OVERVIEW } });

        render(
            <MemoryRouter>
                <HomePage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Fleet Healthy')).toBeInTheDocument();
        });

        expect(screen.getByText('All Systems Operational')).toBeInTheDocument();
        expect(screen.getByText('Prod Cluster')).toBeInTheDocument();
        expect(screen.getByText('Stack: citadel-0.1.0')).toBeInTheDocument();
        expect(screen.getByText(/45\.0\/150G \(30%\)/)).toBeInTheDocument();
        expect(screen.getByText(/0 firing alerts/i)).toBeInTheDocument();
        expect(screen.getByText(/Integrations Synced/i)).toBeInTheDocument();
        expect(screen.getByText('All projects synced')).toBeInTheDocument();
        expect(screen.queryByText('Active Alerts')).not.toBeInTheDocument();
        expect(screen.queryByText('Platform Services Health')).not.toBeInTheDocument();

        // Verify layout order: operational banner -> KPI strip & Cluster Alerts -> Cluster Health -> Last updated
        const operationalBanner = document.getElementById('fleet-all-operational-banner');
        const kpiStrip = document.getElementById('fleet-health-strip');
        const alertsPanel = document.getElementById('fleet-alerts-panel');
        const clusterGrid = document.getElementById('fleet-cluster-health-grid');
        const lastUpdatedEl = document.getElementById('fleet-last-updated');
        const healthBadge = document.getElementById('fleet-overall-health-badge');

        expect(healthBadge).toHaveClass('min-h-[38px]');
        expect(operationalBanner.compareDocumentPosition(kpiStrip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(kpiStrip.compareDocumentPosition(alertsPanel) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(alertsPanel.compareDocumentPosition(clusterGrid) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(lastUpdatedEl).toBeInTheDocument();
        expect(lastUpdatedEl).toHaveTextContent(/Last updated/i);
    });

    it('renders Action Required triage queue, alerts, and supports Refresh', async () => {
        const degraded = {
            ...HEALTHY_OVERVIEW,
            summary: {
                ...HEALTHY_OVERVIEW.summary,
                health: 'critical',
                alerts_critical: 1,
                alerts_total: 1,
                services_error: 1,
                actions_required_count: 2,
            },
            actions_required: [
                {
                    id: 'svc-pgsql-1',
                    severity: 'critical',
                    category: 'platform_service',
                    title: "CloudNative PG 'Primary DB' is error",
                    detail: 'CrashLoopBackOff',
                    target_route: '/platform/pgsql/1',
                },
                {
                    id: 'cluster-sync-1',
                    severity: 'warning',
                    category: 'integration_sync',
                    title: "Cluster 'Prod Cluster' integrations require sync",
                    detail: 'Missing Cert Manager',
                    target_route: '/k8s-clusters/1',
                },
            ],
            alerts: [
                {
                    cluster_id: 1,
                    cluster_name: 'Prod Cluster',
                    name: 'KubePodCrashLooping',
                    severity: 'critical',
                    namespace: 'analytics',
                    summary: 'Pod pg-1 is crash looping',
                },
            ],
        };

        apiClient.get.mockResolvedValue({ data: { data: degraded } });

        render(
            <MemoryRouter>
                <HomePage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Critical Issues')).toBeInTheDocument();
        });

        expect(screen.getByText('Action Required')).toBeInTheDocument();
        expect(screen.getByText("CloudNative PG 'Primary DB' is error")).toBeInTheDocument();
        expect(screen.getByText('KubePodCrashLooping')).toBeInTheDocument();

        // Filter to Critical only
        fireEvent.click(screen.getByRole('button', { name: /Critical \(1\)/i }));
        expect(screen.getByText("CloudNative PG 'Primary DB' is error")).toBeInTheDocument();
        expect(screen.queryByText("Cluster 'Prod Cluster' integrations require sync")).not.toBeInTheDocument();

        // Click Refresh button
        fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));
        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/fleet/_overview', {
                params: { refresh: true },
            });
        });
    });

    it('passes project_id when a project is selected in context', async () => {
        mockOutletContext = {
            selectedProject: { id: 42, title: 'Analytics' },
            projects: [{ id: 42, title: 'Analytics' }],
        };
        apiClient.get.mockResolvedValueOnce({ data: { data: HEALTHY_OVERVIEW } });

        render(
            <MemoryRouter>
                <HomePage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/fleet/_overview', {
                params: { project_id: 42 },
            });
        });
        expect(screen.getByText('Stack: Analytics')).toBeInTheDocument();
    });

    it('renders system update alert in Action Required and navigates to /system/updates', async () => {
        const updateOverview = {
            ...HEALTHY_OVERVIEW,
            summary: {
                ...HEALTHY_OVERVIEW.summary,
                health: 'degraded',
                actions_required_count: 1,
            },
            actions_required: [
                {
                    id: 'system-update-0.2.0',
                    severity: 'warning',
                    category: 'system_update',
                    title: 'Citadel update available: v0.2.0',
                    detail: 'A newer Citadel release (v0.2.0) is available (currently running v0.1.0).',
                    target_route: '/system/updates',
                    cluster_name: null,
                    project_name: null,
                },
            ],
        };
        apiClient.get.mockResolvedValueOnce({ data: { data: updateOverview } });

        render(
            <MemoryRouter>
                <HomePage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Citadel update available: v0.2.0')).toBeInTheDocument();
        });

        const viewUpdatesBtn = screen.getByRole('button', { name: /View Updates/i });
        fireEvent.click(viewUpdatesBtn);
        expect(mockNavigate).toHaveBeenCalledWith('/system/updates');
    });
});
