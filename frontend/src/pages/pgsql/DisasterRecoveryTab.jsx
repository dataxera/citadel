// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    Activity,
    AlertTriangle,
    ArrowRight,
    ArrowUpRight,
    Briefcase,
    CheckCircle2,
    Clock,
    CopyPlus,
    Database,
    HelpCircle,
    Loader2,
    RefreshCw,
    Server,
    XCircle,
} from 'lucide-react';
import BackgroundTaskHistoryCard from '../../components/BackgroundTaskHistoryCard';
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
        label: 'Unknown',
        badgeClass: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
        Icon: HelpCircle,
    },
};

const formatBytes = (bytes) => {
    if (bytes === null || bytes === undefined) return '—';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
};

const formatLagSeconds = (seconds) => {
    if (seconds === null || seconds === undefined) return '—';
    if (seconds < 1) return '< 1s';
    if (seconds < 60) return `${Math.round(seconds)}s`;
    const mins = Math.floor(seconds / 60);
    const rem = Math.round(seconds % 60);
    return `${mins}m ${rem}s`;
};

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
};

const DisasterRecoveryTab = ({
    platformId,
    selectedPlatform,
    platformState,
    pgsql,
    onOpenCreateReplica,
    onOpenPromoteModal,
    onRefreshState,
}) => {
    const { showError, showSuccess } = useNotification();
    const { getReplicationStatus, resumeDrWorkflow } = pgsql;

    const isReplica = Boolean(selectedPlatform?.is_replica);
    const isPromoted = Boolean(selectedPlatform?.promoted_from_id) && !isReplica;
    const isActive = Boolean(platformState?.active);
    const drState = platformState?.extra_data?.dr_state || null;

    const [repStatus, setRepStatus] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [resuming, setResuming] = useState(false);

    const handleResumeDr = async (run) => {
        const targetId = run?.resource_id || platformId;
        if (!targetId || !resumeDrWorkflow) return;
        setResuming(true);
        try {
            await resumeDrWorkflow(targetId);
            showSuccess('DR failover workflow resumed');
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
        } else {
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
                                ? `This cluster is a read-only DR replica replicating via ${selectedPlatform?.replication_mode || 'streaming'}.`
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
                                onClick={onOpenCreateReplica}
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
                <div
                    id="pgsql-dr-sync-card"
                    className="rounded-xl border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 p-5 space-y-5"
                >
                    <div className="flex flex-wrap items-center justify-between gap-4">
                        <div className="flex items-center gap-3">
                            <Activity className="w-5 h-5 text-blue-500 dark:text-blue-400" />
                            <div>
                                <h4 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                                    Replication Synchronization Status
                                </h4>
                                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                                    {repStatus?.checked_at
                                        ? `Last checked: ${formatDateTime(repStatus.checked_at)}`
                                        : 'Live WAL LSN & replay comparison against source database'}
                                </p>
                            </div>
                        </div>

                        <div className="flex items-center gap-2.5">
                            {isActive && repStatus && (
                                <span
                                    id="pgsql-dr-sync-badge"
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
                                    id="pgsql-dr-sync-refresh-btn"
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

                    {!isActive ? (
                        <div className="text-xs text-slate-500 dark:text-slate-400 py-2">
                            Cluster is currently offline. Deploy the replica cluster to inspect live replication synchronization.
                        </div>
                    ) : loading && !repStatus ? (
                        <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 py-4">
                            <Loader2 className="w-4 h-4 animate-spin text-blue-400" />
                            Checking WAL LSN and replication status...
                        </div>
                    ) : error && !repStatus ? (
                        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300 flex items-center gap-2">
                            <AlertTriangle className="w-4 h-4 shrink-0" />
                            <span>Unable to query replication status: {error}</span>
                        </div>
                    ) : repStatus ? (
                        <>
                            {repStatus.sync_message && (
                                <div
                                    id="pgsql-dr-sync-message"
                                    className={cn(
                                        'rounded-lg border px-3.5 py-2.5 text-xs flex items-center gap-2',
                                        repStatus.sync_state === 'synchronized'
                                            ? 'border-emerald-500/25 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                                            : repStatus.sync_state === 'disconnected'
                                            ? 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                                            : 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                                    )}
                                >
                                    <SyncIcon className={cn('w-4 h-4 shrink-0', syncCfg.spin && 'animate-spin')} />
                                    <span>{repStatus.sync_message}</span>
                                </div>
                            )}

                            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5">
                                    <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold">
                                        WAL Byte Lag
                                    </div>
                                    <div id="pgsql-dr-lag-bytes" className="text-base font-semibold text-slate-900 dark:text-slate-100 mt-1 font-mono">
                                        {formatBytes(repStatus.lag_bytes)}
                                    </div>
                                    <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                                        Time lag: {formatLagSeconds(repStatus.lag_seconds)}
                                    </div>
                                </div>

                                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5">
                                    <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold">
                                        Replication Transport
                                    </div>
                                    <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 mt-1 font-mono flex items-center gap-1.5 flex-wrap">
                                        <span>{repStatus.replication_mode}</span>
                                        {repStatus.is_cross_cluster && (
                                            <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border border-indigo-500/30 text-[10px] font-sans font-semibold">
                                                Cilium ClusterMesh
                                            </span>
                                        )}
                                    </div>
                                    <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 truncate" title={repStatus.replica_source_host || undefined}>
                                        {repStatus.wal_receiver?.status
                                            ? `WAL Receiver: ${repStatus.wal_receiver.status}`
                                            : repStatus.replication_mode === 'streaming'
                                            ? 'WAL Receiver: unavailable'
                                            : repStatus.source?.last_archived_wal
                                            ? `Last WAL: ${repStatus.source.last_archived_wal}`
                                            : 'Object Store WAL Restore'}
                                    </div>
                                    {repStatus.replica_source_host && (
                                        <div className="text-[10px] text-slate-400 dark:text-slate-500 mt-0.5 font-mono truncate" title={repStatus.replica_source_host}>
                                            {repStatus.replica_source_host}
                                        </div>
                                    )}
                                </div>

                                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5">
                                    <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold flex items-center gap-1.5">
                                        <Database className="w-3.5 h-3.5 text-slate-400" />
                                        Source Primary
                                    </div>
                                    <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 mt-1 truncate">
                                        {repStatus.source?.title || repStatus.source?.name || 'Unlinked'}
                                    </div>
                                    <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 font-mono">
                                        LSN: {repStatus.source?.current_lsn || '—'} · TL {repStatus.source?.timeline_id ?? '—'}
                                    </div>
                                </div>

                                <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5">
                                    <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold flex items-center gap-1.5">
                                        <Database className="w-3.5 h-3.5 text-blue-400" />
                                        Replica State
                                    </div>
                                    <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 mt-1 truncate">
                                        {repStatus.replica?.current_primary || repStatus.replica?.name}
                                    </div>
                                    <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 font-mono">
                                        Replay: {repStatus.replica?.replay_lsn || '—'} · TL {repStatus.replica?.timeline_id ?? '—'}
                                    </div>
                                </div>
                            </div>

                            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs text-slate-600 dark:text-slate-400 pt-1">
                                <div>
                                    <span className="font-medium text-slate-700 dark:text-slate-300">Replica Received LSN:</span>{' '}
                                    <span className="font-mono">{repStatus.replica?.receive_lsn || '—'}</span>
                                </div>
                                <div>
                                    <span className="font-medium text-slate-700 dark:text-slate-300">Last Replayed Transaction:</span>{' '}
                                    <span>{formatDateTime(repStatus.replica?.last_replay_at)}</span>
                                </div>
                                <div>
                                    <span className="font-medium text-slate-700 dark:text-slate-300">Replica Instances Ready:</span>{' '}
                                    <span>
                                        {repStatus.replica?.ready_instances ?? '—'} / {repStatus.replica?.instances ?? '—'}
                                    </span>
                                </div>
                                <div>
                                    <span className="font-medium text-slate-700 dark:text-slate-300">Source Cluster Phase:</span>{' '}
                                    <span>{repStatus.source?.reachable ? repStatus.source?.phase || 'Online' : 'Unreachable / Unlinked'}</span>
                                </div>
                            </div>
                        </>
                    ) : null}
                </div>
            )}

            <BackgroundTaskHistoryCard
                id="pgsql-dr-history-card"
                taskType="pgsql_failover"
                resourceType="pgsql"
                resourceId={platformId}
                title="Failover Run History"
                subtitle="Historical DR failover executions and step-by-step state"
                emptyText="No failover runs recorded for this cluster yet."
                refreshKey={drState?.updated_at || drState?.status}
                onResume={handleResumeDr}
                resuming={resuming}
                allowResumeInProgress={true}
                renderRunDetails={(run) => {
                    const ctx = run.context || {};
                    const srcId = ctx.source_id || run.related_resource_id;
                    const src = ctx.source_cluster || (srcId || ctx.source_name ? {
                        id: srcId,
                        name: ctx.source_name,
                    } : null);
                    const tgt = ctx.target_cluster || (run.resource_id || run.resource_name || ctx.target_name ? {
                        id: run.resource_id,
                        name: ctx.target_name || run.resource_name,
                    } : null);

                    if (!src && !tgt) return null;

                    const formatEndpoint = (ep, fallbackId) => {
                        if (!ep) return { primary: fallbackId ? `#${fallbackId}` : 'Unknown', secondary: null, project: null, k8s: null };
                        const title = ep.title;
                        const name = ep.name;
                        const primary = title || name || (ep.id ? `#${ep.id}` : 'Unknown');
                        const secondary = title && name && title !== name ? name : null;
                        const project = ep.project_title || ep.project_name || (ep.project_id ? `#${ep.project_id}` : null);
                        const k8s = ep.k8s_cluster_title || ep.k8s_cluster_name || (ep.k8s_cluster_id ? `#${ep.k8s_cluster_id}` : null);
                        return { primary, secondary, project, k8s };
                    };

                    const srcInfo = formatEndpoint(src, srcId);
                    const tgtInfo = formatEndpoint(tgt, run.resource_id);

                    return (
                        <div
                            id={`pgsql-dr-run-direction-${run.id}`}
                            className="flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-3 rounded-md border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900/60 px-3 py-2 text-xs"
                        >
                            <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-baseline gap-1.5">
                                    <span className="text-[10px] uppercase tracking-wider font-semibold text-slate-400 dark:text-slate-500">
                                        From
                                    </span>
                                    <span className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                                        {srcInfo.primary}
                                    </span>
                                    {srcInfo.secondary && (
                                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                                            ({srcInfo.secondary})
                                        </span>
                                    )}
                                </div>
                                {(srcInfo.project || srcInfo.k8s) && (
                                    <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                                        {srcInfo.project && (
                                            <span
                                                className="dxc-project-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/20"
                                                title={`Project: ${srcInfo.project}`}
                                            >
                                                <Briefcase size={12} className="shrink-0" />
                                                <span>{srcInfo.project}</span>
                                            </span>
                                        )}
                                        {srcInfo.k8s && (
                                            <span
                                                className="dxc-k8s-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                                                title={`Kubernetes Cluster: ${srcInfo.k8s}`}
                                            >
                                                <Server size={12} className="shrink-0" />
                                                <span>{srcInfo.k8s}</span>
                                            </span>
                                        )}
                                    </div>
                                )}
                            </div>

                            <ArrowRight className="w-4 h-4 text-indigo-500 dark:text-indigo-400 shrink-0 hidden sm:block" />

                            <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-baseline gap-1.5">
                                    <span className="text-[10px] uppercase tracking-wider font-semibold text-indigo-500 dark:text-indigo-400">
                                        To (Promoted)
                                    </span>
                                    <span className="font-semibold text-slate-800 dark:text-slate-100 truncate">
                                        {tgtInfo.primary}
                                    </span>
                                    {tgtInfo.secondary && (
                                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                                            ({tgtInfo.secondary})
                                        </span>
                                    )}
                                </div>
                                {(tgtInfo.project || tgtInfo.k8s) && (
                                    <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                                        {tgtInfo.project && (
                                            <span
                                                className="dxc-project-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/20"
                                                title={`Project: ${tgtInfo.project}`}
                                            >
                                                <Briefcase size={12} className="shrink-0" />
                                                <span>{tgtInfo.project}</span>
                                            </span>
                                        )}
                                        {tgtInfo.k8s && (
                                            <span
                                                className="dxc-k8s-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                                                title={`Kubernetes Cluster: ${tgtInfo.k8s}`}
                                            >
                                                <Server size={12} className="shrink-0" />
                                                <span>{tgtInfo.k8s}</span>
                                            </span>
                                        )}
                                    </div>
                                )}
                            </div>
                        </div>
                    );
                }}
            />
        </div>
    );
};

export default DisasterRecoveryTab;
