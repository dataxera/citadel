/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import apiClient from '../../services/api';
import BackupsTab from '../doris/BackupsTab';

const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();
const mockNavigate = vi.fn();

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
    };
});

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: vi.fn(),
}));

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn().mockResolvedValue({ data: { data: [] } }),
    },
}));

const sampleSnapshot = {
    backup_id: 'bkp-20261221-020000',
    trigger_type: 'scheduled',
    status: 'completed',
    created_at: '2026-12-21T02:00:00Z',
    databases: [
        {
            database: 'sales',
            snapshot_name: 'citadel_1',
            backup_timestamp: '2026-12-21-02-00-00',
            table_count: 3,
            status: 'finished',
        },
    ],
};

function makeDorisHook(overrides = {}) {
    return {
        platforms: [
            { id: 1, name: 'doris-src', title: 'Doris Src', project_id: 1, fe_replicas: 1, be_replicas: 2 },
            { id: 2, name: 'doris-dst', title: 'Doris Dst', project_id: 1, fe_replicas: 1, be_replicas: 2 },
        ],
        listBackups: vi.fn().mockResolvedValue({
            enabled: true,
            configured: true,
            repo_name: 'citadel_bkp_doris_src',
            backup_destination: 's3://bucket/doris',
            backup_schedule: '0 2 * * *',
            backup_retention_count: 7,
            snapshots: [sampleSnapshot],
            jobs: [],
            cronjob: null,
            restore_state: null,
        }),
        getBackupDetails: vi.fn().mockResolvedValue(sampleSnapshot),
        getBackupJobLogs: vi.fn().mockResolvedValue({
            job_name: 'doris-src-bkp-manual-1',
            backup_id: 'manual-1',
            source: 'kubernetes',
            pod_name: 'doris-src-bkp-manual-1-abcde',
            pods: ['doris-src-bkp-manual-1-abcde'],
            logs: 'ERROR 1105 (HY000): java.lang.UnsupportedOperationException',
            truncated: false,
        }),
        triggerBackup: vi.fn().mockResolvedValue({ name: 'doris-src-bkp-manual' }),
        deleteBackup: vi.fn().mockResolvedValue({ backup_id: 'bkp-20261221-020000' }),
        listDatabases: vi.fn().mockResolvedValue(['sales', 'analytics']),
        restoreFromBackup: vi.fn().mockResolvedValue({ target: { id: 3, name: 'doris-rst' } }),
        resumeRestoreWorkflow: vi.fn().mockResolvedValue({}),
        ...overrides,
    };
}

