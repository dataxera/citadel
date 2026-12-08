// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import S3ServiceView from '../s3_storage/ServiceView';
import GitRepoServiceView from '../git_repos/ServiceView';
import ContainerRegistryServiceView from '../container_registries/ServiceView';
import LdapServiceView from '../ldap_config/ServiceView';
import SmtpServiceView from '../smtp_config/ServiceView';
import SSHKeyServiceView from '../ssh_keys/ServiceView';
import TrustedCertServiceView from '../trusted_certs/ServiceView';
import GitRepoListingView from '../git_repos/ListingView';

vi.mock('react-router-dom', async () => {
    const actual = await vi.importActual('react-router-dom');
    return {
        ...actual,
        useOutletContext: () => ({
            darkMode: false,
            projects: [{ id: 1, name: 'analytics', title: 'Analytics' }],
            selectedProject: { id: 1, name: 'analytics', title: 'Analytics' },
        }),
    };
});

vi.mock('../../hooks/usePermissions', () => ({
    useResourcePermissions: () => ({
        canCreate: true,
        canUpdate: true,
        canDelete: true,
        canExecute: true,
    }),
}));

vi.mock('../../providers/NotificationProvider', () => ({
    useNotification: () => ({
        showSuccess: vi.fn(),
        showError: vi.fn(),
    }),
}));

vi.mock('../../components/DynamicForm', () => ({
    default: ({ entityPath, mode, initialData, renderExtraActions }) => (
        <div data-testid="mock-dynamic-form" data-entity-path={entityPath} data-mode={mode}>
            <span>Form for {initialData?.name}</span>
            {renderExtraActions && renderExtraActions(initialData)}
        </div>
    ),
}));

vi.mock('../../components/ProbeTestControls', () => ({
    default: ({ onTest, formData }) => (
        <button type="button" onClick={() => onTest(formData, 1)}>
            Test Connection
        </button>
    ),
}));

