/*
SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import ProjectNetworkRulesTab from '../ProjectNetworkRulesTab';

const mockGet = vi.fn();
const mockPost = vi.fn();
const mockPut = vi.fn();
const mockPatch = vi.fn();
const mockDelete = vi.fn();
const mockShowNotification = vi.fn();

vi.mock('../../../services/api', () => ({
    default: {
        get: (...args) => mockGet(...args),
        post: (...args) => mockPost(...args),
        put: (...args) => mockPut(...args),
        patch: (...args) => mockPatch(...args),
        delete: (...args) => mockDelete(...args),
    },
}));

vi.mock('../../../providers/NotificationProvider', () => ({
    useNotification: () => ({ showNotification: mockShowNotification }),
}));

const BASE_RESPONSE = {
    config: {
        policy_name: 'citadel-project-network-isolation',
        namespace: 'alpha',
        isolate_namespaces: true,
        allow_system_namespaces: true,
        system_namespaces: ['envoy-gateway-system', 'monitoring', 'kube-system'],
    },
    rules: [
        {
            id: 1,
            project_id: 10,
            source_project_id: 20,
            source_project_name: 'beta',
            source_project_title: 'Beta Project',
            source_cluster_id: 1,
            source_cluster_name: 'cluster-a',
            is_cross_cluster: false,
            source_type: 'project',
            source_namespace: 'beta',
            protocol: 'TCP',
            port: 5432,
            enabled: true,
            description: 'DB read access',
        },
        {
            id: 2,
            project_id: 10,
            source_project_id: 30,
            source_project_name: 'gamma',
            source_project_title: 'Gamma Remote',
            source_cluster_id: 2,
            source_cluster_name: 'cluster-b',
            is_cross_cluster: true,
            source_type: 'project',
            source_namespace: 'gamma',
            protocol: 'ANY',
            port: null,
            enabled: true,
            description: 'Mesh access',
        },
    ],
    available_projects: [
        {
            id: 20,
            name: 'beta',
            title: 'Beta Project',
            k8s_namespace: 'beta',
            k8s_cluster_id: 1,
            k8s_cluster_name: 'cluster-a',
            is_same_cluster: true,
        },
        {
            id: 30,
            name: 'gamma',
            title: 'Gamma Remote',
            k8s_namespace: 'gamma',
            k8s_cluster_id: 2,
            k8s_cluster_name: 'cluster-b',
            is_same_cluster: false,
        },
    ],
    effective_policy_yaml:
        'apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata:\n  name: citadel-project-network-isolation\n',
    live_status: {
        status: 'online',
        message: 'Applied',
    },
    can_manage: true,
};

describe('ProjectNetworkRulesTab', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockGet.mockResolvedValue({ data: BASE_RESPONSE });
    });

    it('renders isolation status card, rules table, and cross-cluster badge', async () => {
        render(<ProjectNetworkRulesTab projectId={10} darkMode />);

        await waitFor(() => {
            expect(screen.getByText('Namespace Firewall & Isolation')).toBeTruthy();
        });

        expect(screen.getByText('Isolated (Ingress Deny)')).toBeTruthy();
        expect(screen.getByText('Beta Project')).toBeTruthy();
        expect(screen.getByText('Gamma Remote')).toBeTruthy();
        expect(screen.getByText(/cluster-b · Cilium/)).toBeTruthy();
        expect(screen.getByText('TCP/5432')).toBeTruthy();
    });

    it('opens modal and submits a custom namespace whitelist rule', async () => {
        mockPost.mockResolvedValue({
            data: { applied: true, message: 'Applied NetworkPolicy.' },
        });
        render(<ProjectNetworkRulesTab projectId={10} darkMode />);

        await waitFor(() => {
            expect(screen.getByRole('button', { name: /Allow Namespace/i })).toBeTruthy();
        });

        fireEvent.click(screen.getByRole('button', { name: /Allow Namespace/i }));
        fireEvent.click(screen.getByRole('button', { name: 'Custom Namespace' }));
        fireEvent.change(screen.getByLabelText('Kubernetes Namespace'), {
            target: { value: 'external-bi' },
        });
        fireEvent.change(screen.getByLabelText('Port (optional)'), {
            target: { value: '8080' },
        });
        fireEvent.click(document.getElementById('project-network-rule-submit-btn'));

        await waitFor(() => {
            expect(mockPost).toHaveBeenCalledWith('/projects/10/_network-rules', {
                source_namespace: 'external-bi',
                protocol: 'ANY',
                port: 8080,
                description: '',
            });
        });
    });

    it('hides mutating controls when user lacks manage permission', async () => {
        mockGet.mockResolvedValue({
            data: { ...BASE_RESPONSE, can_manage: false },
        });
        render(<ProjectNetworkRulesTab projectId={10} darkMode />);

        await waitFor(() => {
            expect(screen.getByText('Namespace Firewall & Isolation')).toBeTruthy();
        });

        expect(screen.queryByRole('button', { name: /Allow Namespace/i })).toBeNull();
        expect(screen.queryByRole('button', { name: /Disable Isolation/i })).toBeNull();
        expect(screen.queryByRole('button', { name: /Apply Now/i })).toBeNull();
    });

    it('defaults Source Type to Citadel Project even when no other projects exist', async () => {
        mockGet.mockResolvedValue({
            data: { ...BASE_RESPONSE, available_projects: [] },
        });
        render(<ProjectNetworkRulesTab projectId={10} darkMode />);

        await waitFor(() => {
            expect(screen.getByRole('button', { name: /Allow Namespace/i })).toBeTruthy();
        });

        fireEvent.click(screen.getByRole('button', { name: /Allow Namespace/i }));
        expect(screen.getByLabelText('Source Project')).toBeTruthy();
    });

    it('renders syntax-highlighted YAML preview when toggled open', async () => {
        render(<ProjectNetworkRulesTab projectId={10} darkMode />);

        await waitFor(() => {
            expect(screen.getByText('Show Rendered NetworkPolicy YAML')).toBeTruthy();
        });

        fireEvent.click(screen.getByText('Show Rendered NetworkPolicy YAML'));
        const preview = document.getElementById('project-network-rules-yaml-preview');
        expect(preview).toBeTruthy();
        expect(preview.textContent).toContain('citadel-project-network-isolation');
        expect(preview.querySelector('.font-semibold')).toBeTruthy();
    });
});
