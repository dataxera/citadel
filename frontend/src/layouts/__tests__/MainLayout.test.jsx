// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import MainLayout from '../MainLayout';

vi.mock('../../hooks/useResources', () => ({
    useProjects: () => ({
        projects: [],
        fetchProjects: vi.fn(),
    }),
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { username: 'admin', is_superadmin: true },
        brandName: 'Citadel',
        brandLogo: null,
        brandBgColor: null,
    }),
}));

vi.mock('../../components/Sidebar', () => ({
    default: () => <aside data-testid="mock-sidebar" />,
}));

vi.mock('../../components/Header', () => ({
    default: () => <header data-testid="mock-header" />,
}));

vi.mock('../../components/GuidedTourModal', () => ({
    default: () => null,
}));

vi.mock('../../components/CommandPalette', () => ({
    default: () => null,
}));

describe('MainLayout', () => {
    beforeEach(() => {
        Object.defineProperty(window, 'matchMedia', {
            writable: true,
            value: vi.fn().mockImplementation((query) => ({
                matches: false,
                media: query,
                addEventListener: vi.fn(),
                removeEventListener: vi.fn(),
            })),
        });
    });

    it('renders main outlet content without the obsolete status footer', () => {
        const { container } = render(
            <MemoryRouter initialEntries={['/']}>
                <Routes>
                    <Route element={<MainLayout />}>
                        <Route path="/" element={<div>Dashboard Content</div>} />
                    </Route>
                </Routes>
            </MemoryRouter>
        );

        expect(screen.getByText('Dashboard Content')).toBeInTheDocument();
        expect(container.querySelector('footer')).toBeNull();
        expect(screen.queryByText(/Orchestrator: Operational/i)).not.toBeInTheDocument();
    });
});
