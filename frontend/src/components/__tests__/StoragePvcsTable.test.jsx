// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import StoragePvcsTable from '../StoragePvcsTable';

const samplePvc = {
    name: 'pg-prod-1',
    namespace: 'data-core',
    status: 'Bound',
    reclaim_policy: 'Retain',
    storage_class: 'longhorn',
    volume_name: 'pvc-abc123',
    attached_pods: ['pg-prod-1'],
    capacity_gib: 10,
    used_gib: 2.5,
    utilization_pct: 25,
};

describe('StoragePvcsTable', () => {
    it('renders the full k8s_cluster PVC columns without actions when onToggleActions is omitted', () => {
        render(<StoragePvcsTable pvcs={[samplePvc]} />);

        expect(document.getElementById('pvcs-table')).toBeInTheDocument();
        expect(screen.getByText('Claim')).toBeInTheDocument();
        expect(screen.getByText('Status')).toBeInTheDocument();
        expect(screen.getByText('Reclaim')).toBeInTheDocument();
        expect(screen.getByText('StorageClass')).toBeInTheDocument();
        expect(screen.getByText('Volume')).toBeInTheDocument();
        expect(screen.getByText('Attached Pods')).toBeInTheDocument();
        expect(screen.getByText('Disk Utilization')).toBeInTheDocument();
        expect(screen.queryByText('Actions')).not.toBeInTheDocument();

        expect(screen.getAllByText('pg-prod-1').length).toBeGreaterThanOrEqual(2);
        expect(screen.getByText('data-core')).toBeInTheDocument();
        expect(screen.getByText('BOUND')).toBeInTheDocument();
        expect(screen.getByText('Retain')).toBeInTheDocument();
        expect(screen.getByText('longhorn')).toBeInTheDocument();
        expect(screen.getByText('pvc-abc123')).toBeInTheDocument();
        expect(screen.getByText('2.50 / 10.0 GiB')).toBeInTheDocument();
        expect(screen.getByText('25%')).toBeInTheDocument();
    });

    it('renders actions column and calls onToggleActions when provided', () => {
        const onToggleActions = vi.fn();
        render(
            <StoragePvcsTable
                pvcs={[samplePvc]}
                onToggleActions={onToggleActions}
            />
        );

        expect(screen.getByText('Actions')).toBeInTheDocument();
        const btn = screen.getByRole('button', { name: 'Actions for PVC data-core/pg-prod-1' });
        fireEvent.click(btn);
        expect(onToggleActions).toHaveBeenCalledTimes(1);
        expect(onToggleActions.mock.calls[0][1]).toBe('data-core/pg-prod-1');
        expect(onToggleActions.mock.calls[0][2]).toEqual(samplePvc);
    });

    it('falls back to legacy phase and defaultNamespace and shows empty message', () => {
        const { rerender } = render(
            <StoragePvcsTable
                pvcs={[{ name: 'data-0', phase: 'Pending', capacity_gib: 5, used_gib: null }]}
                defaultNamespace="analytics"
            />
        );

        expect(screen.getByText('data-0')).toBeInTheDocument();
        expect(screen.getByText('analytics')).toBeInTheDocument();
        expect(screen.getByText('PENDING')).toBeInTheDocument();
        expect(screen.getByText('None')).toBeInTheDocument();
        expect(screen.getByText('5.0 GiB')).toBeInTheDocument();
        expect(screen.getByText('No usage telemetry')).toBeInTheDocument();

        rerender(
            <StoragePvcsTable
                pvcs={[]}
                emptyMessage="No persistent volume claims found for this service."
            />
        );
        expect(screen.getByText('No persistent volume claims found for this service.')).toBeInTheDocument();
    });
});
