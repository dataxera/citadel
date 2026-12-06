// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DetailView from '../data_platforms/DetailView';
import apiClient from '../../services/api';

const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useOutletContext: () => ({
            darkMode: false,
            projects: [{ id: 1, name: 'analytics', title: 'Analytics' }],
        }),
    };
});

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
        delete: vi.fn(),
    },
}));

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: (cb, enabled) => {
        React.useEffect(() => {
            if (enabled) cb();
        }, [cb, enabled]);
    },
}));

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: () => ({
        canUpdate: true,
        canDelete: true,
        canExecute: true,
    }),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

describe('DataPlatform DetailView', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('shows Deploy All button when services are offline and hides it once deployed', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/data-platforms/10') {
                return Promise.resolve({ data: { data: { id: 10, name: 'lh', title: 'LH' } } });
            }
            if (url === '/data-platforms/10/_status') {
                return Promise.resolve({
                    data: {
                        data: {
                            id: 10,
                            name: 'lh',
                            title: 'LH',
                            project_id: 1,
                            blueprint_id: 'sql-lakehouse',
                            deploy_state: {},
                            summary: { total: 2, online: 0, pending: 0, offline: 2, health: 'offline' },
                            services: [
                                { id: 1, step_key: 'pgsql_hms', label: 'HMS PG', title: 'LH PG', name: 'lh-pg', route: '/platform/pgsql/1', status: 'offline', endpoints: {} },
                            ],
                        },
                    },
                });
            }
            return Promise.resolve({ data: {} });
        });

        render(
            <MemoryRouter>
                <DetailView platformId={10} onBack={vi.fn()} />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(document.getElementById('dp-deploy-all-btn')).toBeInTheDocument();
        });

        // Now simulate deployed state returned by refresh
        apiClient.post.mockResolvedValueOnce({
            data: {
                data: {
                    id: 10,
                    name: 'lh',
                    title: 'LH',
                    project_id: 1,
                    blueprint_id: 'sql-lakehouse',
                    deploy_state: { status: 'completed', steps: { pgsql_hms: { status: 'completed' } } },
                    summary: { total: 2, online: 2, pending: 0, offline: 0, health: 'healthy' },
                    services: [
                        {
                            id: 1,
                            step_key: 'pgsql_hms',
                            label: 'HMS PG',
                            title: 'LH PG',
                            name: 'lh-pg',
                            route: '/platform/pgsql/1',
                            status: 'online',
                            endpoints: { load_balancer: '10.0.0.50:5432' },
                        },
                        {
                            id: 2,
                            step_key: 'superset',
                            label: 'Apache Superset',
                            title: 'LH Superset',
                            name: 'lh-superset',
                            route: '/platform/superset/2',
                            status: 'online',
                            endpoints: {},
                            external_url: 'https://superset.example.com',
                        },
                    ],
                },
            },
        });

        fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith('/data-platforms/10/_refresh');
            expect(document.getElementById('dp-deploy-all-btn')).not.toBeInTheDocument();
            expect(screen.getByText('10.0.0.50:5432')).toBeInTheDocument();
            const uiLink = screen.getByRole('link', { name: /Open Service UI/i });
            expect(uiLink).toHaveAttribute('href', 'https://superset.example.com');
        });
    });

    it('renders Deployment in Progress with intermediate percentages for creating and provisioning phases', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/data-platforms/11') {
                return Promise.resolve({ data: { data: { id: 11, name: 'cnpg', title: 'CNPG' } } });
            }
            if (url === '/data-platforms/11/_status') {
                return Promise.resolve({
                    data: {
                        data: {
                            id: 11,
                            name: 'cnpg',
                            title: 'CNPG',
                            project_id: 1,
                            blueprint_id: 'managed-postgresql',
                            deploy_state: {
                                status: 'in_progress',
                                message: 'Creating CloudNativePG resources...',
                                steps: {
                                    pgsql: { status: 'creating', message: 'Creating CloudNativePG resources...' },
                                },
                            },
                            summary: { total: 1, online: 0, pending: 0, offline: 1, health: 'offline' },
                            services: [
                                { id: 1, step_key: 'pgsql', label: 'CloudNativePG', title: 'CNPG', name: 'cnpg-pg', route: '/platform/pgsql/1', status: 'offline', endpoints: {} },
                            ],
                        },
                    },
                });
            }
            return Promise.resolve({ data: {} });
        });

        render(
            <MemoryRouter>
                <DetailView platformId={11} onBack={vi.fn()} />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Deployment in Progress')).toBeInTheDocument();
            expect(screen.getByText('0/1 (33%)')).toBeInTheDocument();
            expect(screen.getByText('Creating resource')).toBeInTheDocument();
        });

        // Transition to provisioning -> 67%
        apiClient.post.mockResolvedValueOnce({
            data: {
                data: {
                    id: 11,
                    name: 'cnpg',
                    title: 'CNPG',
                    project_id: 1,
                    blueprint_id: 'managed-postgresql',
                    deploy_state: {
                        status: 'in_progress',
                        message: 'Provisioning CloudNativePG...',
                        steps: {
                            pgsql: { status: 'provisioning', message: 'Provisioning CloudNativePG...' },
                        },
                    },
                    summary: { total: 1, online: 0, pending: 0, offline: 1, health: 'offline' },
                    services: [
                        { id: 1, step_key: 'pgsql', label: 'CloudNativePG', title: 'CNPG', name: 'cnpg-pg', route: '/platform/pgsql/1', status: 'offline', endpoints: {} },
                    ],
                },
            },
        });

        fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));

        await waitFor(() => {
            expect(screen.getByText('0/1 (67%)')).toBeInTheDocument();
            expect(screen.getByText('Provisioning')).toBeInTheDocument();
        });
    });
});
