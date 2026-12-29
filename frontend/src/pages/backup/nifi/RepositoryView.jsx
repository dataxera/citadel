// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    AlertTriangle,
    Archive,
    CalendarClock,
    History,
    Pause,
    Play,
    Plus,
    RefreshCw,
    RotateCcw,
    Settings,
    Terminal,
    Trash2,
} from 'lucide-react';
import api from '../../../services/api';
import DataTable from '../../../components/DataTable';
import DynamicForm from '../../../components/DynamicForm';
import Modal from '../../../components/Modal';
import { useNotification } from '../../../providers/NotificationProvider';
import { cn } from '../../../utils/cn';

const STATUS_BADGE = {
    completed: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
    running: 'bg-blue-500/15 text-blue-600 dark:text-blue-400',
    in_progress: 'bg-blue-500/15 text-blue-600 dark:text-blue-400',
    pending: 'bg-amber-500/15 text-amber-600 dark:text-amber-400',
    failed: 'bg-rose-500/15 text-rose-600 dark:text-rose-400',
};

const pad2 = (n) => String(n).padStart(2, '0');

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
};

const formatBytes = (bytes) => {
    if (!bytes || bytes <= 0) return '—';
    const units = ['B', 'KB', 'MB', 'GB'];
    const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    const val = bytes / Math.pow(1024, idx);
    return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
};

/**
 * Repository detail view for file-based Apache NiFi flow.json.gz backups, schedules, restore history, and settings.
 */