describe('Configuration Service Views (Overview & Configuration tabs)', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('renders S3 Storage browser in Overview tab and edit form in Configuration tab', async () => {
        const browseStorage = vi.fn().mockResolvedValue({
            items: [{ name: 'lakehouse-bucket', creation_date: '2026-01-01T00:00:00Z' }],
        });
        const testConnection = vi.fn().mockResolvedValue({ message: 'S3 OK' });

        render(
            <MemoryRouter>
                <S3ServiceView
                    darkMode={false}
                    browsingStorage={{ id: 5, name: 'minio-main', title: 'MinIO Main', region: 'us-east-1', project_id: 1 }}
                    s3Storages={{
                        browseStorage,
                        uploadFile: vi.fn(),
                        downloadFile: vi.fn(),
                        deleteFile: vi.fn(),
                        fetchStorages: vi.fn(),
                        testConnection,
                    }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByRole('tab', { name: 'Configuration' })).toBeInTheDocument();

        await waitFor(() => {
            expect(screen.getByText('lakehouse-bucket')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));

        const form = screen.getByTestId('mock-dynamic-form');
        expect(form).toHaveAttribute('data-entity-path', '/s3_storages');
        expect(form).toHaveAttribute('data-mode', 'edit');

        fireEvent.click(screen.getByRole('button', { name: 'Test Connection' }));
        await waitFor(() => {
            expect(testConnection).toHaveBeenCalledWith(expect.objectContaining({
                storage_id: 5,
                probe_project_id: 1,
            }));
        });
    });

    it('renders Git Repository overview and configuration tab', async () => {
        const testConnection = vi.fn().mockResolvedValue({ message: 'Git OK' });

        render(
            <MemoryRouter>
                <GitRepoServiceView
                    darkMode={false}
                    repo={{
                        id: 2,
                        name: 'dags-repo',
                        title: 'DAGs Repo',
                        url: 'https://github.com/org/dags.git',
                        username: 'git-bot',
                        password: '__REDACTED__',
                        project_id: 1,
                    }}
                    gitReposHook={{ fetchRepos: vi.fn(), testConnection }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByText('Repository Connection')).toBeInTheDocument();
        expect(screen.getAllByText('https://github.com/org/dags.git').length).toBeGreaterThan(0);
        expect(screen.getByText('Configured (Redacted)')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/git_repos');
    });

    it('renders Container Registry overview and configuration tab', () => {
        render(
            <MemoryRouter>
                <ContainerRegistryServiceView
                    darkMode={false}
                    registry={{
                        id: 3,
                        name: 'harbor',
                        title: 'Harbor Registry',
                        url: 'https://harbor.example.com',
                        username: 'robot$citadel',
                        password: '__REDACTED__',
                        project_id: 1,
                    }}
                    registriesHook={{ fetchRegistries: vi.fn(), testConnection: vi.fn() }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByText('Registry Endpoint')).toBeInTheDocument();
        expect(screen.getByText('robot$citadel')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/container_registries');
    });

    it('renders LDAP Config overview and configuration tab', () => {
        render(
            <MemoryRouter>
                <LdapServiceView
                    darkMode={false}
                    config={{
                        id: 4,
                        name: 'corp-ldap',
                        title: 'Corporate LDAP',
                        server_url: 'ldaps://ldap.example.com:636',
                        verify_ssl: true,
                        user_search_base: 'ou=users,dc=example,dc=com',
                        user_search_filter: '(uid={0})',
                        username_attr: 'uid',
                        project_id: 1,
                    }}
                    ldapConfigsHook={{ fetchConfigs: vi.fn(), testConnection: vi.fn() }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByText('Directory Connection')).toBeInTheDocument();
        expect(screen.getByText('ou=users,dc=example,dc=com')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/ldap_configs');
    });

    it('renders SMTP Config overview and configuration tab', () => {
        render(
            <MemoryRouter>
                <SmtpServiceView
                    darkMode={false}
                    config={{
                        id: 6,
                        name: 'corp-smtp',
                        title: 'Corporate SMTP',
                        host: 'smtp.example.com',
                        port: 587,
                        encryption: 'starttls',
                        verify_ssl: true,
                        from_email: 'noreply@example.com',
                        project_id: 1,
                    }}
                    smtpConfigsHook={{ fetchConfigs: vi.fn(), testConnection: vi.fn() }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByText('Mail Server Settings')).toBeInTheDocument();
        expect(screen.getByText('smtp.example.com')).toBeInTheDocument();
        expect(screen.getByText('noreply@example.com')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/smtp_configs');
    });

    it('renders SSH Key overview with public key and configuration tab', () => {
        render(
            <MemoryRouter>
                <SSHKeyServiceView
                    darkMode={false}
                    sshKey={{
                        id: 7,
                        name: 'deploy-key',
                        title: 'Deploy Key',
                        algorithm: 'rsa',
                        key_size: 4096,
                        public_key: 'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQC test@citadel',
                        project_id: 1,
                    }}
                    sshKeysHook={{ fetchKeys: vi.fn() }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        expect(screen.getByText('SSH Key Details')).toBeInTheDocument();
        expect(screen.getByText('ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQC test@citadel')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/ssh_keys');
    });

    it('renders Trusted Certificate decoded overview and configuration tab', async () => {
        const decodeCert = vi.fn().mockResolvedValue({
            is_valid: true,
            subject: { commonName: 'corp.internal' },
            issuer: { commonName: 'Corp Root CA' },
            sans: ['corp.internal'],
            valid_from: '2026-01-01T00:00:00Z',
            valid_to: '2027-01-01T00:00:00Z',
            serial_number: '123456',
            signature_algorithm: 'sha256WithRSAEncryption',
            version: 'v3',
        });

        render(
            <MemoryRouter>
                <TrustedCertServiceView
                    darkMode={false}
                    browsingCert={{
                        id: 8,
                        name: 'corp-ca',
                        title: 'Corp CA',
                        certificate: '-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----',
                        project_id: 1,
                    }}
                    certsHook={{ decodeCert, fetchCerts: vi.fn() }}
                    onBack={vi.fn()}
                />
            </MemoryRouter>,
        );

        await waitFor(() => {
            expect(screen.getByText('Certificate is Active & Valid')).toBeInTheDocument();
        });
        expect(screen.getByText('PEM Certificate Content')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('tab', { name: 'Configuration' }));
        expect(screen.getByTestId('mock-dynamic-form')).toHaveAttribute('data-entity-path', '/trusted_certs');
    });

    it('navigates to Overview on item click and Configuration tab on edit click in ListingView', () => {
        const onSelectRepo = vi.fn();
        const repo = { id: 11, name: 'repo-1', title: 'Repo 1', url: 'https://github.com/a/b.git', project_id: 1 };

        render(
            <MemoryRouter>
                <GitRepoListingView
                    darkMode={false}
                    selectedProject={{ id: 1, name: 'analytics' }}
                    gitReposHook={{
                        repos: [repo],
                        loading: false,
                        deleteRepo: vi.fn(),
                        fetchRepos: vi.fn(),
                    }}
                    onSelectRepo={onSelectRepo}
                />
            </MemoryRouter>,
        );

        fireEvent.click(screen.getByText('Repo 1'));
        expect(onSelectRepo).toHaveBeenCalledWith(repo);

        fireEvent.click(screen.getByTitle('Edit'));
        expect(onSelectRepo).toHaveBeenCalledWith(repo, 'configure');
    });
});
