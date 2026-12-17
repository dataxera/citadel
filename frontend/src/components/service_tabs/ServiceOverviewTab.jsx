// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useCallback } from 'react';
import {
    Activity,
    AlertTriangle,
    Bell,
    CheckCircle2,
    Cpu,
    HardDrive,
    Loader2,
    MemoryStick,
    Network,
    RefreshCw,
    Server,
    Zap,
} from 'lucide-react';
import apiClient from '../../services/api';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { cn } from '../../utils/cn';
import PageLayout from '../PageLayout';

const formatAge = (isoTimestamp) => {
    if (!isoTimestamp) return '—';
    const ms = new Date(isoTimestamp).getTime();
    if (Number.isNaN(ms)) return '—';
    const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (diffSec < 60) return `${diffSec}s`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 48) return `${diffHr}h`;
    return `${Math.floor(diffHr / 24)}d`;
};

const PodPhaseBadge = ({ phase, reason }) => {
    const label = reason && reason !== phase ? `${phase} (${reason})` : (phase || 'Unknown');
    const normalized = (phase || '').toLowerCase();
    const cls =
        normalized === 'running'
            ? 'dxc-badge-success'
            : normalized === 'pending'
              ? 'dxc-badge-warning'
              : normalized === 'failed' || normalized === 'unknown' || normalized === 'terminating'
                ? 'dxc-badge-danger'
                : 'dxc-badge-neutral';
    return <span className={cls}>{label}</span>;
};

const ProbeBadge = ({ probe }) => {
    const status = (probe?.status || 'unknown').toLowerCase();
    const cls =
        status === 'online'
            ? 'dxc-badge-success'
            : status === 'offline'
              ? 'dxc-badge-danger'
              : 'dxc-badge-neutral';
    return (
        <span
            className={cn(cls, 'inline-flex items-center gap-1')}
            title={probe?.message || `Probe status: ${status}`}
        >
            <span>{status.toUpperCase()}</span>
            {typeof probe?.latency_ms === 'number' && (
                <span className="opacity-75 font-mono">({probe.latency_ms}ms)</span>
            )}
        </span>
    );
};

const AlertSeverityBadge = ({ severity }) => {
    const norm = (severity || 'warning').toLowerCase();
    const cls =
        norm === 'critical'
            ? 'dxc-badge-danger'
            : norm === 'warning'
              ? 'dxc-badge-warning'
              : 'dxc-badge-neutral';
    return <span className={cls}>{norm.toUpperCase()}</span>;
};

const PvcPhaseBadge = ({ phase }) => {
    const norm = (phase || 'unknown').toLowerCase();
    const cls =
        norm === 'bound'
            ? 'dxc-badge-success'
            : norm === 'pending'
              ? 'dxc-badge-warning'
              : norm === 'lost' || norm === 'failed'
                ? 'dxc-badge-danger'
                : 'dxc-badge-neutral';
    return <span className={cls}>{(phase || 'Unknown').toUpperCase()}</span>;
};

const PvcUtilizationCell = ({ pvc }) => {
    const cap = typeof pvc.capacity_gib === 'number' ? pvc.capacity_gib : 0;
    const hasTelemetry = typeof pvc.used_gib === 'number';
    if (!hasTelemetry) {
        return <span className="text-xs text-slate-400">No live telemetry</span>;
    }
    const pct = cap > 0 ? Math.min(100, Math.round((pvc.used_gib / cap) * 100)) : 0;
    const barClass = pct >= 90 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500';
    return (
        <div className="min-w-[160px] space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {pvc.used_gib.toFixed(2)} / {cap.toFixed(2)} GiB
                </span>
                <span className="text-[11px] font-bold text-slate-400 tabular-nums">{pct}%</span>
            </div>
            <div className="h-1.5 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                <div
                    className={cn('h-full transition-all duration-500', barClass)}
                    style={{ width: `${pct}%` }}
                />
            </div>
        </div>
    );
};

