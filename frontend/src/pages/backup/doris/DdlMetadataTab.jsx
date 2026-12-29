// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { AlertTriangle, CalendarClock, FileCode, Play, Plus, RefreshCw, RotateCcw, Terminal, Trash2 } from 'lucide-react';
import api from '../../../services/api';
import DataTable from '../../../components/DataTable';
import Modal from '../../../components/Modal';
import { useNotification } from '../../../providers/NotificationProvider';
import { cn } from '../../../utils/cn';

const STATUS_BADGE = {
    completed: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400',
    running: 'bg-blue-500/15 text-blue-600 dark:text-blue-400',
    pending: 'bg-amber-500/15 text-amber-600 dark:text-amber-400',
    failed: 'bg-rose-500/15 text-rose-600 dark:text-rose-400',
};

const OBJECT_LABELS = [
    ['databases', 'Databases'],
    ['tables', 'OLAP Tables'],
    ['views', 'Views'],
    ['materialized_views', 'Async Materialized Views'],
    ['catalogs', 'External Catalogs'],
    ['roles', 'Roles'],
    ['users', 'Users'],
    ['grants', 'Grants'],
];

const PRESETS = {
    full_metadata: { databases: true, tables: true, views: true, materialized_views: true, catalogs: true, roles: true, users: true, grants: true },
    schema_only: { databases: true, tables: true, views: true, materialized_views: true, catalogs: false, roles: false, users: false, grants: false },
};

