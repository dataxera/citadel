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
        <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-700/80 p-3 bg-slate-50/50 dark:bg-slate-900/30">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                    Target Scope
                </span>
                <div className="inline-flex rounded-md overflow-hidden border border-slate-200 dark:border-slate-700">
                    {allowAll && (
                        <button
                            type="button"
                            onClick={() => setMode('all')}
                            className={`px-2.5 py-1 text-[11px] font-medium ${
                                mode === 'all'
                                    ? 'bg-indigo-600 text-white'
                                    : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                            }`}
                        >
                            All
                        </button>
                    )}
                    <button
                        type="button"
                        onClick={() => setMode('include')}
                        className={`px-2.5 py-1 text-[11px] font-medium ${
                            mode === 'include'
                                ? 'bg-indigo-600 text-white'
                                : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                        }`}
                    >
                        Include (ON)
                    </button>
                    <button
                        type="button"
                        onClick={() => setMode('exclude')}
                        className={`px-2.5 py-1 text-[11px] font-medium ${
                            mode === 'exclude'
                                ? 'bg-indigo-600 text-white'
                                : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300'
                        }`}
                    >
                        Exclude
                    </button>
                </div>
            </div>

            {mode !== 'all' && (
                <div className="space-y-3">
                    {loadingDbs && (
                        <div className="flex items-center gap-2 text-[11px] text-slate-500">
                            <Loader2 size={12} className="animate-spin" /> Discovering databases...
                        </div>
                    )}
                    {discoveryError && (
                        <p className="text-[11px] text-amber-600 dark:text-amber-400">
                            {discoveryError}
                        </p>
                    )}
                    {databases.length > 0 && (
                        <div className="max-h-48 overflow-y-auto rounded-md border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 divide-y divide-slate-100 dark:divide-slate-800/70">
                            {databases.map((db) => (
                                <div key={db}>
                                    <div className="w-full flex items-center gap-1.5 px-2.5 py-1.5 text-left text-[11px] font-medium hover:bg-slate-50 dark:hover:bg-slate-900">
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
                                            <Database size={12} className="text-indigo-500" />
                                            <span>{db}</span>
                                        </button>
                                    </div>
                                    {expandedDb === db && (
                                        <div className="pl-6 pr-2 pb-2 space-y-1">
                                            {(tablesByDb[db] || []).length === 0 ? (
                                                <div className="text-[11px] text-slate-400 py-1">No tables discovered</div>
                                            ) : (
                                                (tablesByDb[db] || [])
                                                    .filter((t) => (t.table_type || '').toUpperCase().includes('TABLE'))
                                                    .map((t) => {
                                                        const selected = isEntrySelected(db, t.name);
                                                        const partList = partitionsByKey[`${db}.${t.name}`] || [];
                                                        const selEntry = entries.find((e) => e.database === db && e.table === t.name);
                                                        return (
                                                            <div key={t.name} className="space-y-1">
                                                                <label className="flex items-center gap-1.5 text-[11px] cursor-pointer">
                                                                    <input
                                                                        type="checkbox"
                                                                        checked={selected}
                                                                        onChange={() => toggleTable(db, t.name)}
                                                                    />
                                                                    <Table2 size={11} className="text-slate-400" />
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
                                                                                    className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                                                                                        active
                                                                                            ? 'bg-indigo-600 text-white border-indigo-600'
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

                    <div className="grid grid-cols-12 gap-1.5 items-center">
                        <input
                            type="text"
                            placeholder="database"
                            value={manualRow.database}
                            onChange={(e) => setManualRow((r) => ({ ...r, database: e.target.value }))}
                            className="col-span-4 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                        />
                        <input
                            type="text"
                            placeholder="table (optional)"
                            value={manualRow.table}
                            onChange={(e) => setManualRow((r) => ({ ...r, table: e.target.value }))}
                            className="col-span-4 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                        />
                        <input
                            type="text"
                            placeholder="p1,p2"
                            value={manualRow.partitions}
                            onChange={(e) => setManualRow((r) => ({ ...r, partitions: e.target.value }))}
                            className="col-span-3 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-[11px] font-mono"
                        />
                        <button
                            type="button"
                            onClick={addManualEntry}
                            className="col-span-1 flex items-center justify-center rounded bg-slate-200 dark:bg-slate-800 hover:bg-indigo-600 hover:text-white py-1"
                            title="Add entry"
                        >
                            <Plus size={12} />
                        </button>
                    </div>

                    {entries.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                            {entries.map((e, idx) => (
                                <span
                                    key={`${e.database}-${e.table || '*'}-${idx}`}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono bg-indigo-500/10 text-indigo-600 dark:text-indigo-300"
                                >
                                    {e.database}{e.table ? `.${e.table}` : ''}
                                    {e.partitions?.length ? ` [${e.partitions.join(',')}]` : ''}
                                    <button type="button" onClick={() => removeEntryAt(idx)} className="hover:text-rose-500">
                                        <Trash2 size={10} />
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
