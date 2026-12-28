// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { RefreshCcw, ArrowRightLeft } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import Modal from '../../components/Modal';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useProjects } from '../../hooks/useResources';
import DisasterRecoveryTab from './DisasterRecoveryTab';

const DEFAULT_REPLICA_FORM = {
    target_name: '',
    target_title: '',
    target_project_id: '',
    replication_policy: 'identity',
    replica_source_bootstrap: '',
    topics_pattern: '.*',
    groups_pattern: '.*',
    sync_group_offsets: true,
    mm2_replicas: 1,
    replica_count: '',
    storage_size: '',
};

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    kafka
}) => {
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
    } = kafka;
    const { projects } = useProjects();

    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);

    const [createReplicaOpen, setCreateReplicaOpen] = useState(false);
    const [isCreatingReplica, setIsCreatingReplica] = useState(false);
    const [replicaForm, setReplicaForm] = useState(DEFAULT_REPLICA_FORM);

    const [promoteModalOpen, setPromoteModalOpen] = useState(false);
    const [isPromoting, setIsPromoting] = useState(false);
    const [reconfigureSource, setReconfigureSource] = useState(true);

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
            showSuccess('Status refreshed');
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
                showSuccess(force ? 'Kafka cluster force-decommissioned successfully' : 'Kafka cluster decommissioned successfully');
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
            showSuccess('Kafka cluster deleted successfully');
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

    const handleOpenCreateReplica = () => {
        const baseName = (selectedPlatform?.name || 'kafka').slice(0, 29);
        setReplicaForm({
            ...DEFAULT_REPLICA_FORM,
            target_name: `${baseName}-dr`,
            target_title: `${selectedPlatform?.title || selectedPlatform?.name || 'Kafka'} (DR Replica)`,
            target_project_id: selectedPlatform?.project_id ? String(selectedPlatform.project_id) : '',
            replica_count: selectedPlatform?.replica_count ? String(selectedPlatform.replica_count) : '3',
            storage_size: selectedPlatform?.storage_size || '50Gi',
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
                target_title: replicaForm.target_title.trim() || undefined,
                target_project_id: replicaForm.target_project_id ? Number(replicaForm.target_project_id) : undefined,
                replication_policy: replicaForm.replication_policy,
                replica_source_bootstrap: replicaForm.replica_source_bootstrap.trim() || undefined,
                topics_pattern: replicaForm.topics_pattern.trim() || '.*',
                groups_pattern: replicaForm.groups_pattern.trim() || '.*',
                sync_group_offsets: Boolean(replicaForm.sync_group_offsets),
                mm2_replicas: Number(replicaForm.mm2_replicas) || 1,
                replica_count: replicaForm.replica_count ? Number(replicaForm.replica_count) : undefined,
                storage_size: replicaForm.storage_size.trim() || undefined,
                deploy: true,
            };
            await createReplica(selectedPlatformId, payload);
            showSuccess(`DR replica '${payload.target_name}' created and deploying`);
            setCreateReplicaOpen(false);
        } catch (err) {
            showError(`Failed to create DR replica: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsCreatingReplica(false);
        }
    };

    const handleConfirmPromote = async () => {
        if (!selectedPlatformId) return;
        setIsPromoting(true);
        try {
            await promoteCluster(selectedPlatformId, {
                reconfigure_source_as_replica: Boolean(reconfigureSource),
            });
            showSuccess('Kafka DR failover promotion queued');
            setPromoteModalOpen(false);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to promote replica: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsPromoting(false);
        }
    };

    const renderConnectTab = () => {
        const endpoints = [];

        if (platformState?.kafka_url) {
            endpoints.push({
                title: 'Kafka Bootstrap Servers',
                code: platformState.kafka_url,
                description: 'Internal Kafka bootstrap connection string for client applications.'
            });
        } else if (selectedPlatform && platformState?.extra_data?.namespace) {
            const svcName = platformState.extra_data.service_name || selectedPlatform.name;
            const ns = platformState.extra_data.namespace;
            endpoints.push({
                title: 'Kafka Bootstrap Servers',
                code: `${svcName}.${ns}.svc.cluster.local:9092`,
                description: 'Internal Kafka bootstrap connection string for client applications.'
            });
        }

        if (platformState?.kafka_external_url) {
            endpoints.push({
                title: 'External Kafka Bootstrap Servers (LoadBalancer)',
                code: platformState.kafka_external_url,
                description: 'External Kafka bootstrap connection string via LoadBalancer.'
            });
        }

        const externalPorts = [];
        const lbIps = platformState?.extra_data?.load_balancer_ips || [];
        const isLbEnabled = selectedPlatform?.enable_loadbalancer || lbIps.length > 0;

        if (isLbEnabled) {
            externalPorts.push({
                label: 'Kafka SSL LoadBalancer',
                port: 9094,
                load_balancer_ips: lbIps
            });
        }

        const externalPort = platformState?.node_ports?.find(np => np.port === 9094 || np.name?.endsWith('-external-bootstrap'));
        if (externalPort) {
            externalPorts.push({
                label: 'Kafka SSL NodePort',
                node_port: externalPort.node_port
            });
        }

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={RefreshCcw}
                        endpoints={endpoints}
                    />
                )}

                {externalPorts.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={externalPorts}
                        clusterNodes={platformState?.cluster_nodes}
                        cliInfo={{
                            command: (node) => {
                                const target = lbIps.length > 0
                                    ? `${lbIps[0]}:9094`
                                    : (externalPort ? `${node?.hostname || platformState?.cluster_nodes?.[0]?.hostname || '[NODE_HOSTNAME]'}:${externalPort.node_port}` : (platformState?.kafka_external_url || '[LOADBALANCER_OR_NODE_HOSTNAME]:9094'));
                                return `kcat -b ${target} -L -X security.protocol=SSL`;
                            },
                            languageButtons: []
                        }}
                    />
                )}
            </div>
        );
    };

    const headerBadges = selectedPlatform?.is_replica ? (
        <span
            id="kafka-header-replica-badge"
            className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 shrink-0"
            title="This Kafka cluster is a MirrorMaker 2 Disaster Recovery (DR) replica"
        >
            <ArrowRightLeft size={12} />
            <span>DR Replica</span>
        </span>
    ) : null;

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
                fetchActions={fetchActions}
                executeAction={executeAction}
                isRefreshing={isRefreshing}
                onToggleActive={toggleActive}
                onDecommission={handleDecommission}
                onDelete={handleDelete}
                headerBadges={headerBadges}
                deleteModalTitle="Delete Apache Kafka"
                deleteWarningText="Permanently delete this Apache Kafka cluster, topics, and all associated configurations. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
                icon={RefreshCcw}
                iconClassName="text-cyan-400"
                entityPath="/platform/kafka"
                fetchPlatforms={fetchPlatforms}
                renderConnectTab={renderConnectTab}
                extraTabs={[
                    {
                        id: 'disaster-recovery',
                        label: 'Disaster Recovery',
                        render: () => (
                            <DisasterRecoveryTab
                                platformId={selectedPlatformId}
                                selectedPlatform={selectedPlatform}
                                platformState={platformState}
                                kafka={kafka}
                                onOpenCreateReplica={handleOpenCreateReplica}
                                onOpenPromoteModal={() => setPromoteModalOpen(true)}
                                onRefreshState={handleRefresh}
                            />
                        ),
                    },
                ]}
                decommissionWarningText="Permanently delete all associated resources. Ensure no services depend on this cluster before decommissioning."
                notDeployedTitle="Apache Kafka Not Deployed"
                notDeployedDescription="Deploy Apache Kafka to see connection endpoints."
                deployButtonText="DEPLOY KAFKA"
            />

            <Modal
                isOpen={createReplicaOpen}
                onClose={() => !isCreatingReplica && setCreateReplicaOpen(false)}
                title="Create Kafka DR Replica"
            >
                <form id="kafka-create-replica-form" onSubmit={handleCreateReplicaSubmit} className="space-y-4">
                    <div>
                        <label htmlFor="kafka-replica-name" className="dxc-label">Replica Cluster Name</label>
                        <input
                            id="kafka-replica-name"
                            type="text"
                            required
                            maxLength={32}
                            value={replicaForm.target_name}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, target_name: e.target.value }))}
                            className="dxc-input w-full"
                        />
                    </div>
                    <div>
                        <label htmlFor="kafka-replica-title" className="dxc-label">Title</label>
                        <input
                            id="kafka-replica-title"
                            type="text"
                            value={replicaForm.target_title}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, target_title: e.target.value }))}
                            className="dxc-input w-full"
                        />
                    </div>
                    <div>
                        <label htmlFor="kafka-replica-project" className="dxc-label">Target Project</label>
                        <select
                            id="kafka-replica-project"
                            value={replicaForm.target_project_id}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, target_project_id: e.target.value }))}
                            className="dxc-input w-full"
                        >
                            {(projects || []).map((proj) => (
                                <option key={proj.id} value={proj.id}>
                                    {proj.title || proj.name} ({proj.name})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label htmlFor="kafka-replica-policy" className="dxc-label">Replication Policy</label>
                        <select
                            id="kafka-replica-policy"
                            value={replicaForm.replication_policy}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, replication_policy: e.target.value }))}
                            className="dxc-input w-full"
                        >
                            <option value="identity">IdentityReplicationPolicy (Same Topic Names)</option>
                            <option value="default">DefaultReplicationPolicy (Source-Prefixed Topics)</option>
                        </select>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label htmlFor="kafka-replica-brokers" className="dxc-label">Broker Replicas</label>
                            <input
                                id="kafka-replica-brokers"
                                type="number"
                                min={1}
                                max={9}
                                value={replicaForm.replica_count}
                                onChange={(e) => setReplicaForm((f) => ({ ...f, replica_count: e.target.value }))}
                                className="dxc-input w-full"
                            />
                        </div>
                        <div>
                            <label htmlFor="kafka-replica-storage" className="dxc-label">Storage Size</label>
                            <input
                                id="kafka-replica-storage"
                                type="text"
                                value={replicaForm.storage_size}
                                onChange={(e) => setReplicaForm((f) => ({ ...f, storage_size: e.target.value }))}
                                className="dxc-input w-full"
                            />
                        </div>
                    </div>
                    <div>
                        <label htmlFor="kafka-replica-bootstrap" className="dxc-label">
                            External Source Bootstrap Override (optional)
                        </label>
                        <input
                            id="kafka-replica-bootstrap"
                            type="text"
                            placeholder="e.g. kafka-primary.example.com:9094"
                            value={replicaForm.replica_source_bootstrap}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, replica_source_bootstrap: e.target.value }))}
                            className="dxc-input w-full"
                        />
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                            Format: <code className="font-mono">host:port</code> (DNS name or IP of the source Kafka external TLS listener, e.g. LoadBalancer port <code className="font-mono">9094</code>). Only needed when replicating across clusters without Cilium ClusterMesh. Leave blank for automatic internal (<code className="font-mono">:9093</code>) or Cilium ClusterMesh (<code className="font-mono">:9095</code>) routing.
                        </p>
                    </div>
                    <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300 cursor-pointer">
                        <input
                            id="kafka-replica-sync-offsets"
                            type="checkbox"
                            checked={replicaForm.sync_group_offsets}
                            onChange={(e) => setReplicaForm((f) => ({ ...f, sync_group_offsets: e.target.checked }))}
                        />
                        Sync consumer group offsets for seamless client failover
                    </label>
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
                            id="kafka-create-replica-submit-btn"
                            type="submit"
                            disabled={isCreatingReplica}
                            className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
                        >
                            {isCreatingReplica ? 'Creating...' : 'Create & Deploy Replica'}
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal
                isOpen={promoteModalOpen}
                onClose={() => !isPromoting && setPromoteModalOpen(false)}
                title="Promote Kafka DR Replica to Primary"
            >
                <div className="space-y-4 text-sm text-slate-700 dark:text-slate-300">
                    <p>
                        This will stop MirrorMaker 2 replication on{' '}
                        <span className="font-semibold text-slate-900 dark:text-slate-100">
                            {selectedPlatform?.name}
                        </span>{' '}
                        and promote it to a standalone primary Kafka cluster, preserving all replicated topics and synced consumer group offsets.
                    </p>
                    <label className="flex items-start gap-2.5 cursor-pointer rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                        <input
                            id="kafka-promote-reconfigure-source"
                            type="checkbox"
                            className="mt-1"
                            checked={reconfigureSource}
                            onChange={(e) => setReconfigureSource(e.target.checked)}
                        />
                        <span>
                            <span className="font-semibold block text-slate-900 dark:text-slate-100">
                                Automatically reconfigure old primary as DR replica
                            </span>
                            <span className="text-xs text-slate-500 dark:text-slate-400">
                                When the old primary is reachable, configure reverse MirrorMaker 2 replication back to it. Uncheck to promote as standalone only.
                            </span>
                        </span>
                    </label>
                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setPromoteModalOpen(false)}
                            disabled={isPromoting}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                        >
                            Cancel
                        </button>
                        <button
                            id="kafka-promote-confirm-btn"
                            type="button"
                            onClick={handleConfirmPromote}
                            disabled={isPromoting}
                            className="px-4 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 text-xs font-semibold transition-colors disabled:opacity-50"
                        >
                            {isPromoting ? 'Starting Failover...' : 'Promote to Primary'}
                        </button>
                    </div>
                </div>
            </Modal>
        </>
    );
};

export default ServiceView;
