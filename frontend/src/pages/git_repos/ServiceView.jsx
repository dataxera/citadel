// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { GitBranch, KeyRound } from 'lucide-react';
import PanelCard from '../../components/PanelCard';
import ConfigServiceView, {
    ConfigKeyValueRow,
    ConfigCopyableValue,
    SecretStatusBadge,
} from '../../components/ConfigServiceView';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';

/**
 * Detail page for a Git Repository connection with Overview and Configuration tabs.
 */
const ServiceView = ({
    darkMode,
    selectedProject,
    repo,
    gitReposHook,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
}) => {
    const { fetchRepos, testConnection } = gitReposHook;

    if (!repo) return null;

    const urlLower = (repo.url || '').toLowerCase();
    const isSsh = urlLower.startsWith('git@') || urlLower.startsWith('ssh://') || urlLower.startsWith('git+ssh://');
    const hasCreds = repo.username || repo.password || repo.ssh_key_id;
    const authMode = isSsh || repo.ssh_key_id ? 'SSH Key' : (hasCreds ? 'HTTP / Token' : 'None');

    const handleTestConnection = (formData, probeProjectId = null) => {
        const payload = {
            ...formData,
            repo_id: repo.id,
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
                icon={GitBranch}
                iconColorClass="text-emerald-400"
                iconBgClass="bg-emerald-500/10"
                title="Repository Connection"
            >
                <ConfigKeyValueRow label="Repository URL">
                    <ConfigCopyableValue value={repo.url} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Authentication Method" value={authMode} />
                <ConfigKeyValueRow label="Description" value={repo.description} />
            </PanelCard>

            <PanelCard
                darkMode={darkMode}
                icon={KeyRound}
                iconColorClass="text-blue-400"
                iconBgClass="bg-blue-500/10"
                title="Credentials"
            >
                <ConfigKeyValueRow label="Username" value={repo.username} mono />
                <ConfigKeyValueRow label="Password / Token">
                    <SecretStatusBadge isSet={Boolean(repo.password)} />
                </ConfigKeyValueRow>
                <ConfigKeyValueRow
                    label="SSH Key ID"
                    value={repo.ssh_key_id != null ? `#${repo.ssh_key_id}` : null}
                    mono
                />
            </PanelCard>
        </div>
    );

    return (
        <ConfigServiceView
            darkMode={darkMode}
            item={repo}
            entityPath="/git_repos"
            icon={GitBranch}
            iconClassName="text-emerald-400"
            selectedProject={selectedProject}
            onBack={onBack}
            initialTab={initialTab}
            configurationTitle="Git Repository Configuration"
            metaContent={
                <span className="text-xs font-mono text-slate-500 dark:text-slate-400 truncate max-w-md">
                    {repo.url}
                </span>
            }
            renderOverviewTab={renderOverviewTab}
            onRefreshData={() => fetchRepos?.()}
            onTestConnection={handleTestConnection}
        />
    );
};

export default ServiceView;
