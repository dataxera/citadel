// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    History,
    RotateCcw,
    ChevronDown,
    ChevronRight,
    Clock,
    User,
    Loader2,
    AlertTriangle,
    CheckCircle2,
} from 'lucide-react';
import apiClient from '../../services/api';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import Modal from '../Modal';

const ACTION_BADGES = {
    create: {
        label: 'Created',
        className: 'bg-emerald-500/10 text-emerald-500 border-emerald-500/20',
    },
    update: {
        label: 'Updated',
        className: 'bg-blue-500/10 text-blue-500 border-blue-500/20',
    },
    rollback: {
        label: 'Rolled Back',
        className: 'bg-amber-500/10 text-amber-500 border-amber-500/20',
    },
};

/**
 * Formats a field value for display in the version diff viewer,
 * masking redacted secrets and serializing objects cleanly.
 */
const formatDiffValue = (value) => {
    if (value === '__REDACTED__') return '••••••••';
    if (value === null || value === undefined || value === '') return '(empty)';
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    if (typeof value === 'object') {
        if (Array.isArray(value) && value.length === 0) return '[]';
        try {
            return JSON.stringify(value, null, 2);
        } catch {
            return String(value);
        }
    }
    return String(value);
};

/**
 * Formats an ISO timestamp string to a readable local date-time.
 */
const formatTimestamp = (ts) => {
    if (!ts) return '';
    try {
        const d = new Date(ts);
        if (isNaN(d.getTime())) return String(ts);
        return d.toLocaleString();
    } catch {
        return String(ts);
    }
};

/**
 * Version History tab for platform services.
 * Displays immutable configuration snapshots, field diffs against current state,
 * and allows rolling back to any previous version.
 */