const DdlMetadataTab = ({ repoId, dorisClusters, darkMode = true }) => {
    const { showSuccess, showError } = useNotification();
    const basePath = `/backup/doris/${repoId}/_ddl`;

    const [records, setRecords] = useState([]);
    const [schedules, setSchedules] = useState([]);
    const [syncing, setSyncing] = useState(false);

    const [triggerOpen, setTriggerOpen] = useState(false);
    const [triggerForm, setTriggerForm] = useState({
        platform_id: '',
        backup_id: '',
        preset: 'full_metadata',
        databases: '',
        include_objects: { ...PRESETS.full_metadata },
    });

    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [scheduleForm, setScheduleForm] = useState({
        name: '',
        platform_id: '',
        schedule: '0 3 * * *',
        preset: 'schema_only',
        databases: '',
        retention_policy: '30d',
        include_objects: { ...PRESETS.schema_only },
    });

    const [sqlModal, setSqlModal] = useState({ open: false, title: '', text: '' });
    const [logsModal, setLogsModal] = useState({ open: false, title: '', text: '' });
    const [restoreRecord, setRestoreRecord] = useState(null);
    const [restoreForm, setRestoreForm] = useState({
        target_doris_id: '',
        conflict_mode: 'skip',
        databases: '',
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
            showError(err?.response?.data?.detail || 'Failed to load DDL & Metadata backups');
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
            showSuccess(`Synced DDL backups (${info.created || 0} created, ${info.updated || 0} updated)`);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to sync DDL backups');
        } finally {
            setSyncing(false);
        }
    };

    const handleTrigger = async (e) => {
        e.preventDefault();
        try {
            const dbs = triggerForm.databases.split(',').map((s) => s.trim()).filter(Boolean);
            await api.post(`${basePath}/backups`, {
                platform_id: Number(triggerForm.platform_id),
                backup_id: triggerForm.backup_id || null,
                preset: triggerForm.preset,
                databases: dbs.length ? dbs : null,
                include_objects: triggerForm.include_objects,
            });
            showSuccess('DDL & Metadata backup job launched');
            setTriggerOpen(false);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to trigger DDL backup');
        }
    };

    const handleCreateSchedule = async (e) => {
        e.preventDefault();
        try {
            await api.post(`${basePath}/schedules`, {
                name: scheduleForm.name,
                platform_id: Number(scheduleForm.platform_id),
                schedule: scheduleForm.schedule,
                preset: scheduleForm.preset,
                databases: scheduleForm.databases || null,
                retention_policy: scheduleForm.retention_policy || '30d',
                include_objects: scheduleForm.include_objects,
            });
            showSuccess('DDL & Metadata schedule created');
            setScheduleOpen(false);
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to create DDL schedule');
        }
    };

    const handleViewSql = async (rec) => {
        try {
            const resp = await api.get(`${basePath}/backups/${rec.id}/sql`);
            setSqlModal({
                open: true,
                title: `SQL Preview: ${rec.backup_identifier}`,
                text: resp.data?.data?.sql || '-- No SQL available.',
            });
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to fetch SQL preview');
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
            showSuccess('DDL backup deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete DDL backup');
        }
    };

    const handleDeleteSchedule = async (id) => {
        try {
            await api.delete(`${basePath}/schedules/${id}`);
            showSuccess('DDL schedule deleted');
            await loadAll();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete DDL schedule');
        }
    };

    const handleRestore = async (e) => {
        e.preventDefault();
        if (!restoreRecord) return;
        try {
            const dbs = restoreForm.databases.split(',').map((s) => s.trim()).filter(Boolean);
            await api.post(`${basePath}/restore`, {
                record_id: restoreRecord.id,
                target_doris_id: Number(restoreForm.target_doris_id),
                conflict_mode: restoreForm.conflict_mode,
                databases: dbs.length ? dbs : null,
            });
            showSuccess('DDL & Metadata restore workflow started');
            setRestoreRecord(null);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to start DDL restore');
        }
    };

    const applyPreset = (setter, preset) => {
        setter((f) => ({
            ...f,
            preset,
            include_objects: PRESETS[preset] ? { ...PRESETS[preset] } : f.include_objects,
        }));
    };

    return (
        <div className="space-y-6">
            <div className="flex flex-wrap justify-between items-center gap-2">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                    Capture catalogs, databases, table/view/MTMV DDL, roles, users, and grants (including Schema-only preset).
                </p>
                <div className="flex items-center gap-2">
                    <button type="button" onClick={handleSync} disabled={syncing} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">
                        <RefreshCw size={13} className={syncing ? 'animate-spin' : ''} /> Sync
                    </button>
                    <button type="button" onClick={() => setScheduleOpen(true)} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">
                        <Plus size={13} /> New Schedule
                    </button>
                    <button type="button" onClick={() => setTriggerOpen(true)} className="inline-flex h-8 items-center gap-1.5 px-3 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white">
                        <Play size={13} /> Run DDL Backup
                    </button>
                </div>
            </div>

            <DataTable
                id="doris-ddl-backups-table"
                title="DDL & Metadata Backups"
                icon={<FileCode size={16} />}
                iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                showCount
                paginated
                rows={records}
                emptyMessage="No DDL & Metadata backups recorded yet."
                columns={[
                    { key: 'backup_identifier', label: 'Backup ID', mono: true, nowrap: true, className: 'text-slate-900 dark:text-white' },
                    { key: 'source_cluster_name', label: 'Cluster', nowrap: true },
                    { key: 'preset', label: 'Preset', nowrap: true, className: 'capitalize', render: (rec) => String(rec.preset || '').replace('_', ' ') },
                    {
                        key: 'object_counts',
                        label: 'Objects',
                        mono: true,
                        render: (rec) =>
                            Object.entries(rec.object_counts || {})
                                .filter(([, v]) => v > 0)
                                .map(([k, v]) => `${k}:${v}`)
                                .join(', ') || '—',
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
                                <button type="button" onClick={() => handleViewSql(rec)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs hover:bg-slate-500/10"><FileCode size={13} /> SQL</button>
                                <button type="button" onClick={() => handleViewLogs(rec)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs hover:bg-slate-500/10"><Terminal size={13} /> Logs</button>
                                <button type="button" onClick={() => { setRestoreRecord(rec); setRestoreForm({ target_doris_id: rec.source_platform_id || '', conflict_mode: 'skip', databases: '' }); }} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20"><RotateCcw size={13} /> Restore</button>
                                <button type="button" onClick={() => handleDelete(rec.id)} className="inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-rose-500 hover:bg-rose-500/10"><Trash2 size={13} /></button>
                            </div>
                        ),
                    },
                ]}
            />

            {schedules.length > 0 && (
                <DataTable
                    id="doris-ddl-schedules-table"
                    title="DDL Schedules"
                    icon={<CalendarClock size={16} />}
                    iconClassName="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                    showCount
                    paginated
                    rows={schedules}
                    columns={[
                        { key: 'name', label: 'Name', nowrap: true, className: 'font-medium text-slate-900 dark:text-white' },
                        { key: 'cluster_name', label: 'Cluster', nowrap: true, render: (s) => s.cluster_name || '—' },
                        { key: 'preset', label: 'Preset', nowrap: true, className: 'capitalize', render: (s) => String(s.preset || '').replace('_', ' ') },
                        { key: 'schedule', label: 'Cron', mono: true, nowrap: true },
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

            <Modal isOpen={triggerOpen} onClose={() => setTriggerOpen(false)} title="Run DDL & Metadata Backup" darkMode={darkMode}>
                <form onSubmit={handleTrigger} className="space-y-4 text-xs">
                    <div>
                        <label className="block font-medium mb-1">Doris Cluster</label>
                        <select required value={triggerForm.platform_id} onChange={(e) => setTriggerForm((f) => ({ ...f, platform_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="">Select cluster...</option>
                            {dorisClusters.map((c) => <option key={c.id} value={c.id}>{c.title || c.name} ({c.name})</option>)}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Preset</label>
                        <select value={triggerForm.preset} onChange={(e) => applyPreset(setTriggerForm, e.target.value)} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="full_metadata">Full Metadata (Schema + Catalogs + Users/Roles/Grants)</option>
                            <option value="schema_only">Schema Only (Databases, Tables, Views, MTMVs)</option>
                            <option value="custom">Custom</option>
                        </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                        {OBJECT_LABELS.map(([key, label]) => (
                            <label key={key} className="flex items-center gap-2">
                                <input
                                    type="checkbox"
                                    checked={Boolean(triggerForm.include_objects[key])}
                                    onChange={(e) => setTriggerForm((f) => ({ ...f, preset: 'custom', include_objects: { ...f.include_objects, [key]: e.target.checked } }))}
                                />
                                <span>{label}</span>
                            </label>
                        ))}
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Databases (optional comma-separated)</label>
                        <input type="text" value={triggerForm.databases} onChange={(e) => setTriggerForm((f) => ({ ...f, databases: e.target.value }))} placeholder="All user databases" className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setTriggerOpen(false)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">Cancel</button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">Start Backup</button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={scheduleOpen} onClose={() => setScheduleOpen(false)} title="Create DDL & Metadata Schedule" darkMode={darkMode}>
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
                    <div>
                        <label className="block font-medium mb-1">Preset</label>
                        <select value={scheduleForm.preset} onChange={(e) => applyPreset(setScheduleForm, e.target.value)} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="schema_only">Schema Only</option>
                            <option value="full_metadata">Full Metadata</option>
                        </select>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block font-medium mb-1">Cron Expression</label>
                            <input required type="text" value={scheduleForm.schedule} onChange={(e) => setScheduleForm((f) => ({ ...f, schedule: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 font-mono" />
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

            <Modal isOpen={Boolean(restoreRecord)} onClose={() => setRestoreRecord(null)} title="Restore DDL & Metadata" darkMode={darkMode}>
                <form onSubmit={handleRestore} className="space-y-4 text-xs">
                    <div className="flex items-start gap-2 rounded-lg bg-amber-500/10 border border-amber-500/30 p-2.5 text-amber-700 dark:text-amber-300">
                        <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                        <span>User passwords are not exported. After restoring users, reset their passwords manually on the target cluster.</span>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Target Doris Cluster</label>
                        <select required value={restoreForm.target_doris_id} onChange={(e) => setRestoreForm((f) => ({ ...f, target_doris_id: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="">Target Doris cluster...</option>
                            {dorisClusters.map((c) => <option key={c.id} value={c.id}>{c.title || c.name} ({c.name})</option>)}
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Conflict Mode</label>
                        <select value={restoreForm.conflict_mode} onChange={(e) => setRestoreForm((f) => ({ ...f, conflict_mode: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2">
                            <option value="skip">Skip existing objects</option>
                            <option value="replace">Drop & replace existing objects</option>
                            <option value="error">Fail on conflict</option>
                        </select>
                    </div>
                    <div>
                        <label className="block font-medium mb-1">Filter Databases (optional comma-separated)</label>
                        <input type="text" placeholder="All databases in backup" value={restoreForm.databases} onChange={(e) => setRestoreForm((f) => ({ ...f, databases: e.target.value }))} className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2" />
                    </div>
                    <div className="flex justify-end gap-2">
                        <button type="button" onClick={() => setRestoreRecord(null)} className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700">Cancel</button>
                        <button type="submit" className="px-3 py-2 rounded-lg bg-indigo-600 text-white font-semibold">Start Restore</button>
                    </div>
                </form>
            </Modal>

            <Modal isOpen={sqlModal.open} onClose={() => setSqlModal({ open: false, title: '', text: '' })} title={sqlModal.title} darkMode={darkMode}>
                <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 text-slate-200 p-4 text-xs font-mono whitespace-pre-wrap">{sqlModal.text}</pre>
            </Modal>

            <Modal isOpen={logsModal.open} onClose={() => setLogsModal({ open: false, title: '', text: '' })} title={logsModal.title} darkMode={darkMode}>
                <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 text-slate-200 p-4 text-xs font-mono whitespace-pre-wrap">{logsModal.text}</pre>
            </Modal>
        </div>
    );
};

export default DdlMetadataTab;
