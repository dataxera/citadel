// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ServiceView from '../pgsql/ServiceView';
import apiClient from '../../services/api';

const mockNavigate = vi.fn();
const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

const mockProjects = [
    { id: 1, name: 'ews-data-lake', title: 'EWS Data Lake' },
    { id: 2, name: 'dr-site', title: 'DR Site' },
];

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
        useOutletContext: () => ({
            darkMode: false,
            projects: mockProjects,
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

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: () => ({
        canRead: true,
        canCreate: true,
        canUpdate: true,
        canDelete: true,
        canExecute: true,
    }),
}));

vi.mock('../../hooks/useResources', () => ({
    useProjects: () => ({
        projects: mockProjects,
    }),
}));

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: (cb, enabled) => {
        React.useEffect(() => {
            if (enabled) cb();
        }, [cb, enabled]);
    },
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

const sourceCluster = {
    id: 10,
    name: 'pgsql-6gt5wiue',
    title: 'DRTest Main',
    project_id: 1,
    image: 'ghcr.io/cloudnative-pg/postgresql:16',
    is_replica: false,
};

const replicaCluster = {
    id: 20,
    name: 'pgsql-6gt5wiue-dr',
    title: 'DRTest Main (DR Replica)',
    project_id: 2,
    image: 'ghcr.io/cloudnative-pg/postgresql:16',
    is_replica: true,
    replica_source_id: 10,
    replication_mode: 'object_store',
};

const makePgsqlHook = (platforms) => ({
    platforms,
    getPlatformState: vi.fn().mockResolvedValue({
        active: true,
        status: 'online',
        message: 'Phase: Cluster in healthy state, Instances: 1/1',
        extra_data: {},
    }),
    refreshPlatformState: vi.fn(),
    updatePlatformState: vi.fn(),
    fetchPlatforms: vi.fn(),
    fetchActions: vi.fn().mockResolvedValue([]),
    executeAction: vi.fn(),
    deletePlatform: vi.fn(),
    createReplica: vi.fn(),
    promoteCluster: vi.fn(),
});

describe('PgSql ServiceView replica indicators', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({
            data: {
                namespace: 'dr-site',
                pods: [],
                services: [],
                resources: { cpu: {}, memory: {}, storage: { pvcs: [] } },
                alerts: [],
            },
        });
    });

    it('shows DR Replica badge and replicating source in heading pane and overview tab', async () => {
        const pgsqlHook = makePgsqlHook([sourceCluster, replicaCluster]);

        render(
            <MemoryRouter>
                <ServiceView
                    darkMode={false}
                    selectedPlatformId={20}
                    selectedPlatform={replicaCluster}
                    onBack={vi.fn()}
                    initialTab="overview"
                    pgsql={pgsqlHook}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(document.getElementById('pgsql-header-replica-badge')).toBeInTheDocument();
        });

        expect(document.getElementById('pgsql-header-replica-badge')).toHaveTextContent('DR Replica');

        const headerSourceBtn = document.getElementById('pgsql-header-replicating-source-btn');
        expect(headerSourceBtn).toBeInTheDocument();
        expect(headerSourceBtn).toHaveTextContent('Replicating:');
        expect(headerSourceBtn).toHaveTextContent('DRTest Main');
        expect(headerSourceBtn).toHaveTextContent('(pgsql-6gt5wiue)');

        fireEvent.click(headerSourceBtn);
        expect(mockNavigate).toHaveBeenCalledWith('/platform/pgsql/10');

        const overviewBanner = document.getElementById('pgsql-overview-replica-banner');
        expect(overviewBanner).toBeInTheDocument();
        expect(overviewBanner).toHaveTextContent('Disaster Recovery Replica (Read-Only)');
        expect(overviewBanner).toHaveTextContent('Object Store (S3 / Barman WAL)');
        expect(overviewBanner).toHaveTextContent('DRTest Main');
        expect(overviewBanner).toHaveTextContent('pgsql-6gt5wiue');
        expect(overviewBanner).toHaveTextContent('EWS Data Lake');

        const viewSourceBtn = document.getElementById('pgsql-overview-view-source-btn');
        fireEvent.click(viewSourceBtn);
        expect(mockNavigate).toHaveBeenCalledWith('/platform/pgsql/10');
        expect(screen.getByText(/Promote to Primary/i)).toBeInTheDocument();
    });

    it('does not show replica indicators for a primary cluster', async () => {
        const pgsqlHook = makePgsqlHook([sourceCluster, replicaCluster]);

        render(
            <MemoryRouter>
                <ServiceView
                    darkMode={false}
                    selectedPlatformId={10}
                    selectedPlatform={sourceCluster}
                    onBack={vi.fn()}
                    initialTab="overview"
                    pgsql={pgsqlHook}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByRole('heading', { name: 'DRTest Main' })).toBeInTheDocument();
        });

        expect(document.getElementById('pgsql-header-replica-badge')).not.toBeInTheDocument();
        expect(document.getElementById('pgsql-header-replicating-source-btn')).not.toBeInTheDocument();
        expect(document.getElementById('pgsql-overview-replica-banner')).not.toBeInTheDocument();
    });
});
