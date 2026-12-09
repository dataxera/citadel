// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import PlatformServiceView from '../PlatformServiceView';
import { useResourcePermissions } from '../../hooks/usePermissions';

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: vi.fn(),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: vi.fn(),
        showError: vi.fn(),
    }),
}));

vi.mock('../service_tabs', () => ({
    DEFAULT_SERVICE_TAB: 'overview',
    ServiceViewTabs: () => <div data-testid="service-view-tabs" />,
    ServiceDetailHeader: ({ title, status, extraActions }) => (
        <div data-testid="service-detail-header">
            <span>{title}</span>
            <span data-testid="header-status">{status}</span>
            <div data-testid="header-extra-actions">{extraActions}</div>
        </div>
    ),
    ServiceStatusBadge: ({ status }) => <span>{status}</span>,
    ServiceOverviewTab: () => null,
    ConnectionTab: () => null,
    ConfigurationTab: () => null,
    AdministrativeTab: () => null,
    VersionHistoryTab: () => null,
}));

const baseProps = {
    darkMode: false,
    selectedPlatformId: 42,
    selectedPlatform: {
        id: 42,
        name: 'pg-main',
        title: 'PostgreSQL Main',
        project_id: 1,
        image: 'postgres:16',
    },
    projects: [{ id: 1, name: 'core', title: 'Core Project' }],
    entityPath: '/platform/pgsql',
    onBack: vi.fn(),
    onRefresh: vi.fn(),
    fetchPlatforms: vi.fn(),
    renderConnectTab: () => null,
};

const renderView = (overrides = {}) =>
    render(
        <MemoryRouter>
            <PlatformServiceView {...baseProps} {...overrides} />
        </MemoryRouter>
    );

describe('PlatformServiceView sync UI', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        useResourcePermissions.mockReturnValue({
            canUpdate: true,
            canDelete: true,
            canExecute: true,
        });
    });

    it('renders out-of-sync alert box and highlighted Sync Config buttons when status is outdated', () => {
        const onToggleActive = vi.fn();
        renderView({
            platformState: { active: true, status: 'outdated', message: 'Config outdated' },
            onToggleActive,
        });

        const alert = screen.getByRole('alert');
        expect(alert).toHaveAttribute('id', 'platform-service-drift-alert');
        expect(screen.getByText('Configuration Out of Sync')).toBeInTheDocument();

        const headerSyncBtn = document.getElementById('platform-service-sync-btn');
        const alertSyncBtn = document.getElementById('alert-platform-service-sync-btn');
        expect(headerSyncBtn).toBeInTheDocument();
        expect(alertSyncBtn).toBeInTheDocument();
        expect(headerSyncBtn.className).toContain('bg-amber-500');
    });

    it('does not render out-of-sync alert box when status is online or offline', () => {
        const { rerender } = render(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{ active: true, status: 'online' }}
                    onToggleActive={vi.fn()}
                />
            </MemoryRouter>
        );

        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        const headerSyncBtn = document.getElementById('platform-service-sync-btn');
        expect(headerSyncBtn).toBeInTheDocument();
        expect(headerSyncBtn.className).toContain('dxc-btn-secondary');

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{ active: false, status: 'offline' }}
                    onToggleActive={vi.fn()}
                />
            </MemoryRouter>
        );

        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(document.getElementById('platform-service-sync-btn')).not.toBeInTheDocument();
    });

    it('invokes onToggleActive and shows Syncing... state when Sync Config is clicked', async () => {
        let resolveSync;
        const onToggleActive = vi.fn(
            () =>
                new Promise((resolve) => {
                    resolveSync = resolve;
                })
        );

        renderView({
            platformState: { active: true, status: 'outdated' },
            onToggleActive,
        });

        const alertSyncBtn = document.getElementById('alert-platform-service-sync-btn');
        fireEvent.click(alertSyncBtn);

        expect(onToggleActive).toHaveBeenCalledTimes(1);
        expect(screen.getAllByText('Syncing...').length).toBeGreaterThanOrEqual(1);
        expect(alertSyncBtn).toBeDisabled();

        resolveSync();
        await waitFor(() => {
            expect(alertSyncBtn).not.toBeDisabled();
        });
    });

    it('hides sync buttons when user lacks execute permission or service is decommissioning', () => {
        useResourcePermissions.mockReturnValue({
            canUpdate: true,
            canDelete: false,
            canExecute: false,
        });

        const { rerender } = render(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{ active: true, status: 'outdated' }}
                    onToggleActive={vi.fn()}
                />
            </MemoryRouter>
        );

        expect(screen.getByRole('alert')).toBeInTheDocument();
        expect(document.getElementById('platform-service-sync-btn')).not.toBeInTheDocument();
        expect(document.getElementById('alert-platform-service-sync-btn')).not.toBeInTheDocument();

        useResourcePermissions.mockReturnValue({
            canUpdate: true,
            canDelete: true,
            canExecute: true,
        });

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{ active: true, status: 'decommissioning' }}
                    onToggleActive={vi.fn()}
                />
            </MemoryRouter>
        );

        expect(document.getElementById('platform-service-sync-btn')).not.toBeInTheDocument();
    });
});
