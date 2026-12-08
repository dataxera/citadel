// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Layers } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ListingView = ({
    darkMode,
    selectedProject,
    registriesHook,
    onSelectRegistry,
}) => {
    const { registries, loading, deleteRegistry, fetchRegistries } = registriesHook;

    const renderSubtitle = (reg) => (
        <span>{reg.url}</span>
    );

    const renderBadges = (reg) => ([
        { text: reg.username ? 'AUTH' : 'ANONYMOUS', variant: 'dxc-badge-neutral' },
    ]);

    return (
        <GenericListingView
            title="Container Registry"
            description="Manage secure credentials and tokens for pulling container images from external OCI/Docker registries."
            items={registries}
            loading={loading}
            fetchItems={fetchRegistries}
            deleteItem={deleteRegistry}
            onSelectItem={(reg) => onSelectRegistry(reg)}
            onEditItem={(reg) => onSelectRegistry(reg, 'configure')}
            icon={Layers}
            entityPath="/container_registries"
            createConfig={{
                title: 'New Container Registry Connection',
                buttonText: 'New Registry',
                to: '/container-registries/new',
            }}
            searchPlaceholder="Search container registries..."
            emptyState={{
                title: 'No Container Registry connections found',
                description: 'Create your first Container Registry connection to get started.',
                icon: <Layers size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            deleteModalConfig={{
                title: 'Delete Container Registry Connection',
                message: 'Are you sure you want to delete this Container Registry connection? Applications using images from this registry might fail to pull updates.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title', 'url', 'username']}
        />
    );
};

export default ListingView;
