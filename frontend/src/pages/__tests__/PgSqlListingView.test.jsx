// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ListingView from '../pgsql/ListingView';

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: () => ({
        canRead: true,
        canCreate: true,
        canUpdate: true,
        canDelete: true,
        canExecute: true,
        permissions: {},
    }),
}));

vi.mock('../../hooks/useStatePolling', () => ({
    DEFAULT_POLL_INTERVAL_MS: 10000,
    useVisibilityPolling: (cb, enabled) => {
        React.useEffect(() => {
            if (enabled) cb();
        }, [cb, enabled]);
    },
}));

const projects = [
    { id: 1, name: 'ews-data-lake', title: 'EWS Data Lake' },
    { id: 2, name: 'dr-site', title: 'DR Site' },
];

const platforms = [
    {
        id: 10,
        name: 'pgsql-6gt5wiue',
        title: 'DRTest Main',
        project_id: 1,
        is_replica: false,
    },
    {
        id: 20,
        name: 'pgsql-6gt5wiue-dr',
        title: 'DRTest Main (DR Replica)',
        project_id: 2,
        is_replica: true,
        replica_source_id: 10,
    },
];

describe('PgSql ListingView replica indicators', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('shows DR Replica badge and clickable replicating source pill on replica clusters', async () => {
        const onSelectPlatform = vi.fn();
        const pgsql = {
            platforms,
            loading: false,
            fetchPlatforms: vi.fn(),
            getPlatformState: vi.fn().mockResolvedValue({
                active: true,
                status: 'online',
                message: 'Cluster in healthy state',
            }),
        };

        render(
            <MemoryRouter>
                <ListingView
                    darkMode={false}
                    projects={projects}
                    pgsql={pgsql}
                    onSelectPlatform={onSelectPlatform}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('DR Replica')).toBeInTheDocument();
        });

        expect(screen.getAllByText('DR Replica')).toHaveLength(1);

        const sourcePill = document.querySelector('.pgsql-listing-replica-source');
        expect(sourcePill).toBeInTheDocument();
        expect(sourcePill).toHaveTextContent('Replicating:');
        expect(sourcePill).toHaveTextContent('DRTest Main');
        expect(sourcePill).toHaveTextContent('(pgsql-6gt5wiue)');

        fireEvent.click(sourcePill);
        expect(onSelectPlatform).toHaveBeenCalledTimes(1);
        expect(onSelectPlatform).toHaveBeenCalledWith(10);
    });
});
