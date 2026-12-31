// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SystemUpdatesPage from '../system_updates/SystemUpdatesPage';
import { systemUpdateApi } from '../../services/systemUpdate';

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useOutletContext: () => ({ darkMode: true }),
    };
});

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { id: 1, username: 'admin', is_superadmin: true },
    }),
}));

vi.mock('../../services/systemUpdate', () => ({
    systemUpdateApi: {
        getStatus: vi.fn(),
        checkNow: vi.fn(),
        triggerUpgrade: vi.fn(),
        getJobLogs: vi.fn(),
        getChangelog: vi.fn(),
    },
}));

const BASE_STATUS = {
    current_version: '0.4.0',
    chart_version: '0.4.0',
    deployment_mode: 'helm',
    helm_release_name: 'citadel',
    helm_namespace: 'citadel',
    chart_oci: 'oci://ghcr.io/dataxera/citadel/charts/citadel',
    check_status: 'ok',
    update_available: false,
    latest_release: null,
    available_releases: [],
    checked_at: '2026-12-18T07:00:00Z',
    error: null,
    config: {
        update_check_enabled: true,
        auto_update_enabled: false,
    },
    recent_upgrades: [],
};

describe('SystemUpdatesPage retry & manual command', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        systemUpdateApi.getChangelog.mockResolvedValue({
            version: '0.4.0',
            source: 'changelog_md',
            title: 'v0.4.0',
            body: '### Fixed\n- Stability improvements.',
            release_date: '2026-12-18',
            html_url: 'https://github.com/dataxera/citadel/blob/v0.4.0/CHANGELOG.md',
            status: 'ok',
            error: null,
        });
    });

    it('shows Retry button and manual command only for the latest failed upgrade', async () => {
        systemUpdateApi.getStatus.mockResolvedValue({
            ...BASE_STATUS,
            recent_upgrades: [
                {
                    id: 2,
                    from_version: '0.3.9',
                    target_version: '0.4.0',
                    status: 'failed',
                    job_name: 'citadel-upgrade-0-4-0-2',
                    triggered_by: 'manual:admin',
                    started_at: '2026-12-18T07:30:00Z',
                },
                {
                    id: 1,
                    from_version: '0.3.8',
                    target_version: '0.3.9',
                    status: 'failed',
                    job_name: 'citadel-upgrade-0-3-9-1',
                    triggered_by: 'manual:admin',
                    started_at: '2026-12-10T07:30:00Z',
                },
            ],
        });
        systemUpdateApi.triggerUpgrade.mockResolvedValue({
            id: 3,
            target_version: '0.4.0',
            job_name: 'citadel-upgrade-0-4-0-3',
            status: 'running',
        });

        render(
            <MemoryRouter>
                <SystemUpdatesPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Upgrade History')).toBeInTheDocument();
        });

        // Only one Retry button and only one manual command (for 0.4.0, not 0.3.9)
        const retryButtons = screen.getAllByRole('button', { name: /retry/i });
        expect(retryButtons).toHaveLength(1);
        expect(screen.getByText('Manual upgrade command for v0.4.0:')).toBeInTheDocument();
        expect(screen.queryByText('Manual upgrade command for v0.3.9:')).not.toBeInTheDocument();
        expect(
            screen.getByText(
                'helm upgrade citadel oci://ghcr.io/dataxera/citadel/charts/citadel --namespace citadel --version 0.4.0 --reuse-values --set image.tag=0.4.0 --wait'
            )
        ).toBeInTheDocument();

        // Clicking Retry opens confirmation modal and triggers upgrade for 0.4.0
        fireEvent.click(retryButtons[0]);
        const confirmInput = screen.getByPlaceholderText('Type resource name...');
        fireEvent.change(confirmInput, { target: { value: '0.4.0' } });
        fireEvent.click(screen.getByRole('button', { name: 'UPGRADE' }));

        await waitFor(() => {
            expect(systemUpdateApi.triggerUpgrade).toHaveBeenCalledWith('0.4.0');
        });
    });

    it('does not show Retry button or manual command when latest upgrade succeeded even if an older one failed', async () => {
        systemUpdateApi.getStatus.mockResolvedValue({
            ...BASE_STATUS,
            recent_upgrades: [
                {
                    id: 2,
                    from_version: '0.3.9',
                    target_version: '0.4.0',
                    status: 'succeeded',
                    job_name: 'citadel-upgrade-0-4-0-2',
                    triggered_by: 'manual:admin',
                    started_at: '2026-12-18T07:30:00Z',
                },
                {
                    id: 1,
                    from_version: '0.3.8',
                    target_version: '0.3.9',
                    status: 'failed',
                    job_name: 'citadel-upgrade-0-3-9-1',
                    triggered_by: 'manual:admin',
                    started_at: '2026-12-10T07:30:00Z',
                },
            ],
        });

        render(
            <MemoryRouter>
                <SystemUpdatesPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Upgrade History')).toBeInTheDocument();
        });

        expect(screen.queryByRole('button', { name: /retry/i })).not.toBeInTheDocument();
        expect(screen.queryByText(/Manual upgrade command for/)).not.toBeInTheDocument();
        await waitFor(() => {
            expect(screen.getByText('Current Version Changelog (v0.4.0)')).toBeInTheDocument();
        });
        expect(screen.getByText('Stability improvements.')).toBeInTheDocument();
    });

    it('fetches and displays changelog for the selected upgrade version', async () => {
        systemUpdateApi.getStatus.mockResolvedValue({
            ...BASE_STATUS,
            update_available: true,
            latest_release: { version: '0.5.0', tag_name: '0.5.0', channel: 'stable' },
            available_releases: [
                { version: '0.5.0', tag_name: '0.5.0', channel: 'stable' },
                { version: '0.4.1', tag_name: '0.4.1', channel: 'stable' },
            ],
        });
        systemUpdateApi.getChangelog.mockImplementation(async (version) => {
            if (version === '0.5.0') {
                return {
                    version: '0.5.0',
                    source: 'github_release',
                    title: 'v0.5.0',
                    body: '### Added\n- **Global Backup Service** for PostgreSQL and Doris.',
                    release_date: '2026-12-23',
                    html_url: 'https://github.com/dataxera/citadel/releases/tag/v0.5.0',
                    status: 'ok',
                    error: null,
                };
            }
            return {
                version: '0.4.1',
                source: 'changelog_md',
                title: 'v0.4.1',
                body: '### Fixed\n- Minor bug fix in `scheduler`.',
                release_date: '2026-12-19',
                html_url: 'https://github.com/dataxera/citadel/blob/v0.4.1/CHANGELOG.md',
                status: 'ok',
                error: null,
            };
        });

        render(
            <MemoryRouter>
                <SystemUpdatesPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Changelog for v0.5.0')).toBeInTheDocument();
            expect(screen.getByText('Global Backup Service')).toBeInTheDocument();
        });
        expect(systemUpdateApi.getChangelog).toHaveBeenCalledWith('0.5.0');
        expect(screen.getByText('2026-12-23')).toBeInTheDocument();

        const selector = screen.getByLabelText('Select upgrade version');
        fireEvent.change(selector, { target: { value: '0.4.1' } });

        await waitFor(() => {
            expect(screen.getByText('Changelog for v0.4.1')).toBeInTheDocument();
            expect(screen.getByText(/Minor bug fix/)).toBeInTheDocument();
        });
        expect(systemUpdateApi.getChangelog).toHaveBeenCalledWith('0.4.1');
        expect(screen.getByText('scheduler')).toBeInTheDocument();
    });
});
