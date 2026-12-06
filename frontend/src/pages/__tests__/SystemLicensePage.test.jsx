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
        delete: vi.fn(),
    },
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({
        fetchEdition: vi.fn(),
        checkAuth: vi.fn(),
    }),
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

    it('renders expiration warning alert when license expires within 90 days', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: {
                        status: 'expiring_soon',
                        deployment_edition: 'enterprise',
                        license_id: 'LIC-EXP-90',
                        customer_name: 'Acme Corp',
                        licensed_vcpu: 64,
                        not_before: '2026-01-01T00:00:00Z',
                        expires_at: '2027-02-01T00:00:00Z',
                        days_remaining: 45,
                    },
                });
            }
            return Promise.resolve({ data: [] });
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('Expiring Soon')).toBeInTheDocument();
        });
        expect(screen.getByRole('alert')).toHaveTextContent(/expires in 45 day\(s\)/i);
    });

    it('renders installation ID and supports removing the active license', async () => {
        let deleted = false;
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: deleted
                        ? {
                              status: 'missing',
                              deployment_edition: 'community',
                              installation_id: 'INST-ABC123',
                          }
                        : {
                              status: 'active',
                              deployment_edition: 'enterprise',
                              installation_id: 'INST-ABC123',
                              license_id: 'LIC-DEL-1',
                              customer_name: 'Acme Corp',
                              licensed_vcpu: 64,
                              not_before: '2026-01-01T00:00:00Z',
                              expires_at: '2027-01-01T00:00:00Z',
                              days_remaining: 200,
                          },
                });
            }
            return Promise.resolve({ data: [] });
        });
        apiClient.delete.mockImplementation(() => {
            deleted = true;
            return Promise.resolve({
                data: {
                    status: 'missing',
                    deployment_edition: 'community',
                    installation_id: 'INST-ABC123',
                },
            });
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('INST-ABC123')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Remove License/i }));
        fireEvent.click(screen.getByRole('button', { name: /Confirm Remove/i }));

        await waitFor(() => {
            expect(apiClient.delete).toHaveBeenCalledWith('/system/license');
        });
        await waitFor(() => {
            expect(screen.getByText('No License Installed')).toBeInTheDocument();
        });
    });
});
