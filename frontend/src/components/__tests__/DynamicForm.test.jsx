// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import DynamicForm from '../DynamicForm';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
        put: vi.fn(),
    },
}));

const buildPgSqlSchema = () => ({
    jsonschema: {
        properties: {
            id: { type: 'integer', title: 'Id' },
            project_id: { type: 'integer', title: 'Project Id' },
            name: { type: 'string', title: 'Name' },
            title: { type: 'string', title: 'Title' },
            storage_size: { type: 'string', title: 'Storage Size', default: '1Gi' },
            cpu_request: { type: 'number', title: 'Cpu Request', default: 0.5 },
            enable_backup: { type: 'boolean', title: 'Enable Backup', default: false },
            pgbouncer_pool_size: { type: 'integer', title: 'PgBouncer Pool Size', default: 50 },
            unassigned_note: { type: 'string', title: 'Unassigned Note' },
        },
    },
    widgets: {
        project_id: { order: 0, column_span: 1, type: 'text', label: 'Project' },
        name: { order: 1, column_span: 1, type: 'text' },
        title: { order: 2, column_span: 2, type: 'text' },
        cpu_request: { order: 11, type: 'range', min: 0.5, max: 16, step: 0.5, fieldset: 'resources' },
        storage_size: { order: 15, fieldset: 'storage' },
        enable_backup: { order: 16, type: 'boolean', fieldset: 'backup' },
        pgbouncer_pool_size: { order: 26, type: 'number', fieldset: 'networking' },
        unassigned_note: { order: 99, type: 'text' },
    },
    immutable_fields: ['name', 'project_id', 'storage_size'],
    internal_fields: ['id'],
    fieldsets: [
        {
            id: 'general',
            label: 'General',
            description: 'Cluster identity and project assignment.',
            order: 0,
            fields: ['project_id', 'name', 'title'],
        },
        {
            id: 'resources',
            label: 'Resources & Scaling',
            description: 'CPU and scaling settings.',
            order: 1,
            fields: ['cpu_request'],
        },
        {
            id: 'storage',
            label: 'Storage',
            order: 2,
            fields: ['storage_size'],
        },
        {
            id: 'backup',
            label: 'Backup',
            order: 3,
            fields: ['enable_backup'],
        },
        {
            id: 'networking',
            label: 'Networking & Pooling',
            order: 4,
            fields: ['pgbouncer_pool_size'],
        },
    ],
});