const ResourceCard = ({ title, icon, used, total, requested, unit, barColor, subtitle }) => {
    const hasUsed = typeof used === 'number';
    const hasTotal = typeof total === 'number' && total > 0;
    const pct = hasUsed && hasTotal ? Math.min(100, Math.round((used / total) * 100)) : 0;

    return (
        <div className="dxc-overview-resource-card p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-3">
            <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                    <div className="p-2 rounded-xl bg-blue-500/10 text-blue-500">
                        {icon}
                    </div>
                    <div>
                        <h4 className="text-sm font-bold text-slate-800 dark:text-slate-100">{title}</h4>
                        {subtitle && <p className="text-xs text-slate-400">{subtitle}</p>}
                    </div>
                </div>
                {hasUsed && hasTotal && (
                    <span className="text-xs font-bold text-slate-500 dark:text-slate-400 tabular-nums">
                        {pct}%
                    </span>
                )}
            </div>

            <div className="space-y-1.5">
                <div className="flex items-baseline justify-between text-sm">
                    <span className="font-bold text-slate-900 dark:text-white tabular-nums">
                        {hasUsed ? `${used.toFixed(2)} ${unit}` : 'No live telemetry'}
                    </span>
                    <span className="text-xs text-slate-500 tabular-nums">
                        {hasTotal ? `/ ${total.toFixed(2)} ${unit}` : ''}
                    </span>
                </div>
                <div className="h-2 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                    <div
                        className={cn('h-full transition-all duration-500', barColor)}
                        style={{ width: `${hasUsed && hasTotal ? pct : 0}%` }}
                    />
                </div>
                {typeof requested === 'number' && (
                    <p className="text-xs text-slate-500 tabular-nums">
                        Requested: {requested.toFixed(2)} {unit}
                    </p>
                )}
            </div>
        </div>
    );
};

/**
 * Generic Service Overview tab displaying pods, probed service ports,
 * CPU/RAM/Storage usage, and Alertmanager/Prometheus alerts.
 */
