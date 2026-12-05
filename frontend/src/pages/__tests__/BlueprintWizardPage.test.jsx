// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import BlueprintWizardPage from '../getting_started/BlueprintWizardPage';
import apiClient from '../../services/api';

const mockNavigate = vi.fn();
let mockOutletContext = {};
const mockShowSuccess = vi.fn();
const mockShowError = vi.fn();

const mockFetchClusters = vi.fn();
const mockGetClusterState = vi.fn();
const mockExecuteClusterAction = vi.fn();
const mockFetchLdapConfigs = vi.fn();
const mockFetchSmtpConfigs = vi.fn();
const mockFetchHookProjects = vi.fn();
const mockGetProjectState = vi.fn();
const mockExecuteProjectAction = vi.fn();

let mockClusters = [];
let mockLdapConfigs = [];
let mockSmtpConfigs = [];
let mockStacks = [];
let mockHookProjects = [];

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useNavigate: () => mockNavigate,
        useOutletContext: () => mockOutletContext,
    };
});

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
    },
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: mockShowSuccess,
        showError: mockShowError,
    }),
}));

vi.mock('../../hooks/useResources', () => ({
    useK8sClusters: () => ({
        clusters: mockClusters,
        loading: false,
        fetchClusters: mockFetchClusters,
        getClusterState: mockGetClusterState,
        executeAction: mockExecuteClusterAction,
    }),
    useLdapConfigs: () => ({
        configs: mockLdapConfigs,
        loading: false,
        fetchConfigs: mockFetchLdapConfigs,
    }),
    useSmtpConfigs: () => ({
        configs: mockSmtpConfigs,
        loading: false,
        fetchConfigs: mockFetchSmtpConfigs,
    }),
    useStacks: () => ({
        stacks: mockStacks,
        loading: false,
        fetchStacks: vi.fn(),
    }),
    useProjects: () => ({
        projects: mockHookProjects,
        loading: false,
        fetchProjects: mockFetchHookProjects,
        getProjectState: mockGetProjectState,
        executeAction: mockExecuteProjectAction,
    }),
}));

vi.mock('../../hooks/useStatePolling', () => ({
    useVisibilityPolling: vi.fn(),
}));

vi.mock('../../components/DynamicForm', () => ({
    default: ({ entityPath, initialData, onSuccess, onCancel }) => (
        <div data-testid={`dynamic-form-${entityPath}`}>
            <span data-testid={`form-initial-${entityPath}`}>
                {JSON.stringify(initialData || {})}
            </span>
            <button
                type="button"
                data-testid={`submit-form-${entityPath}`}
                onClick={() => {
                    const createdId =
                        entityPath === '/k8s_clusters'
                            ? 10
                            : entityPath === '/ldap_configs'
                            ? 20
                            : entityPath === '/smtp_configs'
                            ? 25
                            : 30;
                    onSuccess?.({ data: { id: createdId, title: `Created ${entityPath}` } });
                }}
            >
                Submit {entityPath}
            </button>
            {onCancel && (
                <button type="button" onClick={onCancel}>
                    Cancel
                </button>
            )}
        </div>
    ),
}));

const SAMPLE_BLUEPRINTS = [
    {
        id: 'pgsql-starter',
        title: 'PostgreSQL Quickstart',
        category: 'database',
        recommended: true,
        description: 'Single managed PostgreSQL cluster.',
        steps: [{ step_key: 'pgsql', label: 'PostgreSQL', name_suffix: '-pg' }],
        estimated_resources: {
            dev: { cpu: '1 vCPU', ram: '2 GiB' },
            standard: { cpu: '4 vCPU', ram: '8 GiB' },
        },
    },
];

