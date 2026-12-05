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

    it('renders healthy fleet overview with KPIs, operational banner, cluster card, and platform matrix', async () => {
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
        expect(screen.getByText('CloudNative PG')).toBeInTheDocument();
        expect(screen.getByText('2 online')).toBeInTheDocument();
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
                    target_route: '/k8s_clusters/1',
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
});
