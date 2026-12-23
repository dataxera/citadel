/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Select from 'react-select';
import {
    ChevronDown,
    ChevronRight,
    Columns3,
    Database,
    FolderTree,
    Layers,
    Library,
    Loader2,
    Plus,
    RefreshCw,
    Search,
    Table2,
    Trash2,
    X,
} from 'lucide-react';
import { getSelectStyles } from './widgetStyles';
import apiClient from '../../services/api';
import { cn } from '../../utils/cn';

/**
 * Canonical hierarchy across RDBMS and lakehouse engines:
 *   catalog -> database -> schema -> table -> (column | partition)
 *
 * Any engine simply selects a subset via `selectable_levels`.
 */
const CONTAINER_LEVELS = ['catalog', 'database', 'schema', 'table'];
const LEAF_LEVELS = ['column', 'partition'];
const ALL_LEVELS = [...CONTAINER_LEVELS, ...LEAF_LEVELS];

const LEVEL_PLURAL = {
    catalog: 'catalogs',
    database: 'databases',
    schema: 'schemas',
    table: 'tables',
    column: 'columns',
    partition: 'partitions',
};

const DEFAULT_LEVEL_LABELS = {
    catalog: 'Catalog',
    database: 'Database',
    schema: 'Schema',
    table: 'Table',
    column: 'Columns',
    partition: 'Partitions',
};

const LEVEL_ICONS = {
    catalog: Library,
    database: Database,
    schema: FolderTree,
    table: Table2,
    column: Columns3,
    partition: Layers,
};

/**
 * Built-in defaults per engine. Custom engines or overrides can be passed via
 * `widget.selectable_levels`, `widget.level_labels`, and `widget.metadata_base_url`.
 */
const ENGINE_PRESETS = {
    doris: {
        sourceLabel: 'Doris Cluster',
        defaultLevels: ['database', 'table', 'partition'],
        baseUrl: (id) => `/platform/doris/${id}/_metadata`,
        filterTables: (t) => (t.table_type || '').toUpperCase().includes('TABLE'),
    },
    pgsql: {
        sourceLabel: 'PostgreSQL Cluster',
        defaultLevels: ['database', 'schema', 'table', 'column', 'partition'],
        baseUrl: (id) => `/platform/pgsql/${id}/_metadata`,
    },
    trino: {
        sourceLabel: 'Trino Cluster',
        defaultLevels: ['catalog', 'schema', 'table', 'column'],
        baseUrl: (id) => `/platform/trino/${id}/_metadata`,
    },
    sparksql: {
        sourceLabel: 'Spark SQL Cluster',
        defaultLevels: ['catalog', 'database', 'table', 'column', 'partition'],
        baseUrl: (id) => `/platform/sparksql/${id}/_metadata`,
    },
    mssql: {
        sourceLabel: 'SQL Server',
        defaultLevels: ['database', 'schema', 'table', 'column', 'partition'],
        baseUrl: (id) => `/data_sources/database/${id}/_metadata`,
    },
    oracle: {
        sourceLabel: 'Oracle Database',
        defaultLevels: ['schema', 'table', 'column', 'partition'],
        levelLabels: { schema: 'Owner' },
        baseUrl: (id) => `/data_sources/database/${id}/_metadata`,
    },
    mysql: {
        sourceLabel: 'MySQL / MariaDB',
        defaultLevels: ['database', 'table', 'column', 'partition'],
        baseUrl: (id) => `/data_sources/database/${id}/_metadata`,
    },
};

const stripApiPrefix = (url) => {
    if (!url) return '';
    return url.startsWith('/api/v1') ? url.slice(7) : url;
};

const resolveBaseUrl = (engine, metadataBaseUrl, sourceId) => {
    if (!sourceId) return '';
    if (metadataBaseUrl) {
        return `${stripApiPrefix(metadataBaseUrl).replace(/\/+$/, '')}/${sourceId}`;
    }
    const preset = ENGINE_PRESETS[engine];
    if (preset?.baseUrl) return preset.baseUrl(sourceId);
    return `/platform/${engine}/${sourceId}/_metadata`;
};

const buildMetadataUrl = (baseUrl, parentPath, level, endpointOverrides) => {
    const seg = endpointOverrides?.[level] || `/${LEVEL_PLURAL[level]}`;
    const prefix = parentPath
        .map(({ level: l, value }) => {
            const pSeg = endpointOverrides?.[l] || `/${LEVEL_PLURAL[l]}`;
            return `${pSeg}/${encodeURIComponent(value)}`;
        })
        .join('');
    return `${baseUrl}${prefix}${seg}`;
};

const pathKey = (path) => path.map((p) => `${p.level}:${p.value}`).join('|');

const extractItemName = (item) => (typeof item === 'string' ? item : item?.name || '');

