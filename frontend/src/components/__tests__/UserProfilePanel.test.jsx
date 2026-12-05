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

    it('renders User Settings button near Log Out button and navigates to /user-settings', () => {
        const onNavigate = vi.fn();
        render(
            <MemoryRouter>
                <UserProfilePanel
                    user={{ name: 'jdoe', display_name: 'Jane Doe', email: 'jdoe@example.com' }}
                    darkMode={true}
                    isCollapsed={false}
                    onNavigate={onNavigate}
                />
            </MemoryRouter>
        );

        // Open the drawer by clicking the profile trigger
        fireEvent.click(screen.getByText('Jane Doe'));

        const settingsBtn = screen.getByRole('button', { name: /user settings/i });
        const logoutBtn = screen.getByRole('button', { name: /log out/i });

        expect(settingsBtn).toBeInTheDocument();
        expect(logoutBtn).toBeInTheDocument();

        fireEvent.click(settingsBtn);
        expect(mockNavigate).toHaveBeenCalledWith('/user-settings');
        expect(onNavigate).toHaveBeenCalledTimes(1);
    });
});
