/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
    HardDrive,
    ShieldCheck,
    Network,
    ScrollText,
    Database,
    Layers,
    ShieldAlert,
    ArrowUpRight,
    GitFork,
    ArrowRightLeft,
    ExternalLink,
    Briefcase,
} from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import Modal from '../../components/Modal';
import { InternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useProjects } from '../../hooks/useResources';
import BackupsTab from './BackupsTab';
import DisasterRecoveryTab from './DisasterRecoveryTab';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    foundationdb
}) => {
    const navigate = useNavigate();
    const { projects } = useProjects();
    const {
        getPlatformState,
        refreshPlatformState,
        updatePlatformState,
        fetchPlatforms,
        fetchActions,
        executeAction,
        deletePlatform,
        createReplica,
        promoteCluster,
        getDorisDependents,
    } = foundationdb;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [availableActions, setAvailableActions] = useState([]);
    const [isExecutingAction, setIsExecutingAction] = useState(null);

    const [createReplicaOpen, setCreateReplicaOpen] = useState(false);
    const [isCreatingReplica, setIsCreatingReplica] = useState(false);
    const [replicaForm, setReplicaForm] = useState({
        target_name: '',
        target_title: '',
        target_project_id: '',
        dr_tag: 'default',
        dr_agent_count: 2,
        replica_source_connection_string: '',
        log_storage_size: '10Gi',
        storage_size: '10Gi',
        deploy: true,
    });

    const [promoteModalOpen, setPromoteModalOpen] = useState(false);
    const [isPromoting, setIsPromoting] = useState(false);
    const [promoteRepointDependents, setPromoteRepointDependents] = useState(true);
    const [dependentDoris, setDependentDoris] = useState([]);
    const [loadingDependents, setLoadingDependents] = useState(false);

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

    useEffect(() => {
        if (selectedPlatformId && platformState?.active && platformState?.status !== 'decommissioning') {
            fetchActions(selectedPlatformId).then(setAvailableActions).catch(() => setAvailableActions([]));
        } else {
            setAvailableActions([]);
        }
    }, [selectedPlatformId, platformState?.active, platformState?.status, fetchActions]);

    const drStatus = platformState?.extra_data?.dr_state?.status;
    useEffect(() => {
        if (drStatus === 'completed' || drStatus === 'error') {
            fetchPlatforms();
        }
    }, [drStatus, fetchPlatforms]);

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
            await fetchPlatforms();
            showSuccess("Status refreshed");
        } finally {
            setIsRefreshing(false);
        }
    };

    const handleExecuteAction = async (actionName) => {
        if (!selectedPlatformId) return;
        setIsExecutingAction(actionName);
        try {
            await executeAction(selectedPlatformId, actionName);
            showSuccess(`Action ${actionName} triggered successfully`);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to trigger action ${actionName}: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsExecutingAction(null);
        }
    };

    const handleOpenCreateReplica = () => {
        if (!selectedPlatform) return;
        setReplicaForm({
            target_name: `${selectedPlatform.name}-dr`.slice(0, 32),
            target_title: `${selectedPlatform.title || selectedPlatform.name} (DR Replica)`,
            target_project_id: selectedPlatform.project_id || '',
            dr_tag: 'default',
            dr_agent_count: 2,
            replica_source_connection_string: '',
            log_storage_size: selectedPlatform.log_storage_size || '10Gi',
            storage_size: selectedPlatform.storage_size || '10Gi',
            deploy: true,
        });
        setCreateReplicaOpen(true);
    };

    const handleCreateReplicaSubmit = async (e) => {
        e.preventDefault();
        if (!selectedPlatformId) return;
        setIsCreatingReplica(true);
        try {
            const payload = {
                target_name: replicaForm.target_name.trim(),
                target_title: replicaForm.target_title.trim() || null,
                target_project_id: replicaForm.target_project_id ? Number(replicaForm.target_project_id) : null,
                dr_tag: replicaForm.dr_tag.trim() || 'default',
                dr_agent_count: Number(replicaForm.dr_agent_count) || 2,
                replica_source_connection_string: replicaForm.replica_source_connection_string.trim() || null,
                log_storage_size: replicaForm.log_storage_size.trim() || null,
                storage_size: replicaForm.storage_size.trim() || null,
                deploy: Boolean(replicaForm.deploy),
            };
            const created = await createReplica(selectedPlatformId, payload);
            showSuccess(`DR Replica '${created?.name || payload.target_name}' created`);
            setCreateReplicaOpen(false);
            if (created?.id) {
                navigate(`/platform/foundationdb/${created.id}`);
            }
        } catch (err) {
            showError(`Failed to create DR replica: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsCreatingReplica(false);
        }
    };

    useEffect(() => {
        if (!promoteModalOpen || !selectedPlatformId || !getDorisDependents) {
            return;
        }
        let cancelled = false;
        setLoadingDependents(true);
        setPromoteRepointDependents(true);
        getDorisDependents(selectedPlatformId)
            .then((items) => {
                if (!cancelled) setDependentDoris(Array.isArray(items) ? items : []);
            })
            .catch(() => {
                if (!cancelled) setDependentDoris([]);
            })
            .finally(() => {
                if (!cancelled) setLoadingDependents(false);
            });
        return () => {
            cancelled = true;
        };
    }, [promoteModalOpen, selectedPlatformId, getDorisDependents]);

    const handlePromoteSubmit = async () => {
        if (!selectedPlatformId) return;
        setIsPromoting(true);
        try {
            await promoteCluster(selectedPlatformId, {
                repoint_dependents: Boolean(promoteRepointDependents),
            });
            showSuccess('DR Replica promotion initiated');
            setPromoteModalOpen(false);
            await fetchPlatforms();
            await handleRefresh();
        } catch (err) {
            showError(`Failed to promote DR replica: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsPromoting(false);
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

    const isReplica = Boolean(selectedPlatform?.is_replica);
    const replicaSourceId = selectedPlatform?.replica_source_id;
    const replicaSourceCluster = isReplica && replicaSourceId
        ? (foundationdb?.platforms || []).find((p) => String(p.id) === String(replicaSourceId))
        : null;
    const replicaSourceProject = replicaSourceCluster
        ? (projects || []).find((proj) => String(proj.id) === String(replicaSourceCluster.project_id))
        : null;
    const replicaSourceDisplay = replicaSourceCluster
        ? (replicaSourceCluster.title || replicaSourceCluster.name)
        : replicaSourceId
            ? `Cluster #${replicaSourceId}`
            : selectedPlatform?.replica_source_connection_string
                ? 'External Connection String'
                : null;

    const replicaHeaderBadges = isReplica ? (
        <span
            id="foundationdb-header-replica-badge"
            className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 shrink-0"
            title="This FoundationDB cluster is a locked Disaster Recovery (DR) replica"
        >
            <GitFork size={12} />
            <span>DR Replica</span>
        </span>
    ) : null;

    const replicaHeaderMeta = isReplica && replicaSourceDisplay ? (
        replicaSourceId ? (
            <button
                id="foundationdb-header-replicating-source-btn"
                type="button"
                onClick={() => navigate(`/platform/foundationdb/${replicaSourceId}`)}
                className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 hover:bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/25 transition-colors cursor-pointer shrink-0"
                title={`Replicating from ${replicaSourceDisplay}${replicaSourceCluster?.name ? ` (${replicaSourceCluster.name})` : ''} — click to open source cluster`}
            >
                <ArrowRightLeft size={12} />
                <span>
                    Replicating:{' '}
                    <span className="font-bold">{replicaSourceDisplay}</span>
                    {replicaSourceCluster?.name && replicaSourceCluster?.title && replicaSourceCluster.title !== replicaSourceCluster.name && (
                        <span className="font-mono opacity-80 ml-1">({replicaSourceCluster.name})</span>
                    )}
                </span>
                <ExternalLink size={11} className="opacity-70" />
            </button>
        ) : (
            <span
                id="foundationdb-header-replicating-source"
                className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25 shrink-0"
            >
                <ArrowRightLeft size={12} />
                <span>Replicating: <span className="font-bold">{replicaSourceDisplay}</span></span>
            </span>
        )
    ) : null;

    const replicaOverviewBanner = isReplica ? (
        <div
            id="foundationdb-overview-replica-banner"
            className="rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
        >
            <div className="flex items-start gap-3.5 min-w-0">
                <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                    <GitFork size={20} />
                </div>
                <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                        <h4 className="text-sm font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                            Disaster Recovery Replica (Locked / Read-Only)
                        </h4>
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 font-mono">
                            fdbdr · tag: {selectedPlatform?.dr_tag || 'default'}
                        </span>
                    </div>
                    <div className="text-sm text-amber-900/90 dark:text-amber-100/90 flex flex-wrap items-center gap-2">
                        <span>Replicating source instance:</span>
                        {replicaSourceDisplay ? (
                            replicaSourceId ? (
                                <>
                                    <button
                                        id="foundationdb-overview-replicating-source-btn"
                                        type="button"
                                        onClick={() => navigate(`/platform/foundationdb/${replicaSourceId}`)}
                                        className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 text-amber-800 dark:text-amber-200 border border-amber-500/30 transition-colors cursor-pointer"
                                        title={`Click to open ${replicaSourceDisplay}`}
                                    >
                                        <ArrowRightLeft size={12} className="shrink-0" />
                                        <span className="font-bold">{replicaSourceDisplay}</span>
                                        {replicaSourceCluster?.name && replicaSourceCluster?.title && replicaSourceCluster.title !== replicaSourceCluster.name && (
                                            <span className="font-mono opacity-80">({replicaSourceCluster.name})</span>
                                        )}
                                        <ExternalLink size={11} className="shrink-0 opacity-70" />
                                    </button>
                                    {replicaSourceProject && (
                                        <span
                                            className="dxc-project-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-700 dark:text-slate-300 border border-slate-500/20"
                                            title={`Source Project: ${replicaSourceProject.title || replicaSourceProject.name}`}
                                        >
                                            <Briefcase size={12} />
                                            <span>{replicaSourceProject.title || replicaSourceProject.name}</span>
                                        </span>
                                    )}
                                </>
                            ) : (
                                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold font-mono bg-amber-500/15 text-amber-800 dark:text-amber-200 border border-amber-500/30">
                                    <ArrowRightLeft size={12} className="shrink-0" />
                                    {replicaSourceDisplay}
                                </span>
                            )
                        ) : (
                            <span className="italic text-amber-700 dark:text-amber-300">Unknown source instance</span>
                        )}
                    </div>
                </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
                {replicaSourceId && (
                    <button
                        id="foundationdb-overview-view-source-btn"
                        type="button"
                        onClick={() => navigate(`/platform/foundationdb/${replicaSourceId}`)}
                        className="px-3.5 py-2 rounded-xl bg-white/70 hover:bg-white dark:bg-slate-900/60 dark:hover:bg-slate-900 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer"
                    >
                        <span>View Source Instance</span>
                        <ExternalLink size={13} />
                    </button>
                )}
                {platformState?.active && (
                    <button
                        id="foundationdb-overview-promote-btn"
                        type="button"
                        onClick={() => setPromoteModalOpen(true)}
                        className="px-3.5 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-800 dark:text-amber-300 text-xs font-bold flex items-center gap-1.5 transition-colors cursor-pointer"
                    >
                        <ArrowUpRight size={14} />
                        <span>Promote to Primary</span>
                    </button>
                )}
            </div>
        </div>
    ) : null;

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
            <div className="space-y-4">
                {replicaOverviewBanner}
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
                {isReplica && (
                    <div
                        id="foundationdb-replica-banner"
                        className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-center justify-between gap-4"
                    >
                        <div className="flex items-start gap-3">
                            <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                            <div>
                                <div className="text-sm font-semibold text-amber-800 dark:text-amber-300">
                                    Disaster Recovery Replica (Locked / Read-Only)
                                </div>
                                <div className="text-xs text-amber-700 dark:text-slate-400 mt-0.5">
                                    DR Tag: <span className="font-mono text-amber-950 dark:text-slate-200">{selectedPlatform?.dr_tag || 'default'}</span>
                                </div>
                            </div>
                        </div>
                        {platformState?.active && (
                            <button
                                id="foundationdb-promote-btn"
                                type="button"
                                onClick={() => setPromoteModalOpen(true)}
                                className="px-3 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 text-xs font-semibold flex items-center gap-1.5 transition-colors"
                            >
                                <ArrowUpRight className="w-3.5 h-3.5" />
                                Promote to Primary
                            </button>
                        )}
                    </div>
                )}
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
        <>
        <PlatformServiceView
            darkMode={darkMode}
            selectedPlatformId={selectedPlatformId}
            selectedPlatform={selectedPlatform}
            platformState={platformState}
            onBack={onBack}
            onRefresh={handleRefresh}
            availableActions={availableActions}
            isExecutingAction={isExecutingAction}
            onExecuteAction={handleExecuteAction}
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
            headerBadges={replicaHeaderBadges}
            headerMetaContent={replicaHeaderMeta}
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
                {
                    id: 'disaster-recovery',
                    label: 'Disaster Recovery',
                    render: () => (
                        <DisasterRecoveryTab
                            platformId={selectedPlatformId}
                            selectedPlatform={selectedPlatform}
                            platformState={platformState}
                            foundationdb={foundationdb}
                            onOpenCreateReplica={handleOpenCreateReplica}
                            onOpenPromoteModal={() => setPromoteModalOpen(true)}
                            onRefreshState={handleRefresh}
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

        <Modal
            isOpen={createReplicaOpen}
            onClose={() => !isCreatingReplica && setCreateReplicaOpen(false)}
            title="Create Disaster Recovery Replica"
        >
            <form id="foundationdb-create-replica-form" onSubmit={handleCreateReplicaSubmit} className="space-y-4">
                <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Replica Cluster Name</label>
                    <input
                        type="text"
                        required
                        maxLength={32}
                        value={replicaForm.target_name}
                        onChange={(e) => setReplicaForm((f) => ({ ...f, target_name: e.target.value }))}
                        className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                    />
                </div>
                <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Title</label>
                    <input
                        type="text"
                        value={replicaForm.target_title}
                        onChange={(e) => setReplicaForm((f) => ({ ...f, target_title: e.target.value }))}
                        className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                    />
                </div>
                <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Target Project (Cluster &amp; Namespace)</label>
                    <select
                        value={replicaForm.target_project_id}
                        onChange={(e) => setReplicaForm((f) => ({ ...f, target_project_id: e.target.value }))}
                        className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                    >
                        {(projects || []).map((p) => (
                            <option key={p.id} value={p.id}>{p.title || p.name}</option>
                        ))}
                    </select>
                </div>
                <div className="grid grid-cols-2 gap-3">
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">DR Tag</label>
                        <input
                            type="text"
                            required
                            maxLength={32}
                            pattern="[A-Za-z0-9_-]{1,32}"
                            value={replicaForm.dr_tag}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, dr_tag: e.target.value }))}
                            className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm font-mono text-slate-900 dark:text-slate-100"
                        />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">DR Agent Replicas</label>
                        <input
                            type="number"
                            min={1}
                            max={8}
                            value={replicaForm.dr_agent_count}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, dr_agent_count: e.target.value }))}
                            className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                        />
                    </div>
                </div>
                <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Source Connection String Override (Optional)</label>
                    <input
                        type="text"
                        placeholder="Auto-resolved from source cluster (Pod IPs across ClusterMesh)"
                        value={replicaForm.replica_source_connection_string}
                        onChange={(e) => setReplicaForm((f) => ({ ...f, replica_source_connection_string: e.target.value }))}
                        className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm font-mono text-slate-900 dark:text-slate-100"
                    />
                </div>
                <div className="grid grid-cols-2 gap-3">
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Log Storage Size</label>
                        <input
                            type="text"
                            value={replicaForm.log_storage_size}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, log_storage_size: e.target.value }))}
                            className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                        />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Storage Size</label>
                        <input
                            type="text"
                            value={replicaForm.storage_size}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, storage_size: e.target.value }))}
                            className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                        />
                    </div>
                </div>
                <div className="flex justify-end gap-2 pt-2">
                    <button
                        type="button"
                        onClick={() => setCreateReplicaOpen(false)}
                        disabled={isCreatingReplica}
                        className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                        Cancel
                    </button>
                    <button
                        id="foundationdb-create-replica-submit"
                        type="submit"
                        disabled={isCreatingReplica}
                        className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
                    >
                        {isCreatingReplica ? 'Creating...' : 'Deploy DR Replica'}
                    </button>
                </div>
            </form>
        </Modal>

        <Modal
            isOpen={promoteModalOpen}
            onClose={() => !isPromoting && setPromoteModalOpen(false)}
            title="Promote DR Replica to Primary"
        >
            <div className="space-y-4">
                <p className="text-sm text-slate-700 dark:text-slate-300">
                    Promoting <span className="font-semibold text-slate-900 dark:text-white">{selectedPlatform?.name}</span> will:
                </p>
                <ul className="list-disc pl-5 space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
                    <li>
                        <strong>Planned Switchover (source online):</strong> Prepares reverse DR agents on the source cluster, waits for sync, executes <code className="text-amber-600 dark:text-amber-300">fdbdr switch</code> (RPO = 0), promotes this replica, and reconfigures the old source as a DR replica.
                    </li>
                    <li>
                        <strong>Unplanned Failover (source unreachable):</strong> Executes <code className="text-amber-600 dark:text-amber-300">fdbdr abort --dstonly</code> to immediately unlock this replica as a standalone read-write primary.
                    </li>
                </ul>

                <div
                    id="foundationdb-promote-doris-dependents"
                    className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 p-3 space-y-2.5"
                >
                    <label className="flex items-start gap-2.5 cursor-pointer text-xs text-slate-700 dark:text-slate-200">
                        <input
                            id="foundationdb-promote-repoint-checkbox"
                            type="checkbox"
                            checked={promoteRepointDependents}
                            onChange={(e) => setPromoteRepointDependents(e.target.checked)}
                            disabled={isPromoting}
                            className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
                        />
                        <span>
                            <strong>Auto re-point dependent Apache Doris (Disaggregated) clusters to promoted primary</strong>
                            <span className="block text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                                Updates MetaService in-place so existing disaggregated Doris deployments keep their FE catalog (<code className="font-mono">doris-meta</code>) and <code className="font-mono">cloud_instance_id</code>.
                            </span>
                        </span>
                    </label>
                    {loadingDependents ? (
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 pl-6">
                            Checking dependent Doris clusters...
                        </p>
                    ) : dependentDoris.length > 0 ? (
                        <ul className="pl-6 space-y-1 text-[11px] text-slate-600 dark:text-slate-300">
                            {dependentDoris.map((d) => (
                                <li key={d.id} className="flex flex-wrap items-center gap-1.5">
                                    <Link
                                        to={`/platform/doris-disaggregated/${d.id}`}
                                        className="font-mono font-medium text-blue-600 dark:text-blue-400 hover:underline"
                                    >
                                        {d.name}
                                    </Link>
                                    {d.cloud_instance_id && (
                                        <span className="text-slate-500 dark:text-slate-400">
                                            (instance {d.cloud_instance_id})
                                        </span>
                                    )}
                                    {!d.same_k8s_cluster && (
                                        <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 text-[10px] font-medium">
                                            cross-cluster
                                        </span>
                                    )}
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 pl-6">
                            No active disaggregated Doris clusters currently depend on the source FoundationDB cluster.
                        </p>
                    )}
                </div>

                <div className="flex justify-end gap-2">
                    <button
                        type="button"
                        onClick={() => setPromoteModalOpen(false)}
                        disabled={isPromoting}
                        className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                        Cancel
                    </button>
                    <button
                        id="foundationdb-promote-confirm-btn"
                        type="button"
                        onClick={handlePromoteSubmit}
                        disabled={isPromoting}
                        className="px-4 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 text-xs font-semibold transition-colors"
                    >
                        {isPromoting ? 'Promoting...' : 'Confirm Promote'}
                    </button>
                </div>
            </div>
        </Modal>
        </>
    );
};

export default ServiceView;
