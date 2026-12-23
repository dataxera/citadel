// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Database, Loader2, Plus, Table2, Trash2 } from 'lucide-react';
import api from '../../../../services/api';

const TargetScopePicker = ({
    repoId,
    platformId,
    value,
    onChange,
    allowAll = true,
}) => {
    const mode = value?.mode || (allowAll ? 'all' : 'include');
    const entries = value?.entries || [];

    const [databases, setDatabases] = useState([]);
    const [loadingDbs, setLoadingDbs] = useState(false);
    const [discoveryError, setDiscoveryError] = useState('');
    const [expandedDb, setExpandedDb] = useState(null);
    const [tablesByDb, setTablesByDb] = useState({});
    const [partitionsByKey, setPartitionsByKey] = useState({});
    const [manualRow, setManualRow] = useState({ database: '', table: '', partitions: '' });

    useEffect(() => {
        if (!platformId || !repoId) {
            setDatabases([]);
            setDiscoveryError('');
            return;
        }
        let cancelled = false;
        const loadDbs = async () => {
            setLoadingDbs(true);
            setDiscoveryError('');
            try {
                const resp = await api.get(`/backup/doris/${repoId}/_metadata/${platformId}/databases`);
                if (!cancelled) {
                    setDatabases(resp.data?.data || []);
                }
            } catch {
                if (!cancelled) {
                    setDatabases([]);
                    setDiscoveryError('Cluster unreachable for live discovery. Use manual entry below.');
                }
            } finally {
                if (!cancelled) setLoadingDbs(false);
            }
        };
        loadDbs();
        return () => {
            cancelled = true;
        };
    }, [repoId, platformId]);

    const toggleExpandDb = async (db) => {
        if (expandedDb === db) {
            setExpandedDb(null);
            return;
        }
        setExpandedDb(db);
        if (!tablesByDb[db]) {
            try {
                const resp = await api.get(
                    `/backup/doris/${repoId}/_metadata/${platformId}/databases/${encodeURIComponent(db)}/tables`
                );
                setTablesByDb((prev) => ({ ...prev, [db]: resp.data?.data || [] }));
            } catch {
                setTablesByDb((prev) => ({ ...prev, [db]: [] }));
            }
        }
    };

    const loadPartitions = async (db, table) => {
        const key = `${db}.${table}`;
        if (partitionsByKey[key]) return;
        try {
            const resp = await api.get(
                `/backup/doris/${repoId}/_metadata/${platformId}/databases/${encodeURIComponent(db)}/tables/${encodeURIComponent(table)}/partitions`
            );
            setPartitionsByKey((prev) => ({ ...prev, [key]: resp.data?.data || [] }));
        } catch {
            setPartitionsByKey((prev) => ({ ...prev, [key]: [] }));
        }
    };

    const setMode = (nextMode) => {
        if (nextMode === 'all') {
            onChange({ mode: 'all', entries: [] });
        } else {
            onChange({ mode: nextMode, entries });
        }
    };

    const isDbSelected = (db) =>
        entries.some((e) => e.database === db && !e.table);

    const isEntrySelected = (db, table) =>
        entries.some((e) => e.database === db && e.table === table);

    const toggleDb = (db) => {
        if (isDbSelected(db)) {
            onChange({
                mode,
                entries: entries.filter((e) => !(e.database === db && !e.table)),
            });
        } else {
            onChange({
                mode,
                entries: [
                    ...entries.filter((e) => e.database !== db),
                    { database: db, table: null, partitions: [] },
                ],
            });
        }
    };

    const toggleTable = (db, table) => {
        if (isEntrySelected(db, table)) {
            onChange({
                mode,
                entries: entries.filter((e) => !(e.database === db && e.table === table)),
            });
        } else {
            onChange({
                mode,
                entries: [
                    ...entries.filter((e) => !(e.database === db && !e.table)),
                    { database: db, table, partitions: [] },
                ],
            });
            loadPartitions(db, table);
        }
    };

    const togglePartition = (db, table, part) => {
        const updated = entries.map((e) => {
            if (e.database !== db || e.table !== table) return e;
            const current = e.partitions || [];
            const nextParts = current.includes(part)
                ? current.filter((p) => p !== part)
                : [...current, part];
            return { ...e, partitions: nextParts };
        });
        onChange({ mode, entries: updated });
    };

    const addManualEntry = () => {
        const db = manualRow.database.trim();
        const tbl = manualRow.table.trim();
        if (!db) return;
        const parts = manualRow.partitions
            .split(',')
            .map((p) => p.trim())
            .filter(Boolean);
        onChange({
            mode: mode === 'all' ? 'include' : mode,
            entries: [...entries, { database: db, table: tbl || null, partitions: parts }],
        });
        setManualRow({ database: '', table: '', partitions: '' });
    };

    const removeEntryAt = (idx) => {
        onChange({ mode, entries: entries.filter((_, i) => i !== idx) });
    };

    return (
        <div className="space-y-3 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 bg-slate-50/50 dark:bg-slate-900/30">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="dxc-label">
                    Target Scope
                </span>
                <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                    {allowAll && (
                        <button
                            type="button"
                            onClick={() => setMode('all')}
                            className={`min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap ${
                                mode === 'all'
                                    ? 'bg-blue-600 text-white shadow-sm'
                                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                            }`}
                        >
                            All
                        </button>
                    )}
                    <button
                        type="button"
                        onClick={() => setMode('include')}
                        className={`min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap ${
                            mode === 'include'
                                ? 'bg-blue-600 text-white shadow-sm'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                    >
                        Include (ON)
                    </button>
                    <button
                        type="button"
                        onClick={() => setMode('exclude')}
                        className={`min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap ${
                            mode === 'exclude'
                                ? 'bg-blue-600 text-white shadow-sm'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                    >
                        Exclude
                    </button>
                </div>
            </div>

            {mode !== 'all' && (
                <div className="space-y-3">
                    {loadingDbs && (
                        <div className="flex items-center gap-2 text-xs text-slate-500">
                            <Loader2 size={12} className="animate-spin" /> Discovering databases...
                        </div>
                    )}
                    {discoveryError && (
                        <p className="text-xs text-amber-600 dark:text-amber-400">
                            {discoveryError}
                        </p>
                    )}
                    {databases.length > 0 && (
                        <div className="max-h-48 overflow-y-auto rounded-md border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 divide-y divide-slate-100 dark:divide-slate-800/70">
                            {databases.map((db) => (
                                <div key={db}>
                                    <div className="w-full flex items-center gap-1.5 px-2.5 py-1.5 text-left text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-900">
                                        <button
                                            type="button"
                                            onClick={() => toggleExpandDb(db)}
                                            className="inline-flex items-center text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                                            aria-label={`Expand database ${db}`}
                                        >
                                            {expandedDb === db ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                                        </button>
                                        <input
                                            type="checkbox"
                                            checked={isDbSelected(db)}
                                            onChange={() => toggleDb(db)}
                                            aria-label={`Select entire database ${db}`}
                                        />
                                        <button
                                            type="button"
                                            onClick={() => toggleExpandDb(db)}
                                            className="inline-flex items-center gap-1.5 flex-1 text-left"
                                        >
                                            <Database size={12} className="text-blue-500" />
                                            <span>{db}</span>
                                        </button>
                                    </div>
                                    {expandedDb === db && (
                                        <div className="pl-6 pr-2 pb-2 space-y-1">
                                            {(tablesByDb[db] || []).length === 0 ? (
                                                <div className="text-xs text-slate-400 py-1">No tables discovered</div>
                                            ) : (
                                                (tablesByDb[db] || [])
                                                    .filter((t) => (t.table_type || '').toUpperCase().includes('TABLE'))
                                                    .map((t) => {
                                                        const selected = isEntrySelected(db, t.name);
                                                        const partList = partitionsByKey[`${db}.${t.name}`] || [];
                                                        const selEntry = entries.find((e) => e.database === db && e.table === t.name);
                                                        return (
                                                            <div key={t.name} className="space-y-1">
                                                                <label className="flex items-center gap-1.5 text-xs cursor-pointer">
                                                                    <input
                                                                        type="checkbox"
                                                                        checked={selected}
                                                                        onChange={() => toggleTable(db, t.name)}
                                                                    />
                                                                    <Table2 size={12} className="text-slate-400" />
                                                                    <span className="font-mono">{t.name}</span>
                                                                </label>
                                                                {selected && partList.length > 0 && (
                                                                    <div className="pl-5 flex flex-wrap gap-1">
                                                                        {partList.map((p) => {
                                                                            const active = (selEntry?.partitions || []).includes(p);
                                                                            return (
                                                                                <button
                                                                                    key={p}
                                                                                    type="button"
                                                                                    onClick={() => togglePartition(db, t.name, p)}
                                                                                    className={`px-2 py-0.5 rounded-md text-xs font-mono border ${
                                                                                        active
                                                                                            ? 'bg-blue-600 text-white border-blue-600'
                                                                                            : 'border-slate-300 dark:border-slate-700 text-slate-500'
                                                                                    }`}
                                                                                >
                                                                                    {p}
                                                                                </button>
                                                                            );
                                                                        })}
                                                                    </div>
                                                                )}
                                                            </div>
                                                        );
                                                    })
                                            )}
                                        </div>
                                    )}
                                </div>
                            ))}
                        </div>
                    )}

                    <div className="grid grid-cols-1 sm:grid-cols-[1fr_1fr_0.75fr_auto] gap-2 items-center">
                        <input
                            type="text"
                            placeholder="database"
                            value={manualRow.database}
                            onChange={(e) => setManualRow((r) => ({ ...r, database: e.target.value }))}
                            className="dxc-input h-[42px] font-mono"
                        />
                        <input
                            type="text"
                            placeholder="table (optional)"
                            value={manualRow.table}
                            onChange={(e) => setManualRow((r) => ({ ...r, table: e.target.value }))}
                            className="dxc-input h-[42px] font-mono"
                        />
                        <input
                            type="text"
                            placeholder="p1,p2"
                            value={manualRow.partitions}
                            onChange={(e) => setManualRow((r) => ({ ...r, partitions: e.target.value }))}
                            className="dxc-input h-[42px] font-mono"
                        />
                        <button
                            type="button"
                            onClick={addManualEntry}
                            className="dxc-btn-primary h-[42px] w-[42px] shrink-0"
                            title="Add entry"
                            aria-label="Add target scope entry"
                        >
                            <Plus size={16} />
                        </button>
                    </div>

                    {entries.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                            {entries.map((e, idx) => (
                                <span
                                    key={`${e.database}-${e.table || '*'}-${idx}`}
                                    className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold font-mono bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                                >
                                    {e.database}{e.table ? `.${e.table}` : ''}
                                    {e.partitions?.length ? ` [${e.partitions.join(',')}]` : ''}
                                    <button type="button" onClick={() => removeEntryAt(idx)} className="hover:text-rose-500" aria-label={`Remove ${e.database}`}>
                                        <Trash2 size={12} />
                                    </button>
                                </span>
                            ))}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
};

export default TargetScopePicker;
