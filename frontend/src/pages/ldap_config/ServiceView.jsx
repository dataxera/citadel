// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { BookA, FolderTree } from 'lucide-react';
import PanelCard from '../../components/PanelCard';
import ConfigServiceView, {
    ConfigKeyValueRow,
    ConfigCopyableValue,
    SecretStatusBadge,
} from '../../components/ConfigServiceView';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';

/**
 * Detail page for an LDAP Configuration with Overview and Configuration tabs.
 */
const ServiceView = ({
    darkMode,
    selectedProject,
    config,
    ldapConfigsHook,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
}) => {
    const { fetchConfigs, testConnection } = ldapConfigsHook;

    if (!config) return null;

    const handleTestConnection = (formData, projectId = null) => {
        const payload = {
            ...formData,
            storage_id: config.id,
        };
        if (projectId) {
            payload.project_id = projectId;
        }
        return testConnection(payload);
    };

    const renderOverviewTab = () => (
        <div className="space-y-6">
            <PanelCard
                darkMode={darkMode}
                icon={BookA}
                iconColorClass="text-violet-400"
                iconBgClass="bg-violet-500/10"
                title="Directory Connection"
            >
                <ConfigKeyValueRow label="Server URL">
                    <ConfigCopyableValue value={config.server_url} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Verify SSL" value={config.verify_ssl ? 'Enabled' : 'Disabled'} />
                <ConfigKeyValueRow label="Bind DN" value={config.bind_dn} mono />
                <ConfigKeyValueRow label="Bind Password">
                    <SecretStatusBadge isSet={Boolean(config.bind_password)} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Description" value={config.description} />
            </PanelCard>

            <PanelCard
                darkMode={darkMode}
                icon={FolderTree}
                iconColorClass="text-blue-400"
                iconBgClass="bg-blue-500/10"
                title="User & Group Search Mapping"
            >
                <ConfigKeyValueRow label="User Search Base" value={config.user_search_base} mono />
                <ConfigKeyValueRow label="User Search Filter" value={config.user_search_filter} mono />
                <ConfigKeyValueRow label="Username Attribute" value={config.username_attr} mono />
                <ConfigKeyValueRow label="Group Search Base" value={config.group_search_base} mono />
                <ConfigKeyValueRow label="Group Search Filter" value={config.group_search_filter} mono />
                <ConfigKeyValueRow label="Group Member Attribute" value={config.group_member_attr} mono />
                <ConfigKeyValueRow label="User Group Attribute" value={config.user_group_attr} mono />
            </PanelCard>
        </div>
    );

    return (
        <ConfigServiceView
            darkMode={darkMode}
            item={config}
            entityPath="/ldap_configs"
            icon={BookA}
            iconClassName="text-violet-400"
            selectedProject={selectedProject}
            onBack={onBack}
            initialTab={initialTab}
            configurationTitle="LDAP Configuration"
            metaContent={
                <span className="text-xs font-mono text-slate-500 dark:text-slate-400 truncate max-w-md">
                    {config.server_url}
                </span>
            }
            renderOverviewTab={renderOverviewTab}
            onRefreshData={() => fetchConfigs?.()}
            onTestConnection={handleTestConnection}
        />
    );
};

export default ServiceView;
