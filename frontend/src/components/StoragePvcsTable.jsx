// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { MoreVertical } from 'lucide-react';
import { cn } from '../utils/cn';
import DataTable from './DataTable';

/**
 * Status badge for Kubernetes PersistentVolumes and PersistentVolumeClaims.
 */
export const PvStatusBadge = ({ status }) => {
    const normalized = (status || 'unknown').toLowerCase();
    const styles = {
        bound: 'dxc-badge-success',
        available: 'dxc-badge-neutral',
        released: 'dxc-badge-warning',
        pending: 'dxc-badge-warning',
        failed: 'dxc-badge-danger',
        lost: 'dxc-badge-danger',
    };
    return (
        <span className={cn(styles[normalized] || 'dxc-badge-neutral')}>
            {(status || 'Unknown').toUpperCase()}
        </span>
    );
};

/**
 * Badge displaying the reclaim policy of a PersistentVolume or bound PVC.
 */
export const ReclaimPolicyBadge = ({ policy }) => {
    if (!policy) {
        return <span className="text-xs text-slate-400">—</span>;
    }
    if (policy === 'Retain') {
        return (
            <span
                title="Retain policy: deleting this resource keeps underlying storage data on the backend."
                className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30"
            >
                Retain
            </span>
        );
    }
    return (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400">
            {policy}
        </span>
    );
};

/**
 * Disk utilization progress bar cell shared by PV and PVC storage tables.
 */
export const PvUtilizationCell = ({ pv }) => {
    const cap = typeof pv?.capacity_gib === 'number' ? pv.capacity_gib : 0;
    const hasTelemetry = typeof pv?.used_gib === 'number';
    if (!hasTelemetry) {
        return (
            <div className="min-w-[160px] space-y-0.5">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {cap > 0 ? `${cap.toFixed(1)} GiB` : '—'}
                </span>
                <p className="text-[11px] text-slate-400">No usage telemetry</p>
            </div>
        );
    }
    const pct = typeof pv.utilization_pct === 'number'
        ? Math.min(100, Math.round(pv.utilization_pct))
        : (cap > 0 ? Math.min(100, Math.round((pv.used_gib / cap) * 100)) : 0);
    const barClass = pct >= 90 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500';
    return (
        <div className="min-w-[160px] space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {pv.used_gib.toFixed(2)} / {cap.toFixed(1)} GiB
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

/**
 * Shared PersistentVolumeClaims table used by Kubernetes cluster storage views
 * and platform service overview tabs.
 */
const StoragePvcsTable = ({
    pvcs = [],
    defaultNamespace = '',
    emptyMessage = 'No persistent volume claims found.',
    onToggleActions = null,
    footer = null,
    id = 'pvcs-table',
    widgetId = 'pvcs-utilization-widget',
}) => {
    const showActions = typeof onToggleActions === 'function';

    const columns = [
        {
            key: 'claim',
            label: 'Claim',
            render: (pvc) => {
                const namespace = pvc.namespace || defaultNamespace || '';
                return (
                    <>
                        <div className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">
                            {pvc.name}
                        </div>
                        {namespace && (
                            <div className="text-xs font-mono text-slate-400 mt-0.5">
                                {namespace}
                            </div>
                        )}
                    </>
                );
            },
        },
        {
            key: 'status',
            label: 'Status',
            render: (pvc) => <PvStatusBadge status={pvc.status || pvc.phase} />,
        },
        {
            key: 'reclaim',
            label: 'Reclaim',
            render: (pvc) => <ReclaimPolicyBadge policy={pvc.reclaim_policy} />,
        },
        {
            key: 'storage_class',
            label: 'StorageClass',
            render: (pvc) => (
                <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-mono text-slate-600 dark:text-slate-300">
                    {pvc.storage_class || '—'}
                </span>
            ),
        },
        {
            key: 'volume_name',
            label: 'Volume',
            mono: true,
            render: (pvc) => pvc.volume_name || '—',
        },
        {
            key: 'attached_pods',
            label: 'Attached Pods',
            mono: true,
            render: (pvc) => {
                const attachedPods = Array.isArray(pvc.attached_pods) ? pvc.attached_pods : [];
                return attachedPods.length > 0 ? (
                    <div className="flex flex-wrap gap-1 max-w-[200px]">
                        {attachedPods.map((podName) => (
                            <span
                                key={podName}
                                className="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-600 dark:text-indigo-300 text-[11px]"
                            >
                                {podName}
                            </span>
                        ))}
                    </div>
                ) : (
                    <span className="text-slate-400">None</span>
                );
            },
        },
        {
            key: 'utilization',
            label: 'Disk Utilization',
            render: (pvc) => <PvUtilizationCell pv={pvc} />,
        },
        ...(showActions
            ? [
                {
                    key: 'actions',
                    label: 'Actions',
                    align: 'right',
                    render: (pvc) => {
                        const namespace = pvc.namespace || defaultNamespace || '';
                        const pvcKey = namespace ? `${namespace}/${pvc.name}` : pvc.name;
                        return (
                            <button
                                type="button"
                                data-pvc-actions-btn={pvcKey}
                                aria-label={`Actions for PVC ${pvcKey}`}
                                onClick={(e) => onToggleActions(e, pvcKey, pvc)}
                                className="inline-flex items-center justify-center w-8 h-8 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                            >
                                <MoreVertical size={15} />
                            </button>
                        );
                    },
                },
            ]
            : []),
    ];

    return (
        <div id={widgetId}>
            <DataTable
                id={id}
                bordered={false}
                emptyVariant="inline"
                emptyMessage={emptyMessage}
                rows={pvcs}
                columns={columns}
                rowKey={(pvc) => {
                    const namespace = pvc.namespace || defaultNamespace || '';
                    return namespace ? `${namespace}/${pvc.name}` : pvc.name;
                }}
                getRowProps={(pvc) => {
                    const namespace = pvc.namespace || defaultNamespace || '';
                    return { 'data-pvc-key': namespace ? `${namespace}/${pvc.name}` : pvc.name };
                }}
                footer={footer}
            />
        </div>
    );
};

export default StoragePvcsTable;
