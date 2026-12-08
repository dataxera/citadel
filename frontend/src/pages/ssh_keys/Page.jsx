/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React from 'react';
import { useOutletContext, useMatch, useNavigate } from 'react-router-dom';
import { Key } from 'lucide-react';
import { useSSHKeys } from '../../hooks/useResources';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ListingView from './ListingView';

const SSHKeysPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/ssh-keys/new'));
    const sshKeysHook = useSSHKeys();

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
                onBack={() => navigate('/ssh-keys')}
                onSuccess={async () => {
                    await sshKeysHook.fetchKeys?.();
                    navigate('/ssh-keys');
                }}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            sshKeysHook={sshKeysHook}
        />
    );
};

export default SSHKeysPage;
