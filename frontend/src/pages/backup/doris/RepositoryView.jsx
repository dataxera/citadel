// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    Archive,
    CalendarClock,
    Download,
    FileCode2,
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
import { useVisibilityPolling } from '../../../hooks/useStatePolling';
import { cn } from '../../../utils/cn';
import DdlMetadataTab from './DdlMetadataTab';
import ExportsTab from './ExportsTab';
import TargetScopePicker from './components/TargetScopePicker';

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

const DorisBackupRepositoryView = ({ repoId, darkMode = true }) => {
    const { showSuccess, showError } = useNotification();

    const [activeTab, setActiveTab] = useState('backups');
    const [repo, setRepo] = useState(null);
    const [backups, setBackups] = useState([]);
    const [schedules, setSchedules] = useState([]);
    const [dorisClusters, setDorisClusters] = useState([]);
    const [syncing, setSyncing] = useState(false);

    const [triggerOpen, setTriggerOpen] = useState(false);
    const [triggerForm, setTriggerForm] = useState({
        platform_id: '',
        backup_id: '',
        databases: '',
        table_scope: { mode: 'all', entries: [] },
    });

    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [scheduleForm, setScheduleForm] = useState({
        name: '',
        platform_id: '',
        schedule: '0 2 * * *',
        databases: '',
        table_scope: { mode: 'all', entries: [] },
        retention_count: 7,
        enabled: true,
    });

    const [logsModal, setLogsModal] = useState({ open: false, text: '', title: '' });
    const [restoreRecord, setRestoreRecord] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_doris_id: '',
        databases: '',
        replication_num: '',
        reserve_replica: false,
        scope_mode: 'include',
        table_aliases: '',
    });

    const basePath = `/backup/doris/${repoId}`;

    const loadAll = useCallback(async () => {
        try {
            const [rResp, bResp, sResp, cResp] = await Promise.all([
                api.get(basePath),
                api.get(`${basePath}/_backups`),
                api.get(`${basePath}/_schedules`),
                api.get('/platform/doris'),
            ]);
            setRepo(rResp.data?.data || null);
            setBackups(bResp.data?.data || []);
            setSchedules(sResp.data?.data || []);
            setDorisClusters(cResp.data?.data || []);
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
            const dbs = triggerForm.databases
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean);
            await api.post(`${basePath}/_backups`, {
                platform_id: Number(triggerForm.platform_id),
                backup_id: triggerForm.backup_id || null,
                databases: dbs.length > 0 ? dbs : null,
                table_scope:
                    triggerForm.table_scope?.mode !== 'all'
                        ? triggerForm.table_scope
                        : null,
            });
            showSuccess('Manual Doris backup job launched');
            setTriggerOpen(false);
            setTriggerForm({
                platform_id: '',
                backup_id: '',
                databases: '',
                table_scope: { mode: 'all', entries: [] },
            });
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
                databases: scheduleForm.databases || null,
                table_scope:
                    scheduleForm.table_scope?.mode !== 'all'
                        ? scheduleForm.table_scope
                        : null,
                retention_count: Number(scheduleForm.retention_count) || 7,
                enabled: scheduleForm.enabled,
            });
            showSuccess('Doris backup schedule created');
            setScheduleOpen(false);
            setScheduleForm({
                name: '',
                platform_id: '',
                schedule: '0 2 * * *',
                databases: '',
                table_scope: { mode: 'all', entries: [] },
                retention_count: 7,
                enabled: true,
            });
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

    const handleViewLogs = async (rec) => {
        try {
            const resp = await api.get(`${basePath}/_backups/${rec.id}/logs`);
            setLogsModal({
                open: true,
                title: `Logs: ${rec.backup_identifier}`,
                text: resp.data?.data?.logs || 'No logs available.',
            });
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to fetch logs');
        }
    };

    const handleDeleteBackup = async (recordId) => {
        try {
            await api.delete(`${basePath}/_backups/${recordId}`);
            showSuccess('Backup snapshot deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete backup');
        }
    };

    const handleRestore = async (e) => {
        e.preventDefault();
        if (!restoreRecord) return;
        try {
            const dbs = restoreForm.databases
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean);
            const tableEntries = (restoreForm.table_aliases || '')
                .split('\n')
                .map((line) => line.trim())
                .filter(Boolean)
                .map((line) => {
                    const [left, alias] = line.split(/\s+as\s+/i).map((s) => s.trim());
                    const [db, tblPart] = left.split('.');
                    const [table, partsRaw] = (tblPart || '').split(':');
                    const partitions = (partsRaw || '')
                        .split(',')
                        .map((p) => p.trim())
                        .filter(Boolean);
                    return {
                        database: db,
                        table,
                        partitions,
                        ...(alias ? { alias } : {}),
                    };
                })
                .filter((e) => e.database && e.table);
            await api.post(`${basePath}/_restore`, {
                record_id: restoreRecord.id,
                target_doris_id: Number(restoreForm.target_doris_id),
                databases: dbs.length > 0 ? dbs : null,
                replication_num:
                    !restoreForm.reserve_replica && restoreForm.replication_num
                        ? Number(restoreForm.replication_num)
                        : null,
                reserve_replica: restoreForm.reserve_replica,
                scope_mode: restoreForm.scope_mode,
                table_entries: tableEntries.length > 0 ? tableEntries : null,
            });
            showSuccess('Doris restore workflow started');
            setRestoreRecord(null);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to start restore');
        }
    };

    return (
        <div className="space-y-6 doris-backup-repo-view">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                        {repo?.title || repo?.name || 'Doris Backup Repository'}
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
                    { id: 'backups', label: 'Snapshots', icon: Archive },
                    { id: 'schedules', label: 'Schedules', icon: CalendarClock },
                    { id: 'ddl', label: 'DDL & Metadata', icon: FileCode2 },
                    { id: 'exports', label: 'Data Exports', icon: Download },
                    { id: 'settings', label: 'Settings', icon: Settings },
                ].map((tab) => {
                    const Icon = tab.icon;
                    return (
                        <button
                            key={tab.id}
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
                    <div className="flex flex-wrap justify-between items-center gap-2">
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            Native Apache Doris SQL snapshots at database, table, or partition granularity.
                        </p>
                        <div className="flex items-center gap-2">
                            <button
                                type="button"
                                onClick={handleSync}
                                disabled={syncing}
                                className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                            >
                                <RefreshCw size={13} className={syncing ? 'animate-spin' : ''} />
                                Refresh
                            </button>
                            <button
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
                        id="doris-snapshots-table"
                        title="Snapshots"
                        icon={<Archive size={16} />}
                        iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                        showCount
                        paginated
                        rows={backups}
                        emptyMessage="No backups recorded yet. Trigger a manual backup or click Refresh."
                        columns={[
                            {
                                key: 'backup_identifier',
                                label: 'Backup ID',
                                mono: true,
                                nowrap: true,
                                className: 'text-slate-900 dark:text-white',
                            },
                            { key: 'source_cluster_name', label: 'Source Cluster', nowrap: true },
                            {
                                key: 'databases',
                                label: 'Databases',
                                render: (rec) =>
                                    (rec.databases || []).map((d) => d.database).filter(Boolean).join(', ') || 'All',
                            },
                            {
                                key: 'trigger_type',
                                label: 'Trigger',
                                nowrap: true,
                                className: 'capitalize',
                            },
                            {
                                key: 'status',
                                label: 'Status',
                                nowrap: true,
                                render: (rec) => (
                                    <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize', STATUS_BADGE[rec.status] || STATUS_BADGE.pending)}>
                                        {rec.status}
                                    </span>
                                ),
                            },
                            {
                                key: 'started_at',
                                label: 'Started',
                                nowrap: true,
                                render: (rec) => formatDateTime(rec.started_at),
                            },
                            {
                                key: 'actions',
                                label: 'Actions',
                                align: 'right',
                                render: (rec) => (
                                    <div className="inline-flex items-center gap-1.5">
                                        <button
                                            type="button"
                                            onClick={() => handleViewLogs(rec)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-slate-600 dark:text-slate-300 hover:bg-slate-500/10"
                                        >
                                            <Terminal size={13} /> Logs
                                        </button>
                                        <button
                                            type="button"
                                            onClick={() => {
                                                setRestoreRecord(rec);
                                                setRestoreForm({
                                                    target_doris_id: rec.source_platform_id || '',
                                                    databases: '',
                                                    replication_num: '',
                                                    reserve_replica: false,
                                                    scope_mode: 'include',
                                                    table_aliases: '',
                                                });
                                            }}
                                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20"
                                        >
                                            <RotateCcw size={13} /> Restore
                                        </button>
                                        <button
                                            type="button"
                                            onClick={() => handleDeleteBackup(rec.id)}
                                            className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-rose-500 hover:bg-rose-500/10"
                                        >
                                            <Trash2 size={13} />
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
                            type="button"
                            onClick={() => setScheduleOpen(true)}
                            className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white"
                        >
                            <Plus size={13} /> New Schedule
                        </button>
                    </div>
                    <DataTable
                        id="doris-schedules-table"
                        title="Schedules"
                        icon={<CalendarClock size={16} />}
                        iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                        showCount
                        paginated
                        rows={schedules}
                        emptyMessage="No schedules configured yet."
                        columns={[
                            { key: 'name', label: 'Name', nowrap: true, className: 'font-medium text-slate-900 dark:text-white' },
                            { key: 'cluster_name', label: 'Cluster', nowrap: true, render: (s) => s.cluster_name || '—' },
                            { key: 'schedule', label: 'Cron', mono: true, nowrap: true },
                            { key: 'databases', label: 'Databases', render: (s) => s.databases || 'All' },
                            { key: 'retention_count', label: 'Keep', nowrap: true },
                            {
                                key: 'actions',
                                label: 'Actions',
                                align: 'right',
                                render: (s) => (
                                    <button
                                        type="button"
                                        onClick={() => handleDeleteSchedule(s.id)}
                                        className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs text-rose-500 hover:bg-rose-500/10"
                                    >
                                        <Trash2 size={13} /> Delete
                                    </button>
                                ),
                            },
                        ]}
                    />
                </div>
            )}

            {activeTab === 'ddl' && (
                <DdlMetadataTab
                    repoId={repoId}
                    dorisClusters={dorisClusters}
                    darkMode={darkMode}
                />
            )}

            {activeTab === 'exports' && (
                <ExportsTab
                    repoId={repoId}
                    dorisClusters={dorisClusters}
                    darkMode={darkMode}
                />
            )}

            {activeTab === 'settings' && (
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a] p-5">
                    <DynamicForm
                        entityPath="/backup/doris"
                        entityId={repoId}
                        mode="edit"
                        onSuccess={() => {
                            showSuccess('Repository updated');
                            loadAll();
                        }}
                    />
                </div>
            )}

            <Modal isOpen={triggerOpen} onClose={() => setTriggerOpen(false)} title="Trigger Manual Doris Backup" darkMode={darkMode}>
                <form onSubmit={handleTriggerBackup} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Doris Cluster</label>
                        <select
                            required
                            value={triggerForm.platform_id}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a cluster...</option>
                            {dorisClusters.map((c) => (
                                <option key={c.id} value={c.id}>
                                    {c.title || c.name} ({c.name})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Backup ID (optional)</label>
                        <input
                            type="text"
                            value={triggerForm.backup_id}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, backup_id: e.target.value }))}
                            placeholder="manual-..."
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Databases (optional comma-separated)</label>
                        <input
                            type="text"
                            value={triggerForm.databases}
                            onChange={(e) => setTriggerForm((f) => ({ ...f, databases: e.target.value }))}
                            placeholder="db1, db2"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <TargetScopePicker
                        repoId={repoId}
                        platformId={triggerForm.platform_id}
                        value={triggerForm.table_scope}
                        onChange={(scope) => setTriggerForm((f) => ({ ...f, table_scope: scope }))}
                        allowAll
                    />
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setTriggerOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">
                            Trigger
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={scheduleOpen} onClose={() => setScheduleOpen(false)} title="Create Doris Backup Schedule" darkMode={darkMode}>
                <form onSubmit={handleCreateSchedule} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Schedule Name</label>
                        <input
                            required
                            type="text"
                            value={scheduleForm.name}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, name: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Doris Cluster</label>
                        <select
                            required
                            value={scheduleForm.platform_id}
                            onChange={(e) => setScheduleForm((f) => ({ ...f, platform_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a cluster...</option>
                            {dorisClusters.map((c) => (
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
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block font-medium mb-1">Databases (optional)</label>
                            <input
                                type="text"
                                value={scheduleForm.databases}
                                onChange={(e) => setScheduleForm((f) => ({ ...f, databases: e.target.value }))}
                                placeholder="db1, db2"
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                            />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Retention Count</label>
                            <input
                                type="number"
                                min={1}
                                max={365}
                                value={scheduleForm.retention_count}
                                onChange={(e) => setScheduleForm((f) => ({ ...f, retention_count: e.target.value }))}
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                            />
                        </div>
                    </div>
                    <TargetScopePicker
                        repoId={repoId}
                        platformId={scheduleForm.platform_id}
                        value={scheduleForm.table_scope}
                        onChange={(scope) => setScheduleForm((f) => ({ ...f, table_scope: scope }))}
                        allowAll
                    />
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setScheduleOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">
                            Create Schedule
                        </button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={logsModal.open} onClose={() => setLogsModal({ open: false, text: '', title: '' })} title={logsModal.title} darkMode={darkMode}>
                <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 text-slate-200 p-4 text-[11px] font-mono whitespace-pre-wrap">
                    {logsModal.text}
                </pre>
            </Modal>

            <Modal isOpen={Boolean(restoreRecord)} onClose={() => setRestoreRecord(null)} title="Restore Doris Backup to Cluster" darkMode={darkMode}>
                <form onSubmit={handleRestore} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Target Doris Cluster</label>
                        <select
                            required
                            value={restoreForm.target_doris_id}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, target_doris_id: e.target.value }))}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        >
                            <option value="">Select a cluster...</option>
                            {dorisClusters.map((c) => (
                                <option key={c.id} value={c.id}>
                                    {c.title || c.name} ({c.name})
                                </option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Databases (optional comma-separated)</label>
                        <input
                            type="text"
                            value={restoreForm.databases}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, databases: e.target.value }))}
                            placeholder="All finished databases"
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                        />
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block font-medium mb-1">Replication Num (optional)</label>
                            <input
                                type="number"
                                min={1}
                                disabled={restoreForm.reserve_replica}
                                value={restoreForm.replication_num}
                                onChange={(e) => setRestoreForm((f) => ({ ...f, replication_num: e.target.value }))}
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 disabled:opacity-50"
                            />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Table Scope Mode</label>
                            <select
                                value={restoreForm.scope_mode}
                                onChange={(e) => setRestoreForm((f) => ({ ...f, scope_mode: e.target.value }))}
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2"
                            >
                                <option value="include">Include (ON)</option>
                                <option value="exclude">Exclude</option>
                            </select>
                        </div>
                    </div>
                    <label className="flex items-center gap-2">
                        <input
                            type="checkbox"
                            checked={restoreForm.reserve_replica}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, reserve_replica: e.target.checked }))}
                        />
                        <span>Reserve original replica count (<code className="font-mono">reserve_replica</code>)</span>
                    </label>
                    <div>
                        <label className="block font-medium mb-1">Table / Partition Overrides & Renames (optional, one per line)</label>
                        <textarea
                            rows={3}
                            value={restoreForm.table_aliases}
                            onChange={(e) => setRestoreForm((f) => ({ ...f, table_aliases: e.target.value }))}
                            placeholder={"sales.orders:p202601,p202602 AS orders_restored\nsales.customers"}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono text-[11px]"
                        />
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setRestoreRecord(null)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">
                            Cancel
                        </button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">
                            Start Restore
                        </button>
                    </div>
                </form>
            </Modal>
        </div>
    );
};

export default DorisBackupRepositoryView;
