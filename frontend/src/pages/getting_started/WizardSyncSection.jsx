/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { AlertCircle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react';
import SyncProgressAccordion from '../../components/SyncProgressAccordion';

/**
 * Shared integration sync status banner and progress accordion for wizard prerequisite steps.
 */
const WizardSyncSection = ({
    idPrefix,
    needsSync,
    isSyncInProgress,
    isReady,
    syncState,
    configList,
    syncButtonLabel,
    needsSyncTitle,
    needsSyncDescription,
    readyMessage,
    inProgressFallback,
    completedTitle,
    errorTitle,
    onSync,
    onResume,
    resuming = false,
}) => {
    const hasSyncState = Boolean(syncState && syncState.total > 0);
    const syncStatus = syncState?.status;
    const syncTasks = syncState?.tasks || {};
    const completedCount = syncState?.completed || 0;
    const totalCount = syncState?.total || configList.length;
    const runningTasks = Object.values(syncTasks).filter((t) => t.status === 'running');

    const syncTitle =
        syncStatus === 'in_progress'
            ? runningTasks.length > 0
                ? `Syncing: ${runningTasks.map((t) => t.label).join(', ')}`
                : inProgressFallback
            : syncStatus === 'completed'
                ? completedTitle
                : errorTitle;

    const syncSteps = configList.reduce((acc, { key, name }) => {
        const task = syncTasks[key];
        if (!task) return acc;
        acc.push({
            key,
            id: `${idPrefix}-sync-task-${key}`,
            label: name,
            status: task.status,
        });
        return acc;
    }, []);

    return (
        <div className="space-y-3">
            {needsSync && !isSyncInProgress && (
                <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="flex items-start gap-3">
                        <AlertCircle size={18} className="text-amber-500 shrink-0 mt-0.5" />
                        <div>
                            <div className="text-sm font-bold text-amber-800 dark:text-amber-300">
                                {needsSyncTitle}
                            </div>
                            <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                                {needsSyncDescription}
                            </p>
                        </div>
                    </div>
                    <button
                        id={`${idPrefix}-sync-btn`}
                        type="button"
                        onClick={onSync}
                        className="shrink-0 bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 text-xs font-bold px-4 py-2 rounded-xl flex items-center gap-1.5 transition-colors"
                    >
                        <RefreshCw size={14} />
                        {syncButtonLabel}
                    </button>
                </div>
            )}

            {isSyncInProgress && !hasSyncState && (
                <div className="p-4 rounded-xl bg-blue-500/10 border border-blue-500/30 flex items-center gap-3 text-sm text-blue-700 dark:text-blue-300">
                    <Loader2 size={16} className="animate-spin shrink-0" />
                    <span className="font-semibold">{inProgressFallback}</span>
                </div>
            )}

            {hasSyncState && (
                <SyncProgressAccordion
                    id={`${idPrefix}-sync-progress`}
                    toggleId={`${idPrefix}-sync-accordion-toggle`}
                    status={syncState.status}
                    title={syncTitle}
                    completedCount={completedCount}
                    totalCount={totalCount}
                    steps={syncSteps}
                    onResume={onResume}
                    resuming={resuming}
                    resumeId={`${idPrefix}-resume-sync-btn`}
                />
            )}

            {isReady && !needsSync && !isSyncInProgress && !hasSyncState && (
                <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center gap-2.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 size={16} className="text-emerald-500 shrink-0" />
                    <span>{readyMessage}</span>
                </div>
            )}
        </div>
    );
};

export default WizardSyncSection;
