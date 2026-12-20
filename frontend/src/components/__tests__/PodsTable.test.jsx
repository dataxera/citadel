// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import PodsTable from '../PodsTable';

const samplePods = [
    {
        name: 'api-0',
        namespace: 'apps',
        phase: 'Running',
        status_reason: 'Running',
        ready: '1/1',
        restarts: 0,
        node_name: 'worker-1',
        pod_ip: '10.0.0.10',
        created_at: '2026-12-01T12:00:00Z',
        containers: ['api', 'metrics'],
        init_containers: [],
    },
    {
        name: 'pg-0',
        namespace: 'data-core',
        phase: 'Pending',
        status_reason: 'ContainerCreating',
        ready: '0/1',
        restarts: 2,
        node_name: 'worker-2',
        pod_ip: '10.0.0.11',
        created_at: '2026-12-01T12:00:00Z',
        containers: ['postgres'],
        init_containers: ['bootstrap'],
    },
];

describe('PodsTable', () => {
    it('hides namespace column and filter by default for platform service views', () => {
        render(<PodsTable pods={samplePods} emptyMessage="No pods found for this service." />);

        expect(screen.getByText('Pods (2)')).toBeInTheDocument();
        expect(screen.queryByRole('columnheader', { name: 'Namespace' })).not.toBeInTheDocument();
        expect(screen.queryByLabelText('Filter pods by namespace')).not.toBeInTheDocument();
        expect(screen.getByText('api-0')).toBeInTheDocument();
        expect(screen.getByText('Pending (ContainerCreating)')).toBeInTheDocument();
    });

    it('shows namespace column and filters pods by namespace when enabled', () => {
        const onNamespaceChange = vi.fn();
        render(
            <PodsTable
                pods={samplePods}
                namespaces={['apps', 'data-core', 'kube-system']}
                showNamespace
                onNamespaceChange={onNamespaceChange}
            />
        );

        expect(screen.getByRole('columnheader', { name: 'Namespace' })).toBeInTheDocument();
        const select = screen.getByLabelText('Filter pods by namespace');
        expect(select).toBeInTheDocument();
        expect(screen.getByRole('option', { name: 'kube-system' })).toBeInTheDocument();

        fireEvent.change(select, { target: { value: 'data-core' } });
        expect(onNamespaceChange).toHaveBeenCalledWith('data-core');
        expect(screen.getByText('Pods (1)')).toBeInTheDocument();
        expect(screen.getByText('pg-0')).toBeInTheDocument();
        expect(screen.queryByText('api-0')).not.toBeInTheDocument();
    });

    it('renders empty message when no pods match', () => {
        render(<PodsTable pods={[]} emptyMessage="No pods found in this cluster." />);
        expect(screen.getByText('Pods (0)')).toBeInTheDocument();
        expect(screen.getByText('No pods found in this cluster.')).toBeInTheDocument();
        expect(document.getElementById('pods-table-pagination-bar')).not.toBeInTheDocument();
    });

    it('paginates pods with default page size 10 and supports 10/20/50/100', () => {
        const manyPods = Array.from({ length: 25 }, (_, i) => ({
            name: `pod-${String(i).padStart(2, '0')}`,
            namespace: i < 15 ? 'ns-a' : 'ns-b',
            phase: 'Running',
            status_reason: 'Running',
            ready: '1/1',
            restarts: 0,
            node_name: 'worker-1',
            pod_ip: `10.0.0.${i + 1}`,
            created_at: '2026-12-01T12:00:00Z',
        }));

        render(<PodsTable pods={manyPods} showNamespace />);

        expect(screen.getByText('Page 1 / 3')).toBeInTheDocument();
        expect(screen.getByText('pod-00')).toBeInTheDocument();
        expect(screen.getByText('pod-09')).toBeInTheDocument();
        expect(screen.queryByText('pod-10')).not.toBeInTheDocument();

        const pageSizeSelect = screen.getByLabelText('Rows per page:');
        expect(pageSizeSelect.value).toBe('10');
        expect(Array.from(pageSizeSelect.options).map((o) => o.value)).toEqual(['10', '20', '50', '100']);

        fireEvent.click(screen.getByRole('button', { name: /Next/i }));
        expect(screen.getByText('Page 2 / 3')).toBeInTheDocument();
        expect(screen.getByText('pod-10')).toBeInTheDocument();
        expect(screen.queryByText('pod-00')).not.toBeInTheDocument();

        fireEvent.change(pageSizeSelect, { target: { value: '20' } });
        expect(screen.getByText('Page 1 / 2')).toBeInTheDocument();
        expect(screen.getByText('pod-00')).toBeInTheDocument();
        expect(screen.getByText('pod-19')).toBeInTheDocument();
        expect(screen.queryByText('pod-20')).not.toBeInTheDocument();

        fireEvent.change(pageSizeSelect, { target: { value: '50' } });
        expect(screen.getByText('Page 1 / 1')).toBeInTheDocument();
        expect(screen.getByText('pod-24')).toBeInTheDocument();
    });

    it('renders actions menu and triggers terminal, logs, and delete flows', async () => {
        const onOpenTerminal = vi.fn();
        const onViewLogs = vi.fn();
        const onDeletePod = vi.fn().mockResolvedValue(undefined);

        render(
            <PodsTable
                pods={samplePods}
                showNamespace
                onOpenTerminal={onOpenTerminal}
                onViewLogs={onViewLogs}
                onDeletePod={onDeletePod}
            />
        );

        expect(screen.getByRole('columnheader', { name: 'Actions' })).toBeInTheDocument();

        // Open Terminal flow
        fireEvent.click(screen.getByRole('button', { name: 'Actions for pod apps/api-0' }));
        fireEvent.click(screen.getByRole('menuitem', { name: 'Open Terminal' }));
        fireEvent.click(screen.getByRole('radio', { name: /metrics/i }));
        fireEvent.click(screen.getByRole('button', { name: 'Open Terminal' }));
        expect(onOpenTerminal).toHaveBeenCalledWith(samplePods[0], 'metrics', 'auto');

        // Logs flow
        fireEvent.click(screen.getByRole('button', { name: 'Actions for pod data-core/pg-0' }));
        fireEvent.click(screen.getByRole('menuitem', { name: 'Logs' }));
        fireEvent.click(screen.getByRole('button', { name: 'View Logs' }));
        expect(onViewLogs).toHaveBeenCalledWith(samplePods[1], 'postgres');

        // Delete Pod flow
        fireEvent.click(screen.getByRole('button', { name: 'Actions for pod apps/api-0' }));
        fireEvent.click(screen.getByRole('menuitem', { name: 'Delete Pod' }));
        const input = screen.getByPlaceholderText('Type resource name...');
        fireEvent.change(input, { target: { value: 'api-0' } });
        fireEvent.click(screen.getByRole('button', { name: 'DELETE POD' }));
        expect(onDeletePod).toHaveBeenCalledWith(samplePods[0]);
    });
});
