/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Server,
    AlertTriangle,
    CheckCircle2,
    RefreshCw,
    ChevronRight,
    HardDrive,
    Boxes,
    Bell,
    Clock,
} from 'lucide-react';

const STATUS_DOT = {
    online: 'bg-emerald-500',
    offline: 'bg-slate-400',
    error: 'bg-red-500',
    unknown: 'bg-amber-500',
};

const barColor = (pct) => {
    if (pct >= 85) return 'bg-red-500';
    if (pct >= 70) return 'bg-amber-500';
    return 'bg-blue-500';
};

const formatRelativeTime = (isoString) => {
    if (!isoString) return null;
    const ts = new Date(isoString).getTime();
    if (Number.isNaN(ts)) return null;
    const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (diffSec < 60) return 'Just now';
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    return `${Math.floor(diffHr / 24)}d ago`;
};

/**
 * Grid of Kubernetes cluster health, capacity, and integration sync cards.
 */
const ClusterHealthGrid = ({ clusters = [] }) => {
    const navigate = useNavigate();

    return (
        <section id="fleet-cluster-health-grid" className="space-y-4">
            <div className="flex items-center justify-between">
                <h3 className="text-lg font-bold tracking-tight text-slate-950 dark:text-white">
                    Cluster Health &amp; Capacity
                </h3>
                <button
                    type="button"
                    onClick={() => navigate('/k8s-clusters')}
                    className="min-h-[36px] px-3 py-1.5 rounded-lg inline-flex items-center text-sm font-semibold text-blue-500 hover:text-blue-400 hover:bg-blue-500/10 transition-colors"
                >
                    Manage Clusters &rarr;
                </button>
            </div>

            {clusters.length === 0 ? (
                <div className="dxc-card p-6 text-center text-sm text-slate-500 dark:text-slate-400">
                    No Kubernetes clusters registered yet.
                </div>
            ) : (
                <div className={`grid gap-4 ${clusters.length === 1 ? 'grid-cols-1' : clusters.length === 2 ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3'}`}>
                    {clusters.map((cluster) => {
                        const cpuPct =
                            cluster.cpu_total > 0
                                ? Math.min(100, Math.round((cluster.cpu_allocated / cluster.cpu_total) * 100))
                                : 0;
                        const ramPct =
                            cluster.ram_total > 0
                                ? Math.min(100, Math.round((cluster.ram_allocated / cluster.ram_total) * 100))
                                : 0;
                        const dotClass = STATUS_DOT[cluster.status] || STATUS_DOT.unknown;
                        const storageTotal = cluster.storage_total_gib ?? 0;
                        const storageUsed = cluster.storage_used_gib;
                        const storagePct =
                            storageTotal > 0 && storageUsed != null
                                ? Math.min(100, Math.round((storageUsed / storageTotal) * 100))
                                : null;
                        const unhealthyNodes = cluster.unhealthy_nodes || [];
                        const missingIntegrations = cluster.missing_integrations || [];
                        const lastChecked = formatRelativeTime(cluster.last_update);

                        return (
                            <div
                                key={cluster.id}
                                onClick={() => navigate(`/k8s-clusters/${cluster.id}`)}
                                className="fleet-cluster-card dxc-card-interactive p-5 space-y-4 border border-slate-200 dark:border-slate-800"
                            >
                                <div className="flex items-start justify-between gap-3">
                                    <div className="flex items-center gap-3 min-w-0">
                                        <div className="w-10 h-10 rounded-xl bg-blue-500/10 flex items-center justify-center text-blue-500 shrink-0">
                                            <Server size={18} />
                                        </div>
                                        <div className="min-w-0">
                                            <div className="flex flex-wrap items-center gap-2">
                                                <span
                                                    className={`w-2.5 h-2.5 rounded-full shrink-0 ${dotClass}`}
                                                    title={`Status: ${cluster.status}`}
                                                />
                                                <h4 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                                                    {cluster.title}
                                                </h4>
                                                {cluster.environment && (
                                                    <span className="dxc-badge dxc-badge-neutral text-[10px] capitalize">
                                                        {cluster.environment}
                                                    </span>
                                                )}
                                            </div>
                                            <div className="flex flex-wrap items-center gap-2 mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                                                <span>{cluster.type}</span>
                                                {cluster.k8s_version && (
                                                    <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                        {cluster.k8s_version}
                                                    </span>
                                                )}
                                                {cluster.stack_name && (
                                                    <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                        Stack: {cluster.stack_name}
                                                    </span>
                                                )}
                                                {cluster.stack_k8s_compatible === false && (
                                                    <span
                                                        className="dxc-badge dxc-badge-warning text-[10px] inline-flex items-center gap-1"
                                                        title={`Supported Kubernetes versions: ${(cluster.stack_supported_k8s_versions || []).join(', ')}`}
                                                    >
                                                        <AlertTriangle size={10} />
                                                        Incompatible Stack
                                                    </span>
                                                )}
                                            </div>
                                        </div>
                                    </div>

                                    <div className="flex items-center gap-2 shrink-0 mt-1">
                                        {lastChecked && (
                                            <span
                                                className="hidden sm:inline-flex items-center gap-1 text-[11px] text-slate-400 dark:text-slate-500"
                                                title={`Last status update: ${cluster.last_update}`}
                                            >
                                                <Clock size={11} />
                                                {lastChecked}
                                            </span>
                                        )}
                                        <ChevronRight size={18} className="text-slate-400" />
                                    </div>
                                </div>

                                {cluster.status !== 'online' && cluster.message && (
                                    <p className="text-xs text-red-600 dark:text-red-400 bg-red-500/10 rounded-lg px-3 py-2 line-clamp-2">
                                        {cluster.message}
                                    </p>
                                )}

                                {unhealthyNodes.length > 0 && (
                                    <div className="text-xs text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/20 rounded-lg px-3 py-2 flex items-start gap-2">
                                        <AlertTriangle size={14} className="shrink-0 mt-0.5 text-amber-500" />
                                        <span className="line-clamp-2">
                                            Unhealthy nodes:{' '}
                                            {unhealthyNodes
                                                .slice(0, 3)
                                                .map((n) => `${n.name} (${n.reason || n.status})`)
                                                .join(', ')}
                                            {unhealthyNodes.length > 3 ? ` +${unhealthyNodes.length - 3} more` : ''}
                                        </span>
                                    </div>
                                )}

                                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
                                    <div>
                                        <div className="flex justify-between mb-1">
                                            <span className="text-slate-500 dark:text-slate-400 font-medium">CPU</span>
                                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                                {(cluster.cpu_allocated ?? 0).toFixed(1)}/{(cluster.cpu_total ?? 0).toFixed(0)}c ({cpuPct}%)
                                            </span>
                                        </div>
                                        <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                                            <div
                                                className={`h-full rounded-full ${barColor(cpuPct)}`}
                                                style={{ width: `${cpuPct}%` }}
                                            />
                                        </div>
                                    </div>
                                    <div>
                                        <div className="flex justify-between mb-1">
                                            <span className="text-slate-500 dark:text-slate-400 font-medium">RAM</span>
                                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                                {(cluster.ram_allocated ?? 0).toFixed(1)}/{(cluster.ram_total ?? 0).toFixed(0)}G ({ramPct}%)
                                            </span>
                                        </div>
                                        <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                                            <div
                                                className={`h-full rounded-full ${barColor(ramPct)}`}
                                                style={{ width: `${ramPct}%` }}
                                            />
                                        </div>
                                    </div>
                                    <div>
                                        <div className="flex justify-between mb-1">
                                            <span className="text-slate-500 dark:text-slate-400 font-medium">Storage (PVs)</span>
                                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                                {(cluster.pv_count ?? 0) === 0
                                                    ? 'No PVs'
                                                    : storagePct != null
                                                        ? `${storageUsed.toFixed(1)}/${storageTotal.toFixed(0)}G (${storagePct}%)`
                                                        : `${storageTotal.toFixed(0)}G (${cluster.pv_bound ?? 0}/${cluster.pv_count} bound)`}
                                            </span>
                                        </div>
                                        <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                                            <div
                                                className={`h-full rounded-full ${
                                                    storagePct != null ? barColor(storagePct) : 'bg-slate-400/50'
                                                }`}
                                                style={{
                                                    width: `${
                                                        storagePct != null
                                                            ? storagePct
                                                            : (cluster.pv_count ?? 0) > 0
                                                                ? Math.round(((cluster.pv_bound ?? 0) / cluster.pv_count) * 100)
                                                                : 0
                                                    }%`,
                                                }}
                                            />
                                        </div>
                                    </div>
                                </div>

                                <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 pt-2.5 border-t border-slate-100 dark:border-slate-800/80 text-xs">
                                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
                                        <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300 font-medium">
                                            <HardDrive size={13} className="text-slate-400" />
                                            Nodes:{' '}
                                            <span
                                                className={
                                                    cluster.ready_nodes < cluster.total_nodes
                                                        ? 'text-red-500 font-bold'
                                                        : 'font-bold'
                                                }
                                            >
                                                {cluster.ready_nodes}/{cluster.total_nodes}
                                            </span>{' '}
                                            Ready
                                        </span>

                                        <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300 font-medium">
                                            <Boxes size={13} className="text-slate-400" />
                                            <span>
                                                <strong className="text-slate-900 dark:text-white">{cluster.projects_count ?? 0}</strong>{' '}
                                                {(cluster.projects_count ?? 0) === 1 ? 'Project' : 'Projects'}
                                            </span>
                                            <span className="text-slate-400">&middot;</span>
                                            <span
                                                className={
                                                    (cluster.services_degraded ?? 0) > 0
                                                        ? 'text-amber-600 dark:text-amber-400 font-semibold'
                                                        : ''
                                                }
                                            >
                                                <strong className={(cluster.services_degraded ?? 0) > 0 ? '' : 'text-slate-900 dark:text-white'}>
                                                    {cluster.services_online ?? 0}/{cluster.services_total ?? 0}
                                                </strong>{' '}
                                                Services
                                            </span>
                                        </span>

                                        <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300 font-medium">
                                            <Bell size={13} className="text-slate-400" />
                                            {!cluster.kube_prometheus_stack_installed ? (
                                                <span className="text-slate-400">Monitoring off</span>
                                            ) : (cluster.alerts_critical ?? 0) > 0 ? (
                                                <span className="text-red-500 font-semibold">
                                                    {cluster.alerts_critical} critical
                                                    {(cluster.alerts_warning ?? 0) > 0 ? `, ${cluster.alerts_warning} warn` : ''}
                                                </span>
                                            ) : (cluster.alerts_warning ?? 0) > 0 ? (
                                                <span className="text-amber-600 dark:text-amber-400 font-semibold">
                                                    {cluster.alerts_warning} warning
                                                </span>
                                            ) : (cluster.alerts_total ?? 0) > 0 ? (
                                                <span className="text-slate-500 dark:text-slate-400">
                                                    {cluster.alerts_total} info
                                                </span>
                                            ) : (
                                                <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                                                    0 firing alerts
                                                </span>
                                            )}
                                        </span>
                                    </div>

                                    {cluster.sync_in_progress ? (
                                        <span className="inline-flex items-center gap-1 text-blue-500 font-semibold">
                                            <RefreshCw size={12} className="animate-spin" />
                                            Syncing...
                                        </span>
                                    ) : cluster.needs_sync ? (
                                        <span
                                            className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-semibold"
                                            title={
                                                missingIntegrations.length > 0
                                                    ? `Missing or errored: ${missingIntegrations.join(', ')}`
                                                    : undefined
                                            }
                                        >
                                            <AlertTriangle size={12} />
                                            Needs Sync
                                            {cluster.integrations_total > 0 && (
                                                <span className="font-mono text-[11px] opacity-80">
                                                    ({cluster.integrations_installed ?? 0}/{cluster.integrations_total})
                                                </span>
                                            )}
                                        </span>
                                    ) : cluster.status === 'online' ? (
                                        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-semibold">
                                            <CheckCircle2 size={12} />
                                            Integrations Synced
                                            {cluster.integrations_total > 0 && (
                                                <span className="font-mono text-[11px] opacity-80">
                                                    ({cluster.integrations_installed ?? 0}/{cluster.integrations_total})
                                                </span>
                                            )}
                                        </span>
                                    ) : null}
                                </div>
                            </div>
                        );
                    })}
                </div>
            )}
        </section>
    );
};

export default ClusterHealthGrid;
