// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    Activity,
    AlertTriangle,
    ArrowUpRight,
    CheckCircle2,
    Clock,
    CopyPlus,
    HelpCircle,
    Loader2,
    RefreshCw,
    Server,
    XCircle,
} from 'lucide-react';
import BackgroundTaskHistoryCard from '../../components/BackgroundTaskHistoryCard';
import DataTable from '../../components/DataTable';
import { useNotification } from '../../providers/NotificationProvider';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { cn } from '../../utils/cn';

const SYNC_STATE_CONFIG = {
    synchronized: {
        label: 'Synchronized',
        badgeClass: 'bg-emerald-500/15 text-emerald-500 dark:text-emerald-400 border-emerald-500/30',
        Icon: CheckCircle2,
    },
    catching_up: {
        label: 'Catching Up',
        badgeClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30',
        Icon: Clock,
    },
    initializing: {
        label: 'Initializing',
        badgeClass: 'bg-blue-500/15 text-blue-600 dark:text-blue-400 border-blue-500/30',
        Icon: Loader2,
        spin: true,
    },
    disconnected: {
        label: 'Disconnected',
        badgeClass: 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30',
        Icon: XCircle,
    },
    unknown: {
        label: 'Lag Unavailable',
        badgeClass: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
        Icon: HelpCircle,
    },
};

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
};

const formatNumber = (val) => {
    if (val === null || val === undefined) return '—';
    return Number(val).toLocaleString();
};

const connectorColumns = [
    {
        key: 'name',
        label: 'Connector',
        render: (row) => <span className="font-mono text-xs text-slate-900 dark:text-slate-100">{row.name}</span>,
    },
    {
        key: 'state',
        label: 'State',
        render: (row) => {
            const state = (row.state || 'UNKNOWN').toUpperCase();
            const badgeClass =
                state === 'RUNNING'
                    ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30'
                    : state === 'FAILED'
                    ? 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30'
                    : 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30';
            return (
                <span className={cn('inline-flex items-center px-2 py-0.5 rounded-md border text-xs font-semibold', badgeClass)}>
                    {state}
                </span>
            );
        },
    },
    {
        key: 'tasks',
        label: 'Tasks Running',
        render: (row) => (
            <span className="font-mono text-xs text-slate-700 dark:text-slate-300">
                {row.tasks_running ?? 0} / {row.tasks_total ?? 0}
            </span>
        ),
    },
];

const topicLagColumns = [
    {
        key: 'topic',
        label: 'Source Topic',
        render: (row) => <span className="font-mono text-xs text-slate-900 dark:text-slate-100">{row.topic}</span>,
    },
    {
        key: 'target_topic',
        label: 'Target Topic',
        render: (row) => <span className="font-mono text-xs text-slate-600 dark:text-slate-400">{row.target_topic}</span>,
    },
    {
        key: 'source_offset',
        label: 'Source Offset',
        align: 'right',
        render: (row) => <span className="font-mono text-xs">{formatNumber(row.source_offset)}</span>,
    },
    {
        key: 'target_offset',
        label: 'Target Offset',
        align: 'right',
        render: (row) => <span className="font-mono text-xs">{formatNumber(row.target_offset)}</span>,
    },
    {
        key: 'lag',
        label: 'Lag (Messages)',
        align: 'right',
        render: (row) => (
            <span
                className={cn(
                    'font-mono text-xs font-semibold',
                    row.lag === 0
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : 'text-amber-600 dark:text-amber-400'
                )}
            >
                {formatNumber(row.lag)}
            </span>
        ),
    },
];

