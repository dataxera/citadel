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
    const [scheduleOpen, setScheduleOpen] = useState(false);
    const [logsModal, setLogsModal] = useState({ open: false, text: '', title: '' });
    const [restoreRecord, setRestoreRecord] = useState(null);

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
                                            onClick={() => setRestoreRecord(rec)}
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
                            { key: 'retention_policy', label: 'Retention', mono: true, nowrap: true },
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

            {activeTab === 'settings' && repo && (
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a] p-5">
                    <DynamicForm
                        entityPath="/backup/doris"
                        initialData={repo}
                        mode="edit"
                        darkMode={darkMode}
                        onSuccess={() => {
                            showSuccess('Repository updated');
                            loadAll();
                        }}
                    />
                </div>
            )}

            <Modal isOpen={triggerOpen} onClose={() => setTriggerOpen(false)} title="Trigger Manual Doris Backup" darkMode={darkMode} maxWidth="max-w-2xl">
                <DynamicForm
                    entityPath={basePath}
                    formView="_trigger-form"
                    submitPath={`${basePath}/_backups`}
                    submitLabel="Trigger"
                    mode="create"
                    darkMode={darkMode}
                    initialData={{
                        platform_id: null,
                        backup_id: '',
                        table_scope: { mode: 'all', entries: [] },
                    }}
                    transformPayload={(d) => ({
                        platform_id: d.platform_id ? Number(d.platform_id) : null,
                        backup_id: d.backup_id || null,
                        table_scope: d.table_scope?.mode !== 'all' ? d.table_scope : null,
                    })}
                    onCancel={() => setTriggerOpen(false)}
                    onSuccess={async () => {
                        showSuccess('Doris backup triggered');
                        setTriggerOpen(false);
                        await loadAll();
                    }}
                />
            </Modal>

            <Modal isOpen={scheduleOpen} onClose={() => setScheduleOpen(false)} title="Create Doris Backup Schedule" darkMode={darkMode} maxWidth="max-w-2xl">
                <DynamicForm
                    entityPath={basePath}
                    formView="_schedule-form"
                    submitPath={`${basePath}/_schedules`}
                    submitLabel="Create Schedule"
                    mode="create"
                    darkMode={darkMode}
                    initialData={{
                        name: '',
                        platform_id: null,
                        schedule: '0 2 * * *',
                        retention_policy: '30d',
                        table_scope: { mode: 'all', entries: [] },
                    }}
                    transformPayload={(d) => ({
                        name: d.name,
                        platform_id: d.platform_id ? Number(d.platform_id) : null,
                        schedule: d.schedule,
                        retention_policy: d.retention_policy || '30d',
                        table_scope: d.table_scope?.mode !== 'all' ? d.table_scope : null,
                        enabled: true,
                    })}
                    onCancel={() => setScheduleOpen(false)}
                    onSuccess={async () => {
                        showSuccess('Doris backup schedule created');
                        setScheduleOpen(false);
                        await loadAll();
                    }}
                />
            </Modal>

            <Modal isOpen={logsModal.open} onClose={() => setLogsModal({ open: false, text: '', title: '' })} title={logsModal.title} darkMode={darkMode}>
                <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 text-slate-200 p-4 text-xs font-mono whitespace-pre-wrap">
                    {logsModal.text}
                </pre>
            </Modal>

            <Modal isOpen={Boolean(restoreRecord)} onClose={() => setRestoreRecord(null)} title="Restore Doris Backup to Cluster" darkMode={darkMode} maxWidth="max-w-2xl">
                {restoreRecord && (
                    <DynamicForm
                        entityPath={basePath}
                        formView="_restore-form"
                        submitPath={`${basePath}/_restore`}
                        submitLabel="Start Restore"
                        mode="create"
                        darkMode={darkMode}
                        initialData={{
                            target_doris_id: restoreRecord.source_platform_id || null,
                            databases: '',
                            replication_num: null,
                            scope_mode: 'include',
                            reserve_replica: false,
                            table_aliases: '',
                        }}
                        transformPayload={(d) => {
                            const dbs = (d.databases || '')
                                .split(',')
                                .map((s) => s.trim())
                                .filter(Boolean);
                            const tableEntries = (d.table_aliases || '')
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
                                });
                            return {
                                record_id: restoreRecord.id,
                                target_doris_id: d.target_doris_id ? Number(d.target_doris_id) : null,
                                databases: dbs.length ? dbs : null,
                                replication_num: d.reserve_replica ? null : (d.replication_num ? Number(d.replication_num) : null),
                                reserve_replica: Boolean(d.reserve_replica),
                                scope_mode: d.scope_mode || 'include',
                                table_entries: tableEntries.length ? tableEntries : null,
                            };
                        }}
                        onCancel={() => setRestoreRecord(null)}
                        onSuccess={async () => {
                            showSuccess('Doris restore started');
                            setRestoreRecord(null);
                            await loadAll();
                        }}
                    />
                )}
            </Modal>
        </div>
    );
};

export default DorisBackupRepositoryView;
