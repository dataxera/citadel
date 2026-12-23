// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Archive,
    CalendarClock,
    Layers,
    Pause,
    Play,
    Plus,
    RefreshCw,
    RotateCcw,
    Settings,
    Trash2,
} from 'lucide-react';
import api from '../../../services/api';
import DynamicForm from '../../../components/DynamicForm';
import Modal from '../../../components/Modal';
import { useNotification } from '../../../providers/NotificationProvider';
import { useProjects } from '../../../hooks/useResources';
import { useVisibilityPolling } from '../../../hooks/useStatePolling';
import { cn } from '../../../utils/cn';

const STATUS_BADGE = {
    completed: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
    running: 'bg-blue-500/15 text-blue-600 dark:text-blue-400',
    pending: 'bg-amber-500/15 text-amber-600 dark:text-amber-400',
    failed: 'bg-rose-500/15 text-rose-600 dark:text-rose-400',
};

const pad2 = (n) => String(n).padStart(2, '0');

const formatTzOffset = (date) => {
    const offsetMin = -date.getTimezoneOffset();
    if (offsetMin === 0) return 'UTC';
    const sign = offsetMin >= 0 ? '+' : '-';
    const abs = Math.abs(offsetMin);
    return `${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`;
};

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())} ${formatTzOffset(d)}`;
};

const formatRelativeAge = (iso) => {
    if (!iso) return null;
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    const secs = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000));
    if (secs < 60) return { label: `${secs}s ago`, tone: 'fresh' };
    const mins = Math.floor(secs / 60);
    if (mins < 60) return { label: `${mins}m ago`, tone: mins < 30 ? 'fresh' : 'warn' };
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return { label: `${hrs}h ago`, tone: hrs < 2 ? 'warn' : 'stale' };
    const days = Math.floor(hrs / 24);
    return { label: `${days}d ago`, tone: 'stale' };
};

const formatBytes = (bytes) => {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    const val = bytes / Math.pow(1024, idx);
    return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
};

const toDateTimeLocalInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
};

const fromDateTimeLocalToIso = (localVal) => {
    if (!localVal) return null;
    const normalized = String(localVal).trim().replace(' ', 'T');
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(normalized)) {
        return null;
    }
    const d = new Date(normalized);
    return Number.isNaN(d.getTime()) ? null : d.toISOString();
};

const PgSqlBackupRepositoryView = ({ repoId, darkMode = true }) => {
    const navigate = useNavigate();
    const { showSuccess, showError } = useNotification();
    const { projects } = useProjects();

    const [activeTab, setActiveTab] = useState('backups');
    const [repo, setRepo] = useState(null);
    const [backups, setBackups] = useState([]);
    const [backupClusterFilter, setBackupClusterFilter] = useState('');
    const [recoveryWindows, setRecoveryWindows] = useState([]);
    const [walClusters, setWalClusters] = useState([]);
    const [walLoading, setWalLoading] = useState(false);
    const [walClusterFilter, setWalClusterFilter] = useState('');
    const [schedules, setSchedules] = useState([]);
    const [clusters, setClusters] = useState([]);
    const [syncing, setSyncing] = useState(false);

    const [triggerOpen, setTriggerOpen] = useState(false);
    const [triggerForm, setTriggerForm] = useState({ platform_id: '', name: '' });

    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [scheduleForm, setScheduleForm] = useState({
        name: '',
        platform_id: '',
        schedule: '0 2 * * *',
        enabled: true,
    });

    const [restoreRecord, setRestoreRecord] = useState(null);
    const [deleteTarget, setDeleteTarget] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_name: '',
        target_project_id: '',
        target_time: '',
        instances: 3,
        storage_size: '5Gi',
    });

    const basePath = `/backup/pgsql/${repoId}`;

    const loadAll = useCallback(async () => {
        try {
            const [rResp, bResp, sResp, cResp] = await Promise.all([
                api.get(basePath),
                api.get(`${basePath}/_backups`),
                api.get(`${basePath}/_schedules`),
                api.get(`${basePath}/_clusters`),
            ]);
            setRepo(rResp.data?.data || null);
            setBackups(bResp.data?.data || []);
            setSchedules(sResp.data?.data || []);
            setClusters(cResp.data?.data || []);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to load repository details');
        }
    }, [basePath, showError]);

    useEffect(() => {
        loadAll();
    }, [loadAll]);

    const pollBackups = useCallback(async () => {
        try {
            const resp = await api.get(`${basePath}/_backups`);
            setBackups(resp.data?.data || []);
        } catch {
            // Silently ignore transient polling errors
        }
    }, [basePath]);

    useVisibilityPolling(pollBackups, activeTab === 'backups', 5000);

    const loadWalBackups = useCallback(async (clusterFilter = walClusterFilter) => {
        setWalLoading(true);
        try {
            const params = clusterFilter ? { source_cluster: clusterFilter } : {};
            const resp = await api.get(`${basePath}/_wal-backups`, { params });
            const info = resp.data?.data || {};
            setRecoveryWindows(info.recovery_windows || []);
            setWalClusters(info.clusters || []);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to load continuous WAL backups');
        } finally {
            setWalLoading(false);
        }
    }, [basePath, walClusterFilter, showError]);

    useEffect(() => {
        if (activeTab === 'wal') {
            loadWalBackups(walClusterFilter);
        }
    }, [activeTab, walClusterFilter, loadWalBackups]);

    const handleSync = async () => {
        setSyncing(true);
        try {
            const resp = await api.post(`${basePath}/_backups/sync`);
            const info = resp.data?.data || {};
            showSuccess(`Synced backups (${info.created || 0} created, ${info.updated || 0} updated)`);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to sync backups');
        } finally {
            setSyncing(false);
        }
    };

    const handleTriggerBackup = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/_backups`, {
                platform_id: Number(triggerForm.platform_id),
                name: triggerForm.name || null,
            });
            showSuccess('Manual PostgreSQL backup triggered');
            setTriggerOpen(false);
            setTriggerForm({ platform_id: '', name: '' });
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to trigger backup');
        }
    };

    const handleCreateSchedule = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/_schedules`, {
                name: scheduleForm.name,
                platform_id: Number(scheduleForm.platform_id),
                schedule: scheduleForm.schedule,
                enabled: scheduleForm.enabled,
            });
            showSuccess('Backup schedule created');
            setScheduleOpen(false);
            setScheduleForm({ name: '', platform_id: '', schedule: '0 2 * * *', enabled: true });
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to create schedule');
        }
    };

    const handleDeleteSchedule = async (scheduleId) => {
        try {
            await api.delete(`${basePath}/_schedules/${scheduleId}`);
            showSuccess('Backup schedule deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete schedule');
        }
    };

    const handleDeleteBackup = async () => {
        if (!deleteTarget) return;
        try {
            await api.delete(`${basePath}/_backups/${deleteTarget.id}`);
            showSuccess('Backup record deleted');
            setDeleteTarget(null);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete backup');
        }
    };

    const handleToggleSchedule = async (sched) => {
        try {
            await api.put(`${basePath}/_schedules/${sched.id}`, {
                enabled: !sched.enabled,
            });
            showSuccess(sched.enabled ? 'Schedule paused' : 'Schedule resumed');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to update schedule');
        }
    };

    const handleRestore = async (e) => {
        e.preventDefault();
        if (!restoreRecord) return;
        try {
            const payload = {
                target_name: restoreForm.target_name,
                target_project_id: Number(restoreForm.target_project_id),
                target_time: fromDateTimeLocalToIso(restoreForm.target_time),
                instances: Number(restoreForm.instances) || 3,
                storage_size: restoreForm.storage_size || '5Gi',
                deploy: true,
            };
            if (restoreRecord.id) {
                payload.record_id = restoreRecord.id;
            } else {
                payload.source_cluster_name = restoreRecord.source_cluster_name;
                if (restoreRecord.cluster_s3_key) {
                    payload.cluster_s3_key = restoreRecord.cluster_s3_key;
                }
            }
            const resp = await api.post(`${basePath}/_restore`, payload);
            showSuccess('Restored PostgreSQL cluster created');
            setRestoreRecord(null);
            const newId = resp.data?.data?.id;
            if (newId) {
                navigate(`/platform/pgsql/${newId}`);
            }
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to restore backup');
        }
    };

    const linkedPrimaryClusters = clusters.filter((c) => !c.is_replica);
    const backupSourceClusters = Array.from(
        new Set([
            ...clusters.map((c) => c.name).filter(Boolean),
            ...backups.map((b) => b.source_cluster_name).filter(Boolean),
        ])
    ).sort();
    const filteredBackups = backupClusterFilter
        ? backups.filter((b) => b.source_cluster_name === backupClusterFilter)
        : backups;
    const allWalClusters = Array.from(
        new Set([
            ...walClusters,
            ...clusters.map((c) => c.name).filter(Boolean),
        ])
    ).sort();

    return (
        <div className="space-y-6 pgsql-backup-repo-view">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                        {repo?.title || repo?.name || 'PostgreSQL Backup Repository'}
                    </h1>
                    {repo && (
                        <p className="text-xs font-mono text-slate-500 dark:text-slate-400 mt-1">
                            {repo.backup_destination}
                        </p>
                    )}
                </div>
                <div className="flex items-center gap-2">
                    <button
                        type="button"
                        onClick={handleSync}
                        disabled={syncing}
                        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                    >
                        <RefreshCw size={14} className={syncing ? 'animate-spin' : ''} />
                        Refresh
                    </button>
                    <button
                        type="button"
                        onClick={() => setTriggerOpen(true)}
                        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-blue-600 hover:bg-blue-700 text-white"
                    >
                        <Play size={14} />
                        Trigger Backup
                    </button>
                </div>
            </div>

            <div className="flex items-center gap-2 border-b border-slate-200 dark:border-slate-800">
                {[
                    { id: 'backups', label: 'Backups', icon: Archive },
                    { id: 'wal', label: 'WAL Backups', icon: Layers },
                    { id: 'schedules', label: 'Schedules', icon: CalendarClock },
                    { id: 'settings', label: 'Settings', icon: Settings },
                ].map((tab) => {
                    const Icon = tab.icon;
                    return (
                        <button
                            key={tab.id}
                            type="button"
                            onClick={() => setActiveTab(tab.id)}
                            className={cn(
                                'inline-flex items-center gap-1.5 px-4 py-2.5 text-xs font-semibold border-b-2 transition-colors',
                                activeTab === tab.id
                                    ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'
                            )}
                        >
                            <Icon size={14} />
                            {tab.label}
                        </button>
                    );
                })}
            </div>

            {activeTab === 'backups' && (
                <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2 text-xs">
                            <label htmlFor="pgsql-backup-cluster-filter" className="font-medium text-slate-600 dark:text-slate-300">
                                Source Cluster
                            </label>
                            <select
                                id="pgsql-backup-cluster-filter"
                                value={backupClusterFilter}
                                onChange={(e) => setBackupClusterFilter(e.target.value)}
                                className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs"
                            >
                                <option value="">All clusters</option>
                                {backupSourceClusters.map((name) => (
                                    <option key={name} value={name}>
                                        {name}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <span className="text-xs text-slate-500 dark:text-slate-400">
                            {filteredBackups.length} backup{filteredBackups.length === 1 ? '' : 's'}
                        </span>
                    </div>
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a]">
                    <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 dark:bg-slate-900/50 text-slate-500 dark:text-slate-400">
                            <tr>
                                <th className="px-4 py-3 font-semibold">Source Cluster</th>
                                <th className="px-4 py-3 font-semibold">Backup</th>
                                <th className="px-4 py-3 font-semibold">Project</th>
                                <th className="px-4 py-3 font-semibold">Trigger</th>
                                <th className="px-4 py-3 font-semibold">Status</th>
                                <th className="px-4 py-3 font-semibold">Started</th>
                                <th className="px-4 py-3 font-semibold">Completed</th>
                                <th className="px-4 py-3 font-semibold text-right">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                            {filteredBackups.length === 0 ? (
                                <tr>
                                    <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                                        {backupClusterFilter
                                            ? `No backups recorded for cluster "${backupClusterFilter}".`
                                            : 'No backups recorded yet. Trigger a manual backup or click Refresh.'}
                                    </td>
                                </tr>
                            ) : (
                                filteredBackups.map((rec) => {
                                    const canRestore = rec.status === 'completed';
                                    return (
                                    <tr key={rec.id} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                        <td className="px-4 py-3 font-medium text-slate-900 dark:text-white">{rec.source_cluster_name}</td>
                                        <td className="px-4 py-3 font-mono text-slate-700 dark:text-slate-300">
                                            {rec.backup_identifier}
                                        </td>
                                        <td className="px-4 py-3">{rec.source_project_name || '—'}</td>
                                        <td className="px-4 py-3 capitalize">{rec.trigger_type}</td>
                                        <td className="px-4 py-3">
                                            <span
                                                title={rec.error_message || undefined}
                                                className={cn('px-2 py-0.5 rounded-full text-[11px] font-semibold capitalize', STATUS_BADGE[rec.status] || STATUS_BADGE.pending)}
                                            >
                                                {rec.status}
                                            </span>
                                            {rec.error_message && (
                                                <p className="text-[11px] text-rose-500 mt-1 max-w-xs truncate" title={rec.error_message}>
                                                    {rec.error_message}
                                                </p>
                                            )}
                                        </td>
                                        <td className="px-4 py-3 whitespace-nowrap">{formatDateTime(rec.started_at)}</td>
                                        <td className="px-4 py-3 whitespace-nowrap">{formatDateTime(rec.completed_at)}</td>
                                        <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                                            <button
                                                type="button"
                                                disabled={!canRestore}
                                                title={!canRestore ? `Cannot restore backup with status "${rec.status}"` : 'Restore this backup to a new cluster'}
                                                onClick={() => {
                                                    setRestoreRecord(rec);
                                                    setRestoreForm({
                                                        target_name: `${rec.source_cluster_name}-restored`,
                                                        target_project_id: projects?.[0]?.id || '',
                                                        target_time: '',
                                                        instances: 3,
                                                        storage_size: '5Gi',
                                                    });
                                                }}
                                                className={cn(
                                                    'inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium',
                                                    canRestore
                                                        ? 'bg-blue-500/10 text-blue-600 dark:text-blue-400 hover:bg-blue-500/20'
                                                        : 'bg-slate-500/10 text-slate-400 cursor-not-allowed'
                                                )}
                                            >
                                                <RotateCcw size={12} /> Restore
                                            </button>
                                            <button
                                                type="button"
                                                onClick={() => setDeleteTarget(rec)}
                                                title="Delete backup record"
                                                className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-rose-500 hover:bg-rose-500/10"
                                            >
                                                <Trash2 size={12} />
                                            </button>
                                        </td>
                                    </tr>
                                    );
                                })
                            )}
                        </tbody>
                    </table>
                    </div>
                </div>
            )}

            {activeTab === 'wal' && (
                <div className="space-y-4 pgsql-wal-backups-tab">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2 text-xs">
                            <label htmlFor="pgsql-wal-cluster-filter" className="font-medium text-slate-600 dark:text-slate-300">
                                Source Cluster
                            </label>
                            <select
                                id="pgsql-wal-cluster-filter"
                                value={walClusterFilter}
                                onChange={(e) => setWalClusterFilter(e.target.value)}
                                className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs"
                            >
                                <option value="">All clusters</option>
                                {allWalClusters.map((name) => (
                                    <option key={name} value={name}>
                                        {name}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <button
                            type="button"
                            onClick={() => loadWalBackups(walClusterFilter)}
                            disabled={walLoading}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                            <RefreshCw size={13} className={walLoading ? 'animate-spin' : ''} />
                            Refresh
                        </button>
                    </div>

                    <div className="space-y-2">
                        <div>
                            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                                Recovery Windows
                            </h3>
                            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                                Continuous WAL archiving windows for point-in-time recovery.
                            </p>
                        </div>
                        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a]">
                            <table className="w-full text-left text-xs">
                                <thead className="bg-slate-50 dark:bg-slate-900/50 text-slate-500 dark:text-slate-400">
                                    <tr>
                                        <th className="px-4 py-3 font-semibold">Source Cluster</th>
                                        <th className="px-4 py-3 font-semibold">Earliest Recoverability</th>
                                        <th className="px-4 py-3 font-semibold">Latest Archived WAL</th>
                                        <th className="px-4 py-3 font-semibold">WAL Segments</th>
                                        <th className="px-4 py-3 font-semibold">Total Size</th>
                                        <th className="px-4 py-3 font-semibold text-right">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                                    {walLoading && recoveryWindows.length === 0 ? (
                                        <tr>
                                            <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                                                Scanning recovery windows from S3...
                                            </td>
                                        </tr>
                                    ) : recoveryWindows.length === 0 ? (
                                        <tr>
                                            <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                                                {walClusterFilter
                                                    ? `No recovery window found for cluster "${walClusterFilter}".`
                                                    : 'No PostgreSQL clusters with archived backups or WAL segments yet.'}
                                            </td>
                                        </tr>
                                    ) : (
                                        recoveryWindows.map((win) => {
                                            const walAge = formatRelativeAge(win.latest_wal_at);
                                            const ageBadgeClass = walAge?.tone === 'fresh'
                                                ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                                                : walAge?.tone === 'warn'
                                                    ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                                                    : 'bg-rose-500/15 text-rose-600 dark:text-rose-400';
                                            return (
                                            <tr key={win.cluster_s3_key || win.source_cluster_name} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                                <td className="px-4 py-3 font-medium text-slate-900 dark:text-white">
                                                    {win.source_cluster_name}
                                                </td>
                                                <td className="px-4 py-3 whitespace-nowrap">
                                                    {win.earliest_backup_at
                                                        ? formatDateTime(win.earliest_backup_at)
                                                        : <span className="text-amber-600 dark:text-amber-400">No base backup</span>}
                                                </td>
                                                <td className="px-4 py-3 whitespace-nowrap">
                                                    <span>{formatDateTime(win.latest_wal_at)}</span>
                                                    {walAge && (
                                                        <span className={cn('ml-2 px-1.5 py-0.5 rounded-full text-[10px] font-semibold', ageBadgeClass)}>
                                                            {walAge.label}
                                                        </span>
                                                    )}
                                                </td>
                                                <td className="px-4 py-3">{win.wal_count}</td>
                                                <td className="px-4 py-3">{formatBytes(win.total_size_bytes)}</td>
                                                <td className="px-4 py-3 text-right">
                                                    <button
                                                        type="button"
                                                        disabled={!win.has_base_backup}
                                                        title={!win.has_base_backup ? 'Requires at least one completed base backup for PITR' : 'Restore cluster to a point in time'}
                                                        onClick={() => {
                                                            setRestoreRecord({
                                                                id: null,
                                                                source_cluster_name: win.source_cluster_name,
                                                                cluster_s3_key: win.cluster_s3_key,
                                                                earliest_backup_at: win.earliest_backup_at,
                                                                latest_wal_at: win.latest_wal_at,
                                                            });
                                                            setRestoreForm({
                                                                target_name: `${win.source_cluster_name}-pitr`,
                                                                target_project_id: projects?.[0]?.id || '',
                                                                target_time: toDateTimeLocalInput(win.latest_wal_at),
                                                                instances: 3,
                                                                storage_size: '5Gi',
                                                            });
                                                        }}
                                                        className={cn(
                                                            'inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium',
                                                            win.has_base_backup
                                                                ? 'bg-blue-500/10 text-blue-600 dark:text-blue-400 hover:bg-blue-500/20'
                                                                : 'bg-slate-500/10 text-slate-400 cursor-not-allowed'
                                                        )}
                                                    >
                                                        <RotateCcw size={12} /> Restore
                                                    </button>
                                                </td>
                                            </tr>
                                            );
                                        })
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            )}

            {activeTab === 'schedules' && (
                <div className="space-y-4">
                    <div className="flex justify-end">
                        <button
                            type="button"
                            onClick={() => setScheduleOpen(true)}
                            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-blue-600 hover:bg-blue-700 text-white"
                        >
                            <Plus size={14} /> New Schedule
                        </button>
                    </div>
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a]">
                        <table className="w-full text-left text-xs">
                            <thead className="bg-slate-50 dark:bg-slate-900/50 text-slate-500 dark:text-slate-400">
                                <tr>
                                    <th className="px-4 py-3 font-semibold">Source Cluster</th>
                                    <th className="px-4 py-3 font-semibold">Name</th>
                                    <th className="px-4 py-3 font-semibold">Cron</th>
                                    <th className="px-4 py-3 font-semibold">Status</th>
                                    <th className="px-4 py-3 font-semibold">Last Run</th>
                                    <th className="px-4 py-3 font-semibold text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                                {schedules.length === 0 ? (
                                    <tr>
                                        <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                                            No schedules configured yet.
                                        </td>
                                    </tr>
                                ) : (
                                    schedules.map((s) => (
                                        <tr key={s.id} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
                                            <td className="px-4 py-3 font-medium text-slate-900 dark:text-white">{s.cluster_name || '—'}</td>
                                            <td className="px-4 py-3">{s.name}</td>
                                            <td className="px-4 py-3 font-mono">{s.schedule}</td>
                                            <td className="px-4 py-3">
                                                <span className={cn(
                                                    'px-2 py-0.5 rounded-full text-[11px] font-semibold',
                                                    s.enabled
                                                        ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                                                        : 'bg-slate-500/15 text-slate-600 dark:text-slate-400'
                                                )}>
                                                    {s.enabled ? 'Active' : 'Paused'}
                                                </span>
                                            </td>
                                            <td className="px-4 py-3 whitespace-nowrap">
                                                {s.last_run_at ? (
                                                    <span>
                                                        {formatDateTime(s.last_run_at)}
                                                        {s.last_status ? ` (${s.last_status})` : ''}
                                                    </span>
                                                ) : '—'}
                                            </td>
                                            <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                                                <button
                                                    type="button"
                                                    onClick={() => handleToggleSchedule(s)}
                                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-slate-500/10 text-slate-700 dark:text-slate-200 hover:bg-slate-500/20"
                                                >
                                                    {s.enabled ? <><Pause size={12} /> Pause</> : <><Play size={12} /> Resume</>}
                                                </button>
                                                <button
                                                    type="button"
                                                    onClick={() => handleDeleteSchedule(s.id)}
                                                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-rose-500 hover:bg-rose-500/10"
                                                >
                                                    <Trash2 size={12} /> Delete
                                                </button>
                                            </td>
                                        </tr>
                                    ))
                                )}
                            </tbody>
                        </table>
                    </div>
                </div>
            )}

            {activeTab === 'settings' && (
                <div className="space-y-6">
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a] p-5">
                        <DynamicForm
                            entityPath="/backup/pgsql"
                            entityId={repoId}
                            mode="edit"
                            onSuccess={() => {
                                showSuccess('Repository updated');
                                loadAll();
                            }}
                        />
                    </div>
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a] p-5">
                        <h3 className="text-sm font-semibold text-slate-900 dark:text-white mb-2">
                            Linked PostgreSQL Clusters ({clusters.length})
                        </h3>
                        {clusters.length === 0 ? (
                            <p className="text-xs text-slate-500">
                                Link a PostgreSQL cluster to this repository in the cluster&apos;s Backup settings.
                            </p>
                        ) : (
                            <ul className="space-y-1.5 text-xs">
                                {clusters.map((c) => (
                                    <li key={c.id} className="flex items-center justify-between">
                                        <button
                                            type="button"
                                            onClick={() => navigate(`/platform/pgsql/${c.id}`)}
                                            className="text-blue-600 dark:text-blue-400 hover:underline font-medium"
                                        >
                                            {c.title || c.name} ({c.project_name || '—'})
                                        </button>
                                        <span className="font-mono text-slate-500">{c.name}</span>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>
                </div>
            )}

            <Modal isOpen={triggerOpen} onClose={() => setTriggerOpen(false)} title="Trigger Manual PostgreSQL Backup" darkMode={darkMode}>
                <form onSubmit={handleTriggerBackup} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Linked PostgreSQL Cluster</label>
                        <select
                            required
                            value={triggerForm.platform_id}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a cluster...</option>
                            {linkedPrimaryClusters.map((c) => (
                                <option key={c.id} value={c.id}>
                                    {c.title || c.name} ({c.name})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Backup Name (optional)</label>
                        <input
                            type="text"
                            value={triggerForm.name}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, name: e.target.value }))}
                            placeholder="backup-manual-..."
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setTriggerOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-blue-600 text-white font-semibold">
                            Trigger
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={scheduleOpen} onClose={() => setScheduleOpen(false)} title="Create Backup Schedule" darkMode={darkMode}>
                <form onSubmit={handleCreateSchedule} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Schedule Name</label>
                        <input
                            required
                            type="text"
                            value={scheduleForm.name}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, name: e.target.value }))}
                            placeholder="daily-backup"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Linked PostgreSQL Cluster</label>
                        <select
                            required
                            value={scheduleForm.platform_id}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a cluster...</option>
                            {linkedPrimaryClusters.map((c) => (
                                <option key={c.id} value={c.id}>
                                    {c.title || c.name} ({c.name})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Cron Expression</label>
                        <input
                            required
                            type="text"
                            value={scheduleForm.schedule}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, schedule: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono"
                        />
                    </div>
                    <label className="inline-flex items-center gap-2">
                        <input
                            type="checkbox"
                            checked={scheduleForm.enabled}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, enabled: e.target.checked }))}
                        />
                        Enabled
                    </label>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setScheduleOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-blue-600 text-white font-semibold">
                            Create Schedule
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={Boolean(restoreRecord)} onClose={() => setRestoreRecord(null)} title="Restore PostgreSQL Backup to New Cluster" darkMode={darkMode}>
                <form onSubmit={handleRestore} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">New Cluster Name</label>
                        <input
                            required
                            type="text"
                            value={restoreForm.target_name}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, target_name: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Target Project</label>
                        <select
                            required
                            value={restoreForm.target_project_id}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, target_project_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a project...</option>
                            {(projects || []).map((p) => (
                                <option key={p.id} value={p.id}>
                                    {p.title || p.name}
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <div className="flex items-center justify-between mb-1">
                            <label htmlFor="pgsql-pitr-target-time" className="font-medium">
                                PITR Target Time ({formatTzOffset(new Date())}, optional)
                            </label>
                            <div className="flex items-center gap-2">
                                {restoreRecord?.latest_wal_at && (
                                    <button
                                        type="button"
                                        onClick={() => setRestoreForm((f) => ({ ...f, target_time: toDateTimeLocalInput(restoreRecord.latest_wal_at) }))}
                                        className="text-[11px] font-medium text-blue-600 dark:text-blue-400 hover:underline"
                                    >
                                        Latest WAL
                                    </button>
                                )}
                                {restoreForm.target_time && (
                                    <button
                                        type="button"
                                        onClick={() => setRestoreForm((f) => ({ ...f, target_time: '' }))}
                                        className="text-[11px] font-medium text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200 hover:underline"
                                    >
                                        Clear
                                    </button>
                                )}
                            </div>
                        </div>
                        <input
                            id="pgsql-pitr-target-time"
                            type="text"
                            placeholder="YYYY-MM-DD HH:MM:SS"
                            pattern="\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
                            title="Use 24-hour format: YYYY-MM-DD HH:MM:SS"
                            value={restoreForm.target_time}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, target_time: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono"
                        />
                        {restoreForm.target_time && (
                            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 font-mono">
                                UTC: {fromDateTimeLocalToIso(restoreForm.target_time) || 'Invalid date/time'}
                            </p>
                        )}
                        {restoreRecord?.earliest_backup_at && (
                            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                                Recoverable window: {formatDateTime(restoreRecord.earliest_backup_at)} → {formatDateTime(restoreRecord.latest_wal_at)}
                            </p>
                        )}
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block font-medium mb-1">Instances</label>
                            <input
                                type="number"
                                min={1}
                                step={2}
                                value={restoreForm.instances}
                                onChange={(e) => setRestoreForm((f) => ({ ...f, instances: e.target.value }))}
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                            />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Storage Size</label>
                            <input
                                type="text"
                                value={restoreForm.storage_size}
                                onChange={(e) => setRestoreForm((f) => ({ ...f, storage_size: e.target.value }))}
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                            />
                        </div>
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setRestoreRecord(null)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-blue-600 text-white font-semibold">
                            Restore Cluster
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal
                isOpen={Boolean(deleteTarget)}
                onClose={() => setDeleteTarget(null)}
                title="Delete Backup Record"
                darkMode={darkMode}
            >
                <div className="space-y-4 text-xs">
                    <p className="text-slate-600 dark:text-slate-300">
                        Are you sure you want to delete backup{' '}
                        <span className="font-mono font-semibold text-slate-900 dark:text-white">
                            {deleteTarget?.backup_identifier}
                        </span>{' '}
                        from cluster{' '}
                        <span className="font-semibold text-slate-900 dark:text-white">
                            {deleteTarget?.source_cluster_name}
                        </span>
                        ? This removes the DB record and attempts to delete the corresponding CNPG Backup CR.
                    </p>
                    <div className="flex justify-end gap-2">
                        <button
                            type="button"
                            onClick={() => setDeleteTarget(null)}
                            className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700"
                        >
                            Cancel
                        </button>
                        <button
                            type="button"
                            onClick={handleDeleteBackup}
                            className="px-3 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold"
                        >
                            Delete
                        </button>
                    </div>
                </div>
            </Modal>
        </div>
    );
};

export default PgSqlBackupRepositoryView;
