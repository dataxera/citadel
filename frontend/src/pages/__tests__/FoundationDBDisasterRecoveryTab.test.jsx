// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import DisasterRecoveryTab from '../foundationdb/DisasterRecoveryTab';

const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: vi.fn(),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

vi.mock('../../components/BackgroundTaskHistoryCard', () => ({
    default: ({ id, onResume, taskType }) => (
        <div id={id} data-testid="bg-history-card" data-task-type={taskType}>
            <button type="button" onClick={onResume}>
                Resume DR
            </button>
        </div>
    ),
}));

describe('FoundationDB DisasterRecoveryTab', () => {
    let fdbApi;

    beforeEach(() => {
        vi.clearAllMocks();
        fdbApi = {
            getReplicationStatus: vi.fn().mockResolvedValue({
                sync_state: 'synchronized',
                sync_message: 'DR stream is active and synchronized (1.20s behind).',
                lag_seconds: 1.2,
                restorable: true,
                dr_status_detail: "The DR on tag 'default' is running and is restorable.",
                dr_tag: 'default',
                is_cross_cluster: true,
                dr_agents_ready: 2,
                dr_agents_desired: 2,
                source: {
                    id: 1,
                    name: 'fdb-primary',
                    title: 'FDB Primary',
                    reachable: true,
                    healthy: true,
                    reconciled_process_groups: 10,
                    desired_process_groups: 10,
                },
                replica: {
                    id: 2,
                    name: 'fdb-dr',
                    title: 'FDB DR',
                    healthy: true,
                    reconciled_process_groups: 10,
                    desired_process_groups: 10,
                },
                checked_at: '2026-12-20T12:00:00Z',
            }),
            resumeDrWorkflow: vi.fn().mockResolvedValue({ dr_state: { status: 'in_progress' } }),
        };
    });

    it('renders Create DR Replica button on active primary cluster', () => {
        const onOpenCreateReplica = vi.fn();
        render(
            <DisasterRecoveryTab
                platformId={1}
                selectedPlatform={{ id: 1, name: 'fdb-primary', is_replica: false }}
                platformState={{ active: true, status: 'online', extra_data: {} }}
                foundationdb={fdbApi}
                onOpenCreateReplica={onOpenCreateReplica}
                onOpenPromoteModal={vi.fn()}
                onRefreshState={vi.fn()}
            />
        );

        const btn = screen.getByRole('button', { name: /Create DR Replica/i });
        expect(btn).toBeInTheDocument();
        fireEvent.click(btn);
        expect(onOpenCreateReplica).toHaveBeenCalledTimes(1);
        expect(fdbApi.getReplicationStatus).not.toHaveBeenCalled();
    });

    it('renders live sync status, lag, Cilium ClusterMesh badge, Promote, Refresh, and Resume on replica cluster', async () => {
        const onOpenPromoteModal = vi.fn();
        const onRefreshState = vi.fn().mockResolvedValue();

        render(
            <DisasterRecoveryTab
                platformId={2}
                selectedPlatform={{ id: 2, name: 'fdb-dr', is_replica: true, dr_tag: 'default' }}
                platformState={{ active: true, status: 'online', extra_data: { dr_state: { status: 'error' } } }}
                foundationdb={fdbApi}
                onOpenCreateReplica={vi.fn()}
                onOpenPromoteModal={onOpenPromoteModal}
                onRefreshState={onRefreshState}
            />
        );

        await waitFor(() => {
            expect(screen.getByText('Synchronized')).toBeInTheDocument();
        });
        expect(screen.getByText('Cilium ClusterMesh')).toBeInTheDocument();
        expect(screen.getByText('1s')).toBeInTheDocument();
        expect(screen.getByText(/Agents: 2\/2/i)).toBeInTheDocument();
        expect(screen.getByTestId('bg-history-card')).toHaveAttribute('data-task-type', 'foundationdb_failover');

        fireEvent.click(screen.getByRole('button', { name: /Promote to Primary/i }));
        expect(onOpenPromoteModal).toHaveBeenCalledTimes(1);

        fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));
        await waitFor(() => {
            expect(fdbApi.getReplicationStatus).toHaveBeenCalledTimes(2);
        });

        fireEvent.click(screen.getByRole('button', { name: /Resume DR/i }));
        await waitFor(() => {
            expect(fdbApi.resumeDrWorkflow).toHaveBeenCalledWith(2);
            expect(onRefreshState).toHaveBeenCalledTimes(1);
        });
    });
});
