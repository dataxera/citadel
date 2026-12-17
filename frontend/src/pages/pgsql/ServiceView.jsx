import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { Database, ShieldAlert, ArrowUpRight, CopyPlus } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import Modal from '../../components/Modal';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useProjects } from '../../hooks/useResources';
import BackupsTab from './BackupsTab';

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
        replication_mode: 'object_store',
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

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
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
            replication_mode: selectedPlatform.backup_destination ? 'object_store' : 'streaming',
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
                                    Replication Mode: <span className="font-mono text-amber-950 dark:text-slate-200">{selectedPlatform?.replication_mode || 'object_store'}</span>
                                </div>
                            </div>
                        </div>
                        {platformState?.active && (
                            <button
                                id="pgsql-promote-btn"
                                type="button"
                                onClick={() => setPromoteModalOpen(true)}
                                className="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 transition-colors"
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

    const renderDisasterRecoveryTab = () => {
        const isReplica = Boolean(selectedPlatform?.is_replica);
        const isPromoted = Boolean(selectedPlatform?.promoted_from_id) && !isReplica;
        const isActive = Boolean(platformState?.active);

        return (
            <div id="pgsql-dr-tab" className="space-y-6">
                <div className="rounded-xl border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-4">
                        <div>
                            <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                                Disaster Recovery (DR) Topology
                            </h3>
                            <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                                {isReplica
                                    ? `This cluster is a read-only DR replica replicating via ${selectedPlatform?.replication_mode || 'object_store'}.`
                                    : isPromoted
                                    ? 'This cluster was promoted from a DR replica to a standalone primary.'
                                    : 'Deploy a separate DR replica in the same or another Kubernetes cluster (over S3 Object Store or Cilium ClusterMesh).'}
                            </p>
                        </div>

                        <div className="flex items-center gap-2">
                            {!isReplica && isActive && (
                                <button
                                    id="pgsql-create-replica-btn"
                                    type="button"
                                    onClick={handleOpenCreateReplica}
                                    className="px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-1.5 transition-colors"
                                >
                                    <CopyPlus className="w-4 h-4" />
                                    Create DR Replica
                                </button>
                            )}
                            {isReplica && isActive && (
                                <button
                                    id="pgsql-dr-promote-btn"
                                    type="button"
                                    onClick={() => setPromoteModalOpen(true)}
                                    className="px-3.5 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 transition-colors"
                                >
                                    <ArrowUpRight className="w-4 h-4" />
                                    Promote to Primary
                                </button>
                            )}
                        </div>
                    </div>
                </div>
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
                    render: () => renderDisasterRecoveryTab(),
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
                        <option value="object_store">Object Store (S3 / Barman WAL)</option>
                        <option value="streaming">Direct Streaming (pg_basebackup / Cilium)</option>
                        <option value="hybrid">Hybrid (Streaming + S3 WAL Fallback)</option>
                    </select>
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
                    Promoting <span className="font-semibold text-slate-900 dark:text-white">{selectedPlatform?.name}</span> will convert it into an independent, read-write primary cluster and switch its PgBouncer pooler to <code className="text-amber-600 dark:text-amber-300">rw</code>.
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
                        className="px-4 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold"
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
