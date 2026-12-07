/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import {
    Server,
    Cpu,
    Boxes,
    HardDrive,
    FolderKanban,
} from 'lucide-react';

const getUsageBarColor = (pct) => {
    if (pct >= 85) return 'bg-red-500';
    if (pct >= 70) return 'bg-amber-500';
    return 'bg-emerald-500';
};

/**
 * Top-level operational KPI strip for Fleet Overview.
 */
const FleetHealthStrip = ({ summary }) => {
    const clustersOnline = summary?.clusters_online ?? 0;
    const clustersTotal = summary?.clusters_total ?? 0;
    const clustersUnhealthy = Math.max(0, clustersTotal - clustersOnline);

    const nodesReady = summary?.nodes_ready ?? 0;
    const nodesTotal = summary?.nodes_total ?? 0;
    const nodesUnhealthy = Math.max(0, nodesTotal - nodesReady);

    const cpuAlloc = summary?.cpu_allocated ?? 0;
    const cpuTotal = summary?.cpu_total ?? 0;
    const cpuPct = cpuTotal > 0 ? Math.min(100, Math.round((cpuAlloc / cpuTotal) * 100)) : 0;

    const ramAlloc = summary?.ram_allocated ?? 0;
    const ramTotal = summary?.ram_total ?? 0;
    const ramPct = ramTotal > 0 ? Math.min(100, Math.round((ramAlloc / ramTotal) * 100)) : 0;

    const projectsTotal = summary?.projects_total ?? 0;
    const projectsNeedingSync = summary?.projects_needing_sync ?? 0;
    const projectsSynced = Math.max(0, projectsTotal - projectsNeedingSync);

    const servicesOnline = summary?.services_online ?? 0;
    const servicesTotal = summary?.services_total ?? 0;
    const servicesDegraded =
        (summary?.services_error ?? 0) +
        (summary?.services_offline ?? 0) +
        (summary?.services_pending ?? 0);

    return (
        <div
            id="fleet-health-strip"
            className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4"
        >
            {/* Clusters Online */}
            <div id="kpi-clusters-online" className="dxc-card p-5 flex flex-col justify-between gap-3">
                <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Clusters Online
                    </span>
                    <div className="w-9 h-9 rounded-xl bg-blue-500/10 flex items-center justify-center text-blue-500">
                        <Server className="w-4 h-4" />
                    </div>
                </div>
                <div>
                    <div className="flex items-baseline gap-1.5 tabular-nums">
                        <span className="text-2xl font-black text-slate-900 dark:text-white">
                            {clustersOnline}
                        </span>
                        <span className="text-sm font-semibold text-slate-400">
                            / {clustersTotal}
                        </span>
                    </div>
                    <p className="text-xs mt-1 text-slate-500 dark:text-slate-400">
                        {clustersUnhealthy > 0 ? (
                            <span className="text-red-500 font-semibold">
                                {clustersUnhealthy} offline / error
                            </span>
                        ) : (
                            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                                All clusters reachable
                            </span>
                        )}
                    </p>
                </div>
            </div>

            {/* Nodes Ready */}
            <div id="kpi-nodes-ready" className="dxc-card p-5 flex flex-col justify-between gap-3">
                <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Nodes Ready
                    </span>
                    <div className="w-9 h-9 rounded-xl bg-indigo-500/10 flex items-center justify-center text-indigo-500">
                        <HardDrive className="w-4 h-4" />
                    </div>
                </div>
                <div>
                    <div className="flex items-baseline gap-1.5 tabular-nums">
                        <span className="text-2xl font-black text-slate-900 dark:text-white">
                            {nodesReady}
                        </span>
                        <span className="text-sm font-semibold text-slate-400">
                            / {nodesTotal}
                        </span>
                    </div>
                    <p className="text-xs mt-1 text-slate-500 dark:text-slate-400">
                        {nodesUnhealthy > 0 ? (
                            <span className="text-red-500 font-semibold">
                                {nodesUnhealthy} not ready / pressured
                            </span>
                        ) : (
                            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                                All nodes healthy
                            </span>
                        )}
                    </p>
                </div>
            </div>

            {/* Platform Services */}
            <div id="kpi-platform-services" className="dxc-card p-5 flex flex-col justify-between gap-3">
                <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Platform Services
                    </span>
                    <div className="w-9 h-9 rounded-xl bg-purple-500/10 flex items-center justify-center text-purple-500">
                        <Boxes className="w-4 h-4" />
                    </div>
                </div>
                <div>
                    <div className="flex items-baseline gap-1.5 tabular-nums">
                        <span className="text-2xl font-black text-slate-900 dark:text-white">
                            {servicesOnline}
                        </span>
                        <span className="text-sm font-semibold text-slate-400">
                            / {servicesTotal}
                        </span>
                    </div>
                    <p className="text-xs mt-1 text-slate-500 dark:text-slate-400">
                        {servicesDegraded > 0 ? (
                            <span className="text-amber-600 dark:text-amber-400 font-semibold">
                                {servicesDegraded} degraded / pending
                            </span>
                        ) : (
                            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                                All services online
                            </span>
                        )}
                    </p>
                </div>
            </div>

            {/* Projects */}
            <div id="kpi-projects" className="dxc-card p-5 flex flex-col justify-between gap-3">
                <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Projects
                    </span>
                    <div
                        className={`w-9 h-9 rounded-xl flex items-center justify-center ${
                            projectsNeedingSync > 0
                                ? 'bg-amber-500/10 text-amber-500'
                                : 'bg-teal-500/10 text-teal-500'
                        }`}
                    >
                        <FolderKanban className="w-4 h-4" />
                    </div>
                </div>
                <div>
                    <div className="flex items-baseline gap-1.5 tabular-nums">
                        <span className="text-2xl font-black text-slate-900 dark:text-white">
                            {projectsSynced}
                        </span>
                        <span className="text-sm font-semibold text-slate-400">
                            / {projectsTotal}
                        </span>
                    </div>
                    <p className="text-xs mt-1 text-slate-500 dark:text-slate-400">
                        {projectsTotal === 0 ? (
                            'No projects created'
                        ) : projectsNeedingSync > 0 ? (
                            <span className="text-amber-600 dark:text-amber-400 font-semibold">
                                {projectsNeedingSync} {projectsNeedingSync === 1 ? 'needs' : 'need'} sync
                            </span>
                        ) : (
                            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                                All projects synced
                            </span>
                        )}
                    </p>
                </div>
            </div>

            {/* Fleet Capacity */}
            <div id="kpi-fleet-capacity" className="dxc-card p-5 flex flex-col justify-between gap-2.5 sm:col-span-2">
                <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Fleet Capacity
                    </span>
                    <div className="w-9 h-9 rounded-xl bg-cyan-500/10 flex items-center justify-center text-cyan-500">
                        <Cpu className="w-4 h-4" />
                    </div>
                </div>
                <div className="space-y-2">
                    <div>
                        <div className="flex justify-between text-xs mb-1">
                            <span className="font-semibold text-slate-600 dark:text-slate-300">CPU</span>
                            <span className="text-slate-500 dark:text-slate-400 font-mono">
                                {cpuAlloc.toFixed(1)}/{cpuTotal.toFixed(0)}c ({cpuPct}%)
                            </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                            <div
                                className={`h-full rounded-full transition-all ${getUsageBarColor(cpuPct)}`}
                                style={{ width: `${cpuPct}%` }}
                            />
                        </div>
                    </div>
                    <div>
                        <div className="flex justify-between text-xs mb-1">
                            <span className="font-semibold text-slate-600 dark:text-slate-300">RAM</span>
                            <span className="text-slate-500 dark:text-slate-400 font-mono">
                                {ramAlloc.toFixed(1)}/{ramTotal.toFixed(0)}G ({ramPct}%)
                            </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                            <div
                                className={`h-full rounded-full transition-all ${getUsageBarColor(ramPct)}`}
                                style={{ width: `${ramPct}%` }}
                            />
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default FleetHealthStrip;