const VersionHistoryTab = ({
    darkMode = true,
    entityPath,
    platformId,
    isActive = false,
    canUpdate = false,
    onRollbackSuccess,
}) => {
    const [versions, setVersions] = useState([]);
    const [loading, setLoading] = useState(true);
    const [expandedVersion, setExpandedVersion] = useState(null);
    const [versionDetails, setVersionDetails] = useState({});
    const [loadingDetail, setLoadingDetail] = useState(null);
    const [confirmVersion, setConfirmVersion] = useState(null);
    const [isRollingBack, setIsRollingBack] = useState(false);

    const { showSuccess, showError } = useNotification();

    const fetchVersions = useCallback(async () => {
        if (!entityPath || !platformId) return;
        setLoading(true);
        try {
            const response = await apiClient.get(`${entityPath}/${platformId}/_versions`);
            setVersions(response.data?.data || []);
        } catch (err) {
            showError(`Failed to load version history: ${err.message}`);
        } finally {
            setLoading(false);
        }
    }, [entityPath, platformId, showError]);

    useEffect(() => {
        fetchVersions();
        setExpandedVersion(null);
        setVersionDetails({});
    }, [fetchVersions]);

    const handleToggleExpand = async (versionNum) => {
        if (expandedVersion === versionNum) {
            setExpandedVersion(null);
            return;
        }
        setExpandedVersion(versionNum);
        if (!versionDetails[versionNum]) {
            setLoadingDetail(versionNum);
            try {
                const response = await apiClient.get(
                    `${entityPath}/${platformId}/_versions/${versionNum}`
                );
                if (response.data?.data) {
                    setVersionDetails((prev) => ({
                        ...prev,
                        [versionNum]: response.data.data,
                    }));
                }
            } catch (err) {
                showError(`Failed to load version ${versionNum} details: ${err.message}`);
            } finally {
                setLoadingDetail(null);
            }
        }
    };

    const handleConfirmRollback = async () => {
        if (!confirmVersion) return;
        setIsRollingBack(true);
        try {
            const response = await apiClient.post(`${entityPath}/${platformId}/_rollback`, {
                version: confirmVersion.version,
            });
            const newVer = response.data?.version;
            showSuccess(
                `Rolled back to v${confirmVersion.version}${newVer ? ` (recorded as v${newVer})` : ''}`
            );
            setConfirmVersion(null);
            setVersionDetails({});
            setExpandedVersion(null);
            await fetchVersions();
            if (onRollbackSuccess) {
                await onRollbackSuccess();
            }
        } catch (err) {
            const detail = err.response?.data?.detail;
            const msg =
                typeof detail === 'string'
                    ? detail
                    : err.response?.data?.message || err.message;
            showError(`Failed to roll back: ${msg}`);
        } finally {
            setIsRollingBack(false);
        }
    };

    return (
        <div className="dxc-version-history-tab dxc-panel animate-in fade-in slide-in-from-top-4 duration-500">
            <div
                className={cn(
                    'p-4 border-b flex items-center justify-between',
                    darkMode ? 'border-slate-800 bg-slate-950/30' : 'border-slate-200 bg-slate-50'
                )}
            >
                <div className="flex items-center gap-3">
                    <div className="p-2 bg-blue-500/10 text-blue-400 rounded-lg">
                        <History size={18} />
                    </div>
                    <div>
                        <h4 className="text-base font-bold tracking-wider leading-none text-slate-900 dark:text-white">
                            Version History
                        </h4>
                        <p className="text-xs text-slate-500 mt-1">
                            Inspect configuration edits and roll back to a previous version.
                        </p>
                    </div>
                </div>
            </div>

            <div className="p-6">
                {loading ? (
                    <div className="flex items-center justify-center py-12 gap-3 text-slate-500">
                        <Loader2 size={20} className="animate-spin text-blue-500" />
                        <span className="text-sm font-medium">Loading version history...</span>
                    </div>
                ) : versions.length === 0 ? (
                    <div className="text-center py-12 text-slate-500 text-sm">
                        No configuration versions recorded yet.
                    </div>
                ) : (
                    <div className="space-y-3">
                        {versions.map((ver) => {
                            const badge = ACTION_BADGES[ver.action] || ACTION_BADGES.update;
                            const isExpanded = expandedVersion === ver.version;
                            const detail = versionDetails[ver.version];
                            const diffEntries = detail?.diff_from_current
                                ? Object.entries(detail.diff_from_current)
                                : [];

                            return (
                                <div
                                    key={ver.version}
                                    className={cn(
                                        'dxc-version-item rounded-xl border transition-all',
                                        darkMode
                                            ? 'border-slate-800 bg-slate-900/40'
                                            : 'border-slate-200 bg-white'
                                    )}
                                >
                                    <div className="p-4 flex flex-wrap items-center justify-between gap-4">
                                        <div className="flex items-start gap-3 min-w-0 flex-1">
                                            <button
                                                type="button"
                                                onClick={() => handleToggleExpand(ver.version)}
                                                className="mt-0.5 p-1 rounded hover:bg-slate-200/50 dark:hover:bg-slate-800 text-slate-400 transition-colors cursor-pointer"
                                                title={isExpanded ? 'Collapse diff' : 'Inspect changes'}
                                            >
                                                {isExpanded ? (
                                                    <ChevronDown size={16} />
                                                ) : (
                                                    <ChevronRight size={16} />
                                                )}
                                            </button>
                                            <div className="min-w-0 flex-1 space-y-1.5">
                                                <div className="flex flex-wrap items-center gap-2">
                                                    <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                                                        v{ver.version}
                                                    </span>
                                                    <span
                                                        className={cn(
                                                            'px-2 py-0.5 rounded-full text-[11px] font-semibold border',
                                                            badge.className
                                                        )}
                                                    >
                                                        {badge.label}
                                                    </span>
                                                    {ver.is_current && (
                                                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/15 text-emerald-500 border border-emerald-500/30">
                                                            <CheckCircle2 size={11} />
                                                            Current
                                                        </span>
                                                    )}
                                                    {ver.change_summary && (
                                                        <span className="text-sm text-slate-600 dark:text-slate-300 truncate">
                                                            {ver.change_summary}
                                                        </span>
                                                    )}
                                                </div>
                                                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500">
                                                    <span className="inline-flex items-center gap-1">
                                                        <Clock size={12} />
                                                        {formatTimestamp(ver.created)}
                                                    </span>
                                                    {ver.created_by && (
                                                        <span className="inline-flex items-center gap-1">
                                                            <User size={12} />
                                                            {ver.created_by}
                                                        </span>
                                                    )}
                                                    {Array.isArray(ver.changed_fields) &&
                                                        ver.changed_fields.length > 0 && (
                                                            <div className="flex flex-wrap gap-1.5">
                                                                {ver.changed_fields.map((field) => (
                                                                    <span
                                                                        key={field}
                                                                        className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono text-[11px] text-slate-600 dark:text-slate-300"
                                                                    >
                                                                        {field}
                                                                    </span>
                                                                ))}
                                                            </div>
                                                        )}
                                                </div>
                                            </div>
                                        </div>

                                        <div className="flex items-center gap-2 shrink-0">
                                            <button
                                                type="button"
                                                onClick={() => handleToggleExpand(ver.version)}
                                                className="dxc-btn-secondary px-3 py-1.5 text-xs"
                                            >
                                                {isExpanded ? 'HIDE DIFF' : 'VIEW DIFF'}
                                            </button>
                                            {canUpdate && !ver.is_current && (
                                                <button
                                                    type="button"
                                                    onClick={() => setConfirmVersion(ver)}
                                                    className="dxc-rollback-btn px-3 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider bg-amber-500/10 hover:bg-amber-500/20 text-amber-500 border border-amber-500/30 flex items-center gap-1.5 transition-colors cursor-pointer"
                                                >
                                                    <RotateCcw size={13} />
                                                    Rollback
                                                </button>
                                            )}
                                        </div>
                                    </div>

                                    {isExpanded && (
                                        <div
                                            className={cn(
                                                'border-t p-4',
                                                darkMode
                                                    ? 'border-slate-800 bg-slate-950/50'
                                                    : 'border-slate-200 bg-slate-50/70'
                                            )}
                                        >
                                            {loadingDetail === ver.version ? (
                                                <div className="flex items-center gap-2 text-xs text-slate-500 py-2">
                                                    <Loader2 size={14} className="animate-spin" />
                                                    Loading diff...
                                                </div>
                                            ) : ver.is_current ? (
                                                <div className="text-xs text-slate-500">
                                                    This is the active current configuration.
                                                </div>
                                            ) : diffEntries.length === 0 ? (
                                                <div className="text-xs text-slate-500">
                                                    No differences compared to the current configuration.
                                                </div>
                                            ) : (
                                                <div className="space-y-2">
                                                    <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                                                        Differences vs Current Configuration
                                                    </div>
                                                    <div className="overflow-x-auto">
                                                        <table className="w-full text-xs font-mono border-collapse">
                                                            <thead>
                                                                <tr className="text-left text-slate-500 border-b border-slate-200 dark:border-slate-800">
                                                                    <th className="py-1.5 pr-4">Field</th>
                                                                    <th className="py-1.5 pr-4">v{ver.version} Value</th>
                                                                    <th className="py-1.5">Current Value</th>
                                                                </tr>
                                                            </thead>
                                                            <tbody>
                                                                {diffEntries.map(([field, vals]) => (
                                                                    <tr
                                                                        key={field}
                                                                        className="border-b last:border-b-0 border-slate-200/60 dark:border-slate-800/60"
                                                                    >
                                                                        <td className="py-2 pr-4 font-semibold text-slate-700 dark:text-slate-300 align-top">
                                                                            {field}
                                                                        </td>
                                                                        <td className="py-2 pr-4 text-emerald-600 dark:text-emerald-400 whitespace-pre-wrap break-all align-top">
                                                                            {formatDiffValue(vals.target)}
                                                                        </td>
                                                                        <td className="py-2 text-rose-600 dark:text-rose-400 whitespace-pre-wrap break-all align-top">
                                                                            {formatDiffValue(vals.current)}
                                                                        </td>
                                                                    </tr>
                                                                ))}
                                                            </tbody>
                                                        </table>
                                                    </div>
                                                </div>
                                            )}
                                        </div>
                                    )}
                                </div>
                            );
                        })}
                    </div>
                )}
            </div>

            {confirmVersion && (
                <Modal
                    isOpen={Boolean(confirmVersion)}
                    onClose={() => !isRollingBack && setConfirmVersion(null)}
                    title={`Confirm Rollback to v${confirmVersion.version}`}
                    maxWidth="max-w-lg"
                >
                    <div className="space-y-4">
                        <div className="flex items-start gap-3 p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-500">
                            <AlertTriangle size={20} className="shrink-0 mt-0.5" />
                            <div className="text-sm space-y-1">
                                <p className="font-semibold">
                                    Restore configuration from v{confirmVersion.version}
                                </p>
                                <p className="text-xs opacity-90">
                                    {isActive
                                        ? 'This service is currently active. Rolling back will automatically redeploy the service to Kubernetes with the restored configuration.'
                                        : 'This will update the stored configuration in the database without deploying.'}
                                </p>
                            </div>
                        </div>

                        <div className="flex justify-end gap-3 pt-2">
                            <button
                                type="button"
                                disabled={isRollingBack}
                                onClick={() => setConfirmVersion(null)}
                                className="dxc-btn-secondary px-4 py-2 text-sm"
                            >
                                CANCEL
                            </button>
                            <button
                                type="button"
                                disabled={isRollingBack}
                                onClick={handleConfirmRollback}
                                className="px-4 py-2 rounded-lg text-sm font-bold bg-amber-500 hover:bg-amber-600 text-white flex items-center gap-2 transition-colors disabled:opacity-50 cursor-pointer"
                            >
                                {isRollingBack ? (
                                    <>
                                        <Loader2 size={15} className="animate-spin" />
                                        ROLLING BACK...
                                    </>
                                ) : (
                                    <>
                                        <RotateCcw size={15} />
                                        ROLLBACK TO v{confirmVersion.version}
                                    </>
                                )}
                            </button>
                        </div>
                    </div>
                </Modal>
            )}
        </div>
    );
};

export default VersionHistoryTab;
