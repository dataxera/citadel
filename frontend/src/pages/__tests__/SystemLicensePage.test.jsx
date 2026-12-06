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

    it('renders per-cluster vCPU utilization and compliance in Managed Kubernetes Clusters widget', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: {
                        status: 'active',
                        deployment_edition: 'enterprise',
                        license_id: 'LIC-2026-0001',
                        customer_name: 'Acme Corp',
                        licensed_vcpu: 130,
                        not_before: '2026-09-01T00:00:00Z',
                        expires_at: '2027-08-31T23:59:59Z',
                        days_remaining: 300,
                        managed_clusters: [
                            {
                                id: 1,
                                name: 'prod-1',
                                title: 'Prod Cluster',
                                environment: 'production',
                                cluster_uid: 'uid-prod-1',
                                cpu_total: 60,
                                cpu_allocated: 24.5,
                                licensed_vcpu: 100,
                                compliance_status: 'compliant',
                            },
                            {
                                id: 2,
                                name: 'dev-1',
                                title: 'Dev Cluster',
                                environment: 'development',
                                cluster_uid: 'uid-dev-1',
                                cpu_total: 35,
                                cpu_allocated: 12,
                                licensed_vcpu: 30,
                                compliance_status: 'over_capacity',
                            },
                        ],
                    },
                });
            }
            return Promise.resolve({ data: [] });
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('Managed Kubernetes Clusters')).toBeInTheDocument();
        });
        expect(screen.queryByText('License Utilization by Environment')).not.toBeInTheDocument();
        expect(screen.getByText('Prod Cluster')).toBeInTheDocument();
        expect(screen.getByText('Dev Cluster')).toBeInTheDocument();
        expect(screen.getByText('60 / 100 vCPU')).toBeInTheDocument();
        expect(screen.getByText('Pod Req: 24.5 vCPU')).toBeInTheDocument();
        expect(screen.getByText('35 / 30 vCPU')).toBeInTheDocument();
        expect(screen.getByText('Pod Req: 12 vCPU')).toBeInTheDocument();
        expect(screen.getByText('Compliant')).toBeInTheDocument();
        expect(screen.getByText('Over Capacity')).toBeInTheDocument();
    });

    it('renders per-license details and resolves cluster names alongside cluster IDs', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: {
                        status: 'active',
                        deployment_edition: 'enterprise',
                        licenses: [
                            {
                                id: 1,
                                status: 'active',
                                license_id: 'LIC-A',
                                customer_name: 'JPS',
                                order_ref: 'ORD-A',
                                licensed_vcpu: 10,
                                not_before: '2026-12-01T00:00:00Z',
                                expires_at: '2026-12-16T00:00:00Z',
                                days_remaining: 9,
                                clusters: [
                                    { cluster_id: 'uid-prod-1', environment: 'production', licensed_vcpu: 10 },
                                ],
                            },
                            {
                                id: 2,
                                status: 'active',
                                license_id: 'LIC-B',
                                customer_name: 'JPS',
                                order_ref: 'ORD-B',
                                licensed_vcpu: 32,
                                not_before: '2026-12-01T00:00:00Z',
                                expires_at: '2027-01-05T00:00:00Z',
                                days_remaining: 29,
                                clusters: [
                                    { cluster_id: 'uid-prod-1', environment: 'production', licensed_vcpu: 32 },
                                ],
                            },
                        ],
                        managed_clusters: [
                            {
                                id: 1,
                                name: 'prod-k8s',
                                title: 'Prod Cluster',
                                environment: 'production',
                                cluster_uid: 'uid-prod-1',
                                cpu_total: 42,
                                cpu_allocated: 10,
                                licensed_vcpu: 42,
                                compliance_status: 'compliant',
                            },
                        ],
                    },
                });
            }
            return Promise.resolve({ data: [] });
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getByText('LIC-A')).toBeInTheDocument();
        });
        expect(screen.getByText('LIC-B')).toBeInTheDocument();
        expect(screen.getByText('10 vCPUs')).toBeInTheDocument();
        expect(screen.getByText('32 vCPUs')).toBeInTheDocument();
        expect(screen.getByText('ORD-A')).toBeInTheDocument();
        expect(screen.getByText('ORD-B')).toBeInTheDocument();
        expect(screen.getAllByText('(uid-prod-1)').length).toBe(2);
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
            expect(screen.getAllByText('Expiring Soon').length).toBeGreaterThanOrEqual(1);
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

    it('renders managed cluster UIDs, compliance badges, and per-license removal', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/system/license') {
                return Promise.resolve({
                    data: {
                        status: 'active',
                        deployment_edition: 'enterprise',
                        installation_id: 'INST-XYZ',
                        license_id: 'LIC-PROD-1',
                        customer_name: 'Acme Corp',
                        licensed_vcpu: 128,
                        not_before: '2026-01-01T00:00:00Z',
                        expires_at: '2027-01-01T00:00:00Z',
                        days_remaining: 200,
                        licenses: [
                            {
                                id: 10,
                                status: 'active',
                                license_id: 'LIC-PROD-1',
                                customer_name: 'Acme Corp',
                                edition: 'enterprise',
                                licensed_vcpu: 128,
                                clusters: [
                                    { cluster_id: 'k8s-uid-prod', environment: 'production', licensed_vcpu: 128 },
                                ],
                                issued_at: '2026-01-01T00:00:00Z',
                                not_before: '2026-01-01T00:00:00Z',
                                expires_at: '2027-01-01T00:00:00Z',
                                uploaded_at: '2026-01-01T00:00:00Z',
                            },
                        ],
                        managed_clusters: [
                            {
                                id: 1,
                                name: 'prod-cluster',
                                title: 'Prod Cluster',
                                environment: 'production',
                                cluster_uid: 'k8s-uid-prod',
                                cpu_total: 64,
                                licensed_vcpu: 128,
                                licensed_environments: ['production'],
                                compliance_status: 'compliant',
                            },
                        ],
                    },
                });
            }
            return Promise.resolve({ data: [] });
        });
        apiClient.delete.mockResolvedValue({
            data: { status: 'missing', deployment_edition: 'community', installation_id: 'INST-XYZ' },
        });

        render(<SystemLicensePage />);

        await waitFor(() => {
            expect(screen.getAllByText('Prod Cluster').length).toBeGreaterThanOrEqual(1);
        });
        expect(screen.getByText('Compliant')).toBeInTheDocument();
        expect(screen.getAllByText('k8s-uid-prod').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByRole('button', { name: /Copy JSON/i })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Download JSON/i })).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: /^Remove$/i }));
        await waitFor(() => {
            expect(apiClient.delete).toHaveBeenCalledWith('/system/license/10');
        });
    });
});