describe('DynamicForm fieldsets & tabs', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('renders flat grid when fieldsets are empty', async () => {
        const flatSchema = buildPgSqlSchema();
        flatSchema.fieldsets = [];
        apiClient.get.mockResolvedValueOnce({ data: { data: flatSchema } });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" />);

        await waitFor(() => {
            expect(screen.getByText('Title')).toBeInTheDocument();
        });

        expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
        expect(screen.getByText('Storage Size')).toBeInTheDocument();
    });

    it('renders tabbed fieldsets, switches tabs, and preserves input state', async () => {
        apiClient.get.mockResolvedValueOnce({ data: { data: buildPgSqlSchema() } });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" />);

        await waitFor(() => {
            expect(screen.getByRole('tablist')).toBeInTheDocument();
        });

        const generalTab = screen.getByRole('tab', { name: /General/i });
        const storageTab = screen.getByRole('tab', { name: /Storage/i });
        const resourcesTab = screen.getByRole('tab', { name: /Resources & Scaling/i });

        expect(generalTab).toHaveAttribute('aria-selected', 'true');
        expect(storageTab).toHaveAttribute('aria-selected', 'false');

        // Unassigned field falls back to General
        expect(screen.getByText('Unassigned Note')).toBeVisible();
        // Storage panel is hidden initially
        expect(screen.getByText('Storage Size').closest('[role="tabpanel"]')).toHaveClass('hidden');

        // Edit Title in General tab
        const titleInput = screen.getByPlaceholderText('Enter title...');
        fireEvent.change(titleInput, { target: { value: 'Primary Analytics DB' } });
        expect(titleInput).toHaveValue('Primary Analytics DB');

        // Switch to Storage tab
        fireEvent.click(storageTab);
        expect(storageTab).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByText('Storage Size').closest('[role="tabpanel"]')).not.toHaveClass('hidden');
        expect(screen.getByText('Title').closest('[role="tabpanel"]')).toHaveClass('hidden');

        // Switch to Resources & Scaling tab and verify description
        fireEvent.click(resourcesTab);
        expect(resourcesTab).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByText('CPU and scaling settings.')).toBeVisible();

        // Switch back to General and verify value was preserved
        fireEvent.click(generalTab);
        expect(screen.getByPlaceholderText('Enter title...')).toHaveValue('Primary Analytics DB');
    });

    it('shows error badges and switches to the first tab with a validation error on submit', async () => {
        apiClient.get.mockResolvedValueOnce({ data: { data: buildPgSqlSchema() } });
        apiClient.post.mockRejectedValueOnce({
            response: {
                status: 422,
                data: {
                    detail: [
                        {
                            loc: ['body', 'cpu_request'],
                            msg: 'CPU request cannot be greater than CPU limit',
                            type: 'value_error',
                        },
                    ],
                },
            },
        });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" />);

        await waitFor(() => {
            expect(screen.getByRole('tablist')).toBeInTheDocument();
        });

        // Start on General tab and submit
        fireEvent.click(screen.getByRole('button', { name: /CREATE RESOURCE/i }));

        await waitFor(() => {
            expect(screen.getByText('CPU request cannot be greater than CPU limit')).toBeInTheDocument();
        });

        // Automatically switched to Resources & Scaling tab
        const resourcesTab = screen.getByRole('tab', { name: /Resources & Scaling/i });
        expect(resourcesTab).toHaveAttribute('aria-selected', 'true');
        expect(resourcesTab).toHaveTextContent('1');
    });

    it('renders stacked fieldset sections when fieldsetLayout="sections"', async () => {
        apiClient.get.mockResolvedValueOnce({ data: { data: buildPgSqlSchema() } });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" fieldsetLayout="sections" />);

        await waitFor(() => {
            expect(screen.getByText('General')).toBeInTheDocument();
        });

        expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
        expect(screen.getByText('Resources & Scaling')).toBeInTheDocument();
        expect(screen.getByText('Storage')).toBeInTheDocument();
        expect(screen.getByText('Backup')).toBeInTheDocument();
        expect(screen.getByText('Networking & Pooling')).toBeInTheDocument();
    });

    it('renders extra actions below the primary submit and cancel buttons', async () => {
        apiClient.get.mockResolvedValueOnce({ data: { data: buildPgSqlSchema() } });

        render(
            <DynamicForm
                entityPath="/platform/pgsql"
                mode="create"
                onCancel={vi.fn()}
                renderExtraActions={() => <button type="button">TEST CONNECTION</button>}
            />,
        );

        await waitFor(() => {
            expect(screen.getByRole('button', { name: /Create Resource/i })).toBeInTheDocument();
        });

        const createBtn = screen.getByRole('button', { name: /Create Resource/i });
        const cancelBtn = screen.getByRole('button', { name: /Cancel/i });
        const testBtn = screen.getByRole('button', { name: /TEST CONNECTION/i });

        // Primary row contains Create and Cancel, while extra actions are in a separate container below
        expect(createBtn.parentElement).toBe(cancelBtn.parentElement);
        expect(testBtn.closest('.dxc-form-extra-actions')).toBeInTheDocument();
        expect(
            createBtn.compareDocumentPosition(testBtn) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy();
        expect(
            cancelBtn.compareDocumentPosition(testBtn) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy();
    });
});