describe('Doris BackupsTab', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('renders unconfigured prompt when S3 storage is not configured', () => {
        const onOpenConfigure = vi.fn();
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{ id: 1, name: 'doris-src' }}
                    isActive={true}
                    doris={makeDorisHook()}
                    onOpenConfigure={onOpenConfigure}
                />
            </MemoryRouter>
        );
        expect(screen.getByText('Native SQL Backups Not Configured')).toBeInTheDocument();
        fireEvent.click(screen.getByText('Open Configuration'));
        expect(onOpenConfigure).toHaveBeenCalledTimes(1);
    });

    it('lists snapshots and triggers manual backup with optional database selection', async () => {
        const doris = makeDorisHook();
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-src',
                        title: 'Doris Src',
                        project_id: 1,
                        enable_backup: true,
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                        backup_schedule: '0 2 * * *',
                        backup_retention_count: 7,
                    }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('bkp-20261221-020000')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByText('Trigger Backup Now'));
        await waitFor(() => {
            expect(screen.getByText('sales')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('sales'));
        fireEvent.click(screen.getByText('Start Backup'));

        await waitFor(() => {
            expect(doris.triggerBackup).toHaveBeenCalledWith(1, { databases: ['sales'] });
        });
    });

    it('supports restore modal across same_cluster, existing_cluster, and new_cluster modes', async () => {
        const doris = makeDorisHook();
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-src',
                        title: 'Doris Src',
                        project_id: 1,
                        fe_replicas: 1,
                        be_replicas: 2,
                        enable_backup: true,
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                    }}
                    isActive={true}
                    doris={doris}
                    projects={[{ id: 1, name: 'proj1', title: 'Project 1' }]}
                    s3Storages={[{ id: 10, name: 'minio', title: 'MinIO' }]}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Restore')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByText('Restore'));
        fireEvent.click(screen.getByText('Existing Cluster'));
        expect(screen.getByLabelText('Target Active Doris Cluster')).toBeInTheDocument();

        fireEvent.click(screen.getByText('New Cluster'));
        expect(screen.getByLabelText('New Cluster Name')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('New Cluster Name'), {
            target: { value: 'doris-cloned' },
        });
        fireEvent.click(screen.getByText('Start Restore'));

        await waitFor(() => {
            expect(doris.restoreFromBackup).toHaveBeenCalledWith(
                1,
                expect.objectContaining({
                    target_mode: 'new_cluster',
                    backup_id: 'bkp-20261221-020000',
                    target_name: 'doris-cloned',
                    databases: ['sales'],
                })
            );
        });
    });

    it('deletes a snapshot via confirmation modal', async () => {
        const doris = makeDorisHook();
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-src',
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                    }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Delete')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('Delete'));
        fireEvent.click(screen.getByText('Delete Snapshot'));

        await waitFor(() => {
            expect(doris.deleteBackup).toHaveBeenCalledWith(1, 'bkp-20261221-020000');
        });
    });

    it('opens scrollable backup job logs modal and displays logs from backend', async () => {
        const doris = makeDorisHook({
            listBackups: vi.fn().mockResolvedValue({
                enabled: true,
                configured: true,
                repo_name: 'citadel_bkp_doris_src',
                snapshots: [sampleSnapshot],
                jobs: [
                    {
                        name: 'doris-src-bkp-manual-1',
                        backup_id: 'manual-1',
                        trigger_type: 'manual',
                        phase: 'failed',
                        started_at: '2026-12-22T10:00:00Z',
                        completed_at: '2026-12-22T10:00:05Z',
                    },
                ],
                cronjob: null,
                restore_state: null,
            }),
        });
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-src',
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                    }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('doris-src-bkp-manual-1')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('Logs'));

        await waitFor(() => {
            expect(doris.getBackupJobLogs).toHaveBeenCalledWith(1, 'doris-src-bkp-manual-1', 2000);
            expect(screen.getByText('Kubernetes Pod')).toBeInTheDocument();
            expect(
                screen.getByText(/java\.lang\.UnsupportedOperationException/)
            ).toBeInTheDocument();
        });
    });

    it('renders snapshot error and scrollable backup logs inside snapshot details modal', async () => {
        const failedSnap = {
            ...sampleSnapshot,
            status: 'failed',
            error: 'CREATE REPOSITORY failed with UnsupportedOperationException',
            logs: '[2026-12-22T10:00:00Z] Fatal error: UnsupportedOperationException\nTraceback...',
        };
        const doris = makeDorisHook({
            listBackups: vi.fn().mockResolvedValue({
                enabled: true,
                configured: true,
                repo_name: 'citadel_bkp_doris_src',
                snapshots: [failedSnap],
                jobs: [],
                cronjob: null,
                restore_state: null,
            }),
            getBackupDetails: vi.fn().mockResolvedValue(failedSnap),
        });
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-src',
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                    }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Details')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('Details'));

        await waitFor(() => {
            expect(screen.getByText('Backup Logs')).toBeInTheDocument();
            expect(
                screen.getByText(/CREATE REPOSITORY failed with UnsupportedOperationException/)
            ).toBeInTheDocument();
            expect(screen.getByText(/Traceback\.\.\./)).toBeInTheDocument();
        });
    });

    it('renders MultiStepTaskWidget and BackgroundTaskHistoryCard for active restore even without backup config', async () => {
        const doris = makeDorisHook({
            listBackups: vi.fn().mockResolvedValue({
                enabled: false,
                configured: false,
                snapshots: [],
                jobs: [],
                cronjob: null,
                restore_state: null,
            }),
        });
        const activeRestore = {
            status: 'in_progress',
            target_mode: 'new_cluster',
            updated_at: '2026-12-22T12:00:00Z',
            context: {
                backup_id: 'bkp-20261221-020000',
                source_name: 'doris-src',
                target_name: 'doris-rst',
            },
            steps: [
                { key: 'deploy_and_wait_target', label: 'Deploy target', status: 'completed', message: 'Ready' },
                { key: 'restore_databases', label: 'Restore databases', status: 'running', message: 'Restoring sales' },
            ],
        };
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={3}
                    selectedPlatform={{ id: 3, name: 'doris-rst', restored_from_id: 1 }}
                    platformState={{ active: true, status: 'online', extra_data: { restore_state: activeRestore } }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Restoring Snapshot: bkp-20261221-020000')).toBeInTheDocument();
            expect(screen.getByText('Restore Run History')).toBeInTheDocument();
        });
        expect(document.getElementById('doris-restore-progress')).toBeInTheDocument();
        expect(document.getElementById('doris-restore-history-card')).toBeInTheDocument();
        expect(document.getElementById('doris-restore-resume-btn')).toBeInTheDocument();

        fireEvent.click(document.getElementById('doris-restore-resume-btn'));
        await waitFor(() => {
            expect(doris.resumeRestoreWorkflow).toHaveBeenCalledWith(3);
        });
    });

    it('resumes the target cluster resource_id when clicking Resume on a cross-cluster run from the source cluster', async () => {
        apiClient.get.mockResolvedValueOnce({
            data: {
                data: [
                    {
                        id: 24,
                        task_type: 'doris_restore',
                        resource_type: 'doris',
                        resource_id: 99,
                        related_resource_type: 'doris',
                        related_resource_id: 1,
                        resource_name: 'doris-rst-123',
                        operation: 'restore:new_cluster',
                        status: 'in_progress',
                        started_at: '2026-12-22T14:40:46Z',
                        steps: [
                            { key: 'deploy_and_wait_target', label: 'Deploy target', status: 'pending' },
                        ],
                        context: {
                            backup_id: 'manual-20261222-141425',
                            target_mode: 'new_cluster',
                            source_name: 'doris-edmbv07x',
                            target_name: 'doris-rst-123',
                        },
                    },
                ],
            },
        });
        const doris = makeDorisHook();
        render(
            <MemoryRouter>
                <BackupsTab
                    platformId={1}
                    selectedPlatform={{
                        id: 1,
                        name: 'doris-edmbv07x',
                        s3_storage_id: 10,
                        backup_destination: 's3://bucket/doris',
                    }}
                    isActive={true}
                    doris={doris}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Run #24 Steps')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByRole('button', { name: 'Resume' }));
        await waitFor(() => {
            expect(doris.resumeRestoreWorkflow).toHaveBeenCalledWith(99);
        });
    });
});
