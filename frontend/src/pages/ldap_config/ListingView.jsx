// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { BookA } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ListingView = ({
    darkMode,
    selectedProject,
    ldapConfigsHook,
    onSelectConfig,
}) => {
    const { configs, loading, deleteConfig, fetchConfigs } = ldapConfigsHook;

    const renderSubtitle = (config) => (
        <span>{config.server_url}</span>
    );

    const renderBadges = (config) => ([
        { text: config.server_url?.startsWith('ldaps') ? 'LDAPS' : 'LDAP', variant: 'dxc-badge-neutral' },
    ]);

    return (
        <GenericListingView
            title="LDAP Configuration"
            description="Manage LDAP directory connections for user authentication and authorization across platforms."
            items={configs}
            loading={loading}
            fetchItems={fetchConfigs}
            deleteItem={deleteConfig}
            onSelectItem={(config) => onSelectConfig(config)}
            onEditItem={(config) => onSelectConfig(config, 'configure')}
            icon={BookA}
            entityPath="/ldap_configs"
            createConfig={{
                title: 'New LDAP Config',
                buttonText: 'New Config',
                to: '/ldap-configs/new',
            }}
            searchPlaceholder="Search LDAP configs..."
            emptyState={{
                title: 'No LDAP configurations found',
                description: selectedProject
                    ? `No LDAP configurations found in ${selectedProject.name}.`
                    : 'Create your first LDAP configuration to get started.',
                icon: <BookA size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            deleteModalConfig={{
                title: 'Delete LDAP Configuration',
                message: 'Are you sure you want to delete this LDAP configuration? This may affect authentication for projects using it.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title', 'server_url']}
        />
    );
};

export default ListingView;
