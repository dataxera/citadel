// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SystemLicensePage from '../system_license/SystemLicensePage';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
    },
}));

describe('SystemLicensePage', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('renders active license details and renewal history', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: {
                        status: 'active',
                        deployment_edition: 'enterprise',
                        license_id: 'LIC-2026-0001',
                        customer_name: 'Acme Corp',
                        order_ref: 'ORD-100',
                        licensed_vcpu: 128,
                        not_before: '2026-09-01T00:00:00Z',
                        expires_at: '2027-08-31T23:59:59Z',
                        days_remaining: 300,
                    },
                });
            }
            return Promise.resolve({
                data: [
                    {
                        id: 1,
                        license_id: 'LIC-2026-0001',
                        customer_name: 'Acme Corp',
                        licensed_vcpu: 128,
                        expires_at: '2027-08-31T23:59:59Z',
                        uploaded_by: 'admin',
                        is_active: true,
                    },
                ],
            });
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('128 vCPUs')).toBeInTheDocument();
        });
        expect(screen.getByText('ORD-100')).toBeInTheDocument();
        expect(screen.getAllByText('Acme Corp').length).toBeGreaterThanOrEqual(1);
    });

    it('displays validation error when uploading an invalid license', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({ data: { status: 'missing', deployment_edition: 'enterprise' } });
            }
            return Promise.resolve({ data: [] });
        });
        apiClient.post.mockRejectedValue({
            response: { data: { detail: 'Invalid license signature.' } },
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('No License Installed')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Paste License JSON Instead/i }));
        fireEvent.change(screen.getByPlaceholderText(/citadel-enterprise-license-v1/i), {
            target: { value: '{"bad": true}' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Verify & Activate License/i }));

        await waitFor(() => {
            expect(screen.getByText('Invalid license signature.')).toBeInTheDocument();
        });
    });
});
