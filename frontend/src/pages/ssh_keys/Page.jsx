// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Key } from 'lucide-react';
import { useOutletContext, useMatch, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useSSHKeys } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const SSHKeysPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch('/ssh-keys/new'));
    const sshKeysHook = useSSHKeys();

    const handleSelectKey = (keyItem, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`/ssh-keys/${keyItem.id}${suffix}`);
    };

    const handleBack = () => {
        navigate('/ssh-keys');
    };

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="Generate New SSH Key"
                description="Manage secure SSH keys. Keys are automatically generated and cannot be manually modified."
                breadcrumbParent="SSH Keys"
                icon={Key}
                entityPath="/ssh_keys"
                initialData={{
                    algorithm: 'rsa',
                    key_size: 4096,
                    project_id: selectedProject?.id,
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    await sshKeysHook.fetchKeys?.();
                    navigate(created?.id ? `/ssh-keys/${created.id}` : '/ssh-keys');
                }}
            />
        );
    }

    if (id) {
        const sshKey = sshKeysHook.keys.find((k) => String(k.id) === String(id));

        if (!sshKey) {
            if (sshKeysHook.loading) {
                return <ResourceLoading message="Loading SSH key..." />;
            }
            return (
                <ResourceNotFound
                    title="SSH Key Not Found"
                    description="The requested SSH key could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                selectedProject={selectedProject}
                sshKey={sshKey}
                sshKeysHook={sshKeysHook}
                initialTab={searchParams.get('tab') || DEFAULT_SERVICE_TAB}
                onBack={handleBack}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            sshKeysHook={sshKeysHook}
            onSelectKey={handleSelectKey}
        />
    );
};

export default SSHKeysPage;
