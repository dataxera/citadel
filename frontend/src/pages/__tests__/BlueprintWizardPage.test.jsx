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
const mockFetchS3Storages = vi.fn();
const mockFetchHookProjects = vi.fn();
const mockUpdateProject = vi.fn();
const mockGetProjectState = vi.fn();
const mockExecuteProjectAction = vi.fn();

let mockClusters = [];
let mockLdapConfigs = [];
let mockSmtpConfigs = [];
let mockS3Storages = [];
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
    useS3Storages: () => ({
        storages: mockS3Storages,
        loading: false,
        fetchStorages: mockFetchS3Storages,
    }),
    useGitRepos: () => ({
        repos: [],
        loading: false,
        fetchRepos: vi.fn(),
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
        updateProject: mockUpdateProject,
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
                            : entityPath === '/s3_storages'
                            ? 40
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
        id: 'managed-postgresql',
        title: 'Managed PostgreSQL',
        category: 'database',
        recommended: true,
        description: 'Single managed PostgreSQL cluster.',
        steps: [{ step_key: 'pgsql', label: 'PostgreSQL', name_suffix: '-pg' }],
        estimated_resources: {
            dev: { cpu: '1 vCPU', ram: '2 GiB' },
            standard: { cpu: '4 vCPU', ram: '8 GiB' },
        },
    },
    {
        id: 'sql-lakehouse',
        title: 'SQL Lakehouse',
        category: 'Lakehouse',
        recommended: false,
        requires_s3_storage: true,
        description: 'Full open-source lakehouse stack.',
        steps: [
            {
                step_key: 'pgsql_hms',
                label: 'HMS PostgreSQL',
                name_suffix: '-hms-pg',
                presets: {
                    dev: { instances: 1, storage_size: '5Gi', cpu_request: 0.25, cpu_limit: 1, mem_request: 0.5, mem_limit: 1 },
                    standard: { instances: 3, storage_size: '20Gi', cpu_request: 0.5, cpu_limit: 2, mem_request: 1, mem_limit: 2 },
                },
            },
            {
                step_key: 'hms',
                label: 'Hive Metastore',
                name_suffix: '-hms',
                presets: {
                    dev: { replica_count: 1, cpu_request: 0.25, cpu_limit: 1, mem_request: 1, mem_limit: 2 },
                    standard: { replica_count: 2, cpu_request: 0.5, cpu_limit: 1, mem_request: 1, mem_limit: 2 },
                },
            },
        ],
        estimated_resources: {
            dev: { cpu: '1.75–6 vCPU', ram: '4–8 GiB' },
            standard: { cpu: '3.5–11 vCPU', ram: '7–14 GiB' },
        },
    },
];

const SYNCED_CLUSTER_STATE = {
    status: 'online',
    argocd_installed: true,
    cert_manager_installed: true,
    cnpg_installed: true,
    envoy_gateway_installed: true,
    kafka_operator_installed: true,
    nifikop_installed: true,
    doris_operator_installed: true,
    fdb_operator_installed: true,
    kube_prometheus_stack_installed: true,
    integrations_status: {
        argocd: { status: 'online' },
        cert_manager: { status: 'online' },
        cnpg: { status: 'online' },
        envoy_gateway: { status: 'online' },
        kafka_operator: { status: 'online' },
        nifikop: { status: 'online' },
        doris_operator: { status: 'online' },
        fdb_operator: { status: 'online' },
        kube_prometheus_stack: { status: 'online' },
    },
};

