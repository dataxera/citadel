// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ListingView from '../data_platforms/ListingView';
import apiClient from '../../services/api';

const mockNavigate = vi.fn();

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
        useOutletContext: () => ({
            darkMode: false,
        }),
    };
});

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        delete: vi.fn(),
    },
}));

vi.mock('../../hooks/useStatePolling', () => ({
    DEFAULT_POLL_INTERVAL_MS: 3000,
    useVisibilityPolling: vi.fn(),
}));

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: () => ({
        permissions: {},
        canCreate: true,
        canUpdate: true,
        canDelete: true,
        canExecute: true,
    }),
}));

describe('DataPlatform ListingView', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({
            data: {
                data: [
                    {
                        id: 1,
                        name: 'analytics-stack',
                        title: 'Analytics Stack',
                        project_id: 10,
                        blueprint_id: 'sql-lakehouse',
                        size_preset: 'dev',
                        services: [{ id: 1 }],
                    },
                ],
            },
        });
    });

    it('navigates to quickstart wizard when clicking New instead of opening create modal', async () => {
        render(
            <MemoryRouter>
                <ListingView
                    darkMode={false}
                    projects={[{ id: 10, name: 'analytics', title: 'Analytics' }]}
                    onSelectPlatform={vi.fn()}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Analytics Stack')).toBeInTheDocument();
        });

        const newButton = screen.getByRole('button', { name: /new data platform/i });
        fireEvent.click(newButton);

        expect(mockNavigate).toHaveBeenCalledWith('/getting-started');
        expect(screen.queryByText('Create Data Platforms')).not.toBeInTheDocument();
    });

    it('does not render a delete button on listing items even when canDelete is true', async () => {
        render(
            <MemoryRouter>
                <ListingView
                    darkMode={false}
                    projects={[{ id: 10, name: 'analytics', title: 'Analytics' }]}
                    onSelectPlatform={vi.fn()}
                />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Analytics Stack')).toBeInTheDocument();
        });

        expect(screen.queryByTitle('Edit')).not.toBeInTheDocument();
        expect(screen.queryByTitle('Delete')).not.toBeInTheDocument();
    });
});