const entryMatchesPath = (entry, activeContainers, path) => {
    const pathMap = Object.fromEntries(path.map((p) => [p.level, p.value]));
    return activeContainers.every((lvl) => (entry[lvl] || null) === (pathMap[lvl] || null));
};

const entryIsDescendantOf = (entry, path) =>
    path.every((p) => (entry[p.level] || null) === p.value);

const entryIsAncestorOf = (entry, activeContainers, path) => {
    const pathMap = Object.fromEntries(path.map((p) => [p.level, p.value]));
    let seenNull = false;
    for (const lvl of activeContainers) {
        const eVal = entry[lvl] || null;
        if (eVal === null) {
            seenNull = true;
        } else if (seenNull || eVal !== pathMap[lvl]) {
            return false;
        }
    }
    return seenNull;
};

const formatRelativeSync = (iso) => {
    if (!iso) return 'Never synced';
    const ts = new Date(iso).getTime();
    if (Number.isNaN(ts)) return '';
    const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (diffSec < 60) return 'Synced just now';
    if (diffSec < 3600) return `Synced ${Math.floor(diffSec / 60)}m ago`;
    if (diffSec < 86400) return `Synced ${Math.floor(diffSec / 3600)}h ago`;
    return `Synced ${Math.floor(diffSec / 86400)}d ago`;
};

/**
 * DbObjectSelectionWidget - Generic composite DynamicForm widget merging a
 * cluster/data-source selector with a DB-snapshot-backed recursive metadata tree
 * (with debounced backend search, per-container refresh, and render pagination)
 * supporting any subset of: catalog, database, schema, table, column, partition.
 */
