/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ProjectVpnTab from '../ProjectVpnTab';
import apiClient from '../../../services/api';

vi.mock('../../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
        put: vi.fn(),
        patch: vi.fn(),
        delete: vi.fn(),
    },
}));

vi.mock('../../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showNotification: vi.fn(),
    }),
}));

const MOCK_VPN_DATA = {
    config: {
        enabled: true,
        transport_mode: 'wss',
        ingress_host: 'vpn.10-210-14-224.sslip.io',
        vpn_subnet: '10.250.1.0/24',
        isolate_namespace: true,
        pod_status: { status: 'online', ready_replicas: 1 },
    },
    peers: [
        {
            id: 1,
            name: 'laptop',
            owner_username: 'dev@example.com',
            assigned_ip: '10.250.1.2',
            status: 'active',
            enabled: true,
            expires_at: null,
            last_handshake_at: null,
        },
    ],
    can_manage: true,
    downloads: [
        {
            os: 'linux',
            arch: 'amd64',
            filename: 'citadel-vpn-linux-amd64.tar.gz',
            label: 'Linux (x86_64)',
        },
    ],
    ttl_presets: ['24h', '7d', '30d', '90d', 'never'],
};

describe('ProjectVpnTab', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({ data: MOCK_VPN_DATA });
    });

    it('fetches from /projects/{id}/_vpn and renders without crashing when createdProfile is null', async () => {
        render(<ProjectVpnTab projectId={3} projectName="myproject2" darkMode={false} />);

        await waitFor(() => {
            expect(apiClient.get).toHaveBeenCalledWith('/projects/3/_vpn');
        });

        expect(await screen.findByText('wss://vpn.10-210-14-224.sslip.io')).toBeInTheDocument();
        expect(screen.getByText('10.250.1.0/24')).toBeInTheDocument();
        expect(screen.getByText('VPN Peers (1)')).toBeInTheDocument();
        expect(screen.getByText('laptop')).toBeInTheDocument();
        expect(screen.getByText('10.250.1.2/32')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Add Device Peer/i })).toBeEnabled();
        expect(screen.getByRole('link', { name: /Linux \(x86_64\)/i })).toHaveAttribute(
            'href',
            '/downloads/citadel-vpn-linux-amd64.tar.gz'
        );
        expect(screen.queryByText('Download VPN Profile (Shown Once)')).not.toBeInTheDocument();
    });

    it('opens Add Device Peer modal and shows one-time profile modal after creation', async () => {
        apiClient.post.mockResolvedValue({
            data: {
                peer: { id: 1, name: 'dev-laptop', assigned_ip: '10.250.1.2', status: 'active' },
                profile_yaml: 'version: 1\nproject: myproject2\n',
                filename: 'myproject2-dev-laptop.citadel-vpn.yaml',
            },
        });

        render(<ProjectVpnTab projectId={3} projectName="myproject2" darkMode={false} />);

        const addBtn = await screen.findByRole('button', { name: /Add Device Peer/i });
        fireEvent.click(addBtn);

        expect(screen.getByText('Add VPN Device Peer')).toBeInTheDocument();

        const nameInput = screen.getByLabelText(/Device Name/i);
        fireEvent.change(nameInput, { target: { value: 'dev-laptop' } });

        fireEvent.click(screen.getByRole('button', { name: /Create Peer/i }));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith('/projects/3/_vpn/peers', {
                name: 'dev-laptop',
                ttl: '30d',
                public_key: null,
                use_preshared_key: true,
            });
        });

        expect(await screen.findByText('Download VPN Profile (Shown Once)')).toBeInTheDocument();
        expect(screen.getByText(/version: 1/)).toBeInTheDocument();
        expect(
            screen.getByRole('button', { name: /Download myproject2-dev-laptop\.citadel-vpn\.yaml/i })
        ).toBeInTheDocument();
    });
});
