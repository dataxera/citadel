// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import StoragePanel from '../StoragePanel';

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: vi.fn(),
        showError: vi.fn(),
    }),
}));

const makePvc = (idx, overrides = {}) => ({
    name: `pg-data-${idx}`,
    namespace: 'data-core',
    status: 'Bound',
    reclaim_policy: 'Retain',
    storage_class: 'longhorn',
    volume_name: `pv-${idx}`,
    attached_pods: [],
    is_attached: false,
    allow_volume_expansion: true,
    capacity_gib: 10,
    used_gib: 2,
    utilization_pct: 20,
    ...overrides,
});

const makePv = (idx, overrides = {}) => ({
    name: `pv-${idx}`,
    status: 'Bound',
    reclaim_policy: 'Retain',
    storage_class: 'longhorn',
    node_name: 'worker-1',
    claim_namespace: 'data-core',
    claim_name: `pg-data-${idx}`,
    access_modes: ['ReadWriteOnce'],
    is_attached: false,
    allow_volume_expansion: true,
    capacity_gib: 10,
    used_gib: 2,
    utilization_pct: 20,
    ...overrides,
});

describe('StoragePanel', () => {
    it('switches between PVCs and PVs sub-tabs and paginates rows', () => {
        const pvcs = Array.from({ length: 12 }, (_, i) => makePvc(i + 1));
        const pvs = Array.from({ length: 2 }, (_, i) => makePv(i + 1));

        render(
            <StoragePanel
                pvcs={pvcs}
                pvs={pvs}
                canUpdate
                canDelete
                onResizePvc={vi.fn()}
                onDeletePvc={vi.fn()}
                onResizeVolume={vi.fn()}
                onDeleteVolume={vi.fn()}
            />
        );

        expect(document.getElementById('storage-subtab-pvcs')).toHaveTextContent('PVCs (12)');
        expect(document.getElementById('storage-subtab-pvs')).toHaveTextContent('PVs (2)');
        expect(document.getElementById('storage-pagination-bar')).toBeInTheDocument();
        expect(screen.getByText('Page 1 / 2')).toBeInTheDocument();
        expect(screen.getByText('pg-data-1')).toBeInTheDocument();
        expect(screen.queryByText('pg-data-11')).not.toBeInTheDocument();

        fireEvent.click(document.getElementById('storage-page-next-btn'));
        expect(screen.getByText('Page 2 / 2')).toBeInTheDocument();
        expect(screen.getByText('pg-data-11')).toBeInTheDocument();

        fireEvent.click(document.getElementById('storage-subtab-pvs'));
        expect(document.getElementById('pvs-table')).toBeInTheDocument();
        expect(screen.getByText('pv-1')).toBeInTheDocument();
        expect(screen.getAllByText('worker-1')).toHaveLength(2);
        expect(screen.getByText('data-core/pg-data-1')).toBeInTheDocument();
    });

    it('opens the row actions dropdown with Edit and Delete actions', () => {
        const onResizePvc = vi.fn().mockResolvedValue({});
        const onDeletePvc = vi.fn().mockResolvedValue({});

        render(
            <StoragePanel
                pvcs={[makePvc(1)]}
                pvs={[makePv(1)]}
                canUpdate
                canDelete
                onResizePvc={onResizePvc}
                onDeletePvc={onDeletePvc}
                onResizeVolume={vi.fn()}
                onDeleteVolume={vi.fn()}
            />
        );

        fireEvent.click(screen.getByRole('button', { name: 'Actions for PVC data-core/pg-data-1' }));
        expect(document.getElementById('storage-row-actions-menu')).toBeInTheDocument();
        expect(document.getElementById('storage-action-edit-btn')).toBeInTheDocument();
        expect(document.getElementById('storage-action-delete-btn')).toBeInTheDocument();
    });
});
