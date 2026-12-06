// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Header from '../Header';
import Sidebar from '../Sidebar';

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: { username: 'admin', is_superadmin: true },
        brandName: 'Citadel',
        brandLogo: null,
        brandBgColor: null,
    }),
}));

describe('Mobile layout responsiveness', () => {
    it('renders mobile menu trigger and compact user menu in Header', () => {
        const onOpenMobileMenu = vi.fn();
        render(
            <MemoryRouter>
                <Header
                    darkMode={true}
                    setDarkMode={vi.fn()}
                    selectedProject={null}
                    setSelectedProject={vi.fn()}
                    projects={[]}
                    onOpenMobileMenu={onOpenMobileMenu}
                />
            </MemoryRouter>
        );

        const menuBtn = screen.getByRole('button', { name: /open navigation menu/i });
        expect(menuBtn).toBeInTheDocument();
        expect(menuBtn.className).toContain('md:hidden');

        const userMenuBtn = screen.getByRole('button', { name: /open user menu/i });
        expect(userMenuBtn).toBeInTheDocument();

        const headerRoleBadge = document.getElementById('user-role-indicator');
        expect(headerRoleBadge.className).toContain('hidden sm:flex');

        fireEvent.click(menuBtn);
        expect(onOpenMobileMenu).toHaveBeenCalledTimes(1);
    });

    it('opens and closes Sidebar mobile drawer and expands labels when open', () => {
        const onCloseMobile = vi.fn();
        const { container, rerender } = render(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={true}
                    toggleSidebar={vi.fn()}
                    isMobileOpen={false}
                    onCloseMobile={onCloseMobile}
                />
            </MemoryRouter>
        );

        const asideClosed = container.querySelector('aside');
        expect(asideClosed.className).toContain('-translate-x-full');
        expect(asideClosed.className).toContain('md:translate-x-0');

        rerender(
            <MemoryRouter>
                <Sidebar
                    darkMode={true}
                    isCollapsed={true}
                    toggleSidebar={vi.fn()}
                    isMobileOpen={true}
                    onCloseMobile={onCloseMobile}
                />
            </MemoryRouter>
        );

        const asideOpen = container.querySelector('aside');
        expect(asideOpen.className).toContain('translate-x-0');
        expect(asideOpen.className).toContain('w-full sm:w-[266px]');
        expect(screen.getByText('Citadel')).toBeInTheDocument();
        expect(screen.getByText('Fleet Overview')).toBeInTheDocument();
        expect(screen.getByText('K8s Clusters')).toBeInTheDocument();

        const closeBtn = screen.getByRole('button', { name: /close navigation menu/i });
        fireEvent.click(closeBtn);
        expect(onCloseMobile).toHaveBeenCalledTimes(1);
    });
});
