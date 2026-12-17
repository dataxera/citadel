// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import SyncProgressAccordion from './SyncProgressAccordion';
import Modal from './Modal';
import { cn } from '../utils/cn';

/**
 * Reusable multi-step background task progress widget.
 * Wraps SyncProgressAccordion with automatic step count/title derivation
 * and a built-in step details modal when a step chip is clicked.
 */
const MultiStepTaskWidget = ({
    id,
    toggleId,
    resumeId,
    status = 'in_progress',
    title,
    subtitle,
    steps = [],
    completedCount: completedCountProp,
    totalCount: totalCountProp,
    progressPercent,
    onResume,
    resuming = false,
    allowResumeInProgress = false,
    onStepClick,
    stepIdPrefix = 'task-step-chip',
}) => {
    const [selectedStep, setSelectedStep] = useState(null);

    const totalCount = totalCountProp !== undefined ? totalCountProp : steps.length;
    const completedCount =
        completedCountProp !== undefined
            ? completedCountProp
            : steps.filter((s) => s.status === 'completed').length;

    const normalizedSteps = steps.map((step) => ({
        key: step.key || step.id,
        id: step.id || `${stepIdPrefix}-${step.key}`,
        label: step.label || step.name || step.key,
        status: step.status || 'pending',
        title: step.title || step.message || 'Click to view step details',
        onClick: () => {
            if (onStepClick) {
                onStepClick(step);
            } else if (step.onClick) {
                step.onClick(step);
            } else {
                setSelectedStep(step);
            }
        },
    }));

    return (
        <>
            <SyncProgressAccordion
                id={id}
                toggleId={toggleId}
                status={status}
                title={title}
                subtitle={subtitle}
                completedCount={completedCount}
                totalCount={totalCount}
                progressPercent={progressPercent}
                steps={normalizedSteps}
                onResume={onResume}
                resuming={resuming}
                resumeId={resumeId}
                allowResumeInProgress={allowResumeInProgress}
            />

            <Modal
                isOpen={Boolean(selectedStep)}
                onClose={() => setSelectedStep(null)}
                title={selectedStep?.label || selectedStep?.name || 'Step Details'}
            >
                {selectedStep && (
                    <div className="space-y-3 text-sm">
                        <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                                Status
                            </span>
                            <span
                                className={cn(
                                    'px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize border',
                                    selectedStep.status === 'completed' &&
                                        'bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400',
                                    selectedStep.status === 'running' &&
                                        'bg-indigo-500/10 border-indigo-500/30 text-indigo-600 dark:text-indigo-400',
                                    (selectedStep.status === 'failed' || selectedStep.status === 'error') &&
                                        'bg-rose-500/10 border-rose-500/30 text-rose-600 dark:text-rose-400',
                                    selectedStep.status === 'pending' &&
                                        'bg-slate-100 dark:bg-slate-800 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-400'
                                )}
                            >
                                {selectedStep.status}
                            </span>
                        </div>

                        {selectedStep.attempts !== undefined && (
                            <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                                    Attempts
                                </span>
                                <span className="font-mono text-xs text-slate-800 dark:text-slate-200">
                                    {selectedStep.attempts}
                                </span>
                            </div>
                        )}

                        {selectedStep.updated_at && (
                            <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                                    Last Updated
                                </span>
                                <span className="font-mono text-xs text-slate-800 dark:text-slate-200">
                                    {new Date(selectedStep.updated_at).toLocaleString()}
                                </span>
                            </div>
                        )}

                        {(selectedStep.message || selectedStep.error) && (
                            <div className="space-y-1">
                                <div className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                                    Details
                                </div>
                                <pre className="p-3 rounded-lg bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-xs text-slate-800 dark:text-slate-200 whitespace-pre-wrap break-words font-mono max-h-64 overflow-y-auto">
                                    {selectedStep.error || selectedStep.message}
                                </pre>
                            </div>
                        )}
                    </div>
                )}
            </Modal>
        </>
    );
};

export default MultiStepTaskWidget;
