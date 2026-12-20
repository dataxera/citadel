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
    Pause,
    Play,
    RefreshCw,
    RotateCcw,
    Settings,
    Square,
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
    paused: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
    stopped: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
    pending: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
    failed: 'bg-rose-500/15 text-rose-700 dark:text-rose-400 border-rose-500/30',
};

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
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

const formatInterval = (seconds) => {
    if (!seconds) return '—';
    if (seconds % 86400 === 0) {
        const days = seconds / 86400;
        return `${days}d`;
    }
    if (seconds % 3600 === 0) {
        const hrs = seconds / 3600;
        return `${hrs}h`;
    }
    if (seconds % 60 === 0) {
        return `${seconds / 60}m`;
    }
    return `${seconds}s`;
};

const BackupsTab = ({
    darkMode = true,
    platformId,
    selectedPlatform,
    isActive,
    foundationdb,
    onOpenConfigure,
}) => {
    const navigate = useNavigate();
    const { showSuccess, showError } = useNotification();
    const { projects } = useProjects();
    const {
        listBackups,
        getBackupDetails,
        triggerBackup,
        updateBackupState,
        deleteBackup,
        restoreFromBackup,
    } = foundationdb;

    const [backups, setBackups] = useState([]);
    const [continuousBackup, setContinuousBackup] = useState(null);
    const [restores, setRestores] = useState([]);
    const [loading, setLoading] = useState(false);
    const [isUpdatingState, setIsUpdatingState] = useState(false);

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
        log_storage_size: '10Gi',
        storage_size: '10Gi',
        key_range_start: '',
        key_range_end: '',
        deploy: true,
    });
    const [isRestoring, setIsRestoring] = useState(false);

    const hasBackupConfig = Boolean(selectedPlatform?.backup_destination && selectedPlatform?.s3_storage_id);

    const fetchBackups = useCallback(async () => {
        if (!platformId || !isActive) return;
        setLoading(true);
        try {
            const data = await listBackups(platformId);
            setBackups(data?.backups || []);
            setContinuousBackup(data?.continuous_backup || null);
            setRestores(data?.restores || []);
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
            setContinuousBackup(null);
            setRestores([]);
        }
    }, [isActive, platformId, fetchBackups]);

    const hasInProgressWork =
        backups.some(
            (b) => b.trigger_type === 'manual' && ['pending', 'running'].includes(b.phase)
        ) || restores.some((r) => r.running || (r.state || '').toLowerCase() !== 'completed');

    useVisibilityPolling(fetchBackups, Boolean(isActive && platformId && hasInProgressWork), 5000);

    const handleStateTransition = async (nextState) => {
        setIsUpdatingState(true);
        try {
            await updateBackupState(platformId, nextState);
            showSuccess(`Continuous backup state updated to ${nextState}`);
            await fetchBackups();
        } catch (err) {
            showError(`Failed to update backup state: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsUpdatingState(false);
        }
    };

    const handleTriggerBackup = async (e) => {
        e.preventDefault();
        setIsTriggering(true);
        try {
            const payload = customBackupName.trim()
                ? { name: customBackupName.trim() }
                : {};
            const res = await triggerBackup(platformId, payload);
            showSuccess(`Snapshot backup "${res?.backup_name || 'on-demand'}" triggered`);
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
            showSuccess(`Backup job "${deleteTarget.name}" deleted`);
            setDeleteTarget(null);
            await fetchBackups();
        } catch (err) {
            showError(`Failed to delete backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsDeleting(false);
        }
    };

    const openRestoreModal = (backup) => {
        const suffix = (backup.backup_name || backup.name || 'rst')
            .toLowerCase()
            .replace(/[^a-z0-9]/g, '')
            .slice(-6) || 'rst';
        const maxPrefixLen = 32 - suffix.length - 5;
        const prefix = (selectedPlatform?.name || 'fdb')
            .slice(0, Math.max(1, maxPrefixLen))
            .replace(/-+$/, '');
        const defaultName = `${prefix}-rst-${suffix}`.slice(0, 32).replace(/-+$/, '');
        setRestoreTarget(backup);
        setRestoreForm({
            target_name: defaultName,
            target_title: `${selectedPlatform?.title || selectedPlatform?.name || 'FoundationDB'} (Restored)`,
            target_project_id: selectedPlatform?.project_id || '',
            log_storage_size: selectedPlatform?.log_storage_size || '10Gi',
            storage_size: selectedPlatform?.storage_size || '10Gi',
            key_range_start: '',
            key_range_end: '',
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
        const keyRanges =
            restoreForm.key_range_start.trim() && restoreForm.key_range_end.trim()
                ? [{ start: restoreForm.key_range_start.trim(), end: restoreForm.key_range_end.trim() }]
                : undefined;

        setIsRestoring(true);
        try {
            const payload = {
                target_name: trimmedName,
                target_title: restoreForm.target_title.trim() || undefined,
                target_project_id: restoreForm.target_project_id
                    ? Number(restoreForm.target_project_id)
                    : undefined,
                backup_name: restoreTarget.backup_name || restoreTarget.name,
                log_storage_size: restoreForm.log_storage_size.trim() || undefined,
                storage_size: restoreForm.storage_size.trim() || undefined,
                key_ranges: keyRanges,
                deploy: Boolean(restoreForm.deploy),
            };
            const created = await restoreFromBackup(platformId, payload);
            showSuccess(`Restored cluster "${created?.name || payload.target_name}" created`);
            setRestoreTarget(null);
            if (created?.id) {
                navigate(`/platform/foundationdb/${created.id}`);
            }
        } catch (err) {
            showError(`Failed to restore backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsRestoring(false);
        }
    };

    if (!isActive) {
        return (
            <div className="dxc-fdb-backups-inactive rounded-xl border border-slate-200 dark:border-slate-800 p-8 text-center">
                <Archive className="mx-auto mb-3 text-slate-400" size={32} />
                <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                    Cluster Not Deployed
                </h3>
                <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                    Deploy this FoundationDB cluster to view, trigger, and restore backups.
                </p>
            </div>
        );
    }

    const currentContinuousState = continuousBackup?.backup_state || (selectedPlatform?.enable_backup ? 'Running' : 'Disabled');
    const continuousBadgeClass = selectedPlatform?.enable_backup && hasBackupConfig
        ? (PHASE_STYLES[(continuousBackup?.phase || currentContinuousState).toLowerCase()] ||
            'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30')
        : 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30';

    return (
        <div className="dxc-fdb-backups-tab space-y-6">
            {/* Restore Status Banner (shown when this cluster was restored via FoundationDBRestore) */}
            {restores.length > 0 && (
                <div className="dxc-fdb-restore-status-card rounded-xl border border-blue-500/30 bg-blue-500/10 p-4 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-blue-700 dark:text-blue-300 font-semibold text-xs">
                            <RotateCcw size={15} />
                            FoundationDB Restore Status
                        </div>
                        <span className="px-2 py-0.5 text-xs font-medium rounded-full border border-blue-500/30 bg-blue-500/15 text-blue-700 dark:text-blue-300">
                            {restores[0].state}
                        </span>
                    </div>
                    <p className="text-xs text-slate-700 dark:text-slate-300">
                        Restoring backup <code className="font-mono">{restores[0].backup_name}</code> from bucket{' '}
                        <code className="font-mono">{restores[0].bucket}</code> into cluster{' '}
                        <code className="font-mono">{restores[0].destination_cluster_name}</code>.
                    </p>
                </div>
            )}

            {/* Continuous Backup Policy Card */}
            <div
                className={cn(
                    'dxc-fdb-backup-policy-card rounded-xl border p-5',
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
                                Continuous Backup Policy
                            </h3>
                            <span
                                className={cn(
                                    'px-2 py-0.5 text-xs font-medium rounded-full border',
                                    continuousBadgeClass
                                )}
                            >
                                {selectedPlatform?.enable_backup && hasBackupConfig
                                    ? currentContinuousState
                                    : 'Disabled'}
                            </span>
                        </div>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            Managed by the FoundationDB operator via <code>FoundationDBBackup</code> (continuous mutation logs + periodic snapshots).
                        </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                        {continuousBackup && selectedPlatform?.enable_backup && (
                            <>
                                {currentContinuousState === 'Running' && (
                                    <button
                                        type="button"
                                        disabled={isUpdatingState}
                                        onClick={() => handleStateTransition('Paused')}
                                        className="dxc-fdb-pause-backup-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-amber-500/40 text-amber-400 hover:bg-amber-500/10 transition-colors disabled:opacity-50"
                                    >
                                        <Pause size={13} />
                                        Pause
                                    </button>
                                )}
                                {currentContinuousState !== 'Running' && (
                                    <button
                                        type="button"
                                        disabled={isUpdatingState}
                                        onClick={() => handleStateTransition('Running')}
                                        className="dxc-fdb-resume-backup-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-emerald-500/40 text-emerald-400 hover:bg-emerald-500/10 transition-colors disabled:opacity-50"
                                    >
                                        <Play size={13} />
                                        {currentContinuousState === 'Paused' ? 'Resume' : 'Start'}
                                    </button>
                                )}
                                {currentContinuousState !== 'Stopped' && (
                                    <button
                                        type="button"
                                        disabled={isUpdatingState}
                                        onClick={() => handleStateTransition('Stopped')}
                                        className="dxc-fdb-stop-backup-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 transition-colors disabled:opacity-50"
                                    >
                                        <Square size={12} />
                                        Stop
                                    </button>
                                )}
                            </>
                        )}
                        {onOpenConfigure && (
                            <button
                                type="button"
                                onClick={onOpenConfigure}
                                className="dxc-fdb-configure-backup-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                            >
                                <Settings size={14} />
                                Configure Backup
                            </button>
                        )}
                    </div>
                </div>

                <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs">
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">S3 Destination</span>
                        <span className="font-mono text-slate-900 dark:text-slate-100 break-all">
                            {selectedPlatform?.backup_destination || 'Not configured'}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Snapshot Interval</span>
                        <span className="font-mono text-slate-900 dark:text-slate-100">
                            {formatInterval(
                                continuousBackup?.snapshot_period_seconds ||
                                    selectedPlatform?.backup_snapshot_period_seconds
                            )}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Backup Agents</span>
                        <span className="font-mono text-slate-900 dark:text-slate-100">
                            {continuousBackup
                                ? `${continuousBackup.agent_count ?? 0} / ${continuousBackup.desired_agent_count ?? selectedPlatform?.backup_agent_count ?? 2}`
                                : selectedPlatform?.backup_agent_count ?? 2}
                        </span>
                    </div>
                    <div>
                        <span className="text-slate-500 dark:text-slate-400 block">Deployment Status</span>
                        <span className="text-slate-900 dark:text-slate-100">
                            {continuousBackup
                                ? continuousBackup.deployment_configured
                                    ? 'Agents Configured'
                                    : 'Configuring...'
                                : 'Not Deployed'}
                        </span>
                    </div>
                </div>
            </div>

            {!hasBackupConfig && (
                <div className="dxc-fdb-backup-warning rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-start gap-3">
                    <AlertTriangle size={18} className="text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                    <div className="text-xs text-amber-800 dark:text-amber-200">
                        <strong>No S3 backup destination configured.</strong> Configure an S3 Storage and Backup S3 Location in the Configuration tab before triggering backups.
                    </div>
                </div>
            )}

            {/* Backups Toolbar & Table */}
            <div
                className={cn(
                    'dxc-fdb-backups-list-card rounded-xl border overflow-hidden',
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
                            Continuous operator backup and on-demand snapshot backups for {selectedPlatform?.name}
                        </p>
                    </div>
                    <div className="flex items-center gap-2">
                        <button
                            type="button"
                            onClick={fetchBackups}
                            disabled={loading}
                            className="dxc-fdb-refresh-backups-btn inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors disabled:opacity-50"
                        >
                            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
                            Refresh
                        </button>
                        <button
                            type="button"
                            onClick={() => setTriggerModalOpen(true)}
                            disabled={!hasBackupConfig}
                            className="dxc-fdb-trigger-backup-btn inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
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
                                    <th className="px-4 py-3">Type</th>
                                    <th className="px-4 py-3">Backup Path</th>
                                    <th className="px-4 py-3">Started</th>
                                    <th className="px-4 py-3">Duration</th>
                                    <th className="px-4 py-3 text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                                {backups.map((b) => {
                                    const phaseKey = (b.phase || 'pending').toLowerCase();
                                    const phaseClass =
                                        PHASE_STYLES[phaseKey] ||
                                        'bg-slate-500/15 text-slate-300 border-slate-500/30';
                                    const isContinuous = b.trigger_type === 'continuous';
                                    const canRestore = isContinuous
                                        ? Boolean(b.backup_name && (b.running || b.paused || b.backup_state === 'Stopped'))
                                        : phaseKey === 'completed';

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
                                                        'inline-flex items-center gap-1 px-2 py-0.5 rounded-full border font-medium capitalize',
                                                        phaseClass
                                                    )}
                                                >
                                                    {phaseKey === 'completed' && <CheckCircle2 size={12} />}
                                                    {phaseKey === 'failed' && <XCircle size={12} />}
                                                    {['running', 'pending', 'paused'].includes(phaseKey) && (
                                                        <Clock size={12} />
                                                    )}
                                                    {b.phase}
                                                </span>
                                            </td>
                                            <td className="px-4 py-3 capitalize text-slate-600 dark:text-slate-300">
                                                {b.trigger_type || 'manual'}
                                            </td>
                                            <td className="px-4 py-3 font-mono text-slate-600 dark:text-slate-300">
                                                {b.backup_name || '—'}
                                            </td>
                                            <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                                                {formatDateTime(b.started_at || b.creation_timestamp)}
                                            </td>
                                            <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                                                {isContinuous ? 'Continuous' : formatDuration(b.started_at, b.stopped_at)}
                                            </td>
                                            <td className="px-4 py-3 text-right">
                                                <div className="inline-flex items-center gap-1.5">
                                                    <button
                                                        type="button"
                                                        onClick={() => handleOpenDetails(b)}
                                                        title="Backup Details"
                                                        className="dxc-fdb-backup-details-btn p-1.5 rounded-md border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                                                    >
                                                        <Info size={14} />
                                                    </button>
                                                    <button
                                                        type="button"
                                                        disabled={!canRestore}
                                                        onClick={() => openRestoreModal(b)}
                                                        title="Restore to New Cluster"
                                                        className="dxc-fdb-backup-restore-btn inline-flex items-center gap-1 px-2 py-1 rounded-md border border-blue-500/40 text-blue-400 hover:bg-blue-500/10 disabled:opacity-40 disabled:cursor-not-allowed"
                                                    >
                                                        <RotateCcw size={13} />
                                                        Restore
                                                    </button>
                                                    {!isContinuous && (
                                                        <button
                                                            type="button"
                                                            onClick={() => setDeleteTarget(b)}
                                                            title="Delete Backup Job"
                                                            className="dxc-fdb-backup-delete-btn p-1.5 rounded-md border border-rose-500/30 text-rose-400 hover:bg-rose-500/10"
                                                        >
                                                            <Trash2 size={14} />
                                                        </button>
                                                    )}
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

            {/* Trigger On-Demand Snapshot Backup Modal */}
            <Modal
                isOpen={triggerModalOpen}
                onClose={() => setTriggerModalOpen(false)}
                title="Trigger On-Demand Snapshot Backup"
                maxWidth="max-w-md"
            >
                <form onSubmit={handleTriggerBackup} className="space-y-4">
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                        Launches a one-shot <code>fdbbackup start -w</code> Kubernetes Job to capture a point-in-time snapshot into your configured S3 bucket.
                    </p>
                    <div>
                        <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                            Snapshot Name (optional)
                        </label>
                        <input
                            type="text"
                            value={customBackupName}
                            onChange={(e) => setCustomBackupName(e.target.value)}
                            placeholder="Leave blank for backup-YYYYMMDD-HHMMSS"
                            className="dxc-fdb-trigger-name-input w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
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
                            Start Snapshot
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
                                <span className="text-slate-500 block">Status</span>
                                <span className="font-semibold capitalize text-slate-900 dark:text-white">
                                    {detailsBackup.phase}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Type</span>
                                <span className="capitalize text-slate-900 dark:text-white">
                                    {detailsBackup.trigger_type || 'manual'}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Backup Name / Prefix</span>
                                <span className="font-mono text-slate-900 dark:text-white break-all">
                                    {detailsBackup.backup_name || '—'}
                                </span>
                            </div>
                            <div>
                                <span className="text-slate-500 block">Started At</span>
                                <span className="text-slate-900 dark:text-white">
                                    {formatDateTime(detailsBackup.started_at || detailsBackup.creation_timestamp)}
                                </span>
                            </div>
                            {detailsBackup.trigger_type === 'continuous' ? (
                                <>
                                    <div>
                                        <span className="text-slate-500 block">Backup Agents</span>
                                        <span className="font-mono text-slate-900 dark:text-white">
                                            {detailsBackup.agent_count ?? 0} / {detailsBackup.desired_agent_count ?? 2}
                                        </span>
                                    </div>
                                    <div>
                                        <span className="text-slate-500 block">Snapshot Interval</span>
                                        <span className="font-mono text-slate-900 dark:text-white">
                                            {formatInterval(detailsBackup.snapshot_period_seconds)}
                                        </span>
                                    </div>
                                </>
                            ) : (
                                <div>
                                    <span className="text-slate-500 block">Completed At</span>
                                    <span className="text-slate-900 dark:text-white">
                                        {formatDateTime(detailsBackup.stopped_at)}
                                    </span>
                                </div>
                            )}
                            <div className="sm:col-span-2">
                                <span className="text-slate-500 block">Blobstore URL</span>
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

            {/* Restore to New Cluster Modal */}
            <Modal
                isOpen={Boolean(restoreTarget)}
                onClose={() => setRestoreTarget(null)}
                title={`Restore from Backup: ${restoreTarget?.name || ''}`}
                maxWidth="max-w-lg"
            >
                <form onSubmit={handleRestoreSubmit} className="space-y-4">
                    <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-800 dark:text-blue-200">
                        FoundationDB restores into a <strong>new empty FoundationDB cluster</strong> using a <code>FoundationDBRestore</code> resource managed by the operator.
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
                                className="dxc-fdb-restore-name-input w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white font-mono"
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
                                className="dxc-fdb-restore-project-select w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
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
                                Log Storage Size
                            </label>
                            <input
                                type="text"
                                value={restoreForm.log_storage_size}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, log_storage_size: e.target.value }))
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Storage Size per Pod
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
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Key Range Start (optional)
                            </label>
                            <input
                                type="text"
                                value={restoreForm.key_range_start}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, key_range_start: e.target.value }))
                                }
                                placeholder="Leave blank for full restore"
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white font-mono"
                            />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                                Key Range End (optional)
                            </label>
                            <input
                                type="text"
                                value={restoreForm.key_range_end}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, key_range_end: e.target.value }))
                                }
                                placeholder="Leave blank for full restore"
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-white font-mono"
                            />
                        </div>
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

            {/* Delete Backup Job Confirmation Modal */}
            <Modal
                isOpen={Boolean(deleteTarget)}
                onClose={() => setDeleteTarget(null)}
                title="Delete Backup Job"
                maxWidth="max-w-md"
            >
                <div className="space-y-4 text-xs">
                    <p className="text-slate-700 dark:text-slate-300">
                        Are you sure you want to delete the Kubernetes backup Job{' '}
                        <strong className="font-mono">{deleteTarget?.name}</strong>?
                    </p>
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-800 dark:text-amber-200">
                        This deletes only the Kubernetes <code>Job</code> record. Existing backup objects stored in S3 remain intact.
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
