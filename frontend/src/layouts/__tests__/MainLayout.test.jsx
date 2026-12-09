// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import MainLayout from '../MainLayout';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        interceptors: {
            response: {
                use: vi.fn(() => 1),
                eject: vi.fn(),
            },
        },
    },
}));

vi.mock('../../hooks/useResources', () => ({
    useProjects: () => ({
        projects: [],
        fetchProjects: vi.fn(),
    }),
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { username: 'admin', is_superadmin: true },
        brandName: 'Citadel',
        brandLogo: null,
        brandBgColor: null,
    }),
}));

vi.mock('../../components/Sidebar', () => ({
    default: ({ platformAlerts }) => (
        <aside data-testid="mock-sidebar" data-alerts={JSON.stringify(platformAlerts || {})} />
    ),
}));

vi.mock('../../components/Header', () => ({
    default: () => <header data-testid="mock-header" />,
}));

vi.mock('../../components/GuidedTourModal', () => ({
    default: () => null,
}));

vi.mock('../../components/CommandPalette', () => ({
    default: () => null,
}));

describe('MainLayout', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({ data: { data: { platforms: [] } } });
        Object.defineProperty(window, 'matchMedia', {
            writable: true,
            value: vi.fn().mockImplementation((query) => ({
                matches: false,
                media: query,
                addEventListener: vi.fn(),
                removeEventListener: vi.fn(),
            })),
        });
    });

    it('renders main outlet content without the obsolete status footer', () => {
        const { container } = render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route element={<MainLayout />}>
                        <Route path="/" element={<div>Dashboard Content</div>} />
                    </Route>
                </Routes>
            </MemoryRouter>
        );

        expect(screen.getByText('Dashboard Content')).toBeInTheDocument();
        expect(container.querySelector('footer')).toBeNull();
        expect(screen.queryByText(/Orchestrator: Operational/i)).not.toBeInTheDocument();
    });

    it('fetches fleet overview and passes platform, cluster, and project alert counts to Sidebar', async () => {
        apiClient.get.mockResolvedValue({
            data: {
                data: {
                    platforms: [
                        { route: '/platform/pgsql', error: 1, offline: 1, pending: 0 },
                        { route: '/platform/kafka', error: 0, offline: 0, pending: 2 },
                        { route: '/platform/trino', error: 0, offline: 0, pending: 0 },
                    ],
                    actions_required: [
                        {
                            id: 'cluster-1',
                            severity: 'critical',
                            category: 'cluster',
                            target_route: '/k8s_clusters/1',
                        },
                        {
                            id: 'cluster-sync-2',
                            severity: 'warning',
                            category: 'integration_sync',
                            target_route: '/k8s_clusters/2',
                        },
                        {
                            id: 'project-sync-5',
                            severity: 'warning',
                            category: 'integration_sync',
                            target_route: '/projects/5',
                        },
                        {
                            id: 'system-update-0.2.0',
                            severity: 'warning',
                            category: 'system_update',
                            target_route: '/system/updates',
                        },
                    ],
                },
            },
        });

        render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route element={<MainLayout />}>
                        <Route path="/" element={<div>Dashboard Content</div>} />
                    </Route>
                </Routes>
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/fleet/_overview', { params: {} });
        });

        await waitFor(() => {
            const sidebar = screen.getByTestId('mock-sidebar');
            const parsed = JSON.parse(sidebar.getAttribute('data-alerts'));
            expect(parsed).toEqual({
                '/platform/pgsql': { count: 2, severity: 'critical' },
                '/platform/kafka': { count: 2, severity: 'warning' },
                '/k8s-clusters': { count: 2, severity: 'critical' },
                '/projects': { count: 1, severity: 'warning' },
                '/system/updates': { count: 1, severity: 'warning' },
            });
        });
    });
});