const DbObjectSelectionWidget = React.memo(({
    name,
    sourceField = 'platform_id',
    widget = {},
    value,
    sourceId,
    sourceOptions = [],
    onChange,
    darkMode,
    isImmutable = false,
    isSourceImmutable = false,
    hasError = false,
    sourceError = null,
    scopeError = null,
    required = false,
}) => {
    const engine = widget.engine || 'doris';
    const preset = ENGINE_PRESETS[engine] || {};

    const selectableLevels = useMemo(() => {
        const raw =
            Array.isArray(widget.selectable_levels) && widget.selectable_levels.length > 0
                ? widget.selectable_levels
                : preset.defaultLevels || ['database', 'table', 'partition'];
        return ALL_LEVELS.filter((lvl) => raw.includes(lvl));
    }, [widget.selectable_levels, preset.defaultLevels]);

    const activeContainers = useMemo(
        () => CONTAINER_LEVELS.filter((lvl) => selectableLevels.includes(lvl)),
        [selectableLevels]
    );
    const activeLeaves = useMemo(
        () => LEAF_LEVELS.filter((lvl) => selectableLevels.includes(lvl)),
        [selectableLevels]
    );

    const levelLabels = useMemo(
        () => ({
            ...DEFAULT_LEVEL_LABELS,
            ...(preset.levelLabels || {}),
            ...(widget.level_labels || {}),
        }),
        [preset.levelLabels, widget.level_labels]
    );

    const endpointOverrides = widget.metadata_endpoints || null;
    const allowAll = widget.allow_all !== false;
    const allowExclude = widget.allow_exclude !== false;
    const allowManualEntry = widget.allow_manual_entry === true;
    const maxVisibleItems = Number(widget.max_visible_items) > 0 ? Number(widget.max_visible_items) : 50;

    const sourceLabel = widget.source_label || preset.sourceLabel || 'Data Source';
    const scopeLabel = widget.label || 'Target Scope';

    const normalizedValue = useMemo(
        () => ({
            mode: value?.mode || (allowAll ? 'all' : 'include'),
            entries: Array.isArray(value?.entries) ? value.entries : [],
        }),
        [value, allowAll]
    );
    const { mode, entries } = normalizedValue;

    const [itemsByKey, setItemsByKey] = useState({});
    const [loadingKeys, setLoadingKeys] = useState({});
    const [refreshingKeys, setRefreshingKeys] = useState({});
    const [expandedKeys, setExpandedKeys] = useState({});
    const [visibleLimits, setVisibleLimits] = useState({});
    const [searchQuery, setSearchQuery] = useState('');
    const [searchResults, setSearchResults] = useState(null);
    const [searchHasMore, setSearchHasMore] = useState(false);
    const [searching, setSearching] = useState(false);
    const [syncStatus, setSyncStatus] = useState(null);
    const [syncingAll, setSyncingAll] = useState(false);
    const [discoveryError, setDiscoveryError] = useState('');
    const [manualRow, setManualRow] = useState({});
    const autoSyncedSourceRef = useRef(null);

    const selectOptions = useMemo(
        () =>
            (Array.isArray(sourceOptions) ? sourceOptions : []).map((opt) => ({
                label: opt.title ? `${opt.title} (${opt.name || opt.id})` : (opt.name || opt.label || String(opt.id)),
                value: opt.id ?? opt.value,
            })),
        [sourceOptions]
    );

    const selectedSourceOption = useMemo(
        () => selectOptions.find((opt) => String(opt.value) === String(sourceId)) || null,
        [selectOptions, sourceId]
    );

    const baseUrl = useMemo(
        () => resolveBaseUrl(engine, widget.metadata_base_url, sourceId),
        [engine, widget.metadata_base_url, sourceId]
    );

    const rootLevel = activeContainers[0] || null;
    const normalizedQuery = searchQuery.trim();

    const loadSnapshotOrLive = useCallback(
        async (parentPath, level, { forceLive = false } = {}) => {
            if (!sourceId || !level) return [];

            // Prefer DB snapshot for container levels when available
            if (!forceLive && CONTAINER_LEVELS.includes(level)) {
                const params = new URLSearchParams({ level });
                parentPath.forEach((p) => params.set(p.level, p.value));
                try {
                    const snapResp = await apiClient.get(
                        `/db-metadata/${engine}/${sourceId}/children?${params.toString()}`
                    );
                    if (snapResp.data?.cached && Array.isArray(snapResp.data?.data)) {
                        let list = snapResp.data.data;
                        if (level === 'table' && preset.filterTables) {
                            list = list.filter(preset.filterTables);
                        }
                        return list;
                    }
                } catch {
                    // Fall through to live discovery
                }
            }

            if (!baseUrl) return [];
            const url = buildMetadataUrl(baseUrl, parentPath, level, endpointOverrides);
            const resp = await apiClient.get(url);
            let list = Array.isArray(resp.data?.data) ? resp.data.data : [];
            if (level === 'table' && preset.filterTables) {
                list = list.filter(preset.filterTables);
            }
            return list;
        },
        [sourceId, engine, baseUrl, endpointOverrides, preset.filterTables]
    );

    // Fetch sync status + root-level objects whenever source cluster changes
    useEffect(() => {
        setItemsByKey({});
        setExpandedKeys({});
        setLoadingKeys({});
        setRefreshingKeys({});
        setVisibleLimits({});
        setSearchQuery('');
        setSearchResults(null);
        setSearchHasMore(false);
        setDiscoveryError('');
        setSyncStatus(null);

        if (!sourceId || !rootLevel) return;

        let cancelled = false;
        const init = async () => {
            const key = `root:${rootLevel}`;
            setLoadingKeys((prev) => ({ ...prev, [key]: true }));
            try {
                const statusResp = await apiClient
                    .get(`/db-metadata/${engine}/${sourceId}/_sync-status`)
                    .catch(() => null);
                const statusData = statusResp?.data?.data || null;
                if (!cancelled && statusData) {
                    setSyncStatus(statusData);
                    // Auto-trigger initial background sync once when never synced
                    const marker = `${engine}:${sourceId}`;
                    if (
                        statusData.status === 'never_synced' &&
                        autoSyncedSourceRef.current !== marker
                    ) {
                        autoSyncedSourceRef.current = marker;
                        apiClient
                            .post(`/db-metadata/${engine}/${sourceId}/_sync`, {})
                            .then((r) => {
                                if (!cancelled && r.data?.data) setSyncStatus(r.data.data);
                            })
                            .catch(() => {});
                    }
                }

                const items = await loadSnapshotOrLive([], rootLevel);
                if (!cancelled) {
                    setItemsByKey({ [key]: items });
                }
            } catch {
                if (!cancelled) {
                    setItemsByKey({ [key]: [] });
                    setDiscoveryError('Source unreachable for live discovery.');
                }
            } finally {
                if (!cancelled) {
                    setLoadingKeys((prev) => ({ ...prev, [key]: false }));
                }
            }
        };
        init();
        return () => {
            cancelled = true;
        };
    }, [sourceId, engine, rootLevel, loadSnapshotOrLive]);

    // Debounced backend search (250ms) returning flat full paths
    useEffect(() => {
        if (!sourceId || !normalizedQuery) {
            setSearchResults(null);
            setSearchHasMore(false);
            setSearching(false);
            return;
        }

        let cancelled = false;
        setSearching(true);
        const timer = setTimeout(async () => {
            try {
                const params = new URLSearchParams({
                    q: normalizedQuery,
                    levels: activeContainers.join(','),
                    limit: String(maxVisibleItems),
                });
                const resp = await apiClient.get(
                    `/db-metadata/${engine}/${sourceId}/search?${params.toString()}`
                );
                if (!cancelled) {
                    setSearchResults(Array.isArray(resp.data?.data) ? resp.data.data : []);
                    setSearchHasMore(Boolean(resp.data?.has_more));
                    if (resp.data?.sync_status) setSyncStatus(resp.data.sync_status);
                }
            } catch {
                if (!cancelled) {
                    setSearchResults([]);
                    setSearchHasMore(false);
                }
            } finally {
                if (!cancelled) setSearching(false);
            }
        }, 250);

        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [sourceId, engine, normalizedQuery, activeContainers, maxVisibleItems]);

    const emitChange = (nextScope) => onChange(name, nextScope);

    const handleSourceChange = (selected) => {
        onChange(sourceField, selected ? selected.value : null);
        emitChange({ mode: allowAll ? 'all' : 'include', entries: [] });
    };

    const setMode = (nextMode) => {
        emitChange(nextMode === 'all' ? { mode: 'all', entries: [] } : { mode: nextMode, entries });
    };

    const handleFullSync = async () => {
        if (!sourceId || syncingAll) return;
        setSyncingAll(true);
        setDiscoveryError('');
        try {
            const resp = await apiClient.post(`/db-metadata/${engine}/${sourceId}/_sync`, {
                sync_now: true,
            });
            if (resp.data?.sync_status) setSyncStatus(resp.data.sync_status);
            if (rootLevel) {
                const rootItems = await loadSnapshotOrLive([], rootLevel);
                setItemsByKey({ [`root:${rootLevel}`]: rootItems });
            }
        } catch {
            setDiscoveryError('Failed to sync metadata cache.');
        } finally {
            setSyncingAll(false);
        }
    };

    const handleRefreshContainer = async (event, path, levelIdx) => {
        event.stopPropagation();
        if (!sourceId) return;
        const pKey = pathKey(path);
        const isLeafContainer = levelIdx === activeContainers.length - 1;
        setRefreshingKeys((prev) => ({ ...prev, [pKey]: true }));
        setDiscoveryError('');

        try {
            if (!isLeafContainer) {
                const pathMap = Object.fromEntries(path.map((p) => [p.level, p.value]));
                const resp = await apiClient.post(`/db-metadata/${engine}/${sourceId}/_sync`, {
                    catalog: pathMap.catalog || null,
                    database: pathMap.database || null,
                    schema_name: pathMap.schema || null,
                    sync_now: true,
                });
                if (resp.data?.sync_status) setSyncStatus(resp.data.sync_status);
                const nextLevel = activeContainers[levelIdx + 1];
                if (nextLevel) {
                    const refreshed = await loadSnapshotOrLive(path, nextLevel, { forceLive: false });
                    setItemsByKey((prev) => ({ ...prev, [`${pKey}->${nextLevel}`]: refreshed }));
                }
            } else if (activeLeaves.length > 0) {
                const results = await Promise.all(
                    activeLeaves.map(async (leaf) => {
                        const list = await loadSnapshotOrLive(path, leaf, { forceLive: true });
                        return [`${pKey}->${leaf}`, list];
                    })
                );
                setItemsByKey((prev) => ({ ...prev, ...Object.fromEntries(results) }));
            }
            setExpandedKeys((prev) => ({ ...prev, [pKey]: true }));
        } catch {
            // Keep existing cached items on transient failure
        } finally {
            setRefreshingKeys((prev) => ({ ...prev, [pKey]: false }));
        }
    };

    const fetchChildren = async (parentPath, childLevel) => {
        if (!sourceId) return;
        const key = `${pathKey(parentPath)}->${childLevel}`;
        if (itemsByKey[key] !== undefined || loadingKeys[key]) return;

        setLoadingKeys((prev) => ({ ...prev, [key]: true }));
        try {
            const list = await loadSnapshotOrLive(parentPath, childLevel);
            setItemsByKey((prev) => ({ ...prev, [key]: list }));
        } catch {
            setItemsByKey((prev) => ({ ...prev, [key]: [] }));
        } finally {
            setLoadingKeys((prev) => ({ ...prev, [key]: false }));
        }
    };

    const toggleExpand = async (path, levelIdx) => {
        const key = pathKey(path);
        const isOpen = Boolean(expandedKeys[key]);
        setExpandedKeys((prev) => ({ ...prev, [key]: !isOpen }));
        if (isOpen) return;

        const nextContainer = activeContainers[levelIdx + 1];
        if (nextContainer) {
            await fetchChildren(path, nextContainer);
        } else if (levelIdx === activeContainers.length - 1 && activeLeaves.length > 0) {
            await Promise.all(activeLeaves.map((leaf) => fetchChildren(path, leaf)));
        }
    };

    const isSelected = (path) =>
        entries.some((e) => entryMatchesPath(e, activeContainers, path));

    const toggleSelect = async (path, levelIdx) => {
        if (isSelected(path)) {
            emitChange({
                mode,
                entries: entries.filter((e) => !entryMatchesPath(e, activeContainers, path)),
            });
            return;
        }

        const newEntry = {};
        activeContainers.forEach((lvl) => {
            const match = path.find((p) => p.level === lvl);
            newEntry[lvl] = match ? match.value : null;
        });
        activeLeaves.forEach((leaf) => {
            newEntry[LEVEL_PLURAL[leaf]] = [];
        });

        const filtered = entries.filter(
            (e) =>
                !entryIsDescendantOf(e, path) &&
                !entryIsAncestorOf(e, activeContainers, path)
        );
        emitChange({ mode, entries: [...filtered, newEntry] });

        if (levelIdx === activeContainers.length - 1 && activeLeaves.length > 0) {
            const key = pathKey(path);
            setExpandedKeys((prev) => ({ ...prev, [key]: true }));
            await Promise.all(activeLeaves.map((leaf) => fetchChildren(path, leaf)));
        }
    };

    const toggleSearchResult = (res) => {
        const path = activeContainers
            .map((lvl) => (res[lvl] ? { level: lvl, value: res[lvl] } : null))
            .filter(Boolean);
        const levelIdx = activeContainers.indexOf(res.object_type);
        toggleSelect(path, levelIdx >= 0 ? levelIdx : path.length - 1);
    };

    const toggleLeafValue = (path, leaf, itemName) => {
        const plural = LEVEL_PLURAL[leaf];
        const updated = entries.map((e) => {
            if (!entryMatchesPath(e, activeContainers, path)) return e;
            const current = Array.isArray(e[plural]) ? e[plural] : [];
            const next = current.includes(itemName)
                ? current.filter((x) => x !== itemName)
                : [...current, itemName];
            return { ...e, [plural]: next };
        });
        emitChange({ mode, entries: updated });
    };

    const addManualEntry = () => {
        const firstVal = (manualRow[rootLevel] || '').trim();
        if (!firstVal) return;

        const entry = {};
        activeContainers.forEach((lvl) => {
            entry[lvl] = (manualRow[lvl] || '').trim() || null;
        });
        activeLeaves.forEach((leaf) => {
            entry[LEVEL_PLURAL[leaf]] = (manualRow[leaf] || '')
                .split(',')
                .map((s) => s.trim())
                .filter(Boolean);
        });

        emitChange({
            mode: mode === 'all' ? 'include' : mode,
            entries: [...entries, entry],
        });
        setManualRow({});
    };

    const removeEntryAt = (idx) => {
        emitChange({ mode, entries: entries.filter((_, i) => i !== idx) });
    };

    const formatEntryLabel = (e) => {
        const base = activeContainers.map((lvl) => e[lvl]).filter(Boolean).join('.');
        const extras = activeLeaves
            .map((leaf) => {
                const vals = e[LEVEL_PLURAL[leaf]];
                return Array.isArray(vals) && vals.length
                    ? `${LEVEL_PLURAL[leaf]}: ${vals.join(',')}`
                    : null;
            })
            .filter(Boolean);
        return extras.length ? `${base} [${extras.join('; ')}]` : base;
    };

    const getVisibleLimit = (key) => visibleLimits[key] || maxVisibleItems;

    const showMoreItems = (key) => {
        setVisibleLimits((prev) => ({
            ...prev,
            [key]: (prev[key] || maxVisibleItems) + maxVisibleItems,
        }));
    };

    const renderLevelNodes = (parentPath, levelIdx) => {
        const level = activeContainers[levelIdx];
        if (!level) return null;
        const isLeafContainer = levelIdx === activeContainers.length - 1;
        const hasChildren = !isLeafContainer || activeLeaves.length > 0;
        const fetchKey = parentPath.length === 0 ? `root:${level}` : `${pathKey(parentPath)}->${level}`;
        const allItems = itemsByKey[fetchKey] || [];
        const limit = getVisibleLimit(fetchKey);
        const items = allItems.slice(0, limit);
        const remainingCount = allItems.length - items.length;
        const isLoading = Boolean(loadingKeys[fetchKey]);
        const Icon = LEVEL_ICONS[level] || Database;

        if (isLoading) {
            return (
                <div className="flex items-center gap-2 text-xs text-slate-500 py-1.5 px-2">
                    <Loader2 size={12} className="animate-spin" />
                    <span>Loading {LEVEL_PLURAL[level]}...</span>
                </div>
            );
        }

        if (parentPath.length > 0 && allItems.length === 0) {
            return (
                <div className="text-xs text-slate-400 py-1.5 px-2">
                    No {LEVEL_PLURAL[level]} discovered
                </div>
            );
        }

        return (
            <>
                {items.map((rawItem) => {
                    const itemName = extractItemName(rawItem);
                    if (!itemName) return null;
                    const currentPath = [...parentPath, { level, value: itemName }];
                    const key = pathKey(currentPath);
                    const isOpen = Boolean(expandedKeys[key]);
                    const isRefreshing = Boolean(refreshingKeys[key]);
                    const selected = isSelected(currentPath);
                    const selEntry = selected
                        ? entries.find((e) => entryMatchesPath(e, activeContainers, currentPath))
                        : null;

                    return (
                        <div key={key}>
                            <div
                                className={cn(
                                    'group w-full flex items-center gap-2 text-left text-xs rounded-lg transition-colors',
                                    levelIdx === 0
                                        ? 'px-3 py-2 font-medium hover:bg-slate-50 dark:hover:bg-slate-900'
                                        : 'px-1.5 py-1 hover:bg-slate-50 dark:hover:bg-slate-900/70'
                                )}
                            >
                                {hasChildren ? (
                                    <button
                                        type="button"
                                        onClick={() => toggleExpand(currentPath, levelIdx)}
                                        className="inline-flex items-center text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 shrink-0"
                                        aria-label={`Expand ${level} ${itemName}`}
                                    >
                                        {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                                    </button>
                                ) : (
                                    <span className="w-3.5 shrink-0" />
                                )}
                                <input
                                    type="checkbox"
                                    checked={selected}
                                    disabled={isImmutable}
                                    onChange={() => toggleSelect(currentPath, levelIdx)}
                                    aria-label={`Select ${level} ${itemName}`}
                                />
                                <button
                                    type="button"
                                    onClick={() =>
                                        hasChildren
                                            ? toggleExpand(currentPath, levelIdx)
                                            : toggleSelect(currentPath, levelIdx)
                                    }
                                    className="inline-flex items-center gap-1.5 flex-1 text-left min-w-0"
                                >
                                    <Icon
                                        size={12}
                                        className={cn(levelIdx === 0 ? 'text-blue-500' : 'text-slate-400', 'shrink-0')}
                                    />
                                    <span className="font-mono text-slate-800 dark:text-slate-200 truncate">
                                        {itemName}
                                    </span>
                                </button>
                                {hasChildren && !isImmutable && (
                                    <button
                                        type="button"
                                        onClick={(e) => handleRefreshContainer(e, currentPath, levelIdx)}
                                        disabled={isRefreshing}
                                        title={`Refresh ${level} ${itemName}`}
                                        aria-label={`Refresh ${level} ${itemName}`}
                                        className="p-1 rounded-md text-slate-400 hover:text-blue-500 hover:bg-blue-500/10 transition-colors shrink-0 opacity-70 group-hover:opacity-100 disabled:opacity-100"
                                    >
                                        <RefreshCw size={12} className={cn(isRefreshing && 'animate-spin text-blue-500')} />
                                    </button>
                                )}
                            </div>

                            {isOpen && hasChildren && (
                                <div className="ml-[22px] pl-4 pr-2 pb-1.5 border-l border-slate-200 dark:border-slate-800 space-y-1">
                                    {!isLeafContainer
                                        ? renderLevelNodes(currentPath, levelIdx + 1)
                                        : activeLeaves.map((leaf) => {
                                              const leafKey = `${key}->${leaf}`;
                                              const allLeafItems = itemsByKey[leafKey] || [];
                                              const leafLimit = getVisibleLimit(leafKey);
                                              const leafItems = allLeafItems.slice(0, leafLimit);
                                              const leafRemaining = allLeafItems.length - leafItems.length;
                                              const leafLoading = Boolean(loadingKeys[leafKey]);
                                              const LeafIcon = LEVEL_ICONS[leaf] || Layers;
                                              const plural = LEVEL_PLURAL[leaf];

                                              if (leafLoading) {
                                                  return (
                                                      <div key={leaf} className="flex items-center gap-2 text-xs text-slate-400 py-1">
                                                          <Loader2 size={12} className="animate-spin" />
                                                          <span>Loading {plural}...</span>
                                                      </div>
                                                  );
                                              }
                                              if (allLeafItems.length === 0) return null;

                                              return (
                                                  <div key={leaf} className="py-1 space-y-1">
                                                      <span className="text-xs font-medium text-slate-400">
                                                          {levelLabels[leaf]} ({allLeafItems.length})
                                                      </span>
                                                      <div className="flex flex-wrap gap-1.5">
                                                          {leafItems.map((rawLeaf) => {
                                                              const lname = extractItemName(rawLeaf);
                                                              if (!lname) return null;
                                                              const active = Boolean(
                                                                  selEntry &&
                                                                      Array.isArray(selEntry[plural]) &&
                                                                      selEntry[plural].includes(lname)
                                                              );
                                                              return (
                                                                  <button
                                                                      key={lname}
                                                                      type="button"
                                                                      disabled={!selected || isImmutable}
                                                                      onClick={() => toggleLeafValue(currentPath, leaf, lname)}
                                                                      className={cn(
                                                                          'inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-mono border transition-colors',
                                                                          !selected && 'opacity-50 cursor-not-allowed',
                                                                          active
                                                                              ? 'bg-blue-600 text-white border-blue-600'
                                                                              : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-400 hover:border-blue-500/50'
                                                                      )}
                                                                  >
                                                                      <LeafIcon size={12} />
                                                                      {lname}
                                                                  </button>
                                                              );
                                                          })}
                                                      </div>
                                                      {leafRemaining > 0 && (
                                                          <button
                                                              type="button"
                                                              onClick={() => showMoreItems(leafKey)}
                                                              className="text-xs font-semibold text-blue-600 dark:text-blue-400 hover:underline pt-0.5"
                                                          >
                                                              Show {Math.min(maxVisibleItems, leafRemaining)} more ({leafRemaining} remaining)
                                                          </button>
                                                      )}
                                                  </div>
                                              );
                                          })}
                                </div>
                            )}
                        </div>
                    );
                })}
                {remainingCount > 0 && (
                    <button
                        type="button"
                        onClick={() => showMoreItems(fetchKey)}
                        className="w-full py-2 px-3 text-left text-xs font-semibold text-blue-600 dark:text-blue-400 hover:bg-slate-50 dark:hover:bg-slate-900/60"
                    >
                        Show {Math.min(maxVisibleItems, remainingCount)} more {LEVEL_PLURAL[level]} ({remainingCount} remaining)
                    </button>
                )}
            </>
        );
    };

    const rootItems = rootLevel ? itemsByKey[`root:${rootLevel}`] || [] : [];
    const rootLoading = rootLevel ? Boolean(loadingKeys[`root:${rootLevel}`]) : false;

    return (
        <div
            className={cn(
                'rounded-2xl border p-4 space-y-4',
                darkMode
                    ? 'bg-slate-900/30 border-slate-800'
                    : 'bg-slate-50/70 border-slate-200',
                (hasError || scopeError) && 'border-rose-500/60'
            )}
        >
            {/* Source Cluster / Instance Selector */}
            <div className="space-y-1.5">
                <label className="dxc-label flex items-center gap-1.5">
                    <Database size={14} className="text-blue-500" />
                    <span>{sourceLabel}</span>
                    {required && <span className="text-rose-500">*</span>}
                </label>
                <Select
                    value={selectedSourceOption}
                    onChange={handleSourceChange}
                    options={selectOptions}
                    isDisabled={isImmutable || isSourceImmutable}
                    isClearable={!required}
                    placeholder={`Select ${sourceLabel.toLowerCase()}...`}
                    styles={getSelectStyles(darkMode, Boolean(sourceError))}
                    classNamePrefix="react-select"
                />
                {sourceError && <p className="text-xs text-rose-500 px-1">{sourceError}</p>}
            </div>

            {/* Scope Header, Sync Status & Segmented Mode Toggle */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-200 dark:border-slate-800">
                <div className="flex flex-wrap items-center gap-2">
                    <span className="dxc-label">{scopeLabel}</span>
                    {entries.length > 0 && (
                        <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 tabular-nums">
                            {entries.length} selected
                        </span>
                    )}
                    {sourceId && mode !== 'all' && (
                        <button
                            type="button"
                            onClick={handleFullSync}
                            disabled={syncingAll || isImmutable}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium text-slate-500 hover:text-blue-600 hover:bg-blue-500/10 transition-colors disabled:opacity-60"
                            title="Sync full metadata cache"
                        >
                            <RefreshCw size={12} className={cn(syncingAll && 'animate-spin')} />
                            <span>{syncingAll ? 'Syncing...' : formatRelativeSync(syncStatus?.last_synced_at)}</span>
                        </button>
                    )}
                </div>
                <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                    {allowAll && (
                        <button
                            type="button"
                            disabled={isImmutable}
                            onClick={() => setMode('all')}
                            className={cn(
                                'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap',
                                mode === 'all'
                                    ? 'bg-blue-600 text-white shadow-sm'
                                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                            )}
                        >
                            All
                        </button>
                    )}
                    <button
                        type="button"
                        disabled={isImmutable}
                        onClick={() => setMode('include')}
                        className={cn(
                            'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap',
                            mode === 'include'
                                ? 'bg-blue-600 text-white shadow-sm'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        )}
                    >
                        Include (ON)
                    </button>
                    {allowExclude && (
                        <button
                            type="button"
                            disabled={isImmutable}
                            onClick={() => setMode('exclude')}
                            className={cn(
                                'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap',
                                mode === 'exclude'
                                    ? 'bg-blue-600 text-white shadow-sm'
                                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                            )}
                        >
                            Exclude
                        </button>
                    )}
                </div>
            </div>

            {/* Search & Tree / Flat Results */}
            {mode !== 'all' && (
                <div className="space-y-3">
                    {sourceId && (
                        <div className="dxc-search-box py-1.5 px-3">
                            <Search size={14} className="text-slate-400 shrink-0" />
                            <input
                                type="text"
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                                placeholder={`Search ${activeContainers.map((l) => LEVEL_PLURAL[l]).join(', ')}...`}
                                className="bg-transparent text-sm focus:outline-none w-full"
                                aria-label="Filter database objects"
                            />
                            {searchQuery && (
                                <button
                                    type="button"
                                    onClick={() => setSearchQuery('')}
                                    aria-label="Clear search"
                                    className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                                >
                                    <X size={14} />
                                </button>
                            )}
                        </div>
                    )}

                    {discoveryError && (
                        <p className="text-xs text-amber-600 dark:text-amber-400">{discoveryError}</p>
                    )}

                    {normalizedQuery ? (
                        <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 divide-y divide-slate-100 dark:divide-slate-800/70">
                            {searching ? (
                                <div className="flex items-center gap-2 text-xs text-slate-500 py-3 px-3">
                                    <Loader2 size={12} className="animate-spin" />
                                    <span>Searching metadata cache...</span>
                                </div>
                            ) : !searchResults || searchResults.length === 0 ? (
                                <div className="text-xs text-slate-400 py-3 px-3">
                                    No matching objects in cache. Click Sync to refresh metadata.
                                </div>
                            ) : (
                                <>
                                    {searchResults.map((res) => {
                                        const ResIcon = LEVEL_ICONS[res.object_type] || Database;
                                        const resPath = activeContainers
                                            .map((lvl) => (res[lvl] ? { level: lvl, value: res[lvl] } : null))
                                            .filter(Boolean);
                                        const checked = isSelected(resPath);
                                        return (
                                            <label
                                                key={`${res.object_type}:${res.full_path}`}
                                                className="flex items-center gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-900"
                                            >
                                                <input
                                                    type="checkbox"
                                                    checked={checked}
                                                    disabled={isImmutable}
                                                    onChange={() => toggleSearchResult(res)}
                                                />
                                                <ResIcon size={12} className="text-blue-500 shrink-0" />
                                                <span className="font-mono text-slate-800 dark:text-slate-200 flex-1 truncate">
                                                    {res.full_path}
                                                </span>
                                                <span className="px-2 py-0.5 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 uppercase">
                                                    {res.object_type}
                                                </span>
                                            </label>
                                        );
                                    })}
                                    {searchHasMore && (
                                        <div className="px-3 py-2 text-xs text-slate-500 bg-slate-50 dark:bg-slate-900/60">
                                            Showing first {searchResults.length} matches — refine search to narrow results.
                                        </div>
                                    )}
                                </>
                            )}
                        </div>
                    ) : (
                        <>
                            {rootLoading && (
                                <div className="flex items-center gap-2 text-xs text-slate-500">
                                    <Loader2 size={12} className="animate-spin" /> Discovering metadata...
                                </div>
                            )}
                            {rootItems.length > 0 && (
                                <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 divide-y divide-slate-100 dark:divide-slate-800/70">
                                    {renderLevelNodes([], 0)}
                                </div>
                            )}
                        </>
                    )}

                    {allowManualEntry && !isImmutable && rootLevel && (
                        <div className="flex flex-col sm:flex-row gap-2 items-stretch sm:items-center">
                            {activeContainers.map((lvl) => (
                                <input
                                    key={lvl}
                                    type="text"
                                    placeholder={levelLabels[lvl].toLowerCase()}
                                    value={manualRow[lvl] || ''}
                                    onChange={(e) => setManualRow((r) => ({ ...r, [lvl]: e.target.value }))}
                                    className="dxc-input h-[42px] font-mono flex-1"
                                />
                            ))}
                            {activeLeaves.map((leaf) => (
                                <input
                                    key={leaf}
                                    type="text"
                                    placeholder={`${LEVEL_PLURAL[leaf]} (a,b)`}
                                    value={manualRow[leaf] || ''}
                                    onChange={(e) => setManualRow((r) => ({ ...r, [leaf]: e.target.value }))}
                                    className="dxc-input h-[42px] font-mono flex-1"
                                />
                            ))}
                            <button
                                type="button"
                                onClick={addManualEntry}
                                className="dxc-btn-primary h-[42px] w-[42px] shrink-0"
                                title="Add entry"
                                aria-label="Add object selection entry"
                            >
                                <Plus size={16} />
                            </button>
                        </div>
                    )}

                    {entries.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                            {entries.map((e, idx) => (
                                <span
                                    key={`${formatEntryLabel(e)}-${idx}`}
                                    className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold font-mono bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                                >
                                    {formatEntryLabel(e)}
                                    {!isImmutable && (
                                        <button
                                            type="button"
                                            onClick={() => removeEntryAt(idx)}
                                            className="hover:text-rose-500"
                                            aria-label={`Remove ${formatEntryLabel(e)}`}
                                        >
                                            <Trash2 size={12} />
                                        </button>
                                    )}
                                </span>
                            ))}
                        </div>
                    )}
                </div>
            )}

            {scopeError && <p className="text-xs text-rose-500 px-1">{scopeError}</p>}
        </div>
    );
});

DbObjectSelectionWidget.displayName = 'DbObjectSelectionWidget';

export default DbObjectSelectionWidget;
