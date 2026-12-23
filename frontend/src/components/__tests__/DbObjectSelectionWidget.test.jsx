// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import DbObjectSelectionWidget from '../form_widgets/DbObjectSelectionWidget';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
    },
}));

describe('DbObjectSelectionWidget', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.post.mockResolvedValue({ data: { data: { status: 'syncing' } } });
    });

    it('navigates Trino catalog -> schema -> table -> column hierarchy', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url.includes('/_sync-status')) return Promise.resolve({ data: { data: { status: 'idle', last_synced_at: '2026-12-23T00:00:00Z' } } });
            if (url.includes('/children?')) return Promise.resolve({ data: { cached: false, data: null } });
            if (url.endsWith('/catalogs')) return Promise.resolve({ data: { data: ['iceberg'] } });
            if (url.endsWith('/catalogs/iceberg/schemas')) return Promise.resolve({ data: { data: ['sales'] } });
            if (url.endsWith('/catalogs/iceberg/schemas/sales/tables')) {
                return Promise.resolve({ data: { data: [{ name: 'orders', table_type: 'BASE TABLE' }] } });
            }
            if (url.endsWith('/catalogs/iceberg/schemas/sales/tables/orders/columns')) {
                return Promise.resolve({ data: { data: [{ name: 'id', type: 'bigint' }] } });
            }
            return Promise.resolve({ data: { data: [] } });
        });

        const onChange = vi.fn();
        render(
            <DbObjectSelectionWidget
                name="scope"
                sourceField="platform_id"
                sourceId={1}
                sourceOptions={[{ id: 1, name: 'trino-main', title: 'Trino Main' }]}
                value={{ mode: 'include', entries: [] }}
                widget={{
                    engine: 'trino',
                    selectable_levels: ['catalog', 'schema', 'table', 'column'],
                }}
                onChange={onChange}
                darkMode={false}
            />
        );

        await waitFor(() => expect(screen.getByText('iceberg')).toBeInTheDocument());
        fireEvent.click(screen.getByLabelText('Expand catalog iceberg'));
        await waitFor(() => expect(screen.getByText('sales')).toBeInTheDocument());
        fireEvent.click(screen.getByLabelText('Expand schema sales'));
        await waitFor(() => expect(screen.getByText('orders')).toBeInTheDocument());
        fireEvent.click(screen.getByLabelText('Select table orders'));

        await waitFor(() => expect(screen.getByText('id')).toBeInTheDocument());
        expect(onChange).toHaveBeenCalledWith('scope', {
            mode: 'include',
            entries: [
                {
                    catalog: 'iceberg',
                    schema: 'sales',
                    table: 'orders',
                    columns: [],
                },
            ],
        });
    });

    it('supports Oracle owner label override without database or catalog', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url.includes('/_sync-status')) return Promise.resolve({ data: { data: { status: 'idle', last_synced_at: '2026-12-23T00:00:00Z' } } });
            if (url.includes('/children?')) return Promise.resolve({ data: { cached: false, data: null } });
            if (url.endsWith('/schemas')) return Promise.resolve({ data: { data: ['HR'] } });
            return Promise.resolve({ data: { data: [] } });
        });

        render(
            <DbObjectSelectionWidget
                name="scope"
                sourceField="data_source_id"
                sourceId={2}
                sourceOptions={[{ id: 2, name: 'ora-prod' }]}
                value={{ mode: 'include', entries: [] }}
                widget={{
                    engine: 'oracle',
                    selectable_levels: ['schema', 'table', 'column'],
                }}
                onChange={vi.fn()}
                darkMode={false}
            />
        );

        await waitFor(() => expect(screen.getByText('HR')).toBeInTheDocument());
        expect(apiClient.get).toHaveBeenCalledWith('/data_sources/database/2/_metadata/schemas');
    });

    it('caps rendered items with Show more pagination', async () => {
        const manyDbs = Array.from({ length: 120 }, (_, i) => `db_${String(i).padStart(3, '0')}`);
        apiClient.get.mockImplementation((url) => {
            if (url.includes('/_sync-status')) return Promise.resolve({ data: { data: { status: 'idle', last_synced_at: '2026-12-23T00:00:00Z' } } });
            if (url.includes('/children?')) return Promise.resolve({ data: { cached: true, data: manyDbs.map((name) => ({ name })) } });
            return Promise.resolve({ data: { data: [] } });
        });

        render(
            <DbObjectSelectionWidget
                name="scope"
                sourceField="platform_id"
                sourceId={4}
                sourceOptions={[{ id: 4, name: 'doris-big' }]}
                value={{ mode: 'include', entries: [] }}
                widget={{
                    engine: 'doris',
                    selectable_levels: ['database', 'table'],
                    max_visible_items: 50,
                }}
                onChange={vi.fn()}
                darkMode={false}
            />
        );

        await waitFor(() => expect(screen.getByText('db_000')).toBeInTheDocument());
        expect(screen.queryByText('db_060')).not.toBeInTheDocument();
        expect(screen.getByText(/Show 50 more databases \(70 remaining\)/)).toBeInTheDocument();

        fireEvent.click(screen.getByText(/Show 50 more databases \(70 remaining\)/));
        expect(screen.getByText('db_060')).toBeInTheDocument();
    });

    it('uses debounced backend search returning flat full paths and supports per-container refresh', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url.includes('/_sync-status')) return Promise.resolve({ data: { data: { status: 'idle', last_synced_at: '2026-12-23T00:00:00Z' } } });
            if (url.includes('/children?')) {
                if (url.includes('level=database')) return Promise.resolve({ data: { cached: true, data: [{ name: 'mydb' }] } });
                return Promise.resolve({ data: { cached: true, data: [{ name: 'tbl1', table_type: 'OLAP TABLE' }] } });
            }
            if (url.includes('/search?')) {
                return Promise.resolve({
                    data: {
                        data: [
                            {
                                object_type: 'table',
                                database: 'mydb',
                                table: 'tbl1',
                                name: 'tbl1',
                                full_path: 'mydb.tbl1',
                            },
                        ],
                        has_more: false,
                        sync_status: { status: 'idle', last_synced_at: '2026-12-23T00:00:00Z' },
                    },
                });
            }
            return Promise.resolve({ data: { data: [] } });
        });

        apiClient.post.mockResolvedValue({
            data: {
                data: { synced_count: 1, scope: 'container' },
                sync_status: { status: 'idle', last_synced_at: '2026-12-23T00:05:00Z' },
            },
        });

        render(
            <DbObjectSelectionWidget
                name="scope"
                sourceField="platform_id"
                sourceId={5}
                sourceOptions={[{ id: 5, name: 'doris-5' }]}
                value={{ mode: 'include', entries: [] }}
                widget={{
                    engine: 'doris',
                    selectable_levels: ['database', 'table', 'partition'],
                }}
                onChange={vi.fn()}
                darkMode={false}
            />
        );

        await waitFor(() => expect(screen.getByText('mydb')).toBeInTheDocument());

        // Per-container refresh calls scoped _sync with sync_now=true
        fireEvent.click(screen.getByLabelText('Refresh database mydb'));
        await waitFor(() =>
            expect(apiClient.post).toHaveBeenCalledWith('/db-metadata/doris/5/_sync', {
                catalog: null,
                database: 'mydb',
                schema_name: null,
                sync_now: true,
            })
        );

        // Backend search finds mydb.tbl1 directly
        fireEvent.change(screen.getByLabelText('Filter database objects'), {
            target: { value: 'tbl1' },
        });
        await waitFor(() => expect(screen.getByText('mydb.tbl1')).toBeInTheDocument());
    });
});
