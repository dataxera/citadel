// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useCallback, useEffect, useState } from 'react';
import { History, RefreshCw } from 'lucide-react';
import apiClient from '../services/api';
import MultiStepTaskWidget from './MultiStepTaskWidget';
import { cn } from '../utils/cn';
import { getStatusStyle } from '../utils/statusStyles';

const formatDateTime = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
};

const formatDuration = (startedAt, completedAt) => {
    if (!startedAt) return '—';
    const start = new Date(startedAt);
    const end = completedAt ? new Date(completedAt) : new Date();
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return '—';
    const secs = Math.max(0, Math.round((end - start) / 1000));
    if (secs < 60) return `${secs}s`;
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${mins}m ${rem}s`;
};

/**
 * Reusable historical background task run tracker card.
 * Fetches runs from /api/v1/background-task-runs and renders expandable MultiStepTaskWidget details.
 */
const BackgroundTaskHistoryCard = ({
    id = 'background-task-history-card',
    taskType,
    resourceType,
    resourceId,
    title = 'Background Task History',
    subtitle = 'Historical multi-step task executions and step states',
    emptyText = 'No background task runs recorded yet.',
    refreshKey,
    limit = 25,
    onResume,
    resuming = false,
    allowResumeInProgress = false,
    renderRunMeta,
    renderRunDetails,
}) => {
    const [runs, setRuns] = useState([]);
    const [loading, setLoading] = useState(false);
    const [toggledRuns, setToggledRuns] = useState({});

    const fetchRuns = useCallback(async () => {
        if (!resourceId && !taskType && !resourceType) return;
        setLoading(true);
        try {
            const params = { limit };
            if (taskType) params.task_type = taskType;
            if (resourceType) params.resource_type = resourceType;
            if (resourceId) params.resource_id = resourceId;
            const res = await apiClient.get('/background-task-runs', { params });
            setRuns(res.data?.data || []);
        } catch (err) {
            console.error('Failed to fetch background task runs:', err);
        } finally {
            setLoading(false);
        }
    }, [taskType, resourceType, resourceId, limit]);

    useEffect(() => {
        fetchRuns();
    }, [fetchRuns, refreshKey]);

    return (
        <div
            id={id}
            className="rounded-xl border border-slate-200 dark:border-slate-700/60 bg-white dark:bg-slate-900/40 p-5 space-y-4"
        >
            <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-2.5">
                    <History className="w-5 h-5 text-indigo-500 dark:text-indigo-400" />
                    <div>
                        <h4 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {title}
                        </h4>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                            {subtitle}
                        </p>
                    </div>
                </div>
                <button
                    id={`${id}-refresh-btn`}
                    type="button"
                    onClick={fetchRuns}
                    disabled={loading}
                    className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center gap-1.5 transition-colors disabled:opacity-50"
                >
                    <RefreshCw className={cn('w-3.5 h-3.5', loading && 'animate-spin')} />
                    Refresh
                </button>
            </div>

            {runs.length === 0 ? (
                <div className="text-xs text-slate-500 dark:text-slate-400 py-2">
                    {emptyText}
                </div>
            ) : (
                <div className="space-y-3">
                    {runs.map((run, index) => {
                        const style = getStatusStyle(run.status);
                        const isLatestRun = index === 0;
                        const isActiveRun = run.status === 'in_progress' || run.status === 'error';
                        const isSelected =
                            toggledRuns[run.id] !== undefined ? toggledRuns[run.id] : isActiveRun;
                        const completedSteps = (run.steps || []).filter(
                            (s) => s.status === 'completed'
                        ).length;
                        const totalSteps = (run.steps || []).length;

                        return (
                            <div
                                key={run.id}
                                id={`background-task-run-${run.id}`}
                                className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 p-3.5 space-y-3"
                            >
                                <div className="flex flex-wrap items-center justify-between gap-3">
                                    <div className="flex items-center gap-3">
                                        <span className={cn('dxc-badge text-xs', style.badge)}>
                                            <span className={cn('w-1.5 h-1.5 rounded-full', style.dot)} />
                                            {run.status}
                                        </span>
                                        <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                                            Run #{run.id} · {run.operation}
                                        </span>
                                        {renderRunMeta ? renderRunMeta(run) : null}
                                        <span className="text-xs text-slate-500 dark:text-slate-400 font-mono">
                                            {completedSteps}/{totalSteps} steps
                                        </span>
                                    </div>

                                    <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
                                        <span>Started: {formatDateTime(run.started_at)}</span>
                                        <span>Duration: {formatDuration(run.started_at, run.completed_at)}</span>
                                        {run.triggered_by && (
                                            <span>By: {run.triggered_by}</span>
                                        )}
                                        <button
                                            type="button"
                                            onClick={() =>
                                                setToggledRuns((prev) => ({
                                                    ...prev,
                                                    [run.id]: !isSelected,
                                                }))
                                            }
                                            className="px-2.5 py-1 rounded border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                                        >
                                            {isSelected ? 'Hide Steps' : 'View Steps'}
                                        </button>
                                    </div>
                                </div>

                                {renderRunDetails ? renderRunDetails(run) : null}

                                {isSelected && (
                                    <MultiStepTaskWidget
                                        id={`background-task-run-steps-${run.id}`}
                                        status={run.status}
                                        title={`Run #${run.id} Steps`}
                                        subtitle={run.error || (run.completed_at ? `Completed ${formatDateTime(run.completed_at)}` : `Started ${formatDateTime(run.started_at)}`)}
                                        steps={run.steps || []}
                                        stepIdPrefix={`bg-run-${run.id}-step`}
                                        onResume={
                                            isActiveRun && isLatestRun && onResume
                                                ? () => onResume(run)
                                                : undefined
                                        }
                                        resuming={resuming}
                                        allowResumeInProgress={allowResumeInProgress}
                                    />
                                )}
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
};

export default BackgroundTaskHistoryCard;
