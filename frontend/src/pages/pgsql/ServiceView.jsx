import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { Database, ShieldAlert, ArrowUpRight, GitFork, ArrowRightLeft, ExternalLink, Briefcase } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import Modal from '../../components/Modal';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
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
    pgsql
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
    } = pgsql;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [availableActions, setAvailableActions] = useState([]);
    const [isExecutingAction, setIsExecutingAction] = useState(null);

    // DR Replica / Promote / Failback modal state
    const [createReplicaOpen, setCreateReplicaOpen] = useState(false);
    const [isCreatingReplica, setIsCreatingReplica] = useState(false);
    const [replicaForm, setReplicaForm] = useState({
        target_name: '',
        target_title: '',
        target_project_id: '',
        replication_mode: 'streaming',
        replica_source_host: '',
        replica_source_port: 5432,
        instances: 3,
        storage_size: '5Gi',
        deploy: true,
    });

    const [promoteModalOpen, setPromoteModalOpen] = useState(false);
    const [isPromoting, setIsPromoting] = useState(false);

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
            fetchActions(selectedPlatformId).then(setAvailableActions);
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
        } finally {
            setIsRefreshing(false);
        }
    };

    const toggleActive = async () => {
        if (!selectedPlatformId || !platformState) return;
        setPlatformState({ ...platformState, active: true, status: 'pending', message: 'Triggering deployment...' });
        try {
            const response = await updatePlatformState(selectedPlatformId, { active: true });
            if (response) {
                setPlatformState(response);
            }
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
            if (response) {
                setPlatformState(response);
            }
            if (response?.status === 'decommissioning' || response?.active) {
                showSuccess('Decommissioning initiated. Waiting for resources to terminate...');
            } else {
                showSuccess(force ? 'Cluster force-decommissioned successfully' : 'Cluster decommissioned successfully');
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
                showError(`Failed to decommission cluster: ${errorMsg}`);
            }
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDelete = async (name) => {
        if (!selectedPlatformId) return;
        try {
            await deletePlatform(selectedPlatformId, name);
            showSuccess('PostgreSQL cluster deleted successfully');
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

    const handleExecuteAction = async (actionName) => {
        if (!selectedPlatformId) return;
        setIsExecutingAction(actionName);
        try {
            await executeAction(selectedPlatformId, actionName);
            showSuccess(`Action ${actionName} triggered successfully`);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to trigger action ${actionName}: ${err.message}`);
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
            replication_mode: 'streaming',
            replica_source_host: '',
            replica_source_port: 5432,
            instances: selectedPlatform.instances || 3,
            storage_size: selectedPlatform.storage_size || '5Gi',
            deploy: true,
        });
        setCreateReplicaOpen(true);
    };

    const handleCreateReplicaSubmit = async (e) => {
        e.preventDefault();
        if (!selectedPlatformId) return;
        if (
            !selectedPlatform?.backup_destination &&
            (replicaForm.replication_mode === 'object_store' || replicaForm.replication_mode === 'hybrid')
        ) {
            showError(
                `Source cluster '${selectedPlatform?.name}' does not have an S3 backup destination configured for ${replicaForm.replication_mode} replication.`
            );
            return;
        }
        setIsCreatingReplica(true);
        try {
            const payload = {
                target_name: replicaForm.target_name.trim(),
                target_title: replicaForm.target_title.trim() || null,
                target_project_id: replicaForm.target_project_id ? Number(replicaForm.target_project_id) : null,
                replication_mode: replicaForm.replication_mode,
                replica_source_host: replicaForm.replica_source_host.trim() || null,
                replica_source_port: Number(replicaForm.replica_source_port) || 5432,
                instances: Number(replicaForm.instances) || 3,
                storage_size: replicaForm.storage_size.trim() || null,
                deploy: Boolean(replicaForm.deploy),
            };
            const created = await createReplica(selectedPlatformId, payload);
            showSuccess(`DR Replica '${created?.name || payload.target_name}' created`);
            setCreateReplicaOpen(false);
            if (created?.id) {
                navigate(`/platform/pgsql/${created.id}`);
            }
        } catch (err) {
            showError(`Failed to create DR replica: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsCreatingReplica(false);
        }
    };

    const handlePromoteSubmit = async () => {
        if (!selectedPlatformId) return;
        setIsPromoting(true);
        try {
            await promoteCluster(selectedPlatformId);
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

    const isReplica = Boolean(selectedPlatform?.is_replica);
    const replicaSourceId = selectedPlatform?.replica_source_id;
    const replicaSourceCluster = isReplica && replicaSourceId
        ? (pgsql?.platforms || []).find((p) => String(p.id) === String(replicaSourceId))
        : null;
    const replicaSourceProject = replicaSourceCluster
        ? (projects || []).find((proj) => String(proj.id) === String(replicaSourceCluster.project_id))
        : null;
    const replicaSourceDisplay = replicaSourceCluster
        ? (replicaSourceCluster.title || replicaSourceCluster.name)
        : replicaSourceId
            ? `Cluster #${replicaSourceId}`
            : selectedPlatform?.replica_source_host
                ? `${selectedPlatform.replica_source_host}:${selectedPlatform.replica_source_port || 5432}`
                : null;
    const replicationModeLabels = {
        object_store: 'Object Store (S3 / Barman WAL)',
        streaming: 'Streaming',
        hybrid: 'Hybrid (Object Store + Streaming)',
    };
    const replicationMode = selectedPlatform?.replication_mode || 'streaming';
    const replicationModeLabel = replicationModeLabels[replicationMode] || replicationMode;

    const replicaHeaderBadges = isReplica ? (
        <span
            id="pgsql-header-replica-badge"
            className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 shrink-0"
            title="This PostgreSQL cluster is a read-only Disaster Recovery (DR) replica"
        >
            <GitFork size={12} />
            <span>DR Replica</span>
        </span>
    ) : null;

    const replicaHeaderMeta = isReplica && replicaSourceDisplay ? (
        replicaSourceId ? (
            <button
                id="pgsql-header-replicating-source-btn"
                type="button"
                onClick={() => navigate(`/platform/pgsql/${replicaSourceId}`)}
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
                id="pgsql-header-replicating-source"
                className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25 shrink-0"
            >
                <ArrowRightLeft size={12} />
                <span>
                    Replicating: <span className="font-mono font-bold">{replicaSourceDisplay}</span>
                </span>
            </span>
        )
    ) : null;

    const replicaOverviewBanner = isReplica ? (
        <div
            id="pgsql-overview-replica-banner"
            className="rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
        >
            <div className="flex items-start gap-3.5 min-w-0">
                <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                    <GitFork size={20} />
                </div>
                <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                        <h4 className="text-sm font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                            Disaster Recovery Replica (Read-Only)
                        </h4>
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">
                            {replicationModeLabel}
                        </span>
                    </div>
                    <div className="text-sm text-amber-900/90 dark:text-amber-100/90 flex flex-wrap items-center gap-2">
                        <span>Replicating source instance:</span>
                        {replicaSourceDisplay ? (
                            replicaSourceId ? (
                                <>
                                    <button
                                        id="pgsql-overview-replicating-source-btn"
                                        type="button"
                                        onClick={() => navigate(`/platform/pgsql/${replicaSourceId}`)}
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
                    {selectedPlatform?.replica_source_host && (
                        <div className="text-xs text-amber-800/80 dark:text-slate-300">
                            Source Host:{' '}
                            <span className="font-mono">
                                {selectedPlatform.replica_source_host}:{selectedPlatform.replica_source_port || 5432}
                            </span>
                        </div>
                    )}
                </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
                {replicaSourceId && (
                    <button
                        id="pgsql-overview-view-source-btn"
                        type="button"
                        onClick={() => navigate(`/platform/pgsql/${replicaSourceId}`)}
                        className="px-3.5 py-2 rounded-xl bg-white/70 hover:bg-white dark:bg-slate-900/60 dark:hover:bg-slate-900 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer"
                    >
                        <span>View Source Instance</span>
                        <ExternalLink size={13} />
                    </button>
                )}
                {platformState?.active && (
                    <button
                        id="pgsql-overview-promote-btn"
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

    const renderConnectTab = () => {
        const lbIps = platformState?.extra_data?.load_balancer_ips || [];
        const isLbEnabled = selectedPlatform?.enable_loadbalancer || lbIps.length > 0;
        const isReplica = Boolean(selectedPlatform?.is_replica);

        return (
            <div className="space-y-6">
                {isReplica && (
                    <div
                        id="pgsql-replica-banner"
                        className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-center justify-between gap-4"
                    >
                        <div className="flex items-start gap-3">
                            <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                            <div>
                                <div className="text-sm font-semibold text-amber-800 dark:text-amber-300">
                                    Disaster Recovery Replica (Read-Only)
                                </div>
                                <div className="text-xs text-amber-700 dark:text-slate-400 mt-0.5">
                                    Replication Mode: <span className="font-mono text-amber-950 dark:text-slate-200">{selectedPlatform?.replication_mode || 'streaming'}</span>
                                </div>
                            </div>
                        </div>
                        {platformState?.active && (
                            <button
                                id="pgsql-promote-btn"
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

                {platformState?.extra_data?.namespace && (
                    <InternalNetworkAccessBlock 
                        darkMode={darkMode}
                        endpoints={[
                            ...(platformState.extra_data.pgbouncer_host ? [{
                                title: isReplica ? 'PgBouncer (Read-Only)' : 'PgBouncer (Read-Write)',
                                subtitle: 'Connection Pooler',
                                code: `${platformState.extra_data.pgbouncer_host}:5432`
                            }] : []),
                            ...(!isReplica ? [{
                                title: 'Read-Write (Direct)',
                                subtitle: 'Internal Only',
                                code: `${selectedPlatform.name}-rw.${platformState.extra_data.namespace}.svc.cluster.local:5432`
                            }] : []),
                            { title: 'Read-Only (Direct)', subtitle: 'Internal Only', code: `${selectedPlatform.name}-ro.${platformState.extra_data.namespace}.svc.cluster.local:5432` },
                        ]}
                    />
                )}

                {isLbEnabled && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={[{
                            label: 'PgBouncer (LoadBalancer)',
                            port: 5432,
                            load_balancer_ips: lbIps
                        }]}
                        clusterNodes={platformState?.cluster_nodes || []}
                        cliInfo={lbIps.length > 0 ? {
                            command: () => `psql "host=${lbIps[0]} port=5432 user=${platformState?.db_user || 'pending'} dbname=${platformState?.db_name || 'pending'}"`,
                            languageButtons: ['python']
                        } : null}
                    />
                )}

                {platformState?.db_user && platformState?.db_pass && (
                    <CredentialBlock
                        darkMode={darkMode}
                        credentials={[
                            { label: 'Username', value: platformState?.db_user },
                            { label: 'Password', value: platformState?.db_pass, isMasked: true },
                            { label: 'Database', value: platformState?.db_name }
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
            initialTab={initialTab}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
            onToggleActive={toggleActive}
            onDecommission={handleDecommission}
            onDelete={handleDelete}
            deleteModalTitle="Delete PostgreSQL Cluster"
            deleteWarningText="Permanently delete this PostgreSQL cluster and all associated database data. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
            availableActions={availableActions}
            isExecutingAction={isExecutingAction}
            onExecuteAction={handleExecuteAction}
            icon={Database}
            iconClassName="text-blue-400"
            entityPath="/platform/pgsql"
            fetchPlatforms={fetchPlatforms}
            headerBadges={replicaHeaderBadges}
            headerMetaContent={replicaHeaderMeta}
            overviewHeaderContent={replicaOverviewBanner}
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
                            pgsql={pgsql}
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
                            pgsql={pgsql}
                            onOpenCreateReplica={handleOpenCreateReplica}
                            onOpenPromoteModal={() => setPromoteModalOpen(true)}
                            onRefreshState={handleRefresh}
                        />
                    ),
                },
            ]}
            decommissionWarningText="Decommissioning this cluster will permanently delete all associated Kubernetes resources and database data. This action cannot be undone."
            notDeployedTitle="Cluster Not Deployed"
            notDeployedDescription="This PostgreSQL cluster is currently not deployed. Deploy the cluster to see connection details and access endpoints."
            deployButtonText="DEPLOY CLUSTER"
        />

        <Modal
            isOpen={createReplicaOpen}
            onClose={() => !isCreatingReplica && setCreateReplicaOpen(false)}
            title="Create Disaster Recovery Replica"
        >
            <form id="pgsql-create-replica-form" onSubmit={handleCreateReplicaSubmit} className="space-y-4">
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
                <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Replication Mode</label>
                    <select
                        value={replicaForm.replication_mode}
                        onChange={(e) => setReplicaForm((f) => ({ ...f, replication_mode: e.target.value }))}
                        className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                    >
                        <option value="streaming">Direct Streaming (pg_basebackup / Cilium)</option>
                        <option value="object_store" disabled={!selectedPlatform?.backup_destination}>
                            Object Store (S3 / Barman WAL){!selectedPlatform?.backup_destination ? ' — Requires Backup' : ''}
                        </option>
                        <option value="hybrid" disabled={!selectedPlatform?.backup_destination}>
                            Hybrid (Streaming + S3 WAL Fallback){!selectedPlatform?.backup_destination ? ' — Requires Backup' : ''}
                        </option>
                    </select>
                    {!selectedPlatform?.backup_destination && (
                        <p className="text-[11px] text-amber-600 dark:text-amber-400 mt-1">
                            Object Store and Hybrid replication are disabled because this cluster has no S3 backup destination configured.
                        </p>
                    )}
                </div>
                {(replicaForm.replication_mode === 'streaming' || replicaForm.replication_mode === 'hybrid') && (
                    <div className="grid grid-cols-3 gap-3">
                        <div className="col-span-2">
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Source Host Override (Optional)</label>
                            <input
                                type="text"
                                placeholder="Auto-resolved via Cilium / K8s DNS"
                                value={replicaForm.replica_source_host}
                                onChange={(e) => setReplicaForm((f) => ({ ...f, replica_source_host: e.target.value }))}
                                className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Port</label>
                            <input
                                type="number"
                                value={replicaForm.replica_source_port}
                                onChange={(e) => setReplicaForm((f) => ({ ...f, replica_source_port: e.target.value }))}
                                className="w-full px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-sm text-slate-900 dark:text-slate-100"
                            />
                        </div>
                    </div>
                )}
                <div className="grid grid-cols-2 gap-3">
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Instances (Odd)</label>
                        <input
                            type="number"
                            min={1}
                            step={2}
                            value={replicaForm.instances}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, instances: e.target.value }))}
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
                        id="pgsql-create-replica-submit"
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
                    Promoting <span className="font-semibold text-slate-900 dark:text-white">{selectedPlatform?.name}</span> will automatically fence the source primary to read-only (if online), wait for 0 replication lag, stop the source cluster without decommissioning, promote this replica to a read-write primary with its PgBouncer pooler switched to <code className="text-amber-600 dark:text-amber-300">rw</code>, and reconfigure the source cluster as a DR replica.
                </p>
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
                        id="pgsql-promote-confirm-btn"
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
