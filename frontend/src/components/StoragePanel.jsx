// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useState } from 'react';
import {
    ChevronLeft,
    ChevronRight,
    HardDrive,
    Maximize2,
    MoreVertical,
    Trash2,
} from 'lucide-react';
import { useNotification } from '../providers/NotificationProvider';
import { cn } from '../utils/cn';
import PanelCard from './PanelCard';
import ResourceConfirmModal from './ResourceConfirmModal';
import ResizeVolumeModal from './ResizeVolumeModal';
import StoragePvcsTable, {
    PvStatusBadge,
    ReclaimPolicyBadge,
    PvUtilizationCell,
} from './StoragePvcsTable';

/**
 * Shared storage pagination bar for PV and PVC tables.
 */
const StoragePaginationBar = ({
    idPrefix = 'storage',
    pageSize,
    onPageSizeChange,
    totalCount,
    currentPage,
    totalPages,
    startIndex,
    onPageChange,
}) => {
    if (totalCount === 0) return null;
    const endIndex = Math.min(startIndex + pageSize, totalCount);
    return (
        <div
            id={`${idPrefix}-pagination-bar`}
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
                    </span>
                    {' '}of{' '}
                    <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                        {totalCount}
                    </span>
                </span>
                <label
                    htmlFor={`${idPrefix}-page-size-select`}
                    className="inline-flex items-center gap-1.5"
                >
                    <span>Rows per page:</span>
                    <select
                        id={`${idPrefix}-page-size-select`}
                        value={pageSize}
                        onChange={(e) => onPageSizeChange(Number(e.target.value))}
                        className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                    >
                        <option value={10}>10</option>
                        <option value={20}>20</option>
                        <option value={50}>50</option>
                        <option value={100}>100</option>
                    </select>
                </label>
            </div>
            <div className="flex items-center gap-2">
                <button
                    id={`${idPrefix}-page-prev-btn`}
                    type="button"
                    disabled={currentPage <= 1}
                    onClick={() => onPageChange(Math.max(1, currentPage - 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                    <ChevronLeft size={14} />
                    Prev
                </button>
                <span className="tabular-nums font-medium">
                    Page {currentPage} / {totalPages}
                </span>
                <button
                    id={`${idPrefix}-page-next-btn`}
                    type="button"
                    disabled={currentPage >= totalPages}
                    onClick={() => onPageChange(Math.min(totalPages, currentPage + 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                    Next
                    <ChevronRight size={14} />
                </button>
            </div>
        </div>
    );
};

/**
 * Shared Storage panel providing PVCs/PVs sub-tabs, pagination, row actions menu,
 * resize modal, and delete confirmation modal for both k8s_cluster and platform services.
 */
const StoragePanel = ({
    darkMode = true,
    pvcs = [],
    pvs = [],
    defaultNamespace = '',
    emptyPvcsMessage = 'No persistent volume claims found.',
    emptyPvsMessage = 'No persistent volumes found.',
    canUpdate = false,
    canDelete = false,
    onResizePvc = null,
    onResizeVolume = null,
    onDeletePvc = null,
    onDeleteVolume = null,
    onAfterChange = null,
}) => {
    const [storageSubTab, setStorageSubTab] = useState('pvcs');
    const [storagePageSize, setStoragePageSize] = useState(10);
    const [pvPage, setPvPage] = useState(1);
    const [pvcPage, setPvcPage] = useState(1);
    const [openStorageMenu, setOpenStorageMenu] = useState(null);
    const [volumeToDelete, setVolumeToDelete] = useState(null);
    const [volumeToResize, setVolumeToResize] = useState(null);
    const { showSuccess } = useNotification();

    const pvcRows = Array.isArray(pvcs) ? pvcs : [];
    const pvRows = Array.isArray(pvs) ? pvs : [];
    const hasActions = Boolean(onResizePvc || onResizeVolume || onDeletePvc || onDeleteVolume);

    useEffect(() => {
        if (!openStorageMenu) return undefined;
        const closeMenu = () => setOpenStorageMenu(null);
        const handleKeyDown = (e) => {
            if (e.key === 'Escape') closeMenu();
        };
        document.addEventListener('click', closeMenu);
        document.addEventListener('keydown', handleKeyDown);
        window.addEventListener('scroll', closeMenu, true);
        return () => {
            document.removeEventListener('click', closeMenu);
            document.removeEventListener('keydown', handleKeyDown);
            window.removeEventListener('scroll', closeMenu, true);
        };
    }, [openStorageMenu]);

    const handleToggleStorageMenu = (event, itemKey, item, itemType) => {
        event.stopPropagation();
        if (openStorageMenu?.key === itemKey) {
            setOpenStorageMenu(null);
            return;
        }
        const rect = event.currentTarget.getBoundingClientRect();
        setOpenStorageMenu({
            key: itemKey,
            type: itemType,
            item,
            top: rect.bottom + 6,
            right: Math.max(8, window.innerWidth - rect.right),
        });
    };

    const handleConfirmDeleteStorage = async () => {
        if (!volumeToDelete) return;
        const ns = volumeToDelete.namespace || defaultNamespace;
        if (volumeToDelete.type === 'pvc') {
            if (!onDeletePvc) return;
            await onDeletePvc(ns, volumeToDelete.name);
            showSuccess(`Deleted PVC ${ns}/${volumeToDelete.name}`);
        } else {
            if (!onDeleteVolume) return;
            await onDeleteVolume(volumeToDelete.name);
            showSuccess(`Deleted PersistentVolume ${volumeToDelete.name}`);
        }
        if (onAfterChange) {
            await onAfterChange();
        }
    };

    const handleSubmitResizeStorage = async (newSizeGib) => {
        if (!volumeToResize) return;
        const ns = volumeToResize.namespace || defaultNamespace;
        if (volumeToResize.type === 'pvc') {
            if (!onResizePvc) return;
            await onResizePvc(ns, volumeToResize.name, newSizeGib);
            showSuccess(`Requested resize of PVC ${ns}/${volumeToResize.name} to ${newSizeGib} GiB`);
        } else {
            if (!onResizeVolume) return;
            await onResizeVolume(volumeToResize.name, newSizeGib);
            showSuccess(`Requested resize of volume ${volumeToResize.name} to ${newSizeGib} GiB`);
        }
        if (onAfterChange) {
            await onAfterChange();
        }
    };

    const totalPvPages = Math.max(1, Math.ceil(pvRows.length / storagePageSize));
    const currentPvPage = Math.min(pvPage, totalPvPages);
    const pvStartIndex = (currentPvPage - 1) * storagePageSize;
    const pagedPvRows = pvRows.slice(pvStartIndex, pvStartIndex + storagePageSize);

    const totalPvcPages = Math.max(1, Math.ceil(pvcRows.length / storagePageSize));
    const currentPvcPage = Math.min(pvcPage, totalPvcPages);
    const pvcStartIndex = (currentPvcPage - 1) * storagePageSize;
    const pagedPvcRows = pvcRows.slice(pvcStartIndex, pvcStartIndex + storagePageSize);

    const totalCapacityGib = pvRows.reduce(
        (sum, pv) => sum + (typeof pv.capacity_gib === 'number' ? pv.capacity_gib : 0),
        0,
    );
    const pvsWithUsage = pvRows.filter((pv) => typeof pv.used_gib === 'number');
    const totalUsedGib = pvsWithUsage.reduce((sum, pv) => sum + pv.used_gib, 0);
    const totalPvcCapacityGib = pvcRows.reduce(
        (sum, pvc) => sum + (typeof pvc.capacity_gib === 'number' ? pvc.capacity_gib : 0),
        0,
    );

    const renderPagination = (totalCount, currentPage, totalPages, startIndex, onPageChange) => (
        <StoragePaginationBar
            idPrefix="storage"
            pageSize={storagePageSize}
            onPageSizeChange={(nextSize) => {
                setStoragePageSize(nextSize);
                setPvPage(1);
                setPvcPage(1);
                setOpenStorageMenu(null);
            }}
            totalCount={totalCount}
            currentPage={currentPage}
            totalPages={totalPages}
            startIndex={startIndex}
            onPageChange={(nextPage) => {
                setOpenStorageMenu(null);
                onPageChange(nextPage);
            }}
        />
    );

    return (
        <>
            <PanelCard
                darkMode={darkMode}
                icon={HardDrive}
                iconColorClass="text-emerald-400"
                iconBgClass="bg-emerald-500/10"
                title={
                    storageSubTab === 'pvs'
                        ? `Persistent Volumes (${pvRows.length})`
                        : `Persistent Volume Claims (${pvcRows.length})`
                }
                subtitle={
                    storageSubTab === 'pvs'
                        ? `Total Allocated: ${totalCapacityGib.toFixed(1)} GiB${pvsWithUsage.length > 0 ? ` • Used: ${totalUsedGib.toFixed(2)} GiB` : ''}`
                        : `Total Requested / Bound: ${totalPvcCapacityGib.toFixed(1)} GiB`
                }
                headerRight={
                    <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                        <button
                            id="storage-subtab-pvcs"
                            type="button"
                            onClick={() => {
                                setOpenStorageMenu(null);
                                setStorageSubTab('pvcs');
                            }}
                            className={cn(
                                'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all',
                                storageSubTab === 'pvcs'
                                    ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                                    : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300',
                            )}
                        >
                            PVCs ({pvcRows.length})
                        </button>
                        <button
                            id="storage-subtab-pvs"
                            type="button"
                            onClick={() => {
                                setOpenStorageMenu(null);
                                setStorageSubTab('pvs');
                            }}
                            className={cn(
                                'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all',
                                storageSubTab === 'pvs'
                                    ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                                    : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300',
                            )}
                        >
                            PVs ({pvRows.length})
                        </button>
                    </div>
                }
                bodyClassName={
                    (storageSubTab === 'pvs' ? pvRows.length : pvcRows.length) > 0
                        ? 'p-0'
                        : 'p-4'
                }
            >
                {storageSubTab === 'pvs' ? (
                    <div id="pvs-utilization-widget">
                        {pvRows.length === 0 ? (
                            <p className="text-sm text-slate-500 dark:text-slate-400">
                                {emptyPvsMessage}
                            </p>
                        ) : (
                            <div className="overflow-x-auto">
                                <table id="pvs-table" className="dxc-table">
                                    <thead>
                                        <tr>
                                            <th className="dxc-table-th">Volume</th>
                                            <th className="dxc-table-th">Status</th>
                                            <th className="dxc-table-th">Reclaim</th>
                                            <th className="dxc-table-th">StorageClass</th>
                                            <th className="dxc-table-th">Node</th>
                                            <th className="dxc-table-th">Claim</th>
                                            <th className="dxc-table-th">Disk Utilization</th>
                                            {hasActions && (
                                                <th className="dxc-table-th text-right">Actions</th>
                                            )}
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {pagedPvRows.map((pv) => {
                                            const claimLabel = pv.claim_namespace && pv.claim_name
                                                ? `${pv.claim_namespace}/${pv.claim_name}`
                                                : 'Unbound';
                                            return (
                                                <tr
                                                    key={pv.name}
                                                    data-pv-name={pv.name}
                                                    className="dxc-table-tr"
                                                >
                                                    <td className="dxc-table-td">
                                                        <div className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">
                                                            {pv.name}
                                                        </div>
                                                        <div className="text-xs text-slate-400 mt-0.5">
                                                            {Array.isArray(pv.access_modes) && pv.access_modes.length > 0
                                                                ? pv.access_modes.join(', ')
                                                                : '—'}
                                                        </div>
                                                    </td>
                                                    <td className="py-3 px-4">
                                                        <PvStatusBadge status={pv.status} />
                                                    </td>
                                                    <td className="py-3 px-4">
                                                        <ReclaimPolicyBadge policy={pv.reclaim_policy} />
                                                    </td>
                                                    <td className="py-3 px-4">
                                                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                            {pv.storage_class || '—'}
                                                        </span>
                                                    </td>
                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                        {pv.node_name || '—'}
                                                    </td>
                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                        {claimLabel}
                                                    </td>
                                                    <td className="py-3 px-4">
                                                        <PvUtilizationCell pv={pv} />
                                                    </td>
                                                    {hasActions && (
                                                        <td className="py-3 px-4 text-right">
                                                            <button
                                                                type="button"
                                                                data-pv-actions-btn={pv.name}
                                                                aria-label={`Actions for volume ${pv.name}`}
                                                                onClick={(e) => handleToggleStorageMenu(e, `pv:${pv.name}`, pv, 'pv')}
                                                                className="inline-flex items-center justify-center w-8 h-8 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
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
                        {renderPagination(pvRows.length, currentPvPage, totalPvPages, pvStartIndex, setPvPage)}
                    </div>
                ) : (
                    <StoragePvcsTable
                        pvcs={pagedPvcRows}
                        defaultNamespace={defaultNamespace}
                        emptyMessage={emptyPvcsMessage}
                        onToggleActions={
                            hasActions
                                ? (e, pvcKey, pvc) => handleToggleStorageMenu(e, `pvc:${pvcKey}`, pvc, 'pvc')
                                : null
                        }
                        footer={renderPagination(pvcRows.length, currentPvcPage, totalPvcPages, pvcStartIndex, setPvcPage)}
                    />
                )}
            </PanelCard>

            {openStorageMenu && (() => {
                const { item, type, top, right } = openStorageMenu;
                const isPv = type === 'pv';
                const itemStatus = item.status || item.phase;
                const canResizeItem = canUpdate
                    && Boolean(isPv ? onResizeVolume : onResizePvc)
                    && itemStatus === 'Bound'
                    && item.allow_volume_expansion === true
                    && (isPv ? Boolean(item.claim_namespace && item.claim_name) : true);
                const canDeleteItem = canDelete
                    && Boolean(isPv ? onDeleteVolume : onDeletePvc)
                    && !item.is_attached
                    && (isPv ? itemStatus !== 'Bound' : true);

                let unavailableHint = null;
                if (!canResizeItem && !canDeleteItem) {
                    if (isPv && itemStatus === 'Bound') {
                        unavailableHint = 'Bound PV — delete its PVC first to remove.';
                    } else if (item.is_attached && Array.isArray(item.attached_pods) && item.attached_pods.length > 0) {
                        unavailableHint = `In use by pod(s): ${item.attached_pods.join(', ')}`;
                    } else if (!item.allow_volume_expansion) {
                        unavailableHint = 'No actions available for this volume.';
                    } else {
                        unavailableHint = 'Insufficient permissions.';
                    }
                }

                return (
                    <div
                        id="storage-row-actions-menu"
                        onClick={(e) => e.stopPropagation()}
                        style={{ top: `${top}px`, right: `${right}px` }}
                        className="fixed z-50 min-w-[185px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl py-1.5 text-xs"
                    >
                        {canResizeItem && (
                            <button
                                id="storage-action-edit-btn"
                                type="button"
                                onClick={() => {
                                    setOpenStorageMenu(null);
                                    setVolumeToResize({ ...item, type });
                                }}
                                className="w-full px-3 py-2 flex items-center gap-2 text-left font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                            >
                                <Maximize2 size={14} className="text-indigo-400" />
                                Edit
                            </button>
                        )}
                        {canDeleteItem && (
                            <button
                                id="storage-action-delete-btn"
                                type="button"
                                onClick={() => {
                                    setOpenStorageMenu(null);
                                    setVolumeToDelete({ ...item, type });
                                }}
                                className="w-full px-3 py-2 flex items-center gap-2 text-left font-medium text-rose-500 hover:bg-rose-500/10 transition-colors"
                            >
                                <Trash2 size={14} />
                                Delete
                            </button>
                        )}
                        {unavailableHint && (
                            <p className="px-3 py-2 text-[11px] text-slate-400 max-w-[240px]">
                                {unavailableHint}
                            </p>
                        )}
                    </div>
                );
            })()}

            <ResizeVolumeModal
                isOpen={Boolean(volumeToResize)}
                onClose={() => setVolumeToResize(null)}
                onSubmit={handleSubmitResizeStorage}
                target={volumeToResize}
                darkMode={darkMode}
            />

            <ResourceConfirmModal
                isOpen={Boolean(volumeToDelete)}
                onClose={() => setVolumeToDelete(null)}
                onConfirm={handleConfirmDeleteStorage}
                resourceName={volumeToDelete?.name || ''}
                darkMode={darkMode}
                title={volumeToDelete?.type === 'pvc' ? 'Delete Persistent Volume Claim' : 'Delete Persistent Volume'}
                confirmText="DELETE"
                icon={Trash2}
                variant="danger"
                message={
                    volumeToDelete?.reclaim_policy === 'Retain'
                        ? `This ${volumeToDelete?.type === 'pvc' ? 'PVC' : 'PV'} uses the Retain reclaim policy. Deleting it removes the Kubernetes resource, but underlying storage data will remain on the backend and may require manual cleanup.`
                        : `Permanently delete this unused ${volumeToDelete?.type === 'pvc' ? 'PersistentVolumeClaim' : 'PersistentVolume'}. This action cannot be undone.`
                }
            />
        </>
    );
};

export default StoragePanel;
