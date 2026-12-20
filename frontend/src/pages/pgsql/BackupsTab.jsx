// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useCallback, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Archive,
    CalendarClock,
    CheckCircle2,
    Clock,
    Info,
    Loader2,
    Play,
    RefreshCw,
    RotateCcw,
    Settings,
    Trash2,
    AlertTriangle,
    XCircle,
} from 'lucide-react';
import Modal from '../../components/Modal';
import { useNotification } from '../../providers/NotificationProvider';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useProjects } from '../../hooks/useResources';
import { cn } from '../../utils/cn';

const PHASE_STYLES = {
    completed: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
    running: 'bg-blue-500/15 text-blue-700 dark:text-blue-400 border-blue-500/30',
    started: 'bg-blue-500/15 text-blue-700 dark:text-blue-400 border-blue-500/30',
    pending: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
    failed: 'bg-rose-500/15 text-rose-700 dark:text-rose-400 border-rose-500/30',
    walArchivingFailing: 'bg-rose-500/15 text-rose-700 dark:text-rose-400 border-rose-500/30',
};

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
};

const formatDuration = (startIso, endIso) => {
    if (!startIso || !endIso) return '—';
    const ms = new Date(endIso).getTime() - new Date(startIso).getTime();
    if (Number.isNaN(ms) || ms < 0) return '—';
    const secs = Math.floor(ms / 1000);
    if (secs < 60) return `${secs}s`;
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${mins}m ${rem}s`;
};

const BackupsTab = ({
    darkMode = true,
    platformId,
    selectedPlatform,
    isActive,
    pgsql,
    onOpenConfigure,
}) => {
    const navigate = useNavigate();
    const { showSuccess, showError } = useNotification();
    const { projects } = useProjects();
    const {
        listBackups,
        getBackupDetails,
        triggerBackup,
        deleteBackup,
        restoreFromBackup,
    } = pgsql;

    const [backups, setBackups] = useState([]);
    const [scheduledBackup, setScheduledBackup] = useState(null);
    const [loading, setLoading] = useState(false);
    const [isTriggering, setIsTriggering] = useState(false);
    const [triggerModalOpen, setTriggerModalOpen] = useState(false);
    const [customBackupName, setCustomBackupName] = useState('');

    const [detailsBackup, setDetailsBackup] = useState(null);
    const [detailsLoading, setDetailsLoading] = useState(false);

    const [deleteTarget, setDeleteTarget] = useState(null);
    const [isDeleting, setIsDeleting] = useState(false);

    const [restoreTarget, setRestoreTarget] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_name: '',
        target_title: '',
        target_project_id: '',
        target_time: '',
        instances: 3,
        storage_size: '5Gi',
        deploy: true,
    });
    const [isRestoring, setIsRestoring] = useState(false);

    const hasBackupConfig = Boolean(selectedPlatform?.backup_destination);

    const fetchBackups = useCallback(async () => {
        if (!platformId || !isActive) return;
        setLoading(true);
        try {
            const data = await listBackups(platformId);
            setBackups(data?.backups || []);
            setScheduledBackup(data?.scheduled_backup || null);
        } catch (err) {
            showError(`Failed to load backups: ${err.response?.data?.detail || err.message}`);
        } finally {
            setLoading(false);
        }
    }, [platformId, isActive, listBackups, showError]);

    useEffect(() => {
        if (isActive && platformId) {
            fetchBackups();
        } else {
            setBackups([]);
            setScheduledBackup(null);
        }
    }, [isActive, platformId, fetchBackups]);

    const hasRunningBackup = backups.some((b) =>
        ['pending', 'started', 'running'].includes(b.phase)
    );
    useVisibilityPolling(fetchBackups, Boolean(isActive && platformId && hasRunningBackup), 5000);

    const handleTriggerBackup = async (e) => {
        e.preventDefault();
        setIsTriggering(true);
        try {
            const payload = customBackupName.trim()
                ? { name: customBackupName.trim() }
                : {};
            const res = await triggerBackup(platformId, payload);
            showSuccess(`Backup "${res?.backup_name || 'on-demand'}" triggered`);
            setTriggerModalOpen(false);
            setCustomBackupName('');
            await fetchBackups();
        } catch (err) {
            showError(`Failed to trigger backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsTriggering(false);
        }
    };

    const handleOpenDetails = async (backup) => {
        setDetailsBackup(backup);
        setDetailsLoading(true);
        try {
            const fresh = await getBackupDetails(platformId, backup.name);
            if (fresh) setDetailsBackup(fresh);
        } catch (err) {
            showError(`Failed to fetch backup details: ${err.response?.data?.detail || err.message}`);
        } finally {
            setDetailsLoading(false);
        }
    };

    const handleConfirmDelete = async () => {
        if (!deleteTarget) return;
        setIsDeleting(true);
        try {
            await deleteBackup(platformId, deleteTarget.name);
            showSuccess(`Backup "${deleteTarget.name}" deleted`);
            setDeleteTarget(null);
            await fetchBackups();
        } catch (err) {
            showError(`Failed to delete backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsDeleting(false);
        }
    };

    const openRestoreModal = (backup) => {
        const suffix =
            (backup.backup_id || backup.name || 'rst')
                .toLowerCase()
                .replace(/[^a-z0-9]/g, '')
                .slice(-6) || 'rst';
        const maxPrefixLen = 32 - suffix.length - 5;
        const prefix = (selectedPlatform?.name || 'pgsql')
            .slice(0, Math.max(1, maxPrefixLen))
            .replace(/-+$/, '');
        const defaultName = `${prefix}-rst-${suffix}`.slice(0, 32).replace(/-+$/, '');
        setRestoreTarget(backup);
        setRestoreForm({
            target_name: defaultName,
            target_title: `${selectedPlatform?.title || selectedPlatform?.name || 'PostgreSQL'} (Restored)`,
            target_project_id: selectedPlatform?.project_id || '',
            target_time: '',
            instances: selectedPlatform?.instances || 3,
            storage_size: selectedPlatform?.storage_size || '5Gi',
            deploy: true,
        });
    };

    const handleRestoreSubmit = async (e) => {
        e.preventDefault();
        if (!restoreTarget) return;
        const trimmedName = restoreForm.target_name.trim();
        if (trimmedName.length > 32) {
            showError('New cluster name cannot be longer than 32 characters.');
            return;
        }
        setIsRestoring(true);
        try {
            const payload = {
                target_name: trimmedName,
                target_title: restoreForm.target_title.trim() || undefined,
                target_project_id: restoreForm.target_project_id
                    ? Number(restoreForm.target_project_id)
                    : undefined,
                backup_name: restoreTarget.name,
                backup_id: restoreTarget.backup_id || undefined,
                target_time: restoreForm.target_time.trim() || undefined,
                instances: Number(restoreForm.instances) || undefined,
                storage_size: restoreForm.storage_size.trim() || undefined,
                deploy: Boolean(restoreForm.deploy),
            };
            const created = await restoreFromBackup(platformId, payload);
            showSuccess(`Restored cluster "${created?.name || payload.target_name}" created`);
            setRestoreTarget(null);
            if (created?.id) {
                navigate(`/platform/pgsql/${created.id}`);
            }
        } catch (err) {
            showError(`Failed to restore backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsRestoring(false);
        }
    };

    if (!isActive) {
        return (
            <div className="dxc-pgsql-backups-inactive rounded-xl border border-slate-200 dark:border-slate-800 p-8 text-center">
                <Archive className="mx-auto mb-3 text-slate-400" size={32} />
                <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                    Cluster Not Deployed
                </h3>
                <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                    Deploy this PostgreSQL cluster to view, trigger, and restore backups.
                </p>
            </div>
        );
    }

    if (selectedPlatform?.is_replica) {
        return (
            <div className="dxc-pgsql-backups-replica-disabled rounded-xl border border-amber-500/30 bg-amber-500/10 p-8 text-center">
                <Archive className="mx-auto h-10 w-10 text-amber-400" />
                <h3 className="mt-3 text-base font-semibold text-slate-900 dark:text-white">
                    Backups Disabled on DR Replica
                </h3>
                <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                    Scheduled and on-demand backups are disabled while this cluster is operating as a Disaster Recovery replica. Promote the cluster to a standalone primary to enable backups.
                </p>
            </div>
        );
    }

    return (
        <div className="dxc-pgsql-backups-tab space-y-6">
            {/* Scheduled Backup Status Card */}
            <div
                className={cn(
                    'dxc-pgsql-backup-schedule-card rounded-xl border p-5',
                    darkMode
                        ? 'bg-slate-900/50 border-slate-800'
                        : 'bg-white border-slate-200'
                )}
            >
                <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="space-y-1">
                        <div className="flex items-center gap-2">
                            <CalendarClock size={18} className="text-blue-400" />
                            <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                                Scheduled Backup Policy
                            </h3>
                            <span
                                className={cn(
                                    'px-2 py-0.5 text-xs font-medium rounded-full border',
                                    selectedPlatform?.enable_backup && hasBackupConfig
                                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30'
                                        : 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30'
                                )}
                            >
                                {selectedPlatform?.enable_backup && hasBackupConfig ? 'Enabled' : 'Disabled'}
                            </span>
                        </div>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            Backup schedule, S3 destination, and retention policy are managed in the Configuration tab.
                        </p>
                    </div>

                    {onOpenConfigure && (
                        <button
                            type="button"
                            onClick={onOpenConfigure}
                            className="dxc-pgsql-configure-backup-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                        >
                            <Settings size={14} />
                            Configure Schedule
                        </button>
                    )}
                </div>

                <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs">
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Destination</span>
                        <span className="font-mono text-slate-900 dark:text-slate-100 break-all">
                            {selectedPlatform?.backup_destination || 'Not configured'}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Cron / Retention</span>
                        <span className="font-mono text-slate-900 dark:text-slate-100">
                            {selectedPlatform?.backup_schedule || '—'} · {selectedPlatform?.backup_retention_policy || '30d'}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Last Scheduled Run</span>
                        <span className="text-slate-900 dark:text-slate-100">
                            {formatDateTime(scheduledBackup?.last_schedule_time)}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Next Scheduled Run</span>
                        <span className="text-slate-900 dark:text-slate-100">
                            {formatDateTime(scheduledBackup?.next_schedule_time)}
                        </span>
                    </div>
                </div>
            </div>

            {!hasBackupConfig && (
                <div className="dxc-pgsql-backup-warning rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-start gap-3">
                    <AlertTriangle size={18} className="text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                    <div className="text-xs text-amber-800 dark:text-amber-200">
                        <strong>No S3 backup destination configured.</strong> Configure an S3 Storage and Backup S3 Location in the Configuration tab before triggering backups.
                    </div>
                </div>
            )}

            {/* Backups Toolbar & Table */}
            <div
                className={cn(
                    'dxc-pgsql-backups-list-card rounded-xl border overflow-hidden',
                    darkMode
                        ? 'bg-slate-900/50 border-slate-800'
                        : 'bg-white border-slate-200'
                )}
            >
                <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-slate-200 dark:border-slate-800">
                    <div>
                        <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                            Cluster Backups ({backups.length})
                        </h3>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            CloudNativePG Barman Object Store backups for {selectedPlatform?.name}
                        </p>
                    </div>
                    <div className="flex items-center gap-2">
                        <button
                            type="button"
                            onClick={fetchBackups}
                            disabled={loading}
                            className="dxc-pgsql-refresh-backups-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors disabled:opacity-50"
                        >
                            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
                            Refresh
                        </button>
                        <button
                            type="button"
                            onClick={() => setTriggerModalOpen(true)}
                            disabled={!hasBackupConfig}
                            className="dxc-pgsql-trigger-backup-btn inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                            <Play size={14} />
                            Trigger Backup
                        </button>
                    </div>
                </div>

                {loading && backups.length === 0 ? (
                    <div className="p-8 text-center text-sm text-slate-400 flex items-center justify-center gap-2">
                        <Loader2 size={18} className="animate-spin" />
                        Loading backups...
                    </div>
                ) : backups.length === 0 ? (
                    <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
                        No backups found for this cluster yet.
                    </div>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs">
                            <thead className="bg-slate-100/70 dark:bg-slate-800/60 text-slate-600 dark:text-slate-300 uppercase tracking-wider">
                                <tr>
                                    <th className="px-4 py-3">Name</th>
                                    <th className="px-4 py-3">Status</th>
                                    <th className="px-4 py-3">Trigger</th>
                                    <th className="px-4 py-3">Backup ID</th>
                                    <th className="px-4 py-3">Started</th>
                                    <th className="px-4 py-3">Duration</th>
                                    <th className="px-4 py-3 text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                                {backups.map((b) => {
                                    const phaseClass =
                                        PHASE_STYLES[b.phase] ||
                                        'bg-slate-500/15 text-slate-300 border-slate-500/30';
                                    const isCompleted = b.phase === 'completed';
                                    return (
                                        <tr
                                            key={b.name}
                                            className="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                                        >
                                            <td className="px-4 py-3 font-mono font-medium text-slate-900 dark:text-slate-100">
                                                {b.name}
                                            </td>
                                            <td className="px-4 py-3">
                                                <span
                                                    className={cn(
                                                        'inline-flex items-center gap-1 px-2 py-0.5 rounded-full border font-medium',
                                                        phaseClass
                                                    )}
                                                >
                                                    {b.phase === 'completed' && <CheckCircle2 size={12} />}
                                                    {b.phase === 'failed' && <XCircle size={12} />}
                                                    {['running', 'started', 'pending'].includes(b.phase) && (
                                                        <Clock size={12} />
                                                    )}
                                                    {b.phase}
                                                </span>
                                            </td>
                                            <td className="px-4 py-3 capitalize text-slate-600 dark:text-slate-300">
                                                {b.trigger_type || 'manual'}
                                            </td>
                                            <td className="px-4 py-3 font-mono text-slate-600 dark:text-slate-300">
                                                {b.backup_id || '—'}
                                            </td>
                                            <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                                                {formatDateTime(b.started_at || b.creation_timestamp)}
                                            </td>
                                            <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                                                {formatDuration(b.started_at, b.stopped_at)}
                                            </td>
                                            <td className="px-4 py-3 text-right">
                                                <div className="inline-flex items-center gap-1.5">
                                                    <button
                                                        type="button"
                                                        onClick={() => handleOpenDetails(b)}
                                                        title="Backup Details"
                                                        className="dxc-pgsql-backup-details-btn p-1.5 rounded-md border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                                                    >
                                                        <Info size={14} />
                                                    </button>
                                                    <button
                                                        type="button"
                                                        disabled={!isCompleted}
                                                        onClick={() => openRestoreModal(b)}
                                                        title="Restore to New Cluster"
                                                        className="dxc-pgsql-backup-restore-btn inline-flex items-center gap-1 px-2 py-1 rounded-md border border-blue-500/40 text-blue-400 hover:bg-blue-500/10 disabled:opacity-40 disabled:cursor-not-allowed"
                                                    >
                                                        <RotateCcw size={13} />
                                                        Restore
                                                    </button>
                                                    <button
                                                        type="button"
                                                        onClick={() => setDeleteTarget(b)}
                                                        title="Delete Backup CR"
                                                        className="dxc-pgsql-backup-delete-btn p-1.5 rounded-md border border-rose-500/30 text-rose-400 hover:bg-rose-500/10"
                                                    >
                                                        <Trash2 size={14} />
                                                    </button>
                                                </div>
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            {/* Trigger Backup Modal */}
            <Modal
                isOpen={triggerModalOpen}
                onClose={() => setTriggerModalOpen(false)}
                title="Trigger On-Demand Backup"
                maxWidth="max-w-md"
            >
                <form onSubmit={handleTriggerBackup} className="space-y-4">
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                            Backup Name (optional)
                        </label>
                        <input
                            type="text"
                            value={customBackupName}
                            onChange={(e) => setCustomBackupName(e.target.value)}
                            placeholder="Leave blank for backup-YYYYMMDD-HHMMSS"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                        />
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setTriggerModalOpen(false)}
                            className="px-4 py-2 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300"
                        >
                            Cancel
                        </button>
                        <button
                            type="submit"
                            disabled={isTriggering}
                            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50"
                        >
                            {isTriggering && <Loader2 size={14} className="animate-spin" />}
                            Start Backup
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Backup Details Modal */}
            <Modal
                isOpen={Boolean(detailsBackup)}
                onClose={() => setDetailsBackup(null)}
                title={`Backup Details: ${detailsBackup?.name || ''}`}
                maxWidth="max-w-2xl"
            >
                {detailsBackup && (
                    <div className="space-y-4 text-xs">
                        {detailsLoading && (
                            <div className="flex items-center gap-2 text-slate-400">
                                <Loader2 size={14} className="animate-spin" />
                                Refreshing metadata...
                            </div>
                        )}
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div>
                                <span className="text-slate-500 block">Phase</span>
                                <span className="font-semibold text-slate-900 dark:text-white">
                                    {detailsBackup.phase}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Backup ID</span>
                                <span className="font-mono text-slate-900 dark:text-white">
                                    {detailsBackup.backup_id || '—'}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Started At</span>
                                <span className="text-slate-900 dark:text-white">
                                    {formatDateTime(detailsBackup.started_at)}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Stopped At</span>
                                <span className="text-slate-900 dark:text-white">
                                    {formatDateTime(detailsBackup.stopped_at)}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Begin WAL / End WAL</span>
                                <span className="font-mono text-slate-900 dark:text-white break-all">
                                    {detailsBackup.begin_wal || '—'} → {detailsBackup.end_wal || '—'}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Begin LSN / End LSN</span>
                                <span className="font-mono text-slate-900 dark:text-white">
                                    {detailsBackup.begin_lsn || '—'} → {detailsBackup.end_lsn || '—'}
                                </span>
                            </div>
                            <div className="sm:col-span-2">
                                <span className="text-slate-500 block">Destination Path</span>
                                <span className="font-mono text-slate-900 dark:text-white break-all">
                                    {detailsBackup.destination_path || '—'}
                                </span>
                            </div>
                        </div>
                        {detailsBackup.error && (
                            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-rose-700 dark:text-rose-300 font-mono whitespace-pre-wrap">
                                {detailsBackup.error}
                            </div>
                        )}
                    </div>
                )}
            </Modal>

            {/* Restore / PITR Modal */}
            <Modal
                isOpen={Boolean(restoreTarget)}
                onClose={() => setRestoreTarget(null)}
                title={`Restore from Backup: ${restoreTarget?.name || ''}`}
                maxWidth="max-w-lg"
            >
                <form onSubmit={handleRestoreSubmit} className="space-y-4">
                    <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-800 dark:text-blue-200">
                        CloudNativePG restores by provisioning a <strong>new PostgreSQL cluster</strong> bootstrapped from this backup in S3.
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                            <div className="flex items-center justify-between mb-1">
                                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                                    New Cluster Name *
                                </label>
                                <span
                                    className={cn(
                                        'text-[11px] font-mono',
                                        restoreForm.target_name.length > 32
                                            ? 'text-rose-400'
                                            : 'text-slate-400'
                                    )}
                                >
                                    {restoreForm.target_name.length}/32
                                </span>
                            </div>
                            <input
                                type="text"
                                required
                                maxLength={32}
                                value={restoreForm.target_name}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, target_name: e.target.value }))
                                }
                                className="dxc-pgsql-restore-name-input w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white font-mono"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Target Project *
                            </label>
                            <select
                                required
                                value={restoreForm.target_project_id}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({
                                        ...prev,
                                        target_project_id: e.target.value,
                                    }))
                                }
                                className="dxc-pgsql-restore-project-select w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                            >
                                <option value="">Select project...</option>
                                {projects.map((proj) => (
                                    <option key={proj.id} value={proj.id}>
                                        {proj.title || proj.name} ({proj.name})
                                    </option>
                                ))}
                            </select>
                        </div>
                        <div className="sm:col-span-2">
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Display Title
                            </label>
                            <input
                                type="text"
                                value={restoreForm.target_title}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, target_title: e.target.value }))
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Instances (odd)
                            </label>
                            <input
                                type="number"
                                min={1}
                                step={2}
                                value={restoreForm.instances}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, instances: e.target.value }))
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Storage Size
                            </label>
                            <input
                                type="text"
                                value={restoreForm.storage_size}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, storage_size: e.target.value }))
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                            />
                        </div>
                    </div>

                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                            Point-in-Time Recovery Target (optional, RFC3339 UTC)
                        </label>
                        <input
                            type="text"
                            value={restoreForm.target_time}
                            onChange={(e) =>
                                setRestoreForm((prev) => ({ ...prev, target_time: e.target.value }))
                            }
                            placeholder="e.g. 2026-12-14T12:00:00Z (blank = recover to backup end)"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white font-mono"
                        />
                    </div>

                    <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
                        <input
                            type="checkbox"
                            checked={restoreForm.deploy}
                            onChange={(e) =>
                                setRestoreForm((prev) => ({ ...prev, deploy: e.target.checked }))
                            }
                        />
                        Deploy restored cluster immediately
                    </label>

                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setRestoreTarget(null)}
                            className="px-4 py-2 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300"
                        >
                            Cancel
                        </button>
                        <button
                            type="submit"
                            disabled={isRestoring}
                            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50"
                        >
                            {isRestoring && <Loader2 size={14} className="animate-spin" />}
                            Create & Restore Cluster
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Delete Confirmation Modal */}
            <Modal
                isOpen={Boolean(deleteTarget)}
                onClose={() => setDeleteTarget(null)}
                title="Delete Backup Resource"
                maxWidth="max-w-md"
            >
                <div className="space-y-4 text-xs">
                    <p className="text-slate-700 dark:text-slate-300">
                        Are you sure you want to delete the Kubernetes Backup resource{' '}
                        <strong className="font-mono">{deleteTarget?.name}</strong>?
                    </p>
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-800 dark:text-amber-200">
                        This deletes only the Kubernetes <code>Backup</code> custom resource. Existing backup objects in S3 remain managed by your Barman retention policy.
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setDeleteTarget(null)}
                            className="px-4 py-2 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300"
                        >
                            Cancel
                        </button>
                        <button
                            type="button"
                            disabled={isDeleting}
                            onClick={handleConfirmDelete}
                            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white disabled:opacity-50"
                        >
                            {isDeleting && <Loader2 size={14} className="animate-spin" />}
                            Delete Backup
                        </button>
                    </div>
                </div>
            </Modal>
        </div>
    );
};

export default BackupsTab;
