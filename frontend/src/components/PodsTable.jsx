// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useMemo, useState } from 'react';
import {
    ChevronLeft,
    ChevronRight,
    MoreVertical,
    ScrollText,
    Server,
    Terminal,
    Trash2,
} from 'lucide-react';
import { cn } from '../utils/cn';
import ContainerSelectModal from './ContainerSelectModal';
import ResourceConfirmModal from './ResourceConfirmModal';

const PAGE_SIZE_OPTIONS = [10, 20, 50, 100];

/**
 * Format an ISO timestamp as a compact Kubernetes-style relative age string.
 */
const formatPodAge = (isoTimestamp) => {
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

/**
 * Status badge for a Kubernetes Pod phase and optional container waiting/termination reason.
 */
export const PodPhaseBadge = ({ phase, reason }) => {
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

/**
 * Reusable Kubernetes pods table shared by platform service overviews and the
 * Kubernetes cluster Pods tab. When `showNamespace` is enabled, renders both a
 * Namespace column and a namespace filter selector.
 */
const PodsTable = ({
    pods = [],
    namespaces = null,
    showNamespace = false,
    selectedNamespace = undefined,
    onNamespaceChange = null,
    emptyMessage = 'No pods found.',
    headerActions = null,
    title = 'Pods',
    id = 'pods-table',
    className = '',
    onOpenTerminal = null,
    onViewLogs = null,
    onDeletePod = null,
    canExec = true,
    canViewLogs = true,
    canDelete = true,
    darkMode = true,
}) => {
    const [internalNamespace, setInternalNamespace] = useState('');
    const [pageSize, setPageSize] = useState(10);
    const [page, setPage] = useState(1);
    const [openPodMenu, setOpenPodMenu] = useState(null);
    const [containerModal, setContainerModal] = useState(null);
    const [podToDelete, setPodToDelete] = useState(null);
    const isControlled = selectedNamespace !== undefined;
    const activeNamespace = isControlled ? selectedNamespace : internalNamespace;

    const showTerminalAction = typeof onOpenTerminal === 'function' && canExec;
    const showLogsAction = typeof onViewLogs === 'function' && canViewLogs;
    const showDeleteAction = typeof onDeletePod === 'function' && canDelete;
    const showActionsColumn = showTerminalAction || showLogsAction || showDeleteAction;

    useEffect(() => {
        if (!openPodMenu) return undefined;
        const closeMenu = () => setOpenPodMenu(null);
        const handleKeyDown = (event) => {
            if (event.key === 'Escape') closeMenu();
        };
        document.addEventListener('click', closeMenu);
        document.addEventListener('keydown', handleKeyDown);
        window.addEventListener('scroll', closeMenu, true);
        return () => {
            document.removeEventListener('click', closeMenu);
            document.removeEventListener('keydown', handleKeyDown);
            window.removeEventListener('scroll', closeMenu, true);
        };
    }, [openPodMenu]);

    const handleTogglePodMenu = (event, podKey, pod) => {
        event.stopPropagation();
        if (openPodMenu?.key === podKey) {
            setOpenPodMenu(null);
            return;
        }
        const rect = event.currentTarget.getBoundingClientRect();
        setOpenPodMenu({
            key: podKey,
            pod,
            top: rect.bottom + 6,
            right: Math.max(8, window.innerWidth - rect.right),
        });
    };

    const availableNamespaces = useMemo(() => {
        if (Array.isArray(namespaces)) {
            return namespaces;
        }
        const unique = new Set();
        pods.forEach((pod) => {
            if (pod?.namespace) {
                unique.add(pod.namespace);
            }
        });
        return Array.from(unique).sort();
    }, [namespaces, pods]);

    const visiblePods = useMemo(() => {
        if (!showNamespace || !activeNamespace) {
            return pods;
        }
        return pods.filter((pod) => pod?.namespace === activeNamespace);
    }, [pods, showNamespace, activeNamespace]);

    const totalPages = Math.max(1, Math.ceil(visiblePods.length / pageSize));
    const currentPage = Math.min(page, totalPages);
    const startIndex = (currentPage - 1) * pageSize;
    const endIndex = Math.min(startIndex + pageSize, visiblePods.length);
    const pagedPods = visiblePods.slice(startIndex, startIndex + pageSize);

    const handleNamespaceSelect = (event) => {
        const nextNamespace = event.target.value;
        setPage(1);
        if (!isControlled) {
            setInternalNamespace(nextNamespace);
        }
        if (typeof onNamespaceChange === 'function') {
            onNamespaceChange(nextNamespace);
        }
    };

    const handlePageSizeChange = (event) => {
        setPageSize(Number(event.target.value));
        setPage(1);
    };

    return (
        <div
            className={cn(
                'dxc-overview-pods-card rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 overflow-hidden',
                className,
            )}
        >
            <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                    <Server size={18} className="text-blue-500" />
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">
                        {title} ({visiblePods.length})
                    </h3>
                </div>
                {(showNamespace || headerActions) && (
                    <div className="flex flex-wrap items-center gap-2">
                        {showNamespace && (
                            <label className="inline-flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                                <span className="font-semibold">Namespace</span>
                                <select
                                    id={`${id}-namespace-filter`}
                                    aria-label="Filter pods by namespace"
                                    value={activeNamespace || ''}
                                    onChange={handleNamespaceSelect}
                                    className="dxc-pods-namespace-filter h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs font-mono text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                                >
                                    <option value="">All namespaces</option>
                                    {availableNamespaces.map((ns) => (
                                        <option key={ns} value={ns}>
                                            {ns}
                                        </option>
                                    ))}
                                </select>
                            </label>
                        )}
                        {headerActions}
                    </div>
                )}
            </div>
            {visiblePods.length === 0 ? (
                <div className="p-6 text-sm text-slate-500 text-center">{emptyMessage}</div>
            ) : (
                <div className="overflow-x-auto">
                    <table id={id} className="w-full text-left text-sm">
                        <thead className="bg-slate-50 dark:bg-slate-800/50 text-xs uppercase text-slate-500">
                            <tr>
                                <th className="px-5 py-3">Name</th>
                                {showNamespace && <th className="px-5 py-3">Namespace</th>}
                                <th className="px-5 py-3">Status</th>
                                <th className="px-5 py-3">Ready</th>
                                <th className="px-5 py-3">Restarts</th>
                                <th className="px-5 py-3">Node</th>
                                <th className="px-5 py-3">Pod IP</th>
                                <th className="px-5 py-3">Age</th>
                                {showActionsColumn && (
                                    <th className="px-5 py-3 text-right">Actions</th>
                                )}
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                            {pagedPods.map((pod) => {
                                const podKey = `${pod.namespace || ''}/${pod.name}`;
                                return (
                                <tr
                                    key={podKey}
                                    className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30"
                                >
                                    <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800 dark:text-slate-200">
                                        {pod.name}
                                    </td>
                                    {showNamespace && (
                                        <td className="px-5 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                                            {pod.namespace || '—'}
                                        </td>
                                    )}
                                    <td className="px-5 py-3">
                                        <PodPhaseBadge phase={pod.phase} reason={pod.status_reason} />
                                    </td>
                                    <td className="px-5 py-3 font-mono text-xs">{pod.ready}</td>
                                    <td className="px-5 py-3 font-mono text-xs">{pod.restarts}</td>
                                    <td className="px-5 py-3 font-mono text-xs text-slate-500">
                                        {pod.node_name || '—'}
                                    </td>
                                    <td className="px-5 py-3 font-mono text-xs text-slate-500">
                                        {pod.pod_ip || '—'}
                                    </td>
                                    <td className="px-5 py-3 font-mono text-xs text-slate-500">
                                        {formatPodAge(pod.created_at)}
                                    </td>
                                    {showActionsColumn && (
                                        <td className="px-5 py-3 text-right">
                                            <button
                                                type="button"
                                                aria-label={`Actions for pod ${podKey}`}
                                                onClick={(e) => handleTogglePodMenu(e, podKey, pod)}
                                                className="dxc-btn-icon-sm inline-flex items-center justify-center"
                                            >
                                                <MoreVertical size={15} />
                                            </button>
                                        </td>
                                    )}
                                </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            )}
            {visiblePods.length > 0 && (
                <div
                    id={`${id}-pagination-bar`}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-t border-slate-200 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400"
                >
                    <div className="flex items-center gap-3">
                        <span>
                            Showing{' '}
                            <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                                {startIndex + 1}
                            </span>
                            –
                            <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                                {endIndex}
                            </span>{' '}
                            of{' '}
                            <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                                {visiblePods.length}
                            </span>
                        </span>
                        <label htmlFor={`${id}-page-size-select`} className="inline-flex items-center gap-1.5">
                            <span>Rows per page:</span>
                            <select
                                id={`${id}-page-size-select`}
                                value={pageSize}
                                onChange={handlePageSizeChange}
                                className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                            >
                                {PAGE_SIZE_OPTIONS.map((size) => (
                                    <option key={size} value={size}>
                                        {size}
                                    </option>
                                ))}
                            </select>
                        </label>
                    </div>
                    <div className="flex items-center gap-2">
                        <button
                            id={`${id}-page-prev-btn`}
                            type="button"
                            disabled={currentPage <= 1}
                            onClick={() => setPage((p) => Math.max(1, p - 1))}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                        >
                            <ChevronLeft size={14} />
                            Prev
                        </button>
                        <span className="tabular-nums font-medium">
                            Page {currentPage} / {totalPages}
                        </span>
                        <button
                            id={`${id}-page-next-btn`}
                            type="button"
                            disabled={currentPage >= totalPages}
                            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                        >
                            Next
                            <ChevronRight size={14} />
                        </button>
                    </div>
                </div>
            )}
            {openPodMenu && (
                <div
                    role="menu"
                    style={{ top: openPodMenu.top, right: openPodMenu.right }}
                    onClick={(e) => e.stopPropagation()}
                    className="dxc-pods-actions-menu fixed z-[90] min-w-[170px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl py-1.5"
                >
                    {showTerminalAction && (
                        <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                                const pod = openPodMenu.pod;
                                setOpenPodMenu(null);
                                setContainerModal({ mode: 'terminal', pod });
                            }}
                            className="w-full px-3.5 py-2 text-left text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 inline-flex items-center gap-2"
                        >
                            <Terminal size={14} className="text-blue-500" />
                            <span>Open Terminal</span>
                        </button>
                    )}
                    {showLogsAction && (
                        <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                                const pod = openPodMenu.pod;
                                setOpenPodMenu(null);
                                setContainerModal({ mode: 'logs', pod });
                            }}
                            className="w-full px-3.5 py-2 text-left text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 inline-flex items-center gap-2"
                        >
                            <ScrollText size={14} className="text-blue-500" />
                            <span>Logs</span>
                        </button>
                    )}
                    {showDeleteAction && (
                        <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                                const pod = openPodMenu.pod;
                                setOpenPodMenu(null);
                                setPodToDelete(pod);
                            }}
                            className="w-full px-3.5 py-2 text-left text-xs font-medium text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-500/10 inline-flex items-center gap-2"
                        >
                            <Trash2 size={14} />
                            <span>Delete Pod</span>
                        </button>
                    )}
                </div>
            )}
            <ContainerSelectModal
                isOpen={Boolean(containerModal)}
                mode={containerModal?.mode || 'logs'}
                pod={containerModal?.pod || null}
                onClose={() => setContainerModal(null)}
                onConfirm={(container, options) => {
                    const current = containerModal;
                    setContainerModal(null);
                    if (!current?.pod) return;
                    if (current.mode === 'terminal' && onOpenTerminal) {
                        onOpenTerminal(current.pod, container, options?.shell || 'auto');
                    } else if (current.mode === 'logs' && onViewLogs) {
                        onViewLogs(current.pod, container);
                    }
                }}
            />
            <ResourceConfirmModal
                isOpen={Boolean(podToDelete)}
                onClose={() => setPodToDelete(null)}
                onConfirm={async () => {
                    if (!podToDelete || !onDeletePod) return;
                    await onDeletePod(podToDelete);
                }}
                resourceName={podToDelete?.name || ''}
                darkMode={darkMode}
                title="Delete Pod"
                message={`Permanently delete pod "${podToDelete?.namespace ? `${podToDelete.namespace}/` : ''}${podToDelete?.name || ''}". Controlled pods may be recreated automatically.`}
                confirmText="DELETE POD"
                icon={Trash2}
                variant="danger"
            />
        </div>
    );
};

export default PodsTable;