describe('BlueprintWizardPage', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockClusters = [];
        mockLdapConfigs = [];
        mockSmtpConfigs = [];
        mockStacks = [{ id: 5, name: 'citadel-1.0', title: 'Citadel Stack', version: '1.0.0', configuration: { components: { pgsql: {} } } }];
        mockHookProjects = [];
        mockOutletContext = {
            darkMode: false,
            selectedProject: null,
            projects: [],
            refreshProjects: vi.fn(),
        };
        apiClient.get.mockResolvedValue({ data: { data: SAMPLE_BLUEPRINTS } });
        apiClient.post.mockResolvedValue({
            data: {
                data: {
                    data_platform_id: 1,
                    data_platform_route: '/data-platforms/1',
                    deploy_state: {
                        status: 'in_progress',
                        steps: {
                            pgsql: { status: 'running' },
                        },
                    },
                    services: [
                        { id: 101, step_key: 'pgsql', label: 'PostgreSQL', title: 'STARTER PG', route: '/pgsql/101' },
                    ],
                },
            },
        });
        mockGetClusterState.mockResolvedValue({ status: 'online', argocd_installed: false });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: { namespace: { status: 'offline' } },
        });
    });

    it('goes straight to project selection when projects exist without showing cluster or LDAP steps', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1 }];

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('PostgreSQL Quickstart')).toBeInTheDocument();
        });

        // Step 1 -> Step 2 (Target Project directly)
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        expect(screen.getByText('Select Target Project')).toBeInTheDocument();
        expect(screen.queryByText('Register Kubernetes Cluster')).not.toBeInTheDocument();
        expect(screen.queryByText('Configure LDAP Directory (Optional)')).not.toBeInTheDocument();

        await waitFor(() => {
            expect(screen.getByText('Project Integrations Need Sync')).toBeInTheDocument();
        });
        fireEvent.click(screen.getByRole('button', { name: /Sync Project Integrations/i }));
        await waitFor(() => {
            expect(mockExecuteProjectAction).toHaveBeenCalledWith('3', 'sync_project_integrations');
        });

        // Step 2 -> Step 3 -> Step 4 -> Provision
        fireEvent.click(screen.getByRole('button', { name: /Next: Configure/i }));
        fireEvent.click(screen.getByRole('button', { name: /Review & Provision/i }));
        fireEvent.click(document.getElementById('wizard-provision-submit-btn'));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/fleet/_provision-blueprint',
                expect.objectContaining({
                    blueprint_id: 'pgsql-starter',
                    project_id: 3,
                }),
                { headers: { 'X-Project-ID': '3' } }
            );
            expect(screen.getByText('Deploying Data Platform Services...')).toBeInTheDocument();
            expect(screen.getByText('Background Deployment in Progress')).toBeInTheDocument();
        });
    });

    it('guides a fresh user through K8s cluster, optional LDAP, and project creation inside Target Project', async () => {
        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('PostgreSQL Quickstart')).toBeInTheDocument();
        });

        // Step 1 -> Step 2 (enters New Project Setup sub-flow starting at Main Details)
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        expect(screen.getByText('New Project Setup')).toBeInTheDocument();
        expect(screen.getByText('Main Project Details')).toBeInTheDocument();

        // Clicking Continue without compulsory fields highlights errors and stays on Main Details
        fireEvent.click(screen.getByRole('button', { name: /Continue to K8s Cluster/i }));
        expect(screen.getByText('Project title is required.')).toBeInTheDocument();
        expect(screen.getByText('Project name is required.')).toBeInTheDocument();
        expect(screen.getByLabelText(/Project Title/i)).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText(/Project Name/i)).toHaveAttribute('aria-invalid', 'true');

        // Fill Main Project Details
        fireEvent.change(screen.getByLabelText(/Project Title/i), { target: { value: 'My Analytics' } });
        fireEvent.change(screen.getByLabelText(/K8s Namespace/i), { target: { value: 'analytics-ns' } });
        fireEvent.change(screen.getByLabelText(/Ingress Domain/i), { target: { value: 'apps.example.com' } });
        fireEvent.click(screen.getByRole('button', { name: /Continue to K8s Cluster/i }));

        expect(screen.getByText('Register Kubernetes Cluster')).toBeInTheDocument();
        expect(screen.getByTestId('dynamic-form-/k8s_clusters')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Continue to LDAP/i })).toBeDisabled();

        // Register cluster
        mockClusters = [{ id: 10, title: 'Primary Cluster', type: 'remote' }];
        fireEvent.click(screen.getByTestId('submit-form-/k8s_clusters'));
        await waitFor(() => {
            expect(mockFetchClusters).toHaveBeenCalled();
            expect(mockShowSuccess).toHaveBeenCalledWith('Kubernetes cluster registered');
        });

        // Continue to LDAP
        fireEvent.click(screen.getByRole('button', { name: /Continue to LDAP/i }));
        expect(screen.getByText('Configure LDAP Directory (Optional)')).toBeInTheDocument();
        expect(screen.getByTestId('dynamic-form-/ldap_configs')).toBeInTheDocument();

        // Create LDAP
        mockLdapConfigs = [{ id: 20, title: 'Corp LDAP', server_url: 'ldaps://ldap.example.com' }];
        fireEvent.click(screen.getByTestId('submit-form-/ldap_configs'));
        await waitFor(() => {
            expect(mockFetchLdapConfigs).toHaveBeenCalled();
            expect(mockShowSuccess).toHaveBeenCalledWith('LDAP configuration created');
        });

        // Continue to SMTP
        fireEvent.click(screen.getByRole('button', { name: /Continue to SMTP/i }));
        expect(screen.getByText('Configure SMTP Server (Optional)')).toBeInTheDocument();
        expect(screen.getByTestId('dynamic-form-/smtp_configs')).toBeInTheDocument();

        // Create SMTP
        mockSmtpConfigs = [{ id: 25, title: 'Corp SMTP', host: 'smtp.example.com', port: 587 }];
        fireEvent.click(screen.getByTestId('submit-form-/smtp_configs'));
        await waitFor(() => {
            expect(mockFetchSmtpConfigs).toHaveBeenCalled();
            expect(mockShowSuccess).toHaveBeenCalledWith('SMTP configuration created');
        });

        // Continue to Stack
        fireEvent.click(screen.getByRole('button', { name: /Continue to Stack/i }));
        expect(screen.getByText('Select Stack Version')).toBeInTheDocument();
        expect(screen.getByText('Citadel Stack')).toBeInTheDocument();

        // Continue to Extra Fields (Project Create)
        fireEvent.click(screen.getByRole('button', { name: /Continue to Project Details/i }));
        expect(screen.getByTestId('dynamic-form-/projects')).toBeInTheDocument();
        const initialJson = screen.getByTestId('form-initial-/projects').textContent;
        expect(initialJson).toContain('"name":"my-analytics"');
        expect(initialJson).toContain('"title":"My Analytics"');
        expect(initialJson).toContain('"k8s_namespace":"analytics-ns"');
        expect(initialJson).toContain('"ingress_domain":"apps.example.com"');
        expect(initialJson).toContain('"k8s_cluster_id":10');
        expect(initialJson).toContain('"ldap_config_id":20');
        expect(initialJson).toContain('"smtp_config_id":25');
        expect(initialJson).toContain('"stack_id":5');
    });
});
