/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useCallback, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Archive,
    CalendarClock,
    CheckCircle2,
    ChevronDown,
    ChevronRight,
    Clock,
    Copy,
    Info,
    Loader2,
    Play,
    RefreshCw,
    RotateCcw,
    Settings,
    Terminal,
    Trash2,
    XCircle,
} from 'lucide-react';
import Modal from '../../components/Modal';
import { useNotification } from '../../providers/NotificationProvider';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import apiClient from '../../services/api';
import { cn } from '../../utils/cn';

const STATUS_STYLES = {
    completed: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
    finished: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
    running: 'bg-blue-500/15 text-blue-700 dark:text-blue-400 border-blue-500/30',
    in_progress: 'bg-blue-500/15 text-blue-700 dark:text-blue-400 border-blue-500/30',
    pending: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
    skipped_empty: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
    failed: 'bg-rose-500/15 text-rose-700 dark:text-rose-400 border-rose-500/30',
    error: 'bg-rose-500/15 text-rose-700 dark:text-rose-400 border-rose-500/30',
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
    return `${Math.floor(secs / 60)}m ${secs % 60}s`;
};

const StatusPill = ({ status }) => {
    const normalized = (status || 'pending').toLowerCase();
    return (
        <span
            className={cn(
                'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border capitalize',
                STATUS_STYLES[normalized] || STATUS_STYLES.pending
            )}
        >
            {(normalized === 'running' || normalized === 'in_progress') && (
                <Loader2 size={11} className="animate-spin" />
            )}
            {(normalized === 'completed' || normalized === 'finished') && (
                <CheckCircle2 size={11} />
            )}
            {(normalized === 'failed' || normalized === 'error') && (
                <XCircle size={11} />
            )}
            {normalized === 'pending' && <Clock size={11} />}
            {normalized.replaceAll('_', ' ')}
        </span>
    );
};