const NifiBackupRepositoryView = ({ repoId, darkMode = true }) => {
    const { showSuccess, showError } = useNotification();

    const [activeTab, setActiveTab] = useState('backups');
    const [repo, setRepo] = useState(null);
    const [backups, setBackups] = useState([]);
    const [schedules, setSchedules] = useState([]);
    const [restores, setRestores] = useState([]);
    const [nifiClusters, setNifiClusters] = useState([]);
    const [syncing, setSyncing] = useState(false);
    const [submitting, setSubmitting] = useState(false);

    const [triggerOpen, setTriggerOpen] = useState(false);
    const [triggerForm, setTriggerForm] = useState({
        platform_id: '',
        backup_id: '',
        include_state: false,
    });

    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [scheduleForm, setScheduleForm] = useState({
        name: '',
        platform_id: '',
        schedule: '0 2 * * *',
        retention_policy: '',
        include_state: false,
        enabled: true,
    });

    const [restoreRecord, setRestoreRecord] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_nifi_id: '',
        restore_state: false,
        restart_pods: true,
    });

    const [logsModal, setLogsModal] = useState({ open: false, text: '', title: '' });

    const basePath = `/backup/nifi/${repoId}`;

    const loadAll = useCallback(async () => {
        try {
            const [rResp, bResp, sResp, rstResp, cResp] = await Promise.all([
                api.get(basePath),
                api.get(`${basePath}/_backups`),
                api.get(`${basePath}/_schedules`),
                api.get(`${basePath}/_restores`),
                api.get('/platform/nifi'),
            ]);
            setRepo(rResp.data?.data || null);
            setBackups(bResp.data?.data || []);
            setSchedules(sResp.data?.data || []);
            setRestores(rstResp.data?.data || []);
            setNifiClusters(cResp.data?.data || []);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to load NiFi backup repository');
        }
    }, [basePath, showError]);

    useEffect(() => {
        loadAll();
    }, [loadAll]);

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
        setSubmitting(true);
        try {
            await api.post(`${basePath}/_backups`, {
                platform_id: Number(triggerForm.platform_id),
                backup_id: triggerForm.backup_id || null,
                include_state: triggerForm.include_state,
            });
            showSuccess('NiFi flow backup completed');
            setTriggerOpen(false);
            setTriggerForm({ platform_id: '', backup_id: '', include_state: false });
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to create backup');
            await loadAll();
        } finally {
            setSubmitting(false);
        }
    };

    const handleCreateSchedule = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/_schedules`, {
                name: scheduleForm.name,
                platform_id: Number(scheduleForm.platform_id),
                schedule: scheduleForm.schedule,
                retention_policy: scheduleForm.retention_policy || null,
                include_state: scheduleForm.include_state,
                enabled: scheduleForm.enabled,
            });
            showSuccess('NiFi backup schedule created');
            setScheduleOpen(false);
            setScheduleForm({
                name: '',
                platform_id: '',
                schedule: '0 2 * * *',
                retention_policy: '',
                include_state: false,
                enabled: true,
            });
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to create schedule');
        }
    };

    const handleToggleSchedule = async (sched) => {
        try {
            await api.put(`${basePath}/_schedules/${sched.id}`, { enabled: !sched.enabled });
            showSuccess(sched.enabled ? 'Schedule paused' : 'Schedule resumed');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to update schedule');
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

    const handleDeleteBackup = async (recordId) => {
        try {
            await api.delete(`${basePath}/_backups/${recordId}`);
            showSuccess('Backup deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete backup');
        }
    };

    const handleViewBackupLogs = async (rec) => {
        try {
            const resp = await api.get(`${basePath}/_backups/${rec.id}/logs`);
            setLogsModal({
                open: true,
                title: `Backup Logs: ${rec.backup_identifier}`,
                text: resp.data?.data?.logs || 'No logs available.',
            });
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to fetch backup logs');
        }
    };

    const handleViewRestoreLogs = async (run) => {
        try {
            const resp = await api.get(`${basePath}/_restores/${run.id}/logs`);
            setLogsModal({
                open: true,
                title: `Restore Logs: ${run.backup_identifier || run.id}`,
                text: resp.data?.data?.logs || 'No logs available.',
            });
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to fetch restore logs');
        }
    };

    const openRestoreModal = (rec) => {
        setRestoreRecord(rec);
        setRestoreForm({
            target_nifi_id: rec.source_platform_id ? String(rec.source_platform_id) : '',
            restore_state: Boolean(rec.include_state),
            restart_pods: true,
        });
    };

    const handleRestore = async (e) => {
        e.preventDefault();
        if (!restoreRecord) return;
        setSubmitting(true);
        try {
            await api.post(`${basePath}/_restore`, {
                record_id: restoreRecord.id,
                target_nifi_id: Number(restoreForm.target_nifi_id),
                restore_state: restoreForm.restore_state,
                restart_pods: restoreForm.restart_pods,
            });
            showSuccess('Restore completed');
            setRestoreRecord(null);
            setActiveTab('restores');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to restore backup');
            await loadAll();
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="space-y-6 nifi-backup-repo-view" id="nifi-backup-repo-view">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                        {repo?.title || repo?.name || 'NiFi Backup Repository'}
                    </h1>
                    {repo && (
                        <p className="text-xs font-mono text-slate-500 dark:text-slate-400 mt-1">
                            {repo.backup_destination}
                        </p>
                    )}
                </div>
            </div>

            <div className="flex items-center gap-2 border-b border-slate-200 dark:border-slate-800 overflow-x-auto">
                {[
                    { id: 'backups', label: 'Backups', icon: Archive },
                    { id: 'schedules', label: 'Schedules', icon: CalendarClock },
                    { id: 'restores', label: 'Restore History', icon: History },
                    { id: 'settings', label: 'Settings', icon: Settings },
                ].map((tab) => {
                    const Icon = tab.icon;
                    return (
                        <button
                            key={tab.id}
                            id={`nifi-backup-tab-${tab.id}`}
                            type="button"
                            onClick={() => setActiveTab(tab.id)}
                            className={cn(
                                'dxc-service-tab-btn inline-flex min-h-[40px] items-center gap-1.5 px-3.5 py-2 text-sm font-semibold tracking-wide border-b-2 whitespace-nowrap transition-all',
                                activeTab === tab.id
                                    ? 'border-indigo-500 text-indigo-600 dark:text-indigo-400'
                                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'
                            )}
                        >
                            <Icon size={15} />
                            {tab.label}
                        </button>
                    );
                })}
            </div>

            {activeTab === 'backups' && (
                <div className="space-y-4">
                    <div className="flex items-start gap-2.5 rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-3 text-xs text-indigo-800 dark:text-indigo-200">
                        <AlertTriangle size={15} className="shrink-0 mt-0.5" />
                        <span>
                            Backups copy <code className="font-mono">flow.json.gz</code>, <code className="font-mono">nifi.sensitive.props.key</code>, and optional <code className="font-mono">state/</code> directly from the NiFi pod via Kubernetes exec so encrypted sensitive properties are preserved on restore.
                        </span>
                    </div>

                    <div className="flex flex-wrap justify-between items-center gap-2">
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            File-based Apache NiFi flow archives stored in S3.
                        </p>
                        <div className="flex items-center gap-2">
                            <button
                                id="nifi-backup-sync-btn"
                                type="button"
                                onClick={handleSync}
                                disabled={syncing}
                                className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                            >
                                <RefreshCw size={13} className={syncing ? 'animate-spin' : ''} />
                                Refresh
                            </button>
                            <button
                                id="nifi-backup-trigger-btn"
                                type="button"
                                onClick={() => setTriggerOpen(true)}
                                className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white"
                            >
                                <Play size={13} />
                                Trigger Backup
                            </button>
                        </div>
                    </div>

                    <DataTable
                        id="nifi-backups-table"
                        title="Backups"
                        icon={<Archive size={16} />}
                        iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                        showCount
                        paginated
                        rows={backups}
                        emptyMessage="No backups recorded yet. Trigger a manual backup or click Refresh."
                        columns={[
                            { key: 'backup_identifier', label: 'Backup ID', mono: true, nowrap: true },
                            { key: 'source_cluster_name', label: 'Source Cluster', nowrap: true },
                            {
                                key: 'files',
                                label: 'Files',
                                mono: true,
                                render: (rec) => (rec.files || ['flow.json.gz']).join(', '),
                            },
                            {
                                key: 'size_bytes',
                                label: 'Size',
                                nowrap: true,
                                render: (rec) => formatBytes(rec.size_bytes),
                            },
                            { key: 'trigger_type', label: 'Trigger', nowrap: true, className: 'capitalize' },
                            {
                                key: 'status',
                                label: 'Status',
                                nowrap: true,
                                render: (rec) => (
                                    <span className={cn('inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold capitalize', STATUS_BADGE[rec.status] || STATUS_BADGE.pending)}>
                                        {rec.status}
                                    </span>
                                ),
                            },
                            {
                                key: 'completed_at',
                                label: 'Completed',
                                nowrap: true,
                                render: (rec) => formatDateTime(rec.completed_at || rec.started_at),
                            },
                            {
                                key: 'actions',
                                label: 'Actions',
                                align: 'right',
                                nowrap: true,
                                render: (rec) => (
                                    <div className="inline-flex items-center gap-1.5">
                                        <button
                                            type="button"
                                            onClick={() => handleViewBackupLogs(rec)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"
                                        >
                                            <Terminal size={12} /> Logs
                                        </button>
                                        {rec.status === 'completed' && (
                                            <button
                                                type="button"
                                                onClick={() => openRestoreModal(rec)}
                                                className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold text-indigo-600 dark:text-indigo-400 border border-indigo-500/30 hover:bg-indigo-500/10"
                                            >
                                                <RotateCcw size={12} /> Restore
                                            </button>
                                        )}
                                        <button
                                            type="button"
                                            onClick={() => handleDeleteBackup(rec.id)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold text-rose-600 dark:text-rose-400 border border-rose-500/30 hover:bg-rose-500/10"
                                        >
                                            <Trash2 size={12} />
                                        </button>
                                    </div>
                                ),
                            },
                        ]}
                    />
                </div>
            )}

            {activeTab === 'schedules' && (
                <div className="space-y-4">
                    <div className="flex justify-end">
                        <button
                            id="nifi-schedule-new-btn"
                            type="button"
                            onClick={() => setScheduleOpen(true)}
                            className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white"
                        >
                            <Plus size={13} /> New Schedule
                        </button>
                    </div>
                    <DataTable
                        id="nifi-schedules-table"
                        title="Schedules"
                        icon={<CalendarClock size={16} />}
                        iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                        showCount
                        paginated
                        rows={schedules}
                        emptyMessage="No schedules configured yet."
                        columns={[
                            { key: 'name', label: 'Name', nowrap: true },
                            { key: 'cluster_name', label: 'Cluster', nowrap: true },
                            {
                                key: 'include_state',
                                label: 'Files',
                                mono: true,
                                render: (s) => (s.include_state ? 'flow.json.gz, state/' : 'flow.json.gz'),
                            },
                            { key: 'schedule', label: 'Cron', mono: true, nowrap: true },
                            { key: 'retention_policy', label: 'Retention', mono: true, nowrap: true },
                            {
                                key: 'enabled',
                                label: 'State',
                                nowrap: true,
                                render: (s) => (
                                    <span className={cn('inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold', s.enabled ? STATUS_BADGE.completed : STATUS_BADGE.pending)}>
                                        {s.enabled ? 'Active' : 'Paused'}
                                    </span>
                                ),
                            },
                            {
                                key: 'last_run_at',
                                label: 'Last Run',
                                nowrap: true,
                                render: (s) => formatDateTime(s.last_run_at),
                            },
                            {
                                key: 'actions',
                                label: 'Actions',
                                align: 'right',
                                nowrap: true,
                                render: (s) => (
                                    <div className="inline-flex items-center gap-1.5">
                                        <button
                                            type="button"
                                            onClick={() => handleToggleSchedule(s)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"
                                        >
                                            {s.enabled ? <Pause size={12} /> : <Play size={12} />}
                                            {s.enabled ? 'Pause' : 'Resume'}
                                        </button>
                                        <button
                                            type="button"
                                            onClick={() => handleDeleteSchedule(s.id)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold text-rose-600 dark:text-rose-400 border border-rose-500/30 hover:bg-rose-500/10"
                                        >
                                            <Trash2 size={12} />
                                        </button>
                                    </div>
                                ),
                            },
                        ]}
                    />
                </div>
            )}

            {activeTab === 'restores' && (
                <DataTable
                    id="nifi-restores-table"
                    title="Restore History"
                    icon={<History size={16} />}
                    iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                    showCount
                    paginated
                    rows={restores}
                    emptyMessage="No restores have been run from this repository yet."
                    columns={[
                        { key: 'backup_identifier', label: 'Backup ID', mono: true, nowrap: true },
                        { key: 'target_cluster_name', label: 'Target Cluster', nowrap: true },
                        {
                            key: 'status',
                            label: 'Status',
                            nowrap: true,
                            render: (r) => (
                                <span className={cn('inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold capitalize', STATUS_BADGE[r.status] || STATUS_BADGE.pending)}>
                                    {String(r.status || '').replace('_', ' ')}
                                </span>
                            ),
                        },
                        {
                            key: 'started_at',
                            label: 'Started',
                            nowrap: true,
                            render: (r) => formatDateTime(r.started_at),
                        },
                        {
                            key: 'actions',
                            label: 'Actions',
                            align: 'right',
                            nowrap: true,
                            render: (r) => (
                                <button
                                    type="button"
                                    onClick={() => handleViewRestoreLogs(r)}
                                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-semibold border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"
                                >
                                    <Terminal size={12} /> Logs
                                </button>
                            ),
                        },
                    ]}
                />
            )}

            {activeTab === 'settings' && repo && (
                <div className="dxc-card p-6">
                    <DynamicForm
                        entityPath="/backup/nifi"
                        initialData={repo}
                        mode="edit"
                        darkMode={darkMode}
                        onSuccess={async () => {
                            showSuccess('Repository settings updated');
                            await loadAll();
                        }}
                    />
                </div>
            )}

            {/* Trigger Manual Backup Modal */}
            <Modal
                isOpen={triggerOpen}
                onClose={() => setTriggerOpen(false)}
                title="Trigger NiFi Flow Backup"
                darkMode={darkMode}
            >
                <form onSubmit={handleTriggerBackup} className="space-y-4 text-sm">
                    <div>
                        <label className="dxc-label block mb-1">NiFi Cluster</label>
                        <select
                            required
                            value={triggerForm.platform_id}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="dxc-input w-full"
                        >
                            <option value="">Select NiFi cluster...</option>
                            {nifiClusters.map((c) => (
                                <option key={c.id} value={c.id}>{c.title || c.name}</option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="dxc-label block mb-1">Backup ID (optional)</label>
                        <input
                            type="text"
                            value={triggerForm.backup_id}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, backup_id: e.target.value }))}
                            placeholder="manual-..."
                            className="dxc-input w-full font-mono"
                        />
                    </div>
                    <label className="flex items-center gap-2 text-xs cursor-pointer">
                        <input
                            type="checkbox"
                            checked={triggerForm.include_state}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, include_state: e.target.checked }))}
                        />
                        Include local <code className="font-mono">state/</code> directory (in addition to <code className="font-mono">flow.json.gz</code>)
                    </label>
                    <div className="flex justify-end gap-2 pt-2">
                        <button type="button" onClick={() => setTriggerOpen(false)} className="dxc-btn-secondary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            Cancel
                        </button>
                        <button type="submit" disabled={submitting} className="dxc-btn-primary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            {submitting ? 'Backing up...' : 'Start Backup'}
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Create Schedule Modal */}
            <Modal
                isOpen={scheduleOpen}
                onClose={() => setScheduleOpen(false)}
                title="New NiFi Backup Schedule"
                darkMode={darkMode}
            >
                <form onSubmit={handleCreateSchedule} className="space-y-4 text-sm">
                    <div>
                        <label className="dxc-label block mb-1">Schedule Name</label>
                        <input
                            type="text"
                            required
                            value={scheduleForm.name}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, name: e.target.value }))}
                            className="dxc-input w-full"
                        />
                    </div>
                    <div>
                        <label className="dxc-label block mb-1">NiFi Cluster</label>
                        <select
                            required
                            value={scheduleForm.platform_id}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="dxc-input w-full"
                        >
                            <option value="">Select NiFi cluster...</option>
                            {nifiClusters.map((c) => (
                                <option key={c.id} value={c.id}>{c.title || c.name}</option>
                            ))}
                        </select>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="dxc-label block mb-1">Cron Expression</label>
                            <input
                                type="text"
                                required
                                value={scheduleForm.schedule}
                                onChange={(e) => setScheduleForm((f) => ({ ...f, schedule: e.target.value }))}
                                placeholder="0 2 * * *"
                                className="dxc-input w-full font-mono"
                            />
                        </div>
                        <div>
                            <label className="dxc-label block mb-1">Retention Override (optional)</label>
                            <input
                                type="text"
                                value={scheduleForm.retention_policy}
                                onChange={(e) => setScheduleForm((f) => ({ ...f, retention_policy: e.target.value }))}
                                placeholder={repo?.retention_policy || '30d'}
                                className="dxc-input w-full font-mono"
                            />
                        </div>
                    </div>
                    <label className="flex items-center gap-2 text-xs cursor-pointer">
                        <input
                            type="checkbox"
                            checked={scheduleForm.include_state}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, include_state: e.target.checked }))}
                        />
                        Include local <code className="font-mono">state/</code> directory
                    </label>
                    <div className="flex justify-end gap-2 pt-2">
                        <button type="button" onClick={() => setScheduleOpen(false)} className="dxc-btn-secondary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            Cancel
                        </button>
                        <button type="submit" className="dxc-btn-primary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            Create Schedule
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Restore Modal */}
            <Modal
                isOpen={Boolean(restoreRecord)}
                onClose={() => setRestoreRecord(null)}
                title={`Restore Backup: ${restoreRecord?.backup_identifier || ''}`}
                darkMode={darkMode}
            >
                <form onSubmit={handleRestore} className="space-y-4 text-sm">
                    <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
                        This replaces <code className="font-mono">flow.json.gz</code> on the target cluster&apos;s NiFi pod(s), restores the backed-up <code className="font-mono">nifi.sensitive.props.key</code> onto the target cluster config (if captured in the archive), and restarts the pods to reload the flow.
                    </div>
                    <div>
                        <label className="dxc-label block mb-1">Target NiFi Cluster</label>
                        <select
                            required
                            value={restoreForm.target_nifi_id}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, target_nifi_id: e.target.value }))}
                            className="dxc-input w-full"
                        >
                            <option value="">Select target NiFi cluster...</option>
                            {nifiClusters.map((c) => (
                                <option key={c.id} value={c.id}>{c.title || c.name}</option>
                            ))}
                        </select>
                    </div>
                    {restoreRecord?.include_state && (
                        <label className="flex items-center gap-2 text-xs cursor-pointer">
                            <input
                                type="checkbox"
                                checked={restoreForm.restore_state}
                                onChange={(e) => setRestoreForm((f) => ({ ...f, restore_state: e.target.checked }))}
                            />
                            Also restore <code className="font-mono">state/</code> directory
                        </label>
                    )}
                    <label className="flex items-center gap-2 text-xs cursor-pointer">
                        <input
                            type="checkbox"
                            checked={restoreForm.restart_pods}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, restart_pods: e.target.checked }))}
                        />
                        Restart target NiFi pod(s) after restoring files
                    </label>
                    <div className="flex justify-end gap-2 pt-2">
                        <button type="button" onClick={() => setRestoreRecord(null)} className="dxc-btn-secondary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            Cancel
                        </button>
                        <button type="submit" disabled={submitting} className="dxc-btn-primary min-h-[38px] px-4 py-2 rounded-xl text-sm font-semibold">
                            {submitting ? 'Restoring...' : 'Restore Backup'}
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Logs Modal */}
            <Modal
                isOpen={logsModal.open}
                onClose={() => setLogsModal({ open: false, text: '', title: '' })}
                title={logsModal.title}
                darkMode={darkMode}
            >
                <pre className="max-h-96 overflow-auto rounded-xl bg-slate-950 p-4 text-xs font-mono text-slate-200 whitespace-pre-wrap">
                    {logsModal.text}
                </pre>
            </Modal>
        </div>
    );
};

export default NifiBackupRepositoryView;
