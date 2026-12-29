// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { CalendarClock, Download, Play, Plus, RefreshCw, RotateCcw, Terminal, Trash2 } from 'lucide-react';
import api from '../../../services/api';
import DataTable from '../../../components/DataTable';
import Modal from '../../../components/Modal';
import { useNotification } from '../../../providers/NotificationProvider';
import { cn } from '../../../utils/cn';
import TargetScopePicker from './components/TargetScopePicker';

const STATUS_BADGE = {
    completed: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
    running: 'bg-blue-500/15 text-blue-600 dark:text-blue-400',
    pending: 'bg-amber-500/15 text-amber-600 dark:text-amber-400',
    failed: 'bg-rose-500/15 text-rose-600 dark:text-rose-400',
};

const ExportsTab = ({ repoId, dorisClusters, darkMode = true }) => {
    const { showSuccess, showError } = useNotification();
    const basePath = `/backup/doris/${repoId}/_exports`;

    const [records, setRecords] = useState([]);
    const [schedules, setSchedules] = useState([]);
    const [syncing, setSyncing] = useState(false);

    const [triggerOpen, setTriggerOpen] = useState(false);
    const [triggerForm, setTriggerForm] = useState({
        platform_id: '',
        backup_id: '',
        parallelism: 1,
        table_scope: { mode: 'include', entries: [] },
    });

    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [scheduleForm, setScheduleForm] = useState({
        name: '',
        platform_id: '',
        schedule: '0 4 * * *',
        parallelism: 1,
        retention_policy: '30d',
        table_scope: { mode: 'include', entries: [] },
    });

    const [logsModal, setLogsModal] = useState({ open: false, title: '', text: '' });
    const [restoreRecord, setRestoreRecord] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_doris_id: '',
        target_database: '',
        truncate_before_load: false,
    });

    const loadAll = useCallback(async () => {
        try {
            const [bResp, sResp] = await Promise.all([
                api.get(`${basePath}/backups`),
                api.get(`${basePath}/schedules`),
            ]);
            setRecords(bResp.data?.data || []);
            setSchedules(sResp.data?.data || []);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to load Parquet exports');
        }
    }, [basePath, showError]);

    useEffect(() => {
        loadAll();
    }, [loadAll]);

    const handleSync = async () => {
        setSyncing(true);
        try {
            const resp = await api.post(`${basePath}/backups/sync`);
            const info = resp.data?.data || {};
            showSuccess(`Synced exports (${info.created || 0} created, ${info.updated || 0} updated)`);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to sync exports');
        } finally {
            setSyncing(false);
        }
    };

    const handleTrigger = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/backups`, {
                platform_id: Number(triggerForm.platform_id),
                backup_id: triggerForm.backup_id || null,
                parallelism: Number(triggerForm.parallelism) || 1,
                table_scope: triggerForm.table_scope.entries.length ? triggerForm.table_scope : null,
            });
            showSuccess('Parquet export job launched');
            setTriggerOpen(false);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to launch export');
        }
    };

    const handleCreateSchedule = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/schedules`, {
                name: scheduleForm.name,
                platform_id: Number(scheduleForm.platform_id),
                schedule: scheduleForm.schedule,
                parallelism: Number(scheduleForm.parallelism) || 1,
                retention_policy: scheduleForm.retention_policy || '30d',
                table_scope: scheduleForm.table_scope.entries.length ? scheduleForm.table_scope : null,
            });
            showSuccess('Export schedule created');
            setScheduleOpen(false);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to create export schedule');
        }
    };

    const handleViewLogs = async (rec) => {
        try {
            const resp = await api.get(`${basePath}/backups/${rec.id}/logs`);
            setLogsModal({
                open: true,
                title: `Logs: ${rec.backup_identifier}`,
                text: resp.data?.data?.logs || 'No logs available.',
            });
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to fetch logs');
        }
    };

    const handleDelete = async (id) => {
        try {
            await api.delete(`${basePath}/backups/${id}`);
            showSuccess('Export deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete export');
        }
    };

    const handleDeleteSchedule = async (id) => {
        try {
            await api.delete(`${basePath}/schedules/${id}`);
            showSuccess('Export schedule deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete export schedule');
        }
    };

    const handleRestore = async (e) => {
        e.preventDefault();
        if (!restoreRecord) return;
        try {
            await api.post(`${basePath}/restore`, {
                record_id: restoreRecord.id,
                target_doris_id: Number(restoreForm.target_doris_id),
                target_database: restoreForm.target_database.trim() || null,
                truncate_before_load: restoreForm.truncate_before_load,
            });
            showSuccess('Parquet S3 TVF restore workflow started');
            setRestoreRecord(null);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to start export restore');
        }
    };

    return (
        <div className="space-y-6">
            <div className="flex flex-wrap justify-between items-center gap-2">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                    Export OLAP tables or partitions to S3 as Parquet using Doris <code className="font-mono">EXPORT TABLE</code>, and reload via S3 TVF.
                </p>
                <div className="flex items-center gap-2">
                    <button type="button" onClick={handleSync} disabled={syncing} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">
                        <RefreshCw size={13} className={syncing ? 'animate-spin' : ''} /> Sync
                    </button>
                    <button type="button" onClick={() => setScheduleOpen(true)} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">
                        <Plus size={13} /> New Schedule
                    </button>
                    <button type="button" onClick={() => setTriggerOpen(true)} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white">
                        <Play size={13} /> Export Parquet
                    </button>
                </div>
            </div>

            <DataTable
                id="doris-exports-table"
                title="Parquet Exports"
                icon={<Download size={16} />}
                iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                showCount
                paginated
                rows={records}
                emptyMessage="No Parquet exports recorded yet."
                columns={[
                    { key: 'backup_identifier', label: 'Export ID', mono: true, nowrap: true, className: 'text-slate-900 dark:text-white' },
                    { key: 'source_cluster_name', label: 'Cluster', nowrap: true },
                    { key: 'file_format', label: 'Format', mono: true, nowrap: true, className: 'uppercase', render: (rec) => rec.file_format || 'parquet' },
                    {
                        key: 'tables',
                        label: 'Tables',
                        mono: true,
                        render: (rec) => (rec.tables || []).map((t) => `${t.database}.${t.table}`).join(', ') || '—',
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
                        key: 'actions',
                        label: 'Actions',
                        align: 'right',
                        render: (rec) => (
                            <div className="inline-flex items-center gap-1.5">
                                <button type="button" onClick={() => handleViewLogs(rec)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs hover:bg-slate-500/10"><Terminal size={13} /> Logs</button>
                                <button type="button" onClick={() => { setRestoreRecord(rec); setRestoreForm({ target_doris_id: rec.source_platform_id || '', target_database: '', truncate_before_load: false }); }} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20"><RotateCcw size={13} /> Restore</button>
                                <button type="button" onClick={() => handleDelete(rec.id)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-rose-500 hover:bg-rose-500/10"><Trash2 size={13} /></button>
                            </div>
                        ),
                    },
                ]}
            />

            {schedules.length > 0 && (
                <DataTable
                    id="doris-export-schedules-table"
                    title="Export Schedules"
                    icon={<CalendarClock size={16} />}
                    iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                    showCount
                    paginated
                    rows={schedules}
                    columns={[
                        { key: 'name', label: 'Name', nowrap: true, className: 'font-medium text-slate-900 dark:text-white' },
                        { key: 'cluster_name', label: 'Cluster', nowrap: true, render: (s) => s.cluster_name || '—' },
                        { key: 'schedule', label: 'Cron', mono: true, nowrap: true },
                        { key: 'parallelism', label: 'Parallelism', nowrap: true },
                        { key: 'retention_policy', label: 'Retention', mono: true, nowrap: true },
                        {
                            key: 'actions',
                            label: 'Actions',
                            align: 'right',
                            render: (s) => (
                                <button type="button" onClick={() => handleDeleteSchedule(s.id)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-rose-500 hover:bg-rose-500/10">
                                    <Trash2 size={13} /> Delete
                                </button>
                            ),
                        },
                    ]}
                />
            )}

            <Modal isOpen={triggerOpen} onClose={() => setTriggerOpen(false)} title="Export Doris Tables to Parquet" darkMode={darkMode}>
                <form onSubmit={handleTrigger} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Doris Cluster</label>
                        <select required value={triggerForm.platform_id} onChange={(e) => setTriggerForm((f) => ({ ...f, platform_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="">Select cluster...</option>
                            {dorisClusters.map((c) => <option key={c.id} value={c.id}>{c.title || c.name} ({c.name})</option>)}
                        </select>
                    </div>
                    <TargetScopePicker
                        repoId={repoId}
                        platformId={triggerForm.platform_id}
                        value={triggerForm.table_scope}
                        onChange={(scope) => setTriggerForm((f) => ({ ...f, table_scope: scope }))}
                        allowAll={false}
                    />
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block font-medium mb-1">Export ID (optional)</label>
                            <input type="text" placeholder="exp-..." value={triggerForm.backup_id} onChange={(e) => setTriggerForm((f) => ({ ...f, backup_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Parallelism (1–32)</label>
                            <input type="number" min={1} max={32} value={triggerForm.parallelism} onChange={(e) => setTriggerForm((f) => ({ ...f, parallelism: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                        </div>
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setTriggerOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">Cancel</button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">Start Export</button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={scheduleOpen} onClose={() => setScheduleOpen(false)} title="Create Parquet Export Schedule" darkMode={darkMode}>
                <form onSubmit={handleCreateSchedule} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Schedule Name</label>
                        <input required type="text" placeholder="Schedule name" value={scheduleForm.name} onChange={(e) => setScheduleForm((f) => ({ ...f, name: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Doris Cluster</label>
                        <select required value={scheduleForm.platform_id} onChange={(e) => setScheduleForm((f) => ({ ...f, platform_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="">Select cluster...</option>
                            {dorisClusters.map((c) => <option key={c.id} value={c.id}>{c.title || c.name} ({c.name})</option>)}
                        </select>
                    </div>
                    <TargetScopePicker
                        repoId={repoId}
                        platformId={scheduleForm.platform_id}
                        value={scheduleForm.table_scope}
                        onChange={(scope) => setScheduleForm((f) => ({ ...f, table_scope: scope }))}
                        allowAll={false}
                    />
                    <div className="grid grid-cols-3 gap-2">
                        <div>
                            <label className="block font-medium mb-1">Cron Expression</label>
                            <input required type="text" value={scheduleForm.schedule} onChange={(e) => setScheduleForm((f) => ({ ...f, schedule: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono" />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Parallelism (1–32)</label>
                            <input type="number" min={1} max={32} value={scheduleForm.parallelism} onChange={(e) => setScheduleForm((f) => ({ ...f, parallelism: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                        </div>
                        <div>
                            <label className="block font-medium mb-1">Retention Policy</label>
                            <input type="text" value={scheduleForm.retention_policy} onChange={(e) => setScheduleForm((f) => ({ ...f, retention_policy: e.target.value }))} placeholder="30d" className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono" />
                        </div>
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setScheduleOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">Cancel</button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">Create</button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={Boolean(restoreRecord)} onClose={() => setRestoreRecord(null)} title="Restore Parquet Export via S3 TVF" darkMode={darkMode}>
                <form onSubmit={handleRestore} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Target Doris Cluster</label>
                        <select required value={restoreForm.target_doris_id} onChange={(e) => setRestoreForm((f) => ({ ...f, target_doris_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="">Target Doris cluster...</option>
                            {dorisClusters.map((c) => <option key={c.id} value={c.id}>{c.title || c.name} ({c.name})</option>)}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Target Database Override (optional)</label>
                        <input type="text" placeholder="Keep original database names" value={restoreForm.target_database} onChange={(e) => setRestoreForm((f) => ({ ...f, target_database: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                    </div>
                    <label className="flex items-center gap-2">
                        <input type="checkbox" checked={restoreForm.truncate_before_load} onChange={(e) => setRestoreForm((f) => ({ ...f, truncate_before_load: e.target.checked }))} />
                        <span>Truncate target tables before loading Parquet files</span>
                    </label>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setRestoreRecord(null)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">Cancel</button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">Start Restore</button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={logsModal.open} onClose={() => setLogsModal({ open: false, title: '', text: '' })} title={logsModal.title} darkMode={darkMode}>
                <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 text-slate-200 p-4 text-xs font-mono whitespace-pre-wrap">{logsModal.text}</pre>
            </Modal>
        </div>
    );
};

export default ExportsTab;