describe('DynamicForm composite s3-location widget', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    const buildCompositeBackupSchema = () => ({
        jsonschema: {
            properties: {
                id: { type: 'integer', title: 'Id' },
                project_id: { type: 'integer', title: 'Project Id' },
                name: { type: 'string', title: 'Name' },
                enable_backup: { type: 'boolean', title: 'Enable Backup', default: false },
                s3_storage_id: { type: 'integer', title: 'S3 Storage Id' },
                backup_destination: { type: 'string', title: 'Backup Destination' },
            },
        },
        widgets: {
            project_id: { order: 0, column_span: 1, type: 'text', label: 'Project' },
            name: { order: 1, column_span: 1, type: 'text' },
            enable_backup: { order: 16, type: 'boolean', fieldset: 'backup' },
            backup_destination: {
                order: 18,
                label: 'Backup S3 Location',
                type: 's3-location',
                fieldset: 'backup',
                column_span: 2,
                storage_field: 's3_storage_id',
                merged_fields: ['s3_storage_id'],
            },
            s3_storage_id: {
                order: 20,
                type: 'relationship',
                endpoint: '/api/v1/s3_storages',
                field: 'id',
                label: 'S3 Storage',
                fieldset: 'backup',
            },
        },
        immutable_fields: ['name'],
        internal_fields: ['id'],
        fieldsets: [
            { id: 'general', label: 'General', order: 0, fields: ['project_id', 'name'] },
            {
                id: 'backup',
                label: 'Backup',
                order: 1,
                fields: ['enable_backup', 'backup_destination', 's3_storage_id'],
            },
        ],
    });

    it('merges s3_storage_id into Backup S3 Location and submits both fields', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/platform/pgsql/_create-form') {
                return Promise.resolve({ data: { data: buildCompositeBackupSchema() } });
            }
            if (url === '/s3_storages') {
                return Promise.resolve({
                    data: {
                        data: [
                            { id: 7, name: 'minio-primary', title: 'MinIO Primary' },
                        ],
                    },
                });
            }
            if (url === '/s3_storages/7/_fs?action=ls') {
                return Promise.resolve({
                    data: {
                        items: [{ name: 'pg-backups' }, { name: 'other-bucket' }],
                    },
                });
            }
            return Promise.resolve({ data: { items: [] } });
        });
        apiClient.post.mockResolvedValueOnce({ data: { data: { id: 1 } } });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" />);

        await waitFor(() => {
            expect(screen.getByRole('tab', { name: /Backup/i })).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('tab', { name: /Backup/i }));

        // Standalone S3 Storage label should not be rendered as a separate DynamicForm field;
        // instead the composite Backup S3 Location widget renders S3 Storage, Bucket, and Backup Path.
        expect(screen.getByText('Backup S3 Location')).toBeInTheDocument();
        expect(screen.getAllByText('S3 Storage')).toHaveLength(1);

        // Select S3 storage
        const storageInput = document.getElementById('s3-location-storage-backup_destination');
        fireEvent.keyDown(storageInput, { key: 'ArrowDown' });
        await waitFor(() => {
            expect(screen.getByText('MinIO Primary')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('MinIO Primary'));

        // Buckets are fetched for storage 7
        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/s3_storages/7/_fs?action=ls');
        });

        // Select bucket
        const bucketInput = document.getElementById('s3-location-bucket-backup_destination');
        fireEvent.keyDown(bucketInput, { key: 'ArrowDown' });
        await waitFor(() => {
            expect(screen.getByText('pg-backups')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByText('pg-backups'));

        // Key in path
        const pathInput = document.getElementById('s3-location-path-backup_destination');
        fireEvent.change(pathInput, { target: { value: 'prod/cluster-1' } });

        expect(screen.getByText('s3://pg-backups/prod/cluster-1')).toBeInTheDocument();

        // Submit form and verify both s3_storage_id and backup_destination are sent
        fireEvent.click(screen.getByRole('button', { name: /Create Resource/i }));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/platform/pgsql',
                expect.objectContaining({
                    s3_storage_id: 7,
                    backup_destination: 's3://pg-backups/prod/cluster-1',
                })
            );
        });
    });

    it('displays validation error on merged s3_storage_id field and switches to Backup tab', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/platform/pgsql/_create-form') {
                return Promise.resolve({ data: { data: buildCompositeBackupSchema() } });
            }
            if (url === '/s3_storages') {
                return Promise.resolve({ data: { data: [] } });
            }
            return Promise.resolve({ data: {} });
        });
        apiClient.post.mockRejectedValueOnce({
            response: {
                status: 422,
                data: {
                    detail: [
                        {
                            loc: ['body', 's3_storage_id'],
                            msg: 'S3 storage is required when backup is enabled',
                            type: 'value_error',
                        },
                    ],
                },
            },
        });

        render(<DynamicForm entityPath="/platform/pgsql" mode="create" />);

        await waitFor(() => {
            expect(screen.getByRole('tab', { name: /General/i })).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Create Resource/i }));

        await waitFor(() => {
            expect(screen.getByText('S3 storage is required when backup is enabled')).toBeInTheDocument();
        });

        const backupTab = screen.getByRole('tab', { name: /Backup/i });
        expect(backupTab).toHaveAttribute('aria-selected', 'true');
        expect(backupTab).toHaveTextContent('1');
    });

    it('uses custom URI scheme (s3a) when configured on s3-location widget', async () => {
        const hmsSchema = {
            jsonschema: {
                properties: {
                    id: { type: 'integer', title: 'Id' },
                    s3_storage_id: { type: 'integer', title: 'S3 Storage Id' },
                    warehouse_dir: { type: 'string', title: 'Warehouse Dir', default: 's3a://metastore/warehouse/' },
                },
            },
            widgets: {
                warehouse_dir: {
                    order: 40,
                    label: 'Warehouse Directory',
                    type: 's3-location',
                    scheme: 's3a',
                    column_span: 2,
                    storage_field: 's3_storage_id',
                    merged_fields: ['s3_storage_id'],
                },
                s3_storage_id: {
                    order: 21,
                    type: 'relationship',
                    endpoint: '/api/v1/s3_storages',
                    field: 'id',
                    label: 'S3 Storage',
                },
            },
            immutable_fields: [],
            internal_fields: ['id'],
            fieldsets: [],
        };

        apiClient.get.mockImplementation((url) => {
            if (url === '/platform/hive_metastore/_create-form') {
                return Promise.resolve({ data: { data: hmsSchema } });
            }
            if (url === '/s3_storages') {
                return Promise.resolve({
                    data: { data: [{ id: 3, name: 'hms-s3', title: 'HMS S3' }] },
                });
            }
            if (url === '/s3_storages/3/_fs?action=ls') {
                return Promise.resolve({
                    data: { items: [{ name: 'lakehouse' }] },
                });
            }
            return Promise.resolve({ data: { items: [] } });
        });
        apiClient.post.mockResolvedValueOnce({ data: { data: { id: 10 } } });

        render(<DynamicForm entityPath="/platform/hive_metastore" mode="create" />);

        await waitFor(() => {
            expect(screen.getByText('Warehouse Directory')).toBeInTheDocument();
        });

        const storageInput = document.getElementById('s3-location-storage-warehouse_dir');
        fireEvent.keyDown(storageInput, { key: 'ArrowDown' });
        await waitFor(() => expect(screen.getByText('HMS S3')).toBeInTheDocument());
        fireEvent.click(screen.getByText('HMS S3'));

        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/s3_storages/3/_fs?action=ls');
        });

        const bucketInput = document.getElementById('s3-location-bucket-warehouse_dir');
        fireEvent.keyDown(bucketInput, { key: 'ArrowDown' });
        await waitFor(() => expect(screen.getByText('lakehouse')).toBeInTheDocument());
        fireEvent.click(screen.getByText('lakehouse'));

        const pathInput = document.getElementById('s3-location-path-warehouse_dir');
        fireEvent.change(pathInput, { target: { value: 'warehouse/iceberg' } });

        expect(screen.getByText('s3a://lakehouse/warehouse/iceberg')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: /Create Resource/i }));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/platform/hive_metastore',
                expect.objectContaining({
                    s3_storage_id: 3,
                    warehouse_dir: 's3a://lakehouse/warehouse/iceberg',
                })
            );
        });
    });
});
