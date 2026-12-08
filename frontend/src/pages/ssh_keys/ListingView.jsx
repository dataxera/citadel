// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Key } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ListingView = ({
    darkMode,
    selectedProject,
    sshKeysHook,
    onSelectKey,
}) => {
    const { keys, loading, deleteKey, fetchKeys } = sshKeysHook;

    const renderSubtitle = (keyItem) => (
        <span className="uppercase text-slate-400 dark:text-slate-500 text-sm">
            {keyItem.algorithm} {keyItem.algorithm === 'rsa' ? `(${keyItem.key_size} bits)` : ''}
        </span>
    );

    return (
        <GenericListingView
            title="SSH Keys"
            description="Manage secure SSH keys. Keys are automatically generated and cannot be manually modified."
            items={keys}
            loading={loading}
            fetchItems={fetchKeys}
            deleteItem={deleteKey}
            onSelectItem={(keyItem) => onSelectKey(keyItem)}
            onEditItem={(keyItem) => onSelectKey(keyItem, 'configure')}
            icon={Key}
            entityPath="/ssh_keys"
            createConfig={{
                title: 'Generate New SSH Key',
                buttonText: 'New SSH Key',
                to: '/ssh-keys/new',
            }}
            searchPlaceholder="Search SSH Keys..."
            emptyState={{
                title: 'No SSH Keys found',
                description: 'Generate your first SSH Key connection to get started.',
                icon: <Key size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            deleteModalConfig={{
                title: 'Delete SSH Key',
                message: 'Are you sure you want to delete this SSH Key? Any Git connections using it will fail to authenticate.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title']}
        />
    );
};

export default ListingView;
