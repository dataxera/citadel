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
                <div className={`grid gap-4 ${clusters.length === 1 ? 'grid-cols-1' : 'grid-cols-1 md:grid-cols-2'}`}>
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
                                            <div className="flex items-center gap-2">
                                                <span
                                                    className={`w-2.5 h-2.5 rounded-full shrink-0 ${dotClass}`}
                                                    title={`Status: ${cluster.status}`}
                                                />
                                                <h4 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                                                    {cluster.title}
                                                </h4>
                                            </div>
                                            <div className="flex items-center gap-2 mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                                                <span>{cluster.type}</span>
                                                {cluster.k8s_version && (
                                                    <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                        {cluster.k8s_version}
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

                                    <ChevronRight size={18} className="text-slate-400 shrink-0 mt-1" />
                                </div>

                                {cluster.status !== 'online' && cluster.message && (
                                    <p className="text-xs text-red-600 dark:text-red-400 bg-red-500/10 rounded-lg px-3 py-2 line-clamp-2">
                                        {cluster.message}
                                    </p>
                                )}

                                <div className="grid grid-cols-2 gap-3 text-xs">
                                    <div>
                                        <div className="flex justify-between mb-1">
                                            <span className="text-slate-500 dark:text-slate-400">CPU</span>
                                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                                {cpuPct}%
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
                                            <span className="text-slate-500 dark:text-slate-400">RAM</span>
                                            <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                                {ramPct}%
                                            </span>
                                        </div>
                                        <div className="h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                                            <div
                                                className={`h-full rounded-full ${barColor(ramPct)}`}
                                                style={{ width: `${ramPct}%` }}
                                            />
                                        </div>
                                    </div>
                                </div>

                                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-xs">
                                    <span className="text-slate-600 dark:text-slate-300 font-medium">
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

                                    {cluster.sync_in_progress ? (
                                        <span className="inline-flex items-center gap-1 text-blue-500 font-semibold">
                                            <RefreshCw size={12} className="animate-spin" />
                                            Syncing...
                                        </span>
                                    ) : cluster.needs_sync ? (
                                        <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-semibold">
                                            <AlertTriangle size={12} />
                                            Needs Sync
                                        </span>
                                    ) : cluster.status === 'online' ? (
                                        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-semibold">
                                            <CheckCircle2 size={12} />
                                            Integrations Synced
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