const ServiceOverviewTab = ({
    entityPath,
    platformId,
    isActive,
    status,
    onDeploy,
    canDeploy = true,
    notDeployedTitle = 'Cluster Not Deployed',
    notDeployedDescription = 'Deploy the service to view pods, port health, resource usage, and alerts.',
    deployButtonText = 'DEPLOY CLUSTER',
    headerContent = null,
}) => {
    const [overview, setOverview] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);

    const fetchOverview = useCallback(
        async (refresh = false) => {
            if (!isActive || !entityPath || !platformId) return;
            setLoading((prev) => (overview === null ? true : prev));
            try {
                const res = await apiClient.get(`${entityPath}/${platformId}/_overview`, {
                    params: refresh ? { refresh: true } : undefined,
                });
                setOverview(res.data);
                setError(null);
            } catch (err) {
                setError(err.response?.data?.detail || err.message || 'Failed to load service overview');
            } finally {
                setLoading(false);
            }
        },
        [isActive, entityPath, platformId, overview],
    );

    const isDecommissioning = status === 'decommissioning';

    useVisibilityPolling(
        () => {
            fetchOverview(false);
        },
        Boolean(isActive && entityPath && platformId),
        isDecommissioning ? 5000 : 10000,
    );

    if (!isActive) {
        return (
            <div className="dxc-overview-tab space-y-6 animate-in fade-in duration-500">
                {headerContent}
                <PageLayout.EmptyState
                    icon={<Zap size={40} />}
                    title={notDeployedTitle}
                    description={notDeployedDescription}
                    className="p-12 bg-slate-50/50 dark:bg-slate-950/20"
                >
                    {canDeploy && onDeploy && (
                        <div className="flex justify-center w-full">
                            <button
                                type="button"
                                onClick={onDeploy}
                                className="dxc-deploy-btn dxc-btn-primary px-8 py-3 flex items-center justify-center gap-2 text-base mt-6"
                            >
                                <Zap size={18} /> {deployButtonText}
                            </button>
                        </div>
                    )}
                </PageLayout.EmptyState>
            </div>
        );
    }

    if (loading && !overview) {
        return (
            <div className="dxc-overview-tab space-y-6 animate-in fade-in duration-500">
                {headerContent}
                <div className="flex items-center justify-center py-16 text-slate-400 gap-2">
                    <Loader2 size={20} className="animate-spin text-blue-500" />
                    <span>Loading service overview...</span>
                </div>
            </div>
        );
    }

    const pods = overview?.pods || [];
    const services = overview?.services || [];
    const resources = overview?.resources || {};
    const alerts = overview?.alerts || [];
    const cpu = resources.cpu || {};
    const mem = resources.memory || {};
    const pvcs = resources.storage?.pvcs || [];

    return (
        <div className="dxc-overview-tab space-y-6 animate-in fade-in duration-500">
            {headerContent}
            {isDecommissioning && (
                <div className="dxc-decommissioning-banner flex items-center gap-3 p-4 rounded-2xl border border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-200">
                    <Loader2 size={18} className="animate-spin text-amber-500 shrink-0" />
                    <div className="text-sm">
                        <span className="font-semibold">Decommissioning in progress.</span>{' '}
                        <span className="opacity-90">
                            Waiting for Kubernetes resources and pods to finish terminating before marking this service offline.
                        </span>
                    </div>
                </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2 text-sm text-slate-500">
                    <Activity size={16} className="text-blue-500" />
                    <span>
                        Namespace:{' '}
                        <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                            {overview?.namespace || '—'}
                        </span>
                    </span>
                </div>
                <button
                    type="button"
                    onClick={() => fetchOverview(true)}
                    disabled={loading}
                    className="dxc-overview-refresh-btn dxc-btn-secondary min-h-[38px] px-4 py-2 text-sm flex items-center gap-2"
                >
                    <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
                    <span>Refresh Live Metrics</span>
                </button>
            </div>

            {error && (
                <div className="p-4 rounded-xl border border-red-500/30 bg-red-500/10 text-red-500 text-sm flex items-center gap-2">
                    <AlertTriangle size={16} />
                    <span>{error}</span>
                </div>
            )}

            {/* 1. Resource Usage (CPU & Memory) */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <ResourceCard
                    title="CPU Usage"
                    icon={<Cpu size={18} />}
                    used={cpu.used_cores}
                    total={cpu.limit_cores || cpu.requested_cores}
                    requested={cpu.requested_cores}
                    unit="cores"
                    barColor="bg-blue-500"
                    subtitle={`${pods.length} pod${pods.length === 1 ? '' : 's'}`}
                />
                <ResourceCard
                    title="Memory Usage"
                    icon={<MemoryStick size={18} />}
                    used={mem.used_gib}
                    total={mem.limit_gib || mem.requested_gib}
                    requested={mem.requested_gib}
                    unit="GiB"
                    barColor="bg-purple-500"
                    subtitle={`${pods.length} pod${pods.length === 1 ? '' : 's'}`}
                />
            </div>

            {/* 2. Storage (Persistent Volume Claims) */}
            <div className="dxc-overview-pvcs-card rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 overflow-hidden">
                <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <HardDrive size={18} className="text-emerald-500" />
                        <h3 className="text-base font-bold text-slate-900 dark:text-white">
                            Storage / PVCs ({pvcs.length})
                        </h3>
                    </div>
                </div>
                {pvcs.length === 0 ? (
                    <div className="p-6 text-sm text-slate-500 text-center">No persistent volume claims found for this service.</div>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead className="bg-slate-50 dark:bg-slate-800/50 text-xs uppercase text-slate-500">
                                <tr>
                                    <th className="px-5 py-3">PVC Name</th>
                                    <th className="px-5 py-3">Status</th>
                                    <th className="px-5 py-3">Capacity</th>
                                    <th className="px-5 py-3">Usage</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                                {pvcs.map((pvc) => (
                                    <tr key={pvc.name} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                        <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800 dark:text-slate-200">
                                            {pvc.name}
                                        </td>
                                        <td className="px-5 py-3">
                                            <PvcPhaseBadge phase={pvc.phase} />
                                        </td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500 tabular-nums">
                                            {typeof pvc.capacity_gib === 'number' ? `${pvc.capacity_gib.toFixed(2)} GiB` : '—'}
                                        </td>
                                        <td className="px-5 py-3">
                                            <PvcUtilizationCell pvc={pvc} />
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            {/* 2. Pods */}
            <div className="dxc-overview-pods-card rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 overflow-hidden">
                <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <Server size={18} className="text-blue-500" />
                        <h3 className="text-base font-bold text-slate-900 dark:text-white">
                            Pods ({pods.length})
                        </h3>
                    </div>
                </div>
                {pods.length === 0 ? (
                    <div className="p-6 text-sm text-slate-500 text-center">No pods found for this service.</div>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead className="bg-slate-50 dark:bg-slate-800/50 text-xs uppercase text-slate-500">
                                <tr>
                                    <th className="px-5 py-3">Name</th>
                                    <th className="px-5 py-3">Status</th>
                                    <th className="px-5 py-3">Ready</th>
                                    <th className="px-5 py-3">Restarts</th>
                                    <th className="px-5 py-3">Node</th>
                                    <th className="px-5 py-3">Pod IP</th>
                                    <th className="px-5 py-3">Age</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                                {pods.map((pod) => (
                                    <tr key={pod.name} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                        <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800 dark:text-slate-200">
                                            {pod.name}
                                        </td>
                                        <td className="px-5 py-3">
                                            <PodPhaseBadge phase={pod.phase} reason={pod.status_reason} />
                                        </td>
                                        <td className="px-5 py-3 font-mono text-xs">{pod.ready}</td>
                                        <td className="px-5 py-3 font-mono text-xs">{pod.restarts}</td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500">{pod.node_name || '—'}</td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500">{pod.pod_ip || '—'}</td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500">{formatAge(pod.created_at)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            {/* 3. Services & Port Health */}
            <div className="dxc-overview-services-card rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 overflow-hidden">
                <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <Network size={18} className="text-blue-500" />
                        <h3 className="text-base font-bold text-slate-900 dark:text-white">
                            Services & Port Health ({services.length})
                        </h3>
                    </div>
                </div>
                {services.length === 0 ? (
                    <div className="p-6 text-sm text-slate-500 text-center">No Kubernetes services found for this service.</div>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead className="bg-slate-50 dark:bg-slate-800/50 text-xs uppercase text-slate-500">
                                <tr>
                                    <th className="px-5 py-3">Service</th>
                                    <th className="px-5 py-3">Type</th>
                                    <th className="px-5 py-3">Cluster IP</th>
                                    <th className="px-5 py-3">External IPs</th>
                                    <th className="px-5 py-3">Ports & Probe Status</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                                {services.map((svc) => (
                                    <tr key={svc.name} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                        <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800 dark:text-slate-200">
                                            {svc.name}
                                        </td>
                                        <td className="px-5 py-3 text-xs">{svc.type}</td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500">{svc.cluster_ip || '—'}</td>
                                        <td className="px-5 py-3 font-mono text-xs text-slate-500">
                                            {svc.external_ips?.length ? svc.external_ips.join(', ') : '—'}
                                        </td>
                                        <td className="px-5 py-3">
                                            <div className="flex flex-wrap gap-2">
                                                {(svc.ports || []).map((p, idx) => (
                                                    <div
                                                        key={`${svc.name}-${p.port}-${idx}`}
                                                        className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800/80 text-xs"
                                                    >
                                                        <span className="font-mono font-semibold">
                                                            {p.port}/{p.protocol}
                                                        </span>
                                                        {p.name && <span className="text-slate-400">({p.name})</span>}
                                                        <ProbeBadge probe={p.probe} />
                                                    </div>
                                                ))}
                                            </div>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            {/* 4. Alerts */}
            <div className="dxc-overview-alerts-card rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 overflow-hidden">
                <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <Bell size={18} className="text-blue-500" />
                        <h3 className="text-base font-bold text-slate-900 dark:text-white">
                            Alerts ({alerts.length})
                        </h3>
                    </div>
                    {!overview?.alertmanager_available && !overview?.prometheus_available && (
                        <span className="text-xs text-slate-400">
                            Alertmanager / Prometheus not detected on cluster
                        </span>
                    )}
                </div>
                {alerts.length === 0 ? (
                    <div className="p-6 flex items-center justify-center gap-2 text-sm text-emerald-500">
                        <CheckCircle2 size={18} />
                        <span>No active alerts for this service.</span>
                    </div>
                ) : (
                    <div className="divide-y divide-slate-200 dark:divide-slate-800">
                        {alerts.map((alert, idx) => (
                            <div key={`${alert.name}-${idx}`} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                                <div className="space-y-1">
                                    <div className="flex items-center gap-2">
                                        <AlertSeverityBadge severity={alert.severity} />
                                        <span className="font-semibold text-sm text-slate-900 dark:text-white">
                                            {alert.name}
                                        </span>
                                        <span className="text-xs text-slate-400 font-mono">
                                            [{alert.state}]
                                        </span>
                                    </div>
                                    {alert.summary && (
                                        <p className="text-xs text-slate-600 dark:text-slate-300">
                                            {alert.summary}
                                        </p>
                                    )}
                                </div>
                                {alert.starts_at && (
                                    <span className="text-xs font-mono text-slate-400 shrink-0">
                                        Since {new Date(alert.starts_at).toLocaleString()}
                                    </span>
                                )}
                            </div>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
};

export default ServiceOverviewTab;
