// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import BackupsTab from '../foundationdb/BackupsTab';

const mockNavigate = vi.fn();
const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

const mockProjects = [
    { id: 1, name: 'analytics', title: 'Analytics' },
    { id: 2, name: 'dr-site', title: 'DR Site' },
];

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
    };
});

vi.mock('../../hooks/useResources', () => ({
    useProjects: () => ({
        projects: mockProjects,
    }),
}));

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: vi.fn(),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

const samplePlatform = {
    id: 5,
    name: 'fdb-main',
    title: 'FDB Main',
    project_id: 1,
    enable_backup: true,
    backup_destination: 's3://backups/fdb',
    s3_storage_id: 10,
    backup_snapshot_period_seconds: 86400,
    backup_agent_count: 2,
    log_storage_size: '10Gi',
    storage_size: '20Gi',
};

describe('FoundationDB BackupsTab', () => {
    let fdbApi;

    beforeEach(() => {
        vi.clearAllMocks();
        fdbApi = {
            listBackups: vi.fn().mockResolvedValue({
                continuous_backup: {
                    name: 'fdb-main-backup',
                    trigger_type: 'continuous',
                    backup_state: 'Running',
                    phase: 'running',
                    running: true,
                    paused: false,
                    agent_count: 2,
                    desired_agent_count: 2,
                    deployment_configured: true,
                    snapshot_period_seconds: 86400,
                    backup_name: 'fdb/fdb-main-continuous',
                    destination_path: 'blobstore://ak@minio:9000/fdb/fdb-main-continuous?bucket=backups&sc=0',
                },
                backups: [
                    {
                        name: 'fdb-main-backup',
                        trigger_type: 'continuous',
                        backup_state: 'Running',
                        phase: 'running',
                        running: true,
                        backup_name: 'fdb/fdb-main-continuous',
                    },
                    {
                        name: 'fdb-main-snap-1',
                        trigger_type: 'manual',
                        phase: 'completed',
                        backup_name: 'fdb/snap-1',
                    },
                ],
                restores: [],
            }),
            getBackupDetails: vi.fn().mockResolvedValue(null),
            triggerBackup: vi.fn().mockResolvedValue({ status: 'success', backup_name: 'snap-2' }),
            updateBackupState: vi.fn().mockResolvedValue({ status: 'success', backup_state: 'Paused' }),
            deleteBackup: vi.fn().mockResolvedValue({ status: 'deleted' }),
            restoreFromBackup: vi.fn().mockResolvedValue({ id: 99, name: 'fdb-main-rst-snap1' }),
        };
    });

    it('renders inactive message when cluster is not deployed', () => {
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={5}
                    selectedPlatform={samplePlatform}
                    isActive={false}
                    foundationdb={fdbApi}
                />
            </MemoryRouter>
        );
        expect(screen.getByText('Cluster Not Deployed')).toBeInTheDocument();
        expect(fdbApi.listBackups).not.toHaveBeenCalled();
    });

    it('renders continuous backup policy, backups list, and supports pause/trigger/restore', async () => {
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={5}
                    selectedPlatform={samplePlatform}
                    isActive={true}
                    foundationdb={fdbApi}
                    onOpenConfigure={vi.fn()}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Cluster Backups (2)')).toBeInTheDocument();
        });
        expect(screen.getByText('s3://backups/fdb')).toBeInTheDocument();
        expect(screen.getByText('fdb-main-snap-1')).toBeInTheDocument();

        // Pause continuous backup
        fireEvent.click(screen.getByRole('button', { name: /Pause/i }));
        await waitFor(() => {
            expect(fdbApi.updateBackupState).toHaveBeenCalledWith(5, 'Paused');
        });

        // Trigger on-demand snapshot
        fireEvent.click(screen.getByRole('button', { name: /Trigger Backup/i }));
        fireEvent.change(screen.getByPlaceholderText(/backup-YYYYMMDD-HHMMSS/i), {
            target: { value: 'snap-2' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Start Snapshot/i }));
        await waitFor(() => {
            expect(fdbApi.triggerBackup).toHaveBeenCalledWith(5, { name: 'snap-2' });
        });

        // Restore from completed manual snapshot
        const restoreButtons = screen.getAllByRole('button', { name: /Restore/i });
        fireEvent.click(restoreButtons[1]);
        fireEvent.click(screen.getByRole('button', { name: /Create & Restore Cluster/i }));
        await waitFor(() => {
            expect(fdbApi.restoreFromBackup).toHaveBeenCalledWith(
                5,
                expect.objectContaining({
                    backup_name: 'fdb/snap-1',
                    deploy: true,
                })
            );
            expect(mockNavigate).toHaveBeenCalledWith('/platform/foundationdb/99');
        });
    });
});