describe('BlueprintWizardPage', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mockClusters = [];
        mockLdapConfigs = [];
        mockSmtpConfigs = [];
        mockS3Storages = [];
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
        mockGetClusterState.mockResolvedValue(SYNCED_CLUSTER_STATE);
        mockUpdateProject.mockResolvedValue({
            data: { id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' },
        });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: { namespace: { status: 'offline' } },
        });
    });

    it('goes straight to project selection when projects exist without showing cluster or LDAP steps', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        // Step 1 -> Step 2 (Target Project directly)
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        expect(screen.getByText('Select Target Project')).toBeInTheDocument();
        expect(screen.queryByText('Register Kubernetes Cluster')).not.toBeInTheDocument();
        expect(screen.queryByText('Configure LDAP Directory (Optional)')).not.toBeInTheDocument();

        await waitFor(() => {
            expect(screen.getByText('Project Integrations Need Sync')).toBeInTheDocument();
        });
        // Cannot proceed while project is not yet synced and LB IP is unavailable
        expect(document.getElementById('wizard-next-step2')).toBeDisabled();

        // Sync project and return synced state with LoadBalancer IP
        mockGetProjectState.mockResolvedValueOnce({
            cluster: { status: 'online' },
            sync_state: { status: 'completed', total: 1, completed: 1, tasks: {} },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });

        fireEvent.click(screen.getByRole('button', { name: /Sync Project Integrations/i }));
        await waitFor(() => {
            expect(mockExecuteProjectAction).toHaveBeenCalledWith('3', 'sync_project_integrations');
            expect(document.getElementById('wizard-next-step2')).not.toBeDisabled();
        });

        // Step 2 -> Step 3 (DNS Setup) -> Step 4 (Configure) -> Provision
        fireEvent.click(document.getElementById('wizard-next-step2'));
        expect(screen.getByText('Configure DNS CNAME Record')).toBeInTheDocument();
        expect(document.getElementById('wizard-dns-wildcard-host')).toHaveTextContent('*.apps.example.com');
        expect(screen.getByText('203.0.113.10')).toBeInTheDocument();

        fireEvent.click(document.getElementById('wizard-dns-next-btn'));
        fireEvent.click(screen.getByRole('button', { name: /Review & Provision/i }));
        fireEvent.click(document.getElementById('wizard-provision-submit-btn'));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/fleet/_provision-blueprint',
                expect.objectContaining({
                    blueprint_id: 'managed-postgresql',
                    project_id: 3,
                }),
                { headers: { 'X-Project-ID': '3' } }
            );
            expect(screen.getByText('Deploying Data Platform Services...')).toBeInTheDocument();
            expect(screen.getByText('Deployment in Progress')).toBeInTheDocument();
            expect(document.getElementById('wizard-service-badge-pgsql')).toHaveAttribute('data-status', 'running');
        });
    });

    it('guides a fresh user through K8s cluster, optional LDAP, and project creation inside Target Project', async () => {
        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        // Step 1 -> Step 2 (enters New Project Setup sub-flow starting at Main Details)
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        expect(screen.getByText('New Project Setup')).toBeInTheDocument();
        expect(screen.getByText('Main Project Details')).toBeInTheDocument();

        // Clicking Continue without compulsory fields highlights errors and stays on Main Details
        fireEvent.click(screen.getByRole('button', { name: /Continue to K8s Cluster/i }));
        expect(screen.getByText('Project title is required.')).toBeInTheDocument();
        expect(screen.getByText('Project name is required.')).toBeInTheDocument();
        expect(screen.getByText('Ingress domain is required.')).toBeInTheDocument();
        expect(screen.getByLabelText(/Project Title/i)).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText(/Project Name/i)).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText(/Ingress Domain/i)).toHaveAttribute('aria-invalid', 'true');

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
        expect(initialJson).not.toContain('"stack_id"');
    });

    it('requires an S3 storage connection step for sql-lakehouse and sends s3_storage_id on provision', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('SQL Lakehouse')).toBeInTheDocument();
        });

        // Select Lakehouse blueprint
        fireEvent.click(document.getElementById('blueprint-card-sql-lakehouse'));

        // Step 1 -> Step 2 (Target Project)
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        expect(screen.getAllByText('S3 Connection').length).toBeGreaterThan(0);
        expect(screen.getByText('Select Target Project')).toBeInTheDocument();
        await waitFor(() => {
            expect(document.getElementById('wizard-next-step2')).not.toBeDisabled();
        });

        // Step 2 -> Step 3 (DNS Setup) -> Step 4 (S3 Connection)
        fireEvent.click(document.getElementById('wizard-next-step2'));
        expect(screen.getByText('Configure DNS CNAME Record')).toBeInTheDocument();
        fireEvent.click(document.getElementById('wizard-dns-next-btn'));
        expect(screen.getByText('Register S3 Storage Connection')).toBeInTheDocument();
        expect(screen.getByTestId('dynamic-form-/s3_storages')).toBeInTheDocument();
        expect(document.getElementById('wizard-next-s3')).toBeDisabled();

        // Register new S3 storage
        mockS3Storages = [{ id: 40, title: 'Lakehouse MinIO', region: 'us-east-1', endpoint_url: 'http://minio:9000' }];
        fireEvent.click(screen.getByTestId('submit-form-/s3_storages'));
        await waitFor(() => {
            expect(mockFetchS3Storages).toHaveBeenCalled();
            expect(mockShowSuccess).toHaveBeenCalledWith('S3 storage connection created');
        });

        // Next: Configure is now enabled
        await waitFor(() => {
            expect(document.getElementById('wizard-next-s3')).not.toBeDisabled();
        });
        fireEvent.click(document.getElementById('wizard-next-s3'));

        // Configure stage shows per-service resource breakdown and allows editing allocations
        const presetDetails = document.getElementById('wizard-preset-details');
        expect(presetDetails).toHaveTextContent('HMS PostgreSQL');
        expect(document.getElementById('wizard-alloc-pgsql_hms-cpu-req')).toHaveValue(0.25);
        expect(document.getElementById('wizard-alloc-pgsql_hms-storage')).toHaveValue('5Gi');

        fireEvent.click(document.getElementById('wizard-preset-standard'));
        expect(document.getElementById('wizard-alloc-pgsql_hms-storage')).toHaveValue('20Gi');
        expect(document.getElementById('wizard-alloc-pgsql_hms-cpu-req')).toHaveValue(0.5);

        // Modify allocation
        fireEvent.change(document.getElementById('wizard-alloc-pgsql_hms-storage'), { target: { value: '50Gi' } });
        fireEvent.change(document.getElementById('wizard-alloc-hms-replicas'), { target: { value: '3' } });

        apiClient.post.mockResolvedValueOnce({
            data: {
                data: {
                    data_platform_id: 2,
                    data_platform_route: '/data-platforms/2',
                    deploy_state: {
                        status: 'in_progress',
                        steps: {
                            pgsql_hms: { status: 'completed' },
                            hms: { status: 'pending' },
                        },
                    },
                    services: [
                        { id: 201, step_key: 'pgsql_hms', label: 'HMS PostgreSQL', title: 'STARTER HMS PG', route: '/platform/pgsql/201' },
                        { id: 202, step_key: 'hms', label: 'Hive Metastore', title: 'STARTER HMS', route: '/platform/hive-metastore/202' },
                    ],
                },
            },
        });

        fireEvent.click(screen.getByRole('button', { name: /Review & Provision/i }));
        fireEvent.click(document.getElementById('wizard-provision-submit-btn'));

        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/fleet/_provision-blueprint',
                expect.objectContaining({
                    blueprint_id: 'sql-lakehouse',
                    project_id: 3,
                    s3_storage_id: 40,
                    size_preset: 'standard',
                    step_overrides: {
                        pgsql_hms: { storage_size: '50Gi' },
                        hms: { replica_count: 3 },
                    },
                }),
                { headers: { 'X-Project-ID': '3' } }
            );
            expect(document.getElementById('wizard-service-badge-pgsql_hms')).toHaveAttribute('data-status', 'completed');
            expect(document.getElementById('wizard-service-badge-pgsql_hms')).not.toHaveTextContent('1');
            expect(document.getElementById('wizard-service-badge-hms')).toHaveAttribute('data-status', 'pending');
            expect(document.getElementById('wizard-service-badge-hms')).toHaveTextContent('2');
        });
    });

    it('allows selecting an existing S3 storage connection for sql-lakehouse', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });
        mockS3Storages = [
            { id: 7, title: 'Primary S3', region: 'us-east-1', endpoint_url: 'https://s3.example.com' },
            { id: 8, title: 'Archive S3', region: 'eu-west-1', endpoint_url: 'https://s3-eu.example.com' },
        ];

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('SQL Lakehouse')).toBeInTheDocument();
        });

        fireEvent.click(document.getElementById('blueprint-card-sql-lakehouse'));
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        await waitFor(() => {
            expect(document.getElementById('wizard-next-step2')).not.toBeDisabled();
        });
        fireEvent.click(document.getElementById('wizard-next-step2'));
        fireEvent.click(document.getElementById('wizard-dns-next-btn'));

        expect(screen.getByText('Select S3 Storage Connection')).toBeInTheDocument();
        fireEvent.click(document.getElementById('wizard-s3-8'));
        fireEvent.click(document.getElementById('wizard-next-s3'));

        // Configure stage shows per-service resource breakdown and updates on preset switch
        const presetDetails = document.getElementById('wizard-preset-details');
        expect(presetDetails).toHaveTextContent('HMS PostgreSQL');
        expect(document.getElementById('wizard-alloc-pgsql_hms-cpu-req')).toHaveValue(0.25);
        expect(document.getElementById('wizard-alloc-pgsql_hms-storage')).toHaveValue('5Gi');

        fireEvent.click(document.getElementById('wizard-preset-standard'));
        expect(document.getElementById('wizard-alloc-pgsql_hms-storage')).toHaveValue('20Gi');
        expect(document.getElementById('wizard-alloc-pgsql_hms-cpu-req')).toHaveValue(0.5);

        fireEvent.click(screen.getByRole('button', { name: /Review & Provision/i }));
        expect(screen.getByText('Archive S3')).toBeInTheDocument();

        fireEvent.click(document.getElementById('wizard-provision-submit-btn'));
        await waitFor(() => {
            expect(apiClient.post).toHaveBeenCalledWith(
                '/fleet/_provision-blueprint',
                expect.objectContaining({
                    blueprint_id: 'sql-lakehouse',
                    project_id: 3,
                    s3_storage_id: 8,
                }),
                { headers: { 'X-Project-ID': '3' } }
            );
        });
    });

    it('prompts for ingress_domain and auto-triggers sync when an existing project lacks ingress_domain', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Legacy Project', name: 'legacy', k8s_cluster_id: 1 }];
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'offline' },
                wildcard_certificate: { status: 'offline' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(document.getElementById('wizard-missing-ingress-card')).toBeInTheDocument();
        });
        expect(document.getElementById('wizard-next-step2')).toBeDisabled();

        // Enter invalid domain first
        fireEvent.change(document.getElementById('wizard-inline-ingress-input'), { target: { value: 'not a domain' } });
        fireEvent.click(document.getElementById('wizard-save-ingress-domain-btn'));
        expect(mockUpdateProject).not.toHaveBeenCalled();

        // Enter valid domain and save -> auto-triggers sync
        fireEvent.change(document.getElementById('wizard-inline-ingress-input'), { target: { value: 'apps.example.com' } });
        fireEvent.click(document.getElementById('wizard-save-ingress-domain-btn'));

        await waitFor(() => {
            expect(mockUpdateProject).toHaveBeenCalledWith('3', { ingress_domain: 'apps.example.com' });
            expect(mockExecuteProjectAction).toHaveBeenCalledWith('3', 'sync_project_integrations');
        });
    });

    it('blocks proceeding past Target Project when synced but LoadBalancer IP is still pending', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: [] }],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(document.getElementById('wizard-waiting-lb-banner')).toBeInTheDocument();
        });
        expect(document.getElementById('wizard-next-step2')).toBeDisabled();
    });

    it('defaults to the first blueprint in the list even when managed-postgresql is present later', async () => {
        apiClient.get.mockImplementation((url) => {
            if (url === '/fleet/_blueprints') {
                return Promise.resolve({
                    data: {
                        data: [SAMPLE_BLUEPRINTS[1], SAMPLE_BLUEPRINTS[0]],
                    },
                });
            }
            if (url === '/s3-storages') {
                return Promise.resolve({ data: { data: [{ id: 1, title: 'Default S3' }] } });
            }
            if (url === '/git-repos') {
                return Promise.resolve({ data: { data: [] } });
            }
            if (url === '/clusters') {
                return Promise.resolve({ data: { data: mockClusters } });
            }
            if (url === '/stacks') {
                return Promise.resolve({ data: { data: mockStacks } });
            }
            return Promise.resolve({ data: { data: [] } });
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('SQL Lakehouse')).toBeInTheDocument();
        });

        const firstCard = document.getElementById('blueprint-card-sql-lakehouse');
        const pgsqlCard = document.getElementById('blueprint-card-managed-postgresql');
        expect(firstCard.className).toContain('border-blue-500');
        expect(pgsqlCard.className).not.toContain('border-blue-500');
    });

    it('blocks proceeding past Target Project when the project k8s cluster integrations are not synced and allows syncing them', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetClusterState.mockResolvedValue({
            status: 'online',
            argocd_installed: false,
            integrations_status: {
                argocd: { status: 'offline' },
            },
        });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(screen.getByText('Cluster Core Integrations Need Sync')).toBeInTheDocument();
        });
        expect(document.getElementById('wizard-next-step2')).toBeDisabled();

        mockGetClusterState.mockResolvedValueOnce(SYNCED_CLUSTER_STATE);
        fireEvent.click(document.getElementById('wizard-target-cluster-sync-btn'));

        await waitFor(() => {
            expect(mockExecuteClusterAction).toHaveBeenCalledWith('1', 'sync_core_integrations');
            expect(document.getElementById('wizard-next-step2')).not.toBeDisabled();
        });
    });

    it('blocks proceeding past Target Project when the project k8s cluster is offline', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetClusterState.mockResolvedValue({
            status: 'offline',
        });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'offline' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(document.getElementById('wizard-target-cluster-offline-alert')).toBeInTheDocument();
        });
        expect(document.getElementById('wizard-next-step2')).toBeDisabled();
        expect(mockExecuteClusterAction).not.toHaveBeenCalled();
        expect(mockExecuteProjectAction).not.toHaveBeenCalled();
    });

    it('auto-triggers cluster sync first and only triggers project sync once cluster sync is ok', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetClusterState.mockResolvedValue({
            status: 'online',
            argocd_installed: false,
            integrations_status: {
                argocd: { status: 'offline' },
            },
        });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'offline' },
                argocd_project: { status: 'offline' },
                self_signed_issuer: { status: 'offline' },
                trusted_certs: { status: 'offline' },
                container_registries: { status: 'offline' },
                envoy_gateway: { status: 'offline' },
                wildcard_certificate: { status: 'offline' },
                citadel_project_integrations: { status: 'offline' },
            },
            ingress_ports: [],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        // Cluster sync should be triggered first; project sync must NOT be triggered yet
        mockGetClusterState.mockResolvedValueOnce({
            status: 'online',
            argocd_installed: false,
            integrations_status: {
                argocd: { status: 'offline' },
            },
        });
        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(mockExecuteClusterAction).toHaveBeenCalledWith('1', 'sync_core_integrations');
        });
        expect(mockExecuteProjectAction).not.toHaveBeenCalled();

        // Once cluster sync completes ok, project integration sync should auto-trigger
        mockGetClusterState.mockResolvedValue(SYNCED_CLUSTER_STATE);
        fireEvent.click(document.getElementById('wizard-target-cluster-sync-btn'));

        await waitFor(() => {
            expect(mockExecuteProjectAction).toHaveBeenCalledWith('3', 'sync_project_integrations');
        });
    });

    it('does not auto-trigger project sync when cluster sync has errors', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetClusterState.mockResolvedValue({
            status: 'online',
            sync_state: { status: 'error', total: 1, completed: 0, tasks: {} },
            integrations_status: {
                argocd: { status: 'error' },
            },
        });
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'offline' },
            },
            ingress_ports: [],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));

        await waitFor(() => {
            expect(screen.getByText('Cluster Core Integrations Need Sync')).toBeInTheDocument();
        });
        expect(mockExecuteClusterAction).not.toHaveBeenCalled();
        expect(mockExecuteProjectAction).not.toHaveBeenCalled();
    });

    it('defaults resource name prefix to bp-<random> on the Configure step', async () => {
        mockClusters = [{ id: 1, title: 'Prod Cluster', type: 'remote' }];
        mockHookProjects = [{ id: 3, title: 'Analytics', name: 'analytics', k8s_cluster_id: 1, ingress_domain: 'apps.example.com' }];
        mockGetProjectState.mockResolvedValue({
            cluster: { status: 'online' },
            integrations_status: {
                namespace: { status: 'online' },
                argocd_project: { status: 'online' },
                self_signed_issuer: { status: 'online' },
                trusted_certs: { status: 'online' },
                container_registries: { status: 'online' },
                envoy_gateway: { status: 'online' },
                wildcard_certificate: { status: 'online' },
                citadel_project_integrations: { status: 'online' },
            },
            ingress_ports: [{ name: 'envoy', port: 443, load_balancer_ips: ['203.0.113.10'] }],
        });

        render(
            <MemoryRouter>
                <BlueprintWizardPage />
            </MemoryRouter>
        );

        await waitFor(() => {
            expect(screen.getByText('Managed PostgreSQL')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /Next: Target Project/i }));
        await waitFor(() => {
            expect(document.getElementById('wizard-next-step2')).not.toBeDisabled();
        });
        fireEvent.click(document.getElementById('wizard-next-step2'));
        fireEvent.click(document.getElementById('wizard-dns-next-btn'));

        await waitFor(() => {
            expect(document.getElementById('wizard-name-prefix')).toBeInTheDocument();
        });
        expect(document.getElementById('wizard-name-prefix').value).toMatch(/^bp-[a-z0-9]{4}$/);
    });
});
