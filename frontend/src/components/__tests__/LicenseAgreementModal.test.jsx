// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import LicenseAgreementModal from '../LicenseAgreementModal';
import apiClient from '../../services/api';

const mockAcceptLicense = vi.fn();
const mockLogout = vi.fn();

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
    },
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        acceptLicense: mockAcceptLicense,
        logout: mockLogout,
    }),
}));

describe('LicenseAgreementModal', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockAcceptLicense.mockResolvedValue({ license_accepted: true });
    });

    it('renders community license and requires checkbox before accepting', async () => {
        apiClient.get.mockResolvedValue({
            data: {
                edition: 'community',
                title: 'GNU Affero General Public License v3 (AGPLv3)',
                version: '3.0',
                content: 'GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3',
            },
        });

        render(<LicenseAgreementModal />);

        await waitFor(() => {
            expect(screen.getByText('Community Edition')).toBeInTheDocument();
        });

        expect(screen.getByText(/GNU AFFERO GENERAL PUBLIC LICENSE/)).toBeInTheDocument();

        const acceptBtn = screen.getByRole('button', { name: /Accept & Continue/i });
        expect(acceptBtn).toBeDisabled();

        const checkbox = screen.getByRole('checkbox');
        fireEvent.click(checkbox);
        expect(acceptBtn).not.toBeDisabled();

        fireEvent.click(acceptBtn);
        await waitFor(() => {
            expect(mockAcceptLicense).toHaveBeenCalledTimes(1);
        });
    });

    it('renders enterprise edition badge and supports decline/logout', async () => {
        apiClient.get.mockResolvedValue({
            data: {
                edition: 'enterprise',
                title: 'KOSLAB Enterprise License Agreement (v1.0.0)',
                version: '1.0.0',
                content: 'KOSLAB ENTERPRISE LICENSE AGREEMENT',
            },
        });

        render(<LicenseAgreementModal />);

        await waitFor(() => {
            expect(screen.getByText('Enterprise Edition')).toBeInTheDocument();
        });

        const declineBtn = screen.getByRole('button', { name: /Decline & Sign Out/i });
        fireEvent.click(declineBtn);
        expect(mockLogout).toHaveBeenCalledTimes(1);
    });
});
