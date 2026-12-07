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
                            service_key: 'pgsql',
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
                            service_key: 'superset',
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
            expect(screen.getByText(/psql "host=10\.0\.0\.50 port=5432/)).toBeInTheDocument();
            const uiLink = screen.getByRole('link', { name: /Apache Superset UI/i });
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

    it('renders suite summary, resource allocation, internal endpoints, and omits redundant Online badge when completed', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/data-platforms/12') {
                return Promise.resolve({ data: { data: { id: 12, name: 'lh2', title: 'LH2' } } });
            }
            if (url === '/data-platforms/12/_status') {
                return Promise.resolve({
                    data: {
                        data: {
                            id: 12,
                            name: 'lh2',
                            title: 'LH2',
                            project_id: 1,
                            blueprint_id: 'sql-lakehouse',
                            blueprint: {
                                id: 'sql-lakehouse',
                                title: 'SQL Lakehouse',
                                category: 'Lakehouse',
                                description: 'Full open-source lakehouse platform.',
                            },
                            size_preset: 'dev',
                            deploy_state: {
                                status: 'completed',
                                steps: {
                                    pgsql_hms: { status: 'completed' },
                                    hms: { status: 'completed' },
                                },
                            },
                            summary: { total: 2, online: 2, pending: 0, offline: 0, health: 'healthy' },
                            services: [
                                {
                                    id: 1,
                                    step_key: 'pgsql_hms',
                                    label: 'HMS PostgreSQL',
                                    title: 'LH2 HMS PostgreSQL',
                                    name: 'lh2-hms-pg',
                                    route: '/platform/pgsql/1',
                                    status: 'online',
                                    endpoints: {},
                                    internal_endpoints: { db_name: 'app', db_user: 'app' },
                                    resources: {
                                        instances: 1,
                                        cpu_request: 0.25,
                                        cpu_limit: 1,
                                        mem_request: 0.5,
                                        mem_limit: 1,
                                        storage_size: '10Gi',
                                    },
                                    depends_on: [],
                                },
                                {
                                    id: 2,
                                    step_key: 'hms',
                                    label: 'Hive Metastore',
                                    title: 'LH2 Hive Metastore',
                                    name: 'lh2-hms',
                                    route: '/platform/hive-metastore/2',
                                    status: 'online',
                                    endpoints: {},
                                    internal_endpoints: {
                                        hms_uri: 'thrift://lh2-hms:9083',
                                        iceberg_uri: 'http://lh2-hms:8181',
                                    },
                                    resources: {
                                        replica_count: 1,
                                        cpu_request: 0.25,
                                        cpu_limit: 1,
                                        mem_request: 1,
                                        mem_limit: 2,
                                    },
                                    depends_on: ['pgsql_hms'],
                                },
                            ],
                        },
                    },
                });
            }
            return Promise.resolve({ data: {} });
        });

        render(
            <MemoryRouter>
                <DetailView platformId={12} onBack={vi.fn()} />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('SQL Lakehouse')).toBeInTheDocument();
            expect(screen.getByText('dev preset')).toBeInTheDocument();
            expect(screen.getByText('0.5–2 vCPU')).toBeInTheDocument();
            expect(screen.getByText('1.5–3 GiB')).toBeInTheDocument();
            expect(screen.getByText('10 GiB')).toBeInTheDocument();
        });

        expect(screen.queryByText('thrift://lh2-hms:9083')).not.toBeInTheDocument();
        expect(screen.queryByText('http://lh2-hms:8181')).not.toBeInTheDocument();
        expect(screen.queryByText('Open Service UI')).not.toBeInTheDocument();
        expect(screen.queryByText(/Step 1/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Step 2/i)).not.toBeInTheDocument();

        // Deployment Completed accordion is hidden once completed
        expect(screen.queryByText('Deployment Completed')).not.toBeInTheDocument();

        // Each card should have only 1 status badge (no duplicate "Online" deploy-step pill)
        const pgCard = document.getElementById('dp-service-card-pgsql_hms');
        const hmsCard = document.getElementById('dp-service-card-hms');
        expect(pgCard.textContent.match(/online/gi)).toHaveLength(1);
        expect(hmsCard.textContent.match(/online/gi)).toHaveLength(1);
    });

    it('renders Airflow DAGs git-sync deployment instructions when dags_config is enabled', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/data-platforms/13') {
                return Promise.resolve({ data: { data: { id: 13, name: 'bo', title: 'BO' } } });
            }
            if (url === '/data-platforms/13/_status') {
                return Promise.resolve({
                    data: {
                        data: {
                            id: 13,
                            name: 'bo',
                            title: 'BO',
                            project_id: 1,
                            blueprint_id: 'batch-orchestration',
                            deploy_state: { status: 'completed', steps: { airflow: { status: 'completed' } } },
                            summary: { total: 1, online: 1, pending: 0, offline: 0, health: 'healthy' },
                            services: [
                                {
                                    id: 5,
                                    step_key: 'airflow',
                                    service_key: 'airflow',
                                    label: 'Apache Airflow',
                                    title: 'BO Airflow',
                                    name: 'bo-airflow',
                                    route: '/platform/airflow/5',
                                    status: 'online',
                                    endpoints: {},
                                    external_url: 'https://airflow.example.com',
                                    dags_config: {
                                        enabled: true,
                                        repo_url: 'https://git.example.com/team/dags.git',
                                        branch: 'production',
                                        subpath: 'pipelines/dags',
                                    },
                                },
                            ],
                        },
                    },
                });
            }
            return Promise.resolve({ data: {} });
        });

        render(
            <MemoryRouter>
                <DetailView platformId={13} onBack={vi.fn()} />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText(/Deploy DAGs to BO Airflow/i)).toBeInTheDocument();
            expect(screen.getByText('git clone -b production https://git.example.com/team/dags.git')).toBeInTheDocument();
            expect(screen.getByText('/pipelines/dags')).toBeInTheDocument();
        });
    });
});
