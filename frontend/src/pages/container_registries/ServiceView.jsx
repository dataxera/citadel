// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Layers, KeyRound } from 'lucide-react';
import PanelCard from '../../components/PanelCard';
import ConfigServiceView, {
    ConfigKeyValueRow,
    ConfigCopyableValue,
    SecretStatusBadge,
} from '../../components/ConfigServiceView';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';

/**
 * Detail page for a Container Registry connection with Overview and Configuration tabs.
 */
const ServiceView = ({
    darkMode,
    selectedProject,
    registry,
    registriesHook,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
}) => {
    const { fetchRegistries, testConnection } = registriesHook;

    if (!registry) return null;

    const handleTestConnection = (formData, probeProjectId = null) => {
        const payload = {
            ...formData,
            registry_id: registry.id,
        };
        if (probeProjectId) {
            payload.probe_project_id = probeProjectId;
        }
        return testConnection(payload);
    };

    const renderOverviewTab = () => (
        <div className="space-y-6">
            <PanelCard
                darkMode={darkMode}
                icon={Layers}
                iconColorClass="text-cyan-400"
                iconBgClass="bg-cyan-500/10"
                title="Registry Endpoint"
            >
                <ConfigKeyValueRow label="Registry URL">
                    <ConfigCopyableValue value={registry.url} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Description" value={registry.description} />
            </PanelCard>

            <PanelCard
                darkMode={darkMode}
                icon={KeyRound}
                iconColorClass="text-blue-400"
                iconBgClass="bg-blue-500/10"
                title="Authentication"
            >
                <ConfigKeyValueRow label="Username" value={registry.username} mono />
                <ConfigKeyValueRow label="Password / Token">
                    <SecretStatusBadge isSet={Boolean(registry.password)} />
                </ConfigKeyValueRow>
            </PanelCard>
        </div>
    );

    return (
        <ConfigServiceView
            darkMode={darkMode}
            item={registry}
            entityPath="/container_registries"
            icon={Layers}
            iconClassName="text-cyan-400"
            selectedProject={selectedProject}
            onBack={onBack}
            initialTab={initialTab}
            configurationTitle="Container Registry Configuration"
            metaContent={
                <span className="text-xs font-mono text-slate-500 dark:text-slate-400 truncate max-w-md">
                    {registry.url}
                </span>
            }
            renderOverviewTab={renderOverviewTab}
            onRefreshData={() => fetchRegistries?.()}
            onTestConnection={handleTestConnection}
        />
    );
};

export default ServiceView;