const DisasterRecoveryTab = ({
    platformId,
    selectedPlatform,
    platformState,
    kafka,
    onOpenCreateReplica,
    onOpenPromoteModal,
    onRefreshState,
}) => {
    const { showError, showSuccess } = useNotification();
    const { getReplicationStatus, resumeDrWorkflow } = kafka;

    const isReplica = Boolean(selectedPlatform?.is_replica);
    const isPromoted = Boolean(selectedPlatform?.promoted_from_id) && !isReplica;
    const isActive = Boolean(platformState?.active);
    const drState = platformState?.extra_data?.dr_state || null;

    const cachedRepStatus = platformState?.extra_data?.replication_status || null;
    const [repStatus, setRepStatus] = useState(cachedRepStatus);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [resuming, setResuming] = useState(false);

    useEffect(() => {
        setRepStatus(cachedRepStatus);
    }, [platformId]); // eslint-disable-line react-hooks/exhaustive-deps

    useEffect(() => {
        if (cachedRepStatus && !repStatus) {
            setRepStatus(cachedRepStatus);
        }
    }, [cachedRepStatus, repStatus]);

    const handleResumeDr = async (run) => {
        const targetId = run?.resource_id || platformId;
        if (!targetId || !resumeDrWorkflow) return;
        setResuming(true);
        try {
            await resumeDrWorkflow(targetId);
            showSuccess('Kafka DR failover workflow resumed');
            if (onRefreshState) await onRefreshState();
        } catch (err) {
            showError(`Failed to resume DR workflow: ${err.response?.data?.detail || err.message}`);
        } finally {
            setResuming(false);
        }
    };

    const fetchReplicationStatus = useCallback(
        async (silent = false) => {
            if (!platformId || !isReplica || !isActive || drState?.status === 'in_progress') return;
            if (!silent) setLoading(true);
            try {
                const data = await getReplicationStatus(platformId);
                setRepStatus(data || null);
                setError(null);
            } catch (err) {
                if (err.response?.status === 422) {
                    setRepStatus(null);
                    setError(null);
                    return;
                }
                const msg = err.response?.data?.detail || err.message;
                setError(msg);
                if (!silent) {
                    showError(`Failed to fetch replication status: ${msg}`);
                }
            } finally {
                if (!silent) setLoading(false);
            }
        },
        [platformId, isReplica, isActive, drState?.status, getReplicationStatus, showError]
    );

    useEffect(() => {
        if (platformId && isReplica && isActive && drState?.status !== 'in_progress') {
            fetchReplicationStatus(false);
        } else if (!isReplica || !isActive) {
            setRepStatus(null);
            setError(null);
        }
    }, [platformId, isReplica, isActive, drState?.status, fetchReplicationStatus]);

    useVisibilityPolling(
        () => fetchReplicationStatus(true),
        Boolean(platformId && isReplica && isActive && drState?.status !== 'in_progress'),
        10000
    );

    const syncCfg = SYNC_STATE_CONFIG[repStatus?.sync_state] || SYNC_STATE_CONFIG.unknown;
    const SyncIcon = syncCfg.Icon;
    const connectors = repStatus?.mm2?.connectors || [];
    const topicLags = repStatus?.per_topic_lag || [];

    return (
        <div id="kafka-dr-tab" className="space-y-6">
            <div className="dxc-card p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                    <div>
                        <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                            Disaster Recovery (DR) Topology
                        </h3>
                        <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                            {isReplica
                                ? `This cluster is a MirrorMaker 2 DR replica using ${
                                      selectedPlatform?.replication_policy === 'default'
                                          ? 'DefaultReplicationPolicy (source-prefixed topics)'
                                          : 'IdentityReplicationPolicy (same topic names)'
                                  }.`
                                : isPromoted
                                ? 'This cluster was promoted from a MirrorMaker 2 DR replica to a standalone primary.'
                                : 'Deploy a separate DR replica in the same or another Kubernetes cluster via Strimzi MirrorMaker 2 and Cilium ClusterMesh.'}
                        </p>
                    </div>

                    <div className="flex items-center gap-2">
                        {!isReplica && isActive && (
                            <button
                                id="kafka-create-replica-btn"
                                type="button"
                                onClick={onOpenCreateReplica}
                                className="px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-1.5 transition-colors"
                            >
                                <CopyPlus className="w-4 h-4" />
                                Create DR Replica
                            </button>
                        )}
                        {isReplica && isActive && (
                            <button
                                id="kafka-dr-promote-btn"
                                type="button"
                                onClick={onOpenPromoteModal}
                                disabled={drState?.status === 'in_progress'}
                                className="px-3.5 py-2 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 text-xs font-semibold flex items-center gap-1.5 transition-colors disabled:opacity-50"
                            >
                                <ArrowUpRight className="w-4 h-4" />
                                Promote to Primary
                            </button>
                        )}
                    </div>
                </div>
            </div>

            {isReplica && (
                <>
                    <div id="kafka-dr-sync-card" className="dxc-card p-5 space-y-5">
                        <div className="flex flex-wrap items-center justify-between gap-4">
                            <div className="flex items-center gap-3">
                                <Activity className="w-5 h-5 text-cyan-500 dark:text-cyan-400" />
                                <div>
                                    <h4 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                                        MirrorMaker 2 Replication Status
                                    </h4>
                                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                                        {repStatus?.checked_at
                                            ? `Last checked: ${formatDateTime(repStatus.checked_at)}`
                                            : 'Live connector health and topic offset lag against source cluster'}
                                    </p>
                                </div>
                            </div>

                            <div className="flex items-center gap-2.5">
                                {isActive && repStatus && (
                                    <span
                                        id="kafka-dr-sync-badge"
                                        className={cn(
                                            'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-semibold',
                                            syncCfg.badgeClass
                                        )}
                                    >
                                        <SyncIcon className={cn('w-3.5 h-3.5', syncCfg.spin && 'animate-spin')} />
                                        {syncCfg.label}
                                    </span>
                                )}
                                {isActive && (
                                    <button
                                        id="kafka-dr-sync-refresh-btn"
                                        type="button"
                                        onClick={() => fetchReplicationStatus(false)}
                                        disabled={loading}
                                        className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center gap-1.5 transition-colors disabled:opacity-50"
                                    >
                                        <RefreshCw className={cn('w-3.5 h-3.5', loading && 'animate-spin')} />
                                        Refresh
                                    </button>
                                )}
                            </div>
                        </div>

                        {error && (
                            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2">
                                <AlertTriangle size={14} />
                                <span>{error}</span>
                            </div>
                        )}

                        {repStatus && (
                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                                <div className="rounded-xl border border-slate-200 dark:border-slate-700/60 p-3.5">
                                    <div className="text-xs text-slate-500 dark:text-slate-400">Total Message Lag</div>
                                    <div className="text-lg font-bold font-mono text-slate-900 dark:text-slate-100 mt-1">
                                        {formatNumber(repStatus.total_lag_messages)}
                                    </div>
                                </div>
                                <div className="rounded-xl border border-slate-200 dark:border-slate-700/60 p-3.5">
                                    <div className="text-xs text-slate-500 dark:text-slate-400">Replicated Topics</div>
                                    <div className="text-lg font-bold font-mono text-slate-900 dark:text-slate-100 mt-1">
                                        {formatNumber(repStatus.replicated_topics_count)}
                                    </div>
                                </div>
                                <div className="rounded-xl border border-slate-200 dark:border-slate-700/60 p-3.5">
                                    <div className="text-xs text-slate-500 dark:text-slate-400">MirrorMaker 2 Replicas</div>
                                    <div className="text-lg font-bold font-mono text-slate-900 dark:text-slate-100 mt-1">
                                        {repStatus.mm2?.ready ? 'Ready' : 'Pending'} ({repStatus.mm2?.replicas ?? 0})
                                    </div>
                                </div>
                                <div className="rounded-xl border border-slate-200 dark:border-slate-700/60 p-3.5">
                                    <div className="text-xs text-slate-500 dark:text-slate-400">Group Offset Sync</div>
                                    <div className="text-lg font-bold text-slate-900 dark:text-slate-100 mt-1">
                                        {repStatus.sync_group_offsets ? 'Enabled' : 'Disabled'}
                                    </div>
                                </div>
                            </div>
                        )}

                        {repStatus?.sync_message && (
                            <p className="text-xs text-slate-600 dark:text-slate-400">
                                {repStatus.sync_message}
                                {repStatus.replica_source_bootstrap && (
                                    <span className="ml-2 font-mono text-slate-500">
                                        ({repStatus.replica_source_bootstrap})
                                    </span>
                                )}
                            </p>
                        )}
                    </div>

                    <DataTable
                        id="kafka-dr-connectors-table"
                        title="MirrorMaker 2 Connectors"
                        subtitle="Live status of source, checkpoint, and heartbeat connectors"
                        icon={<Server size={16} />}
                        columns={connectorColumns}
                        rows={connectors}
                        rowKey={(row) => row.name}
                        showCount
                        emptyMessage="No MirrorMaker 2 connector status reported yet."
                    />

                    <DataTable
                        id="kafka-dr-topic-lag-table"
                        title="Per-Topic Replication Lag"
                        subtitle="Top 50 topics ordered by message lag (end-offset delta)"
                        icon={<Activity size={16} />}
                        columns={topicLagColumns}
                        rows={topicLags}
                        rowKey={(row) => `${row.topic}:${row.target_topic}`}
                        showCount
                        paginated
                        pageSize={10}
                        emptyMessage="No user topics reported from source cluster yet."
                    />
                </>
            )}

            <BackgroundTaskHistoryCard
                id="kafka-dr-history-card"
                taskType="kafka_failover"
                resourceId={platformId}
                title="DR Failover History"
                onResume={handleResumeDr}
                resuming={resuming}
            />
        </div>
    );
};

export default DisasterRecoveryTab;