const BackupsTab = ({
    darkMode = true,
    platformId,
    selectedPlatform,
    platformState,
    isActive,
    doris,
    projects = [],
    s3Storages = [],
    onOpenConfigure,
    onRefreshState,
}) => {
    const navigate = useNavigate();
    const { showSuccess, showError } = useNotification();
    const {
        platforms = [],
        listBackups,
        getBackupDetails,
        getBackupJobLogs,
        triggerBackup,
        deleteBackup,
        listDatabases,
        restoreFromBackup,
        resumeRestoreWorkflow,
    } = doris;

    const [backupData, setBackupData] = useState({
        enabled: false,
        configured: false,
        repo_name: '',
        snapshots: [],
        jobs: [],
        cronjob: null,
        restore_state: null,
    });
    const [restoreHistory, setRestoreHistory] = useState([]);
    const [loading, setLoading] = useState(false);

    const [triggerModalOpen, setTriggerModalOpen] = useState(false);
    const [customBackupId, setCustomBackupId] = useState('');
    const [availableDbs, setAvailableDbs] = useState([]);
    const [loadingDbs, setLoadingDbs] = useState(false);
    const [selectedBackupDbs, setSelectedBackupDbs] = useState([]);
    const [isTriggering, setIsTriggering] = useState(false);

    const [detailsBackup, setDetailsBackup] = useState(null);
    const [detailsLoading, setDetailsLoading] = useState(false);

    const [jobLogsTarget, setJobLogsTarget] = useState(null);
    const [jobLogsData, setJobLogsData] = useState(null);
    const [jobLogsLoading, setJobLogsLoading] = useState(false);
    const [jobLogsError, setJobLogsError] = useState(null);

    const [deleteTarget, setDeleteTarget] = useState(null);
    const [isDeleting, setIsDeleting] = useState(false);

    const [restoreTarget, setRestoreTarget] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_mode: 'same_cluster',
        target_doris_id: '',
        target_name: '',
        target_title: '',
        target_project_id: '',
        fe_replicas: 1,
        be_replicas: 1,
        fe_storage_size: '10Gi',
        be_storage_size: '50Gi',
        replication_num: '',
        databases: [],
        use_override_s3: false,
        override_s3_storage_id: '',
        override_backup_destination: '',
        deploy: true,
    });
    const [showOverrideS3, setShowOverrideS3] = useState(false);
    const [isRestoring, setIsRestoring] = useState(false);
    const [isResuming, setIsResuming] = useState(false);

    const hasBackupConfig = Boolean(
        selectedPlatform?.s3_storage_id && selectedPlatform?.backup_destination
    );

    const fetchBackups = useCallback(async () => {
        if (!platformId) return;
        setLoading(true);
        try {
            const [data, runsRes] = await Promise.all([
                listBackups(platformId),
                apiClient
                    .get('/background-task-runs', {
                        params: {
                            task_type: 'doris_restore',
                            resource_type: 'doris',
                            resource_id: platformId,
                            limit: 10,
                        },
                    })
                    .catch(() => ({ data: { data: [] } })),
            ]);
            setBackupData(data || { enabled: false, configured: false, snapshots: [], jobs: [] });
            setRestoreHistory(runsRes?.data?.data || []);
        } catch (err) {
            showError(`Failed to load backups: ${err.response?.data?.detail || err.message}`);
        } finally {
            setLoading(false);
        }
    }, [platformId, listBackups, showError]);

    useEffect(() => {
        if (platformId) {
            fetchBackups();
        }
    }, [platformId, fetchBackups]);

    const activeRestoreState =
        platformState?.extra_data?.restore_state || backupData?.restore_state || null;

    const hasInProgressWork =
        (backupData.jobs || []).some((j) => ['pending', 'running'].includes(j.phase)) ||
        activeRestoreState?.status === 'in_progress';

    useVisibilityPolling(fetchBackups, Boolean(platformId && hasInProgressWork), 5000);

    const openTriggerModal = async () => {
        setCustomBackupId('');
        setSelectedBackupDbs([]);
        setTriggerModalOpen(true);
        if (!isActive) return;
        setLoadingDbs(true);
        try {
            const dbs = await listDatabases(platformId);
            setAvailableDbs(dbs || []);
        } catch {
            setAvailableDbs([]);
        } finally {
            setLoadingDbs(false);
        }
    };

    const handleTriggerSubmit = async (e) => {
        e.preventDefault();
        setIsTriggering(true);
        try {
            const payload = {};
            if (customBackupId.trim()) payload.backup_id = customBackupId.trim();
            if (selectedBackupDbs.length > 0) payload.databases = selectedBackupDbs;
            const res = await triggerBackup(platformId, payload);
            showSuccess(`Backup job "${res?.name || 'manual'}" started`);
            setTriggerModalOpen(false);
            await fetchBackups();
        } catch (err) {
            showError(`Failed to trigger backup: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsTriggering(false);
        }
    };

    const handleOpenDetails = async (snapshot) => {
        setDetailsBackup(snapshot);
        setDetailsLoading(true);
        try {
            const fresh = await getBackupDetails(platformId, snapshot.backup_id);
            if (fresh) setDetailsBackup(fresh);
        } catch (err) {
            showError(`Failed to load snapshot details: ${err.response?.data?.detail || err.message}`);
        } finally {
            setDetailsLoading(false);
        }
    };

    const loadJobLogs = useCallback(
        async (job) => {
            if (!job?.name || !getBackupJobLogs) return;
            setJobLogsTarget(job);
            setJobLogsLoading(true);
            setJobLogsError(null);
            try {
                const data = await getBackupJobLogs(platformId, job.name, 2000);
                setJobLogsData(data);
            } catch (err) {
                setJobLogsData(null);
                setJobLogsError(err.response?.data?.detail || err.message || 'Failed to fetch logs');
            } finally {
                setJobLogsLoading(false);
            }
        },
        [platformId, getBackupJobLogs]
    );

    const handleCopyText = async (text, label = 'Logs') => {
        if (!text) return;
        try {
            await navigator.clipboard.writeText(text);
            showSuccess(`${label} copied to clipboard`);
        } catch {
            showError(`Failed to copy ${label.toLowerCase()}`);
        }
    };

    const handleConfirmDelete = async () => {
        if (!deleteTarget) return;
        setIsDeleting(true);
        try {
            await deleteBackup(platformId, deleteTarget.backup_id);
            showSuccess(`Snapshot "${deleteTarget.backup_id}" deleted`);
            setDeleteTarget(null);
            await fetchBackups();
        } catch (err) {
            showError(`Failed to delete snapshot: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsDeleting(false);
        }
    };

    const openRestoreModal = (snapshot) => {
        const finishedDbs = (snapshot.databases || [])
            .filter((d) => d.status === 'finished')
            .map((d) => d.database);
        const otherClusters = platforms.filter(
            (p) => String(p.id) !== String(platformId)
        );
        const suffix = (snapshot.backup_id || 'rst')
            .toLowerCase()
            .replace(/[^a-z0-9]/g, '')
            .slice(-6) || 'rst';
        const maxPrefixLen = 32 - suffix.length - 5;
        const prefix = (selectedPlatform?.name || 'doris')
            .slice(0, Math.max(1, maxPrefixLen))
            .replace(/-+$/, '');

        setRestoreTarget(snapshot);
        setShowOverrideS3(false);
        setRestoreForm({
            target_mode: 'same_cluster',
            target_doris_id: otherClusters.length > 0 ? String(otherClusters[0].id) : '',
            target_name: `${prefix}-rst-${suffix}`.slice(0, 32).replace(/-+$/, ''),
            target_title: `${selectedPlatform?.title || selectedPlatform?.name || 'Doris'} (Restored)`,
            target_project_id: selectedPlatform?.project_id ? String(selectedPlatform.project_id) : '',
            fe_replicas: selectedPlatform?.fe_replicas || 1,
            be_replicas: selectedPlatform?.be_replicas || 1,
            fe_storage_size: selectedPlatform?.fe_storage_size || '10Gi',
            be_storage_size: selectedPlatform?.be_storage_size || '50Gi',
            replication_num: '',
            databases: finishedDbs,
            use_override_s3: false,
            override_s3_storage_id: s3Storages.length > 0 ? String(s3Storages[0].id) : '',
            override_backup_destination: selectedPlatform?.backup_destination || '',
            deploy: true,
        });
    };

    const handleRestoreSubmit = async (e) => {
        e.preventDefault();
        if (!restoreTarget) return;
        setIsRestoring(true);
        try {
            const payload = {
                target_mode: restoreForm.target_mode,
                backup_id: restoreTarget.backup_id,
                databases: restoreForm.databases.length > 0 ? restoreForm.databases : undefined,
                replication_num: restoreForm.replication_num
                    ? Number(restoreForm.replication_num)
                    : undefined,
                deploy: Boolean(restoreForm.deploy),
            };
            if (restoreForm.target_mode === 'existing_cluster') {
                payload.target_doris_id = Number(restoreForm.target_doris_id);
            } else if (restoreForm.target_mode === 'new_cluster') {
                payload.target_name = restoreForm.target_name.trim();
                payload.target_title = restoreForm.target_title.trim() || undefined;
                payload.target_project_id = restoreForm.target_project_id
                    ? Number(restoreForm.target_project_id)
                    : undefined;
                payload.fe_replicas = Number(restoreForm.fe_replicas) || 1;
                payload.be_replicas = Number(restoreForm.be_replicas) || 1;
                payload.fe_storage_size = restoreForm.fe_storage_size.trim() || '10Gi';
                payload.be_storage_size = restoreForm.be_storage_size.trim() || '50Gi';
            }
            if (restoreForm.use_override_s3) {
                payload.override_s3_storage_id = restoreForm.override_s3_storage_id
                    ? Number(restoreForm.override_s3_storage_id)
                    : undefined;
                payload.override_backup_destination =
                    restoreForm.override_backup_destination.trim() || undefined;
            }
            const res = await restoreFromBackup(platformId, payload);
            showSuccess(
                restoreForm.target_mode === 'new_cluster'
                    ? `Restore initiated into new cluster "${res?.target?.name || payload.target_name}"`
                    : `Restore workflow started for snapshot "${restoreTarget.backup_id}"`
            );
            setRestoreTarget(null);
            await fetchBackups();
            if (onRefreshState) await onRefreshState();
            if (restoreForm.target_mode === 'new_cluster' && res?.target?.id) {
                navigate(`/platform/doris/${res.target.id}`);
            }
        } catch (err) {
            showError(`Failed to start restore: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsRestoring(false);
        }
    };

    const handleResumeRestore = async () => {
        setIsResuming(true);
        try {
            await resumeRestoreWorkflow(platformId);
            showSuccess('Restore workflow resumed');
            await fetchBackups();
            if (onRefreshState) await onRefreshState();
        } catch (err) {
            showError(`Failed to resume restore: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsResuming(false);
        }
    };

    const toggleDbSelection = (list, setList, dbName) => {
        if (list.includes(dbName)) {
            setList(list.filter((d) => d !== dbName));
        } else {
            setList([...list, dbName]);
        }
    };

    const cardClass = cn(
        'rounded-xl border p-5',
        darkMode ? 'bg-slate-900/60 border-slate-800 text-slate-200' : 'bg-white border-slate-200 text-slate-800'
    );
    const otherClusters = platforms.filter((p) => String(p.id) !== String(platformId));
    const restoreFinishedDbs = (restoreTarget?.databases || []).filter(
        (d) => d.status === 'finished'
    );

    if (!hasBackupConfig) {
        return (
            <div id="doris-backups-unconfigured" className={cardClass}>
                <div className="flex flex-col items-start gap-3">
                    <div className="flex items-center gap-2 text-base font-semibold">
                        <Archive size={18} className="text-cyan-500" />
                        Native SQL Backups Not Configured
                    </div>
                    <p className="text-sm text-slate-500 dark:text-slate-400">
                        Configure an S3 storage connection and backup destination in the Configuration tab to enable scheduled or on-demand native Doris <code className="font-mono">BACKUP SNAPSHOT</code> backups and restores.
                    </p>
                    {onOpenConfigure && (
                        <button
                            id="doris-backups-configure-btn"
                            type="button"
                            onClick={onOpenConfigure}
                            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold"
                        >
                            <Settings size={14} />
                            Open Configuration
                        </button>
                    )}
                </div>
            </div>
        );
    }

    return (
        <div id="doris-backups-tab" className="space-y-6">
            <div className={cn(cardClass, 'flex flex-wrap items-center justify-between gap-3')}>
                <div>
                    <h3 className="text-base font-semibold flex items-center gap-2">
                        <Archive size={18} className="text-cyan-500" />
                        Native SQL Backups &amp; Restore
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        Uses Apache Doris built-in <code className="font-mono">BACKUP SNAPSHOT</code> and <code className="font-mono">RESTORE SNAPSHOT</code> against S3.
                    </p>
                </div>
                <div className="flex items-center gap-2">
                    <button
                        id="doris-backups-refresh-btn"
                        type="button"
                        onClick={fetchBackups}
                        disabled={loading}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                        <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
                        Refresh
                    </button>
                    {onOpenConfigure && (
                        <button
                            id="doris-backups-settings-btn"
                            type="button"
                            onClick={onOpenConfigure}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                        >
                            <Settings size={13} />
                            Configure
                        </button>
                    )}
                    <button
                        id="doris-backups-trigger-btn"
                        type="button"
                        onClick={openTriggerModal}
                        disabled={!isActive}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold"
                    >
                        <Play size={13} />
                        Trigger Backup Now
                    </button>
                </div>
            </div>

            <div className={cardClass}>
                <div className="flex items-center justify-between mb-3">
                    <h4 className="text-sm font-semibold flex items-center gap-2">
                        <CalendarClock size={16} className="text-blue-500" />
                        Schedule &amp; S3 Repository
                    </h4>
                    <span
                        className={cn(
                            'px-2 py-0.5 rounded-full text-[11px] font-semibold border',
                            selectedPlatform?.enable_backup
                                ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30'
                                : 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30'
                        )}
                    >
                        {selectedPlatform?.enable_backup ? 'Schedule Enabled' : 'Manual Only'}
                    </span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs">
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Cron Schedule</div>
                        <div className="font-mono font-medium mt-0.5">
                            {backupData.backup_schedule || selectedPlatform?.backup_schedule || '0 2 * * *'}
                        </div>
                    </div>
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Retention</div>
                        <div className="font-medium mt-0.5">
                            {backupData.backup_retention_count || selectedPlatform?.backup_retention_count || 7} snapshots
                        </div>
                    </div>
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Database Allowlist</div>
                        <div className="font-mono font-medium mt-0.5 break-all">
                            {selectedPlatform?.backup_databases || 'All user databases'}
                        </div>
                    </div>
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Repository Name</div>
                        <div className="font-mono font-medium mt-0.5">
                            {backupData.repo_name || '—'}
                        </div>
                    </div>
                    <div className="sm:col-span-2">
                        <div className="text-slate-500 dark:text-slate-400">S3 Destination</div>
                        <div className="font-mono font-medium mt-0.5 break-all">
                            {selectedPlatform?.backup_destination || '—'}
                        </div>
                    </div>
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Last Scheduled Run</div>
                        <div className="font-medium mt-0.5">
                            {formatDateTime(backupData.cronjob?.last_schedule_time)}
                        </div>
                    </div>
                    <div>
                        <div className="text-slate-500 dark:text-slate-400">Last Successful Run</div>
                        <div className="font-medium mt-0.5">
                            {formatDateTime(backupData.cronjob?.last_successful_time)}
                        </div>
                    </div>
                </div>
            </div>

            {(activeRestoreState || restoreHistory.length > 0) && (
                <div id="doris-restore-history-panel" className={cardClass}>
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                        <h4 className="text-sm font-semibold flex items-center gap-2">
                            <RotateCcw size={16} className="text-cyan-500" />
                            Restore Progress &amp; History
                        </h4>
                        {activeRestoreState &&
                            ['in_progress', 'error'].includes(activeRestoreState.status) && (
                                <button
                                    id="doris-restore-resume-btn"
                                    type="button"
                                    onClick={handleResumeRestore}
                                    disabled={isResuming}
                                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-white text-xs font-semibold"
                                >
                                    <RotateCcw size={13} />
                                    {isResuming ? 'Resuming...' : 'Resume Restore'}
                                </button>
                            )}
                    </div>
                    {activeRestoreState && (
                        <div className="space-y-2 mb-4 p-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50">
                            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                                <span className="font-semibold">
                                    Active Restore: <code className="font-mono">{activeRestoreState.context?.backup_id}</code> ({activeRestoreState.target_mode})
                                </span>
                                <StatusPill status={activeRestoreState.status} />
                            </div>
                            <ul className="space-y-1.5 text-xs">
                                {(activeRestoreState.steps || []).map((step) => (
                                    <li key={step.key} className="flex items-start justify-between gap-2">
                                        <div>
                                            <div className="font-medium">{step.label}</div>
                                            {step.message && (
                                                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                                    {step.message}
                                                </div>
                                            )}
                                        </div>
                                        <StatusPill status={step.status} />
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                    {restoreHistory.length > 0 && (
                        <div className="overflow-x-auto">
                            <table className="w-full text-xs text-left">
                                <thead className="text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800">
                                    <tr>
                                        <th className="py-2 pr-3">Snapshot</th>
                                        <th className="py-2 pr-3">Mode</th>
                                        <th className="py-2 pr-3">Status</th>
                                        <th className="py-2 pr-3">Started</th>
                                        <th className="py-2">Duration</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
                                    {restoreHistory.map((run) => (
                                        <tr key={run.id}>
                                            <td className="py-2 pr-3 font-mono">{run.context?.backup_id || '—'}</td>
                                            <td className="py-2 pr-3">{run.context?.target_mode || run.operation}</td>
                                            <td className="py-2 pr-3"><StatusPill status={run.status} /></td>
                                            <td className="py-2 pr-3">{formatDateTime(run.started_at)}</td>
                                            <td className="py-2">{formatDuration(run.started_at, run.completed_at)}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </div>
            )}

            <div className={cardClass}>
                <h4 className="text-sm font-semibold mb-3">S3 Snapshots</h4>
                {(backupData.snapshots || []).length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                        No backup snapshots found in S3 yet.
                    </p>
                ) : (
                    <div className="overflow-x-auto">
                        <table id="doris-snapshots-table" className="w-full text-xs text-left">
                            <thead className="text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800">
                                <tr>
                                    <th className="py-2 pr-3">Backup ID</th>
                                    <th className="py-2 pr-3">Trigger</th>
                                    <th className="py-2 pr-3">Status</th>
                                    <th className="py-2 pr-3">Databases</th>
                                    <th className="py-2 pr-3">Created</th>
                                    <th className="py-2 text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
                                {backupData.snapshots.map((snap) => {
                                    const dbs = snap.databases || [];
                                    const okCount = dbs.filter((d) => d.status === 'finished').length;
                                    return (
                                        <tr key={snap.backup_id}>
                                            <td className="py-2.5 pr-3 font-mono font-medium">{snap.backup_id}</td>
                                            <td className="py-2.5 pr-3 capitalize">{snap.trigger_type || 'scheduled'}</td>
                                            <td className="py-2.5 pr-3"><StatusPill status={snap.status} /></td>
                                            <td className="py-2.5 pr-3">
                                                {okCount}/{dbs.length} finished
                                            </td>
                                            <td className="py-2.5 pr-3">{formatDateTime(snap.created_at)}</td>
                                            <td className="py-2.5 text-right whitespace-nowrap space-x-1.5">
                                                <button
                                                    type="button"
                                                    onClick={() => handleOpenDetails(snap)}
                                                    className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
                                                >
                                                    <Info size={12} />
                                                    Details
                                                </button>
                                                <button
                                                    type="button"
                                                    onClick={() => openRestoreModal(snap)}
                                                    disabled={okCount === 0}
                                                    className="inline-flex items-center gap-1 px-2 py-1 rounded bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-white font-medium"
                                                >
                                                    <RotateCcw size={12} />
                                                    Restore
                                                </button>
                                                <button
                                                    type="button"
                                                    onClick={() => setDeleteTarget(snap)}
                                                    className="inline-flex items-center gap-1 px-2 py-1 rounded border border-rose-500/40 text-rose-600 dark:text-rose-400 hover:bg-rose-500/10"
                                                >
                                                    <Trash2 size={12} />
                                                    Delete
                                                </button>
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            <div className={cardClass}>
                <h4 className="text-sm font-semibold mb-3">Recent Backup Jobs</h4>
                {(backupData.jobs || []).length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                        No recent Kubernetes backup jobs found.
                    </p>
                ) : (
                    <div className="overflow-x-auto">
                        <table id="doris-backup-jobs-table" className="w-full text-xs text-left">
                            <thead className="text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800">
                                <tr>
                                    <th className="py-2 pr-3">Job Name</th>
                                    <th className="py-2 pr-3">Backup ID</th>
                                    <th className="py-2 pr-3">Trigger</th>
                                    <th className="py-2 pr-3">Phase</th>
                                    <th className="py-2 pr-3">Started</th>
                                    <th className="py-2 pr-3">Duration</th>
                                    <th className="py-2 text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
                                {backupData.jobs.map((job) => (
                                    <tr key={job.name}>
                                        <td className="py-2 pr-3 font-mono">{job.name}</td>
                                        <td className="py-2 pr-3 font-mono">{job.backup_id || '—'}</td>
                                        <td className="py-2 pr-3 capitalize">{job.trigger_type}</td>
                                        <td className="py-2 pr-3"><StatusPill status={job.phase} /></td>
                                        <td className="py-2 pr-3">{formatDateTime(job.started_at)}</td>
                                        <td className="py-2 pr-3">{formatDuration(job.started_at, job.completed_at)}</td>
                                        <td className="py-2 text-right whitespace-nowrap">
                                            <button
                                                type="button"
                                                id={`doris-backup-job-logs-btn-${job.name}`}
                                                onClick={() => loadJobLogs(job)}
                                                className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
                                            >
                                                <Terminal size={12} />
                                                Logs
                                            </button>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            <Modal
                isOpen={triggerModalOpen}
                onClose={() => !isTriggering && setTriggerModalOpen(false)}
                title="Trigger Doris Backup"
            >
                <form id="doris-trigger-backup-form" onSubmit={handleTriggerSubmit} className="space-y-4">
                    <div>
                        <label htmlFor="doris-backup-id-input" className="block text-xs font-medium mb-1">
                            Custom Backup ID (Optional)
                        </label>
                        <input
                            id="doris-backup-id-input"
                            type="text"
                            value={customBackupId}
                            onChange={(e) => setCustomBackupId(e.target.value)}
                            placeholder="Auto-generated (e.g. manual-20261221-020000)"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                        />
                    </div>
                    <div>
                        <div className="text-xs font-medium mb-1">
                            Databases to Back Up (leave unchecked for configured default / all user DBs)
                        </div>
                        {loadingDbs ? (
                            <p className="text-xs text-slate-500">Loading databases...</p>
                        ) : availableDbs.length === 0 ? (
                            <p className="text-xs text-slate-500">
                                Using configured allowlist or all user databases.
                            </p>
                        ) : (
                            <div className="max-h-40 overflow-y-auto border border-slate-200 dark:border-slate-700 rounded-lg p-2 space-y-1">
                                {availableDbs.map((db) => (
                                    <label key={db} className="flex items-center gap-2 text-xs cursor-pointer">
                                        <input
                                            type="checkbox"
                                            checked={selectedBackupDbs.includes(db)}
                                            onChange={() =>
                                                toggleDbSelection(selectedBackupDbs, setSelectedBackupDbs, db)
                                            }
                                        />
                                        <span className="font-mono">{db}</span>
                                    </label>
                                ))}
                            </div>
                        )}
                    </div>
                    <div className="flex justify-end gap-2">
                        <button
                            type="button"
                            onClick={() => setTriggerModalOpen(false)}
                            disabled={isTriggering}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs"
                        >
                            Cancel
                        </button>
                        <button
                            id="doris-trigger-backup-submit"
                            type="submit"
                            disabled={isTriggering}
                            className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold"
                        >
                            {isTriggering ? 'Starting...' : 'Start Backup'}
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal
                isOpen={Boolean(detailsBackup)}
                onClose={() => setDetailsBackup(null)}
                title={`Snapshot Details: ${detailsBackup?.backup_id || ''}`}
            >
                {detailsBackup && (
                    <div className="space-y-3 text-xs">
                        <div className="grid grid-cols-2 gap-2">
                            <div>
                                <div className="text-slate-500">Status</div>
                                <div className="mt-0.5"><StatusPill status={detailsBackup.status} /></div>
                            </div>
                            <div>
                                <div className="text-slate-500">Created</div>
                                <div className="mt-0.5">{formatDateTime(detailsBackup.created_at)}</div>
                            </div>
                        </div>
                        {detailsLoading && (
                            <p className="text-slate-500">Refreshing manifest from S3...</p>
                        )}
                        <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-lg">
                            <table className="w-full text-left">
                                <thead className="bg-slate-50 dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800">
                                    <tr>
                                        <th className="p-2">Database</th>
                                        <th className="p-2">Snapshot</th>
                                        <th className="p-2">Timestamp</th>
                                        <th className="p-2">Tables</th>
                                        <th className="p-2">Status</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
                                    {(detailsBackup.databases || []).map((db) => (
                                        <tr key={db.database}>
                                            <td className="p-2 font-mono">{db.database}</td>
                                            <td className="p-2 font-mono">{db.snapshot_name || '—'}</td>
                                            <td className="p-2 font-mono">{db.backup_timestamp || '—'}</td>
                                            <td className="p-2">{db.table_count ?? '—'}</td>
                                            <td className="p-2">
                                                <StatusPill status={db.status} />
                                                {db.error && (
                                                    <div className="text-[11px] text-rose-500 mt-0.5 whitespace-pre-wrap break-words">{db.error}</div>
                                                )}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                        {detailsBackup.error && (
                            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-600 dark:text-rose-400">
                                <div className="font-semibold mb-1">Error</div>
                                <div className="font-mono text-[11px] whitespace-pre-wrap break-words">
                                    {detailsBackup.error}
                                </div>
                            </div>
                        )}
                        {detailsBackup.logs && (
                            <div className="space-y-1.5">
                                <div className="flex items-center justify-between">
                                    <div className="font-semibold flex items-center gap-1.5">
                                        <Terminal size={13} />
                                        Backup Logs
                                    </div>
                                    <button
                                        type="button"
                                        onClick={() => handleCopyText(detailsBackup.logs, 'Backup logs')}
                                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-[11px]"
                                    >
                                        <Copy size={11} />
                                        Copy
                                    </button>
                                </div>
                                <pre
                                    id="doris-snapshot-logs-pane"
                                    className="max-h-64 overflow-auto rounded-lg border border-slate-800 bg-slate-950 text-slate-100 p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words"
                                >
                                    {detailsBackup.logs}
                                </pre>
                            </div>
                        )}
                    </div>
                )}
            </Modal>

            <Modal
                isOpen={Boolean(jobLogsTarget)}
                onClose={() => {
                    setJobLogsTarget(null);
                    setJobLogsData(null);
                    setJobLogsError(null);
                }}
                title={`Backup Job Logs: ${jobLogsTarget?.name || ''}`}
            >
                <div id="doris-backup-logs-modal" className="space-y-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 text-slate-500 dark:text-slate-400">
                            {jobLogsData?.source && (
                                <span
                                    id="doris-backup-logs-source"
                                    className={cn(
                                        'px-2 py-0.5 rounded-full text-[11px] font-semibold border',
                                        jobLogsData.source === 'kubernetes'
                                            ? 'bg-blue-500/15 text-blue-700 dark:text-blue-400 border-blue-500/30'
                                            : jobLogsData.source === 's3_manifest'
                                            ? 'bg-cyan-500/15 text-cyan-700 dark:text-cyan-400 border-cyan-500/30'
                                            : 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30'
                                    )}
                                >
                                    {jobLogsData.source === 'kubernetes'
                                        ? 'Kubernetes Pod'
                                        : jobLogsData.source === 's3_manifest'
                                        ? 'S3 Manifest'
                                        : 'Unavailable'}
                                </span>
                            )}
                            {jobLogsData?.pod_name && (
                                <span className="font-mono text-[11px]">Pod: {jobLogsData.pod_name}</span>
                            )}
                        </div>
                        <div className="flex items-center gap-1.5">
                            <button
                                type="button"
                                onClick={() => jobLogsTarget && loadJobLogs(jobLogsTarget)}
                                disabled={jobLogsLoading}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
                            >
                                <RefreshCw size={12} className={jobLogsLoading ? 'animate-spin' : ''} />
                                Refresh
                            </button>
                            <button
                                type="button"
                                onClick={() => handleCopyText(jobLogsData?.logs || '', 'Job logs')}
                                disabled={!jobLogsData?.logs}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40"
                            >
                                <Copy size={12} />
                                Copy
                            </button>
                        </div>
                    </div>

                    {jobLogsLoading ? (
                        <div className="flex items-center gap-2 py-8 justify-center text-slate-500">
                            <Loader2 size={14} className="animate-spin" />
                            Loading backup job logs...
                        </div>
                    ) : jobLogsError ? (
                        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-rose-600 dark:text-rose-400">
                            {jobLogsError}
                        </div>
                    ) : (
                        <>
                            {jobLogsData?.truncated && (
                                <div className="text-[11px] text-amber-600 dark:text-amber-400">
                                    Output truncated to the most recent 250 KB.
                                </div>
                            )}
                            <pre
                                id="doris-backup-logs-pane"
                                className="max-h-96 min-h-[12rem] overflow-auto rounded-lg border border-slate-800 bg-slate-950 text-slate-100 p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words"
                            >
                                {jobLogsData?.logs || 'No logs available for this backup job.'}
                            </pre>
                        </>
                    )}
                </div>
            </Modal>

            <Modal
                isOpen={Boolean(deleteTarget)}
                onClose={() => !isDeleting && setDeleteTarget(null)}
                title="Delete Backup Snapshot"
            >
                <div className="space-y-4 text-xs">
                    <p>
                        Permanently delete snapshot <code className="font-mono font-semibold">{deleteTarget?.backup_id}</code> and its S3 data objects? This action cannot be undone.
                    </p>
                    <div className="flex justify-end gap-2">
                        <button
                            type="button"
                            onClick={() => setDeleteTarget(null)}
                            disabled={isDeleting}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700"
                        >
                            Cancel
                        </button>
                        <button
                            id="doris-delete-backup-confirm"
                            type="button"
                            onClick={handleConfirmDelete}
                            disabled={isDeleting}
                            className="px-4 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white font-semibold"
                        >
                            {isDeleting ? 'Deleting...' : 'Delete Snapshot'}
                        </button>
                    </div>
                </div>
            </Modal>

            <Modal
                isOpen={Boolean(restoreTarget)}
                onClose={() => !isRestoring && setRestoreTarget(null)}
                title={`Restore Snapshot: ${restoreTarget?.backup_id || ''}`}
            >
                <form id="doris-restore-backup-form" onSubmit={handleRestoreSubmit} className="space-y-4 text-xs">
                    <div>
                        <div className="font-medium mb-1.5">Restore Target</div>
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                            {[
                                { id: 'same_cluster', label: 'Same Cluster' },
                                { id: 'existing_cluster', label: 'Existing Cluster' },
                                { id: 'new_cluster', label: 'New Cluster' },
                            ].map((opt) => (
                                <label
                                    key={opt.id}
                                    className={cn(
                                        'flex items-center gap-2 p-2.5 rounded-lg border cursor-pointer',
                                        restoreForm.target_mode === opt.id
                                            ? 'border-blue-500 bg-blue-500/10 text-blue-600 dark:text-blue-400 font-semibold'
                                            : 'border-slate-300 dark:border-slate-700'
                                    )}
                                >
                                    <input
                                        type="radio"
                                        name="doris_restore_target_mode"
                                        value={opt.id}
                                        checked={restoreForm.target_mode === opt.id}
                                        onChange={() =>
                                            setRestoreForm((prev) => ({ ...prev, target_mode: opt.id }))
                                        }
                                    />
                                    <span>{opt.label}</span>
                                </label>
                            ))}
                        </div>
                    </div>

                    {restoreForm.target_mode === 'existing_cluster' && (
                        <div>
                            <label htmlFor="doris-restore-target-cluster" className="block font-medium mb-1">
                                Target Active Doris Cluster
                            </label>
                            <select
                                id="doris-restore-target-cluster"
                                value={restoreForm.target_doris_id}
                                onChange={(e) =>
                                    setRestoreForm((prev) => ({ ...prev, target_doris_id: e.target.value }))
                                }
                                required
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                            >
                                {otherClusters.length === 0 ? (
                                    <option value="">No other coupled Doris clusters available</option>
                                ) : (
                                    otherClusters.map((c) => (
                                        <option key={c.id} value={c.id}>
                                            {c.title ? `${c.title} (${c.name})` : c.name}
                                        </option>
                                    ))
                                )}
                            </select>
                        </div>
                    )}

                    {restoreForm.target_mode === 'new_cluster' && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div>
                                <label htmlFor="doris-restore-new-name" className="block font-medium mb-1">
                                    New Cluster Name
                                </label>
                                <input
                                    id="doris-restore-new-name"
                                    type="text"
                                    required
                                    maxLength={32}
                                    value={restoreForm.target_name}
                                    onChange={(e) =>
                                        setRestoreForm((prev) => ({ ...prev, target_name: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                                />
                            </div>
                            <div>
                                <label htmlFor="doris-restore-new-title" className="block font-medium mb-1">
                                    Title
                                </label>
                                <input
                                    id="doris-restore-new-title"
                                    type="text"
                                    value={restoreForm.target_title}
                                    onChange={(e) =>
                                        setRestoreForm((prev) => ({ ...prev, target_title: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                                />
                            </div>
                            <div>
                                <label htmlFor="doris-restore-new-project" className="block font-medium mb-1">
                                    Target Project
                                </label>
                                <select
                                    id="doris-restore-new-project"
                                    value={restoreForm.target_project_id}
                                    onChange={(e) =>
                                        setRestoreForm((prev) => ({ ...prev, target_project_id: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                                >
                                    {projects.map((p) => (
                                        <option key={p.id} value={p.id}>
                                            {p.title || p.name}
                                        </option>
                                    ))}
                                </select>
                            </div>
                            <div className="grid grid-cols-2 gap-2">
                                <div>
                                    <label htmlFor="doris-restore-fe-replicas" className="block font-medium mb-1">
                                        FE Replicas
                                    </label>
                                    <input
                                        id="doris-restore-fe-replicas"
                                        type="number"
                                        min={1}
                                        step={2}
                                        value={restoreForm.fe_replicas}
                                        onChange={(e) =>
                                            setRestoreForm((prev) => ({ ...prev, fe_replicas: e.target.value }))
                                        }
                                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-sm"
                                    />
                                </div>
                                <div>
                                    <label htmlFor="doris-restore-be-replicas" className="block font-medium mb-1">
                                        BE Replicas
                                    </label>
                                    <input
                                        id="doris-restore-be-replicas"
                                        type="number"
                                        min={1}
                                        value={restoreForm.be_replicas}
                                        onChange={(e) =>
                                            setRestoreForm((prev) => ({ ...prev, be_replicas: e.target.value }))
                                        }
                                        className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-sm"
                                    />
                                </div>
                            </div>
                            <div>
                                <label htmlFor="doris-restore-fe-storage" className="block font-medium mb-1">
                                    FE Storage Size
                                </label>
                                <input
                                    id="doris-restore-fe-storage"
                                    type="text"
                                    value={restoreForm.fe_storage_size}
                                    onChange={(e) =>
                                        setRestoreForm((prev) => ({ ...prev, fe_storage_size: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                                />
                            </div>
                            <div>
                                <label htmlFor="doris-restore-be-storage" className="block font-medium mb-1">
                                    BE Storage Size
                                </label>
                                <input
                                    id="doris-restore-be-storage"
                                    type="text"
                                    value={restoreForm.be_storage_size}
                                    onChange={(e) =>
                                        setRestoreForm((prev) => ({ ...prev, be_storage_size: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                                />
                            </div>
                        </div>
                    )}

                    <div>
                        <div className="font-medium mb-1">Databases to Restore</div>
                        <div className="max-h-32 overflow-y-auto border border-slate-200 dark:border-slate-700 rounded-lg p-2 space-y-1">
                            {restoreFinishedDbs.map((db) => (
                                <label key={db.database} className="flex items-center gap-2 cursor-pointer">
                                    <input
                                        type="checkbox"
                                        checked={restoreForm.databases.includes(db.database)}
                                        onChange={() =>
                                            setRestoreForm((prev) => ({
                                                ...prev,
                                                databases: prev.databases.includes(db.database)
                                                    ? prev.databases.filter((d) => d !== db.database)
                                                    : [...prev.databases, db.database],
                                            }))
                                        }
                                    />
                                    <span className="font-mono">{db.database}</span>
                                    <span className="text-slate-500">({db.table_count ?? 0} tables)</span>
                                </label>
                            ))}
                        </div>
                    </div>

                    <div>
                        <label htmlFor="doris-restore-replication-num" className="block font-medium mb-1">
                            Replication Factor Override (Optional)
                        </label>
                        <input
                            id="doris-restore-replication-num"
                            type="number"
                            min={1}
                            placeholder="Auto (min(3, target BE replicas))"
                            value={restoreForm.replication_num}
                            onChange={(e) =>
                                setRestoreForm((prev) => ({ ...prev, replication_num: e.target.value }))
                            }
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"
                        />
                    </div>

                    <div className="border border-slate-200 dark:border-slate-800 rounded-lg p-3 space-y-2">
                        <button
                            type="button"
                            onClick={() => setShowOverrideS3((v) => !v)}
                            className="flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-300"
                        >
                            {showOverrideS3 ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                            Optional: Override S3 Source (DR Replica Bucket)
                        </button>
                        {showOverrideS3 && (
                            <div className="space-y-2 pt-1">
                                <label className="flex items-center gap-2 cursor-pointer">
                                    <input
                                        id="doris-restore-use-override-s3"
                                        type="checkbox"
                                        checked={restoreForm.use_override_s3}
                                        onChange={(e) =>
                                            setRestoreForm((prev) => ({
                                                ...prev,
                                                use_override_s3: e.target.checked,
                                            }))
                                        }
                                    />
                                    <span>Read backup from a separate S3 connection / path</span>
                                </label>
                                {restoreForm.use_override_s3 && (
                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                                        <select
                                            id="doris-restore-override-s3-storage"
                                            value={restoreForm.override_s3_storage_id}
                                            onChange={(e) =>
                                                setRestoreForm((prev) => ({
                                                    ...prev,
                                                    override_s3_storage_id: e.target.value,
                                                }))
                                            }
                                            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-xs"
                                        >
                                            {s3Storages.map((s) => (
                                                <option key={s.id} value={s.id}>
                                                    {s.title || s.name}
                                                </option>
                                            ))}
                                        </select>
                                        <input
                                            id="doris-restore-override-s3-dest"
                                            type="text"
                                            value={restoreForm.override_backup_destination}
                                            onChange={(e) =>
                                                setRestoreForm((prev) => ({
                                                    ...prev,
                                                    override_backup_destination: e.target.value,
                                                }))
                                            }
                                            placeholder="s3://dr-bucket/doris/backups"
                                            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-xs font-mono"
                                        />
                                    </div>
                                )}
                            </div>
                        )}
                    </div>

                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setRestoreTarget(null)}
                            disabled={isRestoring}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700"
                        >
                            Cancel
                        </button>
                        <button
                            id="doris-restore-submit-btn"
                            type="submit"
                            disabled={
                                isRestoring ||
                                restoreForm.databases.length === 0 ||
                                (restoreForm.target_mode === 'existing_cluster' &&
                                    !restoreForm.target_doris_id)
                            }
                            className="px-4 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold"
                        >
                            {isRestoring ? 'Starting Restore...' : 'Start Restore'}
                        </button>
                    </div>
                </form>
            </Modal>
        </div>
    );
};

export default BackupsTab;
