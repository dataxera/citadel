// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Sidebar from '../Sidebar';

let mockEdition = 'community';

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { username: 'admin', is_superadmin: true },
        brandName: 'Citadel',
        brandLogo: null,
        brandBgColor: null,
        edition: mockEdition,
    }),
}));

describe('Sidebar platform alert pills', () => {
    beforeEach(() => {
        localStorage.clear();
    });

    it('renders alert pills only for platform service categories with alerts', () => {
        render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                    platformAlerts={{
                        '/platform/pgsql': { count: 3, severity: 'critical' },
                        '/platform/kafka': { count: 1, severity: 'warning' },
                    }}
                />
            </MemoryRouter>
        );

        const criticalPill = screen.getByLabelText('3 alerts');
        expect(criticalPill).toBeInTheDocument();
        expect(criticalPill).toHaveTextContent('3');
        expect(criticalPill.className).toContain('text-red-600');

        const warningPill = screen.getByLabelText('1 alert');
        expect(warningPill).toBeInTheDocument();
        expect(warningPill).toHaveTextContent('1');
        expect(warningPill.className).toContain('text-amber-600');
    });

    it('renders compact alert pills when sidebar is collapsed', () => {
        render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={true}
                    toggleSidebar={vi.fn()}
                    platformAlerts={{
                        '/platform/pgsql': { count: 2, severity: 'critical' },
                    }}
                />
            </MemoryRouter>
        );

        const pill = screen.getByLabelText('2 alerts');
        expect(pill).toBeInTheDocument();
        expect(pill).toHaveTextContent('2');
        expect(pill.className).toContain('bg-red-500');
    });

    it('renders aggregated alert pill on Infrastructure section header when collapsed', () => {
        render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                    platformAlerts={{
                        '/platform/pgsql': { count: 2, severity: 'critical' },
                        '/platform/trino': { count: 1, severity: 'warning' },
                    }}
                />
            </MemoryRouter>
        );

        const infraToggle = screen.getByRole('button', { name: /Infrastructure/i });
        fireEvent.click(infraToggle);

        const sectionPill = screen.getByLabelText('3 alerts');
        expect(sectionPill).toBeInTheDocument();
        expect(sectionPill).toHaveTextContent('3');
    });

    it('renders CE or EE edition badge right after brand name', () => {
        mockEdition = 'community';
        const { rerender } = render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                />
            </MemoryRouter>
        );
        expect(screen.getByText('CE')).toBeInTheDocument();

        mockEdition = 'enterprise';
        rerender(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                />
            </MemoryRouter>
        );
        expect(screen.getByText('EE')).toBeInTheDocument();
    });

    it('renders alert pill on Enterprise License nav item when license is expiring', () => {
        render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                    platformAlerts={{
                        '/system/license': { count: 1, severity: 'warning' },
                    }}
                />
            </MemoryRouter>
        );

        const licPill = screen.getByLabelText('1 alert');
        expect(licPill).toBeInTheDocument();
        expect(licPill).toHaveTextContent('1');
        expect(licPill.className).toContain('text-amber-600');
    });

    it('renders alert pill on Administration section and System Updates nav item when updates are available', () => {
        render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={false}
                    toggleSidebar={vi.fn()}
                    platformAlerts={{
                        '/system/updates': { count: 1, severity: 'warning' },
                    }}
                />
            </MemoryRouter>
        );

        // Administration is collapsed by default, so section header shows the alert pill
        const sectionPill = screen.getByLabelText('1 alert');
        expect(sectionPill).toBeInTheDocument();
        expect(sectionPill).toHaveTextContent('1');
        expect(sectionPill.className).toContain('text-amber-600');

        // Expanding Administration reveals System Updates with its alert pill
        const adminToggle = screen.getByRole('button', { name: /Administration/i });
        fireEvent.click(adminToggle);

        expect(screen.getByText('System Updates')).toBeInTheDocument();
        const navPill = screen.getByLabelText('1 alert');
        expect(navPill).toBeInTheDocument();
        expect(navPill).toHaveTextContent('1');
        expect(navPill.className).toContain('text-amber-600');
    });
});
