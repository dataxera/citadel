/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useCallback } from 'react';
import { HardDrive, ShieldCheck, Network, ScrollText, Database, Layers } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import { InternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import BackupsTab from './BackupsTab';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    foundationdb
}) => {
    const { getPlatformState, refreshPlatformState, updatePlatformState, fetchPlatforms, fetchActions, executeAction, deletePlatform } = foundationdb;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);

    const { showSuccess, showError } = useNotification();

    const pollPlatformState = useCallback(() => {
        if (!selectedPlatformId) return;
        getPlatformState(selectedPlatformId).then(setPlatformState).catch(console.error);
    }, [selectedPlatformId, getPlatformState]);

    useEffect(() => {
        if (!selectedPlatformId) {
            setPlatformState(null);
        }
    }, [selectedPlatformId]);

    useVisibilityPolling(pollPlatformState, Boolean(selectedPlatformId));

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
            showSuccess("Status refreshed");
        } finally {
            setIsRefreshing(false);
        }
    };

    const toggleActive = async () => {
        if (!selectedPlatformId || !platformState) return;
        setPlatformState({ ...platformState, active: true, status: 'pending', message: 'Triggering deployment...' });
        try {
            const response = await updatePlatformState(selectedPlatformId, { active: true });
            if (response) setPlatformState(response);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to trigger deployment: ${err.message}`);
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDecommission = async (name, options = {}) => {
        if (!selectedPlatformId) return;
        const force = Boolean(options?.force);
        setPlatformState({
            ...platformState,
            active: !force,
            status: force ? 'offline' : 'decommissioning',
            message: force ? 'Force decommissioning...' : 'Decommissioning...'
        });
        try {
            const response = await updatePlatformState(
                selectedPlatformId,
                { active: false, force },
                { 'X-RESOURCE-NAME': name }
            );
            if (response) setPlatformState(response);
            if (response?.status === 'decommissioning' || response?.active) {
                showSuccess('Decommissioning initiated. Waiting for resources to terminate...');
            } else {
                showSuccess(force ? 'FoundationDB cluster force-decommissioned successfully' : 'FoundationDB cluster decommissioned successfully');
            }
            await handleRefresh();
        } catch (err) {
            let errorMsg = err.message;
            if (err.response?.data?.detail) {
                const detail = err.response.data.detail;
                if (Array.isArray(detail) && detail.length > 0) {
                    errorMsg = detail[0].msg || errorMsg;
                } else if (typeof detail === 'string') {
                    errorMsg = detail;
                }
            } else if (err.response?.data?.message) {
                errorMsg = err.response.data.message;
            }
            if (err.response?.status !== 422) {
                showError(`Failed to decommission: ${errorMsg}`);
            }
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDelete = async (name) => {
        if (!selectedPlatformId) return;
        try {
            await deletePlatform(selectedPlatformId, name);
            showSuccess('FoundationDB cluster deleted successfully');
            if (onBack) onBack();
        } catch (err) {
            let errorMsg = err.message;
            if (err.response?.data?.detail) {
                const detail = err.response.data.detail;
                if (Array.isArray(detail) && detail.length > 0) {
                    errorMsg = detail[0].msg || errorMsg;
                } else if (typeof detail === 'string') {
                    errorMsg = detail;
                }
            } else if (err.response?.data?.message) {
                errorMsg = err.response.data.message;
            }
            if (err.response?.status !== 422) {
                showError(`Failed to delete cluster: ${errorMsg}`);
            }
        }
    };

    const renderOverviewHeader = () => {
        if (!selectedPlatform) return null;

        const redundancyMode = selectedPlatform.redundancy_mode || 'double';
        const statelessValue = selectedPlatform.stateless_count === -1
            ? 'Auto'
            : (selectedPlatform.stateless_count ?? '—');
        const statelessSubtitle = selectedPlatform.stateless_count === -1
            ? 'Managed by operator (-1)'
            : 'Proxies & resolvers';

        const stats = [
            {
                id: 'fdb-stat-redundancy',
                label: 'Redundancy Mode',
                value: redundancyMode.charAt(0).toUpperCase() + redundancyMode.slice(1),
                subtitle: 'Replication policy',
                icon: <ShieldCheck size={16} />,
                iconClass: 'bg-emerald-500/10 text-emerald-500',
            },
            {
                id: 'fdb-stat-controllers',
                label: 'Cluster Controllers',
                value: selectedPlatform.cluster_controller_count ?? '—',
                subtitle: 'Control plane',
                icon: <Network size={16} />,
                iconClass: 'bg-blue-500/10 text-blue-500',
            },
            {
                id: 'fdb-stat-logs',
                label: 'Log Processes',
                value: selectedPlatform.log_count ?? '—',
                subtitle: selectedPlatform.log_storage_size
                    ? `Tx logs · ${selectedPlatform.log_storage_size}`
                    : 'Transaction logs',
                icon: <ScrollText size={16} />,
                iconClass: 'bg-amber-500/10 text-amber-500',
            },
            {
                id: 'fdb-stat-storage',
                label: 'Storage Processes',
                value: selectedPlatform.storage_count ?? '—',
                subtitle: selectedPlatform.storage_size
                    ? `Key-value · ${selectedPlatform.storage_size}`
                    : 'Key-value storage',
                icon: <Database size={16} />,
                iconClass: 'bg-purple-500/10 text-purple-500',
            },
            {
                id: 'fdb-stat-stateless',
                label: 'Stateless Processes',
                value: statelessValue,
                subtitle: statelessSubtitle,
                icon: <Layers size={16} />,
                iconClass: 'bg-cyan-500/10 text-cyan-500',
            },
        ];

        return (
            <div
                id="foundationdb-cluster-topology-overview"
                className="dxc-fdb-overview-topology grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4"
            >
                {stats.map(({ id, label, value, subtitle, icon, iconClass }) => (
                    <div
                        key={id}
                        id={id}
                        className="dxc-fdb-stat-card p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 flex flex-col justify-between gap-3"
                    >
                        <div className="flex items-center justify-between gap-2">
                            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                                {label}
                            </span>
                            <div className={`p-2 rounded-xl shrink-0 ${iconClass}`}>
                                {icon}
                            </div>
                        </div>
                        <div>
                            <div className="text-2xl font-bold text-slate-900 dark:text-white tabular-nums leading-tight">
                                {value}
                            </div>
                            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate">
                                {subtitle}
                            </p>
                        </div>
                    </div>
                ))}
            </div>
        );
    };

    const renderConnectTab = () => {
        const ns = platformState?.namespace || platformState?.extra_data?.namespace || 'default';
        const cmName = platformState?.config_map_name || (selectedPlatform ? `${selectedPlatform.name}-config` : '');
        const endpoints = [];
        if (selectedPlatform) {
            endpoints.push({
                title: 'Cluster ConfigMap',
                subtitle: 'Kubernetes Reference',
                code: `${ns}/${cmName}`,
                description: 'ConfigMap containing the fdb.cluster file for Kubernetes clients and Doris MetaService.'
            });
        }

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={HardDrive}
                        endpoints={endpoints}
                    />
                )}
                {platformState?.connection_string && (
                    <CredentialBlock
                        darkMode={darkMode}
                        credentials={[
                            {
                                label: 'FDB Connection String',
                                value: platformState.connection_string,
                                isMasked: true,
                            },
                        ]}
                    />
                )}
            </div>
        );
    };

    return (
        <PlatformServiceView
            darkMode={darkMode}
            selectedPlatformId={selectedPlatformId}
            selectedPlatform={selectedPlatform}
            platformState={platformState}
            onBack={onBack}
            onRefresh={handleRefresh}
            fetchActions={fetchActions}
            executeAction={executeAction}
            isRefreshing={isRefreshing}
            onToggleActive={toggleActive}
            onDecommission={handleDecommission}
            onDelete={handleDelete}
            deleteModalTitle="Delete FoundationDB Cluster"
            deleteWarningText="Permanently delete this FoundationDB cluster and all associated storage. Dependent services like decoupled Doris clusters must be decommissioned first. This action cannot be undone."
            icon={HardDrive}
            iconClassName="text-amber-400"
            entityPath="/platform/foundationdb"
            fetchPlatforms={fetchPlatforms}
            overviewHeaderContent={renderOverviewHeader()}
            renderConnectTab={renderConnectTab}
            extraTabs={[
                {
                    id: 'backups',
                    label: 'Backups',
                    render: ({ setActiveTab }) => (
                        <BackupsTab
                            darkMode={darkMode}
                            platformId={selectedPlatformId}
                            selectedPlatform={selectedPlatform}
                            isActive={Boolean(platformState?.active)}
                            foundationdb={foundationdb}
                            onOpenConfigure={() => setActiveTab('configure')}
                        />
                    ),
                },
            ]}
            initialTab={initialTab}
            decommissionWarningText="Permanently delete all associated Kubernetes resources and data for this FoundationDB cluster. This action cannot be undone."
            notDeployedTitle="FoundationDB Not Deployed"
            notDeployedDescription="Deploy the FoundationDB cluster to provide transactional metadata storage."
            deployButtonText="DEPLOY FOUNDATIONDB"
        />
    );
};

export default ServiceView;
