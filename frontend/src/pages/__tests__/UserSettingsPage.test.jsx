// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import UserSettingsPage from '../user_settings/Page';
import apiClient from '../../services/api';

const mockCheckAuth = vi.fn();
const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        put: vi.fn(),
        post: vi.fn(),
        delete: vi.fn(),
    },
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        user: {
            id: 42,
            name: 'regularguy',
            email: 'regular@example.com',
            display_name: 'Regular Guy',
            title: 'Engineer',
            is_superadmin: false,
        },
        checkAuth: mockCheckAuth,
    }),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

describe('UserSettingsPage', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({ data: { data: [] } });
        apiClient.put.mockResolvedValue({ data: {} });
        apiClient.post.mockResolvedValue({ data: { status: 'success' } });
        apiClient.delete.mockResolvedValue({ data: { data: { deleted: true } } });
        mockCheckAuth.mockResolvedValue();
    });

    it('renders platform-style header and tabs, and updates profile on Profile tab', async () => {
        render(
            <MemoryRouter>
                <UserSettingsPage />
            </MemoryRouter>
        );

        expect(screen.getByRole('heading', { name: 'Regular Guy' })).toBeInTheDocument();
        expect(screen.getByText('USER')).toBeInTheDocument();
        expect(screen.getByText('regularguy')).toBeInTheDocument();
        expect(screen.getByText('Engineer')).toBeInTheDocument();
        expect(screen.getByText('regular@example.com')).toBeInTheDocument();

        expect(screen.getByRole('tab', { name: /profile/i })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByRole('tab', { name: /security/i })).toHaveAttribute('aria-selected', 'false');

        const displayNameInput = screen.getByLabelText(/display name/i);
        const titleInput = screen.getByLabelText(/^title$/i);

        expect(displayNameInput.value).toBe('Regular Guy');
        expect(titleInput.value).toBe('Engineer');

        fireEvent.change(displayNameInput, { target: { value: 'Updated Guy' } });
        fireEvent.change(titleInput, { target: { value: 'Senior Engineer' } });

        fireEvent.click(screen.getByRole('button', { name: /save profile/i }));

        await waitFor(() => {
            expect(apiClient.put).toHaveBeenCalledWith('/auth/me', {
                display_name: 'Updated Guy',
                title: 'Senior Engineer',
            });
            expect(mockCheckAuth).toHaveBeenCalledTimes(1);
            expect(mockShowSuccess).toHaveBeenCalledWith('Profile updated successfully');
        });
    });

    it('switches to Security tab and validates password length and confirmation', async () => {
        render(
            <MemoryRouter>
                <UserSettingsPage />
            </MemoryRouter>
        );

        fireEvent.click(screen.getByRole('tab', { name: /security/i }));
        expect(screen.getByRole('tab', { name: /security/i })).toHaveAttribute('aria-selected', 'true');

        const newPasswordInput = screen.getByLabelText(/^new password$/i);
        const confirmPasswordInput = screen.getByLabelText(/confirm new password/i);
        const submitBtn = screen.getByRole('button', { name: /change password/i });

        fireEvent.change(newPasswordInput, { target: { value: 'short' } });
        fireEvent.change(confirmPasswordInput, { target: { value: 'short' } });
        fireEvent.click(submitBtn);

        expect(screen.getByText('Password must be at least 8 characters long.')).toBeInTheDocument();
        expect(apiClient.post).not.toHaveBeenCalled();

        fireEvent.change(newPasswordInput, { target: { value: 'password123' } });
        fireEvent.change(confirmPasswordInput, { target: { value: 'different123' } });
        fireEvent.click(submitBtn);

        expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
        expect(apiClient.post).not.toHaveBeenCalled();
    });

    it('submits password change on Security tab and clears inputs on success', async () => {
        render(
            <MemoryRouter>
                <UserSettingsPage />
            </MemoryRouter>
        );

        fireEvent.click(screen.getByRole('tab', { name: /security/i }));

        const newPasswordInput = screen.getByLabelText(/^new password$/i);
        const confirmPasswordInput = screen.getByLabelText(/confirm new password/i);
        const submitBtn = screen.getByRole('button', { name: /change password/i });

        fireEvent.change(newPasswordInput, { target: { value: 'newpassword456' } });
        fireEvent.change(confirmPasswordInput, { target: { value: 'newpassword456' } });
        fireEvent.click(submitBtn);

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith('/users/42/_change_password', {
                password: 'newpassword456',
            });
            expect(mockShowSuccess).toHaveBeenCalledWith('Password updated successfully');
            expect(newPasswordInput.value).toBe('');
            expect(confirmPasswordInput.value).toBe('');
        });
    });

    it('switches to API Keys tab, creates a key with one-time reveal, revokes, and deletes it', async () => {
        const createdKey = {
            id: 7,
            name: 'claude-desktop',
            key_prefix: 'ctd_abcd1234',
            read_only: true,
            is_active: true,
            created: '2026-12-10T10:00:00Z',
            expires_at: null,
            last_used_at: null,
            api_key: 'ctd_abcd1234_secret_token_value',
        };
        apiClient.get
            .mockResolvedValueOnce({ data: { data: [] } })
            .mockResolvedValueOnce({ data: { data: [createdKey] } })
            .mockResolvedValueOnce({ data: { data: [{ ...createdKey, is_active: false }] } })
            .mockResolvedValueOnce({ data: { data: [] } });
        apiClient.post.mockResolvedValueOnce({ data: { data: createdKey } });

        render(
            <MemoryRouter>
                <UserSettingsPage />
            </MemoryRouter>
        );

        fireEvent.click(screen.getByRole('tab', { name: /api keys/i }));
        expect(screen.getByRole('tab', { name: /api keys/i })).toHaveAttribute('aria-selected', 'true');

        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/api-keys');
        });

        fireEvent.change(screen.getByLabelText(/key name/i), {
            target: { value: 'claude-desktop' },
        });
        fireEvent.click(screen.getByLabelText(/read-only/i));
        fireEvent.click(screen.getByRole('button', { name: /create key/i }));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith('/api-keys', {
                name: 'claude-desktop',
                read_only: true,
                expires_at: null,
            });
            expect(screen.getByText('ctd_abcd1234_secret_token_value')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /revoke/i }));
        await waitFor(() => {
            expect(apiClient.put).toHaveBeenCalledWith('/api-keys/7', { is_active: false });
        });

        fireEvent.click(screen.getByRole('button', { name: /delete api key claude-desktop/i }));
        await waitFor(() => {
            expect(apiClient.delete).toHaveBeenCalledWith('/api-keys/7');
        });
    });
});
