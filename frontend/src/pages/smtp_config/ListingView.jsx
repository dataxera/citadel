// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Mail } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ENCRYPTION_LABELS = {
    none: 'Plain',
    starttls: 'STARTTLS',
    tls: 'SSL/TLS',
};

const ListingView = ({
    darkMode,
    selectedProject,
    smtpConfigsHook,
    onSelectConfig,
}) => {
    const { configs, loading, deleteConfig, fetchConfigs } = smtpConfigsHook;

    const renderSubtitle = (config) => (
        <span>{config.host}:{config.port} ({config.from_email})</span>
    );

    const renderBadges = (config) => ([
        {
            text: ENCRYPTION_LABELS[config.encryption] || (config.encryption || 'STARTTLS').toUpperCase(),
            variant: 'dxc-badge-neutral',
        },
    ]);

    return (
        <GenericListingView
            title="SMTP Configuration"
            description="Manage SMTP mail server connections for sending notifications and alerts across platforms."
            items={configs}
            loading={loading}
            fetchItems={fetchConfigs}
            deleteItem={deleteConfig}
            onSelectItem={(config) => onSelectConfig(config)}
            onEditItem={(config) => onSelectConfig(config, 'configure')}
            icon={Mail}
            entityPath="/smtp_configs"
            createConfig={{
                title: 'New SMTP Config',
                buttonText: 'New Config',
                to: '/smtp-configs/new',
            }}
            searchPlaceholder="Search SMTP configs..."
            emptyState={{
                title: 'No SMTP configurations found',
                description: 'Create your first SMTP configuration to enable email notifications.',
                icon: <Mail size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            deleteModalConfig={{
                title: 'Delete SMTP Configuration',
                message: 'Are you sure you want to delete this SMTP configuration? Platforms relying on it will no longer be able to send emails.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title', 'host', 'from_email']}
        />
    );
};

export default ListingView;
