// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Mail, Shield } from 'lucide-react';
import PanelCard from '../../components/PanelCard';
import ConfigServiceView, {
    ConfigKeyValueRow,
    ConfigCopyableValue,
    SecretStatusBadge,
} from '../../components/ConfigServiceView';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';

const ENCRYPTION_LABELS = {
    none: 'Plain (None)',
    starttls: 'STARTTLS',
    tls: 'SSL/TLS',
};

/**
 * Detail page for an SMTP Configuration with Overview and Configuration tabs.
 */
const ServiceView = ({
    darkMode,
    selectedProject,
    config,
    smtpConfigsHook,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
}) => {
    const { fetchConfigs, testConnection } = smtpConfigsHook;

    if (!config) return null;

    const handleTestConnection = (formData, projectId = null) => {
        const payload = {
            ...formData,
            config_id: config.id,
        };
        if (projectId) {
            payload.project_id = projectId;
        }
        return testConnection(payload);
    };

    const encryptionLabel = ENCRYPTION_LABELS[config.encryption] || (config.encryption || 'STARTTLS').toUpperCase();

    const renderOverviewTab = () => (
        <div className="space-y-6">
            <PanelCard
                darkMode={darkMode}
                icon={Mail}
                iconColorClass="text-amber-400"
                iconBgClass="bg-amber-500/10"
                title="Mail Server Settings"
            >
                <ConfigKeyValueRow label="SMTP Host">
                    <ConfigCopyableValue value={config.host} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Port" value={config.port} mono />
                <ConfigKeyValueRow label="Encryption" value={encryptionLabel} />
                <ConfigKeyValueRow label="Verify SSL" value={config.verify_ssl ? 'Enabled' : 'Disabled'} />
                <ConfigKeyValueRow label="Description" value={config.description} />
            </PanelCard>

            <PanelCard
                darkMode={darkMode}
                icon={Shield}
                iconColorClass="text-blue-400"
                iconBgClass="bg-blue-500/10"
                title="Authentication & Sender"
            >
                <ConfigKeyValueRow label="Username" value={config.username} mono />
                <ConfigKeyValueRow label="Password">
                    <SecretStatusBadge isSet={Boolean(config.password)} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="From Email">
                    <ConfigCopyableValue value={config.from_email} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="From Name" value={config.from_name} />
            </PanelCard>
        </div>
    );

    return (
        <ConfigServiceView
            darkMode={darkMode}
            item={config}
            entityPath="/smtp_configs"
            icon={Mail}
            iconClassName="text-amber-400"
            selectedProject={selectedProject}
            onBack={onBack}
            initialTab={initialTab}
            configurationTitle="SMTP Configuration"
            metaContent={
                <span className="text-xs font-mono text-slate-500 dark:text-slate-400 truncate max-w-md">
                    {config.host}:{config.port} ({config.from_email})
                </span>
            }
            renderOverviewTab={renderOverviewTab}
            onRefreshData={() => fetchConfigs?.()}
            onTestConnection={handleTestConnection}
        />
    );
};

export default ServiceView;
