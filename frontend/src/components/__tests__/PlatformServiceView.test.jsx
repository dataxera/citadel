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
    ServiceDetailHeader: ({ title, status, metaContent, extraActions }) => (
        <div data-testid="service-detail-header">
            <span>{title}</span>
            <span data-testid="header-status">{status}</span>
            {metaContent && <div data-testid="header-meta-content">{metaContent}</div>}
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

    it('does not render out-of-sync alert box or sync button when status is online or offline', () => {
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
        expect(document.getElementById('platform-service-sync-btn')).not.toBeInTheDocument();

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

    it('renders View Changes button and DriftDetailsModal when drift_details are present', () => {
        renderView({
            platformState: {
                active: true,
                status: 'outdated',
                message: 'Config outdated',
                drift_details: [
                    {
                        app_name: 'pg-main',
                        changes: [
                            {
                                path: 'targetRevision',
                                change_type: 'modified',
                                live: '1.0.0',
                                expected: '2.0.0',
                            },
                            {
                                path: 'values.auth.password',
                                change_type: 'modified',
                                live: '__REDACTED__',
                                expected: '__REDACTED__',
                            },
                        ],
                    },
                ],
            },
            onToggleActive: vi.fn(),
        });

        expect(screen.getByText(/Changed: targetRevision, values\.auth\.password/)).toBeInTheDocument();

        const viewChangesBtn = document.getElementById('platform-service-drift-details-btn');
        expect(viewChangesBtn).toBeInTheDocument();
        fireEvent.click(viewChangesBtn);

        const modal = document.getElementById('drift-details-modal');
        expect(modal).toBeInTheDocument();
        expect(screen.getByText('pg-main')).toBeInTheDocument();
        expect(screen.getByText('targetRevision')).toBeInTheDocument();
        expect(screen.getByText('1.0.0')).toBeInTheDocument();
        expect(screen.getByText('2.0.0')).toBeInTheDocument();
        expect(screen.getAllByText('••••••••').length).toBe(2);
    });
});

describe('PlatformServiceView ArgoCD action', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        useResourcePermissions.mockReturnValue({
            canUpdate: true,
            canDelete: true,
            canExecute: true,
        });
    });

    it('renders Open in ArgoCD link in Actions menu when argocd_url is present and service is active', () => {
        renderView({
            platformState: {
                active: true,
                status: 'online',
                argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
            },
            availableActions: ['restart_service'],
        });

        const actionsBtn = document.getElementById('platform-service-actions-btn');
        expect(actionsBtn).toBeInTheDocument();
        fireEvent.click(actionsBtn);

        const argoLink = document.getElementById('platform-service-argocd-link');
        expect(argoLink).toBeInTheDocument();
        expect(argoLink).toHaveAttribute(
            'href',
            'https://argocd.example.com/applications/argocd/pg-main'
        );
        expect(argoLink).toHaveAttribute('target', '_blank');
        expect(argoLink).toHaveAttribute('rel', 'noopener noreferrer');
        expect(screen.getByText('Open in ArgoCD')).toBeInTheDocument();
        expect(screen.getByText('Restart Service')).toBeInTheDocument();
    });

    it('renders Actions menu with only Open in ArgoCD when user lacks execute permission', () => {
        useResourcePermissions.mockReturnValue({
            canUpdate: false,
            canDelete: false,
            canExecute: false,
        });

        renderView({
            platformState: {
                active: true,
                status: 'online',
                argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
            },
            availableActions: ['restart_service'],
        });

        const actionsBtn = document.getElementById('platform-service-actions-btn');
        expect(actionsBtn).toBeInTheDocument();
        fireEvent.click(actionsBtn);

        expect(document.getElementById('platform-service-argocd-link')).toBeInTheDocument();
        expect(screen.queryByText('Restart Service')).not.toBeInTheDocument();
    });

    it('hides Open in ArgoCD link when argocd_url is missing or service is inactive/decommissioning', () => {
        const { rerender } = render(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{ active: true, status: 'online' }}
                    availableActions={[]}
                />
            </MemoryRouter>
        );
        expect(document.getElementById('platform-service-actions-btn')).not.toBeInTheDocument();

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{
                        active: false,
                        status: 'offline',
                        argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
                    }}
                    availableActions={['restart_service']}
                />
            </MemoryRouter>
        );
        expect(document.getElementById('platform-service-actions-btn')).not.toBeInTheDocument();

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{
                        active: true,
                        status: 'decommissioning',
                        argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
                    }}
                    availableActions={['restart_service']}
                />
            </MemoryRouter>
        );
        expect(document.getElementById('platform-service-actions-btn')).not.toBeInTheDocument();
    });

    it('renders Open in ArgoCD link in Service Status Details modal when argocd_url is present and service is active', () => {
        renderView({
            platformState: {
                active: true,
                status: 'online',
                message: 'Phase: Cluster in healthy state, Instances: 1/1',
                argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
            },
        });

        const statusBtn = document.getElementById('platform-service-status-details-btn');
        expect(statusBtn).toBeInTheDocument();
        fireEvent.click(statusBtn);

        expect(screen.getByText('Service Status Details')).toBeInTheDocument();
        const modalArgoLink = document.getElementById('platform-service-status-argocd-link');
        expect(modalArgoLink).toBeInTheDocument();
        expect(modalArgoLink).toHaveAttribute(
            'href',
            'https://argocd.example.com/applications/argocd/pg-main'
        );
        expect(modalArgoLink).toHaveAttribute('target', '_blank');
        expect(modalArgoLink).toHaveAttribute('rel', 'noopener noreferrer');
    });

    it('hides Open in ArgoCD link in Service Status Details modal when argocd_url is missing or service is inactive/decommissioning', () => {
        const { rerender } = render(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{
                        active: true,
                        status: 'online',
                        message: 'Healthy',
                    }}
                />
            </MemoryRouter>
        );

        fireEvent.click(document.getElementById('platform-service-status-details-btn'));
        expect(screen.getByText('Service Status Details')).toBeInTheDocument();
        expect(document.getElementById('platform-service-status-argocd-link')).not.toBeInTheDocument();

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{
                        active: false,
                        status: 'offline',
                        message: 'Stopped',
                        argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
                    }}
                />
            </MemoryRouter>
        );
        expect(document.getElementById('platform-service-status-argocd-link')).not.toBeInTheDocument();

        rerender(
            <MemoryRouter>
                <PlatformServiceView
                    {...baseProps}
                    platformState={{
                        active: true,
                        status: 'decommissioning',
                        message: 'Removing',
                        argocd_url: 'https://argocd.example.com/applications/argocd/pg-main',
                    }}
                />
            </MemoryRouter>
        );
        expect(document.getElementById('platform-service-status-argocd-link')).not.toBeInTheDocument();
    });
});
