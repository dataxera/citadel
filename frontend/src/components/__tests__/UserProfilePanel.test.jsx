// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import UserProfilePanel from '../UserProfilePanel';

const mockNavigate = vi.fn();
const mockLogout = vi.fn();

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
    };
});

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        logout: mockLogout,
    }),
}));

describe('UserProfilePanel', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('renders User Settings, Quick Help, Theme Toggle, and Log Out in dropdown', () => {
        const onNavigate = vi.fn();
        const onOpenHelp = vi.fn();
        const setDarkMode = vi.fn();

        render(
            <MemoryRouter>
                <UserProfilePanel
                    user={{ name: 'jdoe', display_name: 'Jane Doe', email: 'jdoe@example.com', is_superadmin: true }}
                    darkMode={true}
                    setDarkMode={setDarkMode}
                    onOpenHelp={onOpenHelp}
                    onNavigate={onNavigate}
                />
            </MemoryRouter>
        );

        const trigger = screen.getByRole('button', { name: /open user menu/i });
        // Name label is hidden on small screens (compact avatar) and shown on sm+
        expect(screen.getByText('Jane Doe').parentElement.className).toContain('hidden sm:flex');

        // Open the dropdown
        fireEvent.click(trigger);

        const roleBadge = screen.getByText('Superadmin');
        expect(roleBadge.parentElement.className).toContain('sm:hidden');

        const settingsBtn = screen.getByRole('button', { name: /user settings/i });
        const helpBtn = screen.getByRole('button', { name: /open quick help/i });
        const themeBtn = screen.getByRole('button', { name: /switch to light mode/i });
        const logoutBtn = screen.getByRole('button', { name: /log out/i });

        expect(settingsBtn).toBeInTheDocument();
        expect(helpBtn).toBeInTheDocument();
        expect(themeBtn).toBeInTheDocument();
        expect(logoutBtn).toBeInTheDocument();

        fireEvent.click(themeBtn);
        expect(setDarkMode).toHaveBeenCalledWith(false);

        fireEvent.click(helpBtn);
        expect(onOpenHelp).toHaveBeenCalledTimes(1);

        // Re-open and test navigation to /user-settings
        fireEvent.click(trigger);
        fireEvent.click(screen.getByRole('button', { name: /user settings/i }));
        expect(mockNavigate).toHaveBeenCalledWith('/user-settings');
        expect(onNavigate).toHaveBeenCalledTimes(1);

        // Re-open and test logout
        fireEvent.click(trigger);
        fireEvent.click(screen.getByRole('button', { name: /log out/i }));
        expect(mockLogout).toHaveBeenCalledTimes(1);
    });
});
