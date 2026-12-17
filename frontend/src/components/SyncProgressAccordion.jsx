// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import {
    AlertCircle,
    CheckCircle2,
    ChevronDown,
    Clock,
    Loader2,
    RefreshCw,
} from 'lucide-react';
import { cn } from '../utils/cn';

/**
 * Shared collapsible progress accordion for background sync and deployment workflows
 * (used across Kubernetes Clusters, Projects, and Data Platforms).
 */
const SyncProgressAccordion = ({
    id,
    toggleId,
    status = 'completed',
    title,
    subtitle,
    completedCount = 0,
    totalCount = 0,
    progressPercent: progressPercentProp,
    steps = [],
    onResume,
    resuming = false,
    resumeId,
    allowResumeInProgress = false,
}) => {
    const [manualExpanded, setManualExpanded] = useState(null);
    const isError = status === 'error' || status === 'failed';
    const canResume = Boolean(onResume) && (isError || (allowResumeInProgress && status === 'in_progress'));
    const isExpanded = manualExpanded !== null ? manualExpanded : status !== 'completed';
    const progressPercent =
        progressPercentProp !== undefined
            ? progressPercentProp
            : totalCount > 0
                ? Math.round((completedCount / totalCount) * 100)
                : 0;

    return (
        <div
            id={id}
            className="px-4 py-3 bg-white dark:bg-slate-800/90 rounded-xl border border-slate-200 dark:border-slate-700 space-y-3"
        >
            <div
                role="button"
                tabIndex={0}
                id={toggleId}
                onClick={() => setManualExpanded(!isExpanded)}
                onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setManualExpanded(!isExpanded);
                    }
                }}
                aria-expanded={isExpanded}
                className="flex flex-wrap items-center justify-between gap-2 cursor-pointer select-none"
            >
                <div className="flex items-center gap-2 min-w-0">
                    {status === 'in_progress' && (
                        <Loader2 size={16} className="text-indigo-500 animate-spin shrink-0" />
                    )}
                    {status === 'completed' && (
                        <CheckCircle2 size={16} className="text-emerald-500 shrink-0" />
                    )}
                    {isError && (
                        <AlertCircle size={16} className="text-rose-500 shrink-0" />
                    )}
                    <span className="text-sm font-semibold text-slate-800 dark:text-slate-100 truncate">
                        {title}
                    </span>
                </div>

                <div className="flex items-center gap-3 shrink-0">
                    {canResume && (
                        <button
                            type="button"
                            id={resumeId}
                            onClick={(e) => {
                                e.stopPropagation();
                                onResume();
                            }}
                            disabled={resuming}
                            title="Resume any interrupted tasks"
                            className="dxc-btn-secondary min-h-[30px] py-1 px-2.5 text-xs flex items-center gap-1.5 disabled:opacity-60"
                        >
                            <RefreshCw size={12} className={resuming ? 'animate-spin' : ''} />
                            {resuming ? 'Resuming...' : 'Resume'}
                        </button>
                    )}
                    <span className="text-xs font-mono font-semibold text-slate-500 dark:text-slate-400">
                        {completedCount}/{totalCount} ({progressPercent}%)
                    </span>
                    <ChevronDown
                        size={16}
                        className={cn(
                            'text-slate-400 transition-transform duration-200',
                            isExpanded ? 'rotate-180' : ''
                        )}
                    />
                </div>
            </div>

            {isExpanded && (
                <>
                    {subtitle && (
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                            {subtitle}
                        </p>
                    )}

                    <div className="h-2 w-full bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
                        <div
                            className={cn(
                                'h-full transition-all duration-500 rounded-full',
                                isError
                                    ? 'bg-rose-500'
                                    : status === 'completed'
                                        ? 'bg-emerald-500'
                                        : 'bg-indigo-500'
                            )}
                            style={{ width: `${progressPercent}%` }}
                        />
                    </div>

                    {steps.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-0.5">
                            {steps.map((step) => {
                                const isDone = step.status === 'completed';
                                const isRunning =
                                    step.status === 'running' ||
                                    step.status === 'deploying' ||
                                    step.status === 'creating' ||
                                    step.status === 'provisioning';
                                const isFailed = step.status === 'failed' || step.status === 'error';
                                const isWaiting = step.status === 'waiting_ready';
                                const chipClass = cn(
                                    'px-2.5 py-1 rounded-lg text-xs font-semibold border inline-flex items-center gap-1.5 transition-all',
                                    isDone && 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400',
                                    isRunning && 'bg-indigo-500/10 border-indigo-500/20 text-indigo-600 dark:text-indigo-400',
                                    isWaiting && 'bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400',
                                    isFailed && 'bg-rose-500/10 border-rose-500/30 text-rose-600 dark:text-rose-400',
                                    !isDone && !isRunning && !isWaiting && !isFailed && 'bg-slate-100 dark:bg-slate-700/50 border-slate-200 dark:border-slate-600 text-slate-500 dark:text-slate-400',
                                    step.onClick && 'cursor-pointer hover:brightness-95 dark:hover:brightness-110',
                                    isFailed && step.onClick && 'underline decoration-rose-400/50 underline-offset-2'
                                );

                                const icon = isRunning ? (
                                    <Loader2 size={12} className="animate-spin" />
                                ) : isDone ? (
                                    <CheckCircle2 size={12} />
                                ) : isFailed ? (
                                    <AlertCircle size={12} />
                                ) : (
                                    <Clock size={12} />
                                );

                                if (step.onClick) {
                                    return (
                                        <button
                                            key={step.key}
                                            type="button"
                                            id={step.id}
                                            onClick={step.onClick}
                                            title={step.title || 'Click to view task details & logs'}
                                            className={chipClass}
                                        >
                                            {icon}
                                            <span>{step.label}</span>
                                        </button>
                                    );
                                }

                                return (
                                    <span key={step.key} id={step.id} className={chipClass}>
                                        {icon}
                                        <span>{step.label}</span>
                                    </span>
                                );
                            })}
                        </div>
                    )}
                </>
            )}
        </div>
    );
};

export default SyncProgressAccordion;
