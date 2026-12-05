/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Check } from 'lucide-react';
import { cn } from '../utils/cn';

const CHEVRON_CLIPS = {
    first: 'polygon(0 0, calc(100% - 14px) 0, 100% 50%, calc(100% - 14px) 100%, 0 100%)',
    middle: 'polygon(0 0, calc(100% - 14px) 0, 100% 50%, calc(100% - 14px) 100%, 0 100%, 14px 50%)',
    last: 'polygon(0 0, 100% 0, 100% 100%, 0 100%, 14px 50%)',
};

/**
 * Responsive multi-step wizard stepper.
 * Renders interlocked arrow-shaped (chevron) boxes on desktop (`md+`) and compact 2x2 pills on mobile.
 *
 * @param {object} props
 * @param {Array<{ id: number|string, label: string }>} props.steps - Ordered list of steps.
 * @param {number|string} props.currentStep - Currently active step id.
 * @param {boolean} [props.isCompletedAll] - Marks all steps completed (e.g. after final submission).
 * @param {boolean} [props.disabled] - Disables step navigation clicks.
 * @param {function} [props.onStepClick] - Callback invoked with clicked step object when navigating back.
 */
const WizardStepper = ({
    steps = [],
    currentStep,
    isCompletedAll = false,
    disabled = false,
    onStepClick,
}) => {
    const currentIndex = steps.findIndex((s) => s.id === currentStep);

    return (
        <div className="w-full" role="navigation" aria-label="Wizard progress">
            {/* Desktop: Arrow-shaped chevron flow */}
            <div className="hidden md:flex items-stretch rounded-xl overflow-hidden border border-slate-200 dark:border-slate-800 bg-slate-100/60 dark:bg-slate-900/60 gap-0.5">
                {steps.map((step, idx) => {
                    const active = !isCompletedAll && step.id === currentStep;
                    const completed = isCompletedAll || (currentIndex !== -1 && idx < currentIndex);
                    const canNavigateBack = !disabled && !isCompletedAll && completed && Boolean(onStepClick);

                    const clipPos =
                        idx === 0 ? 'first' : idx === steps.length - 1 ? 'last' : 'middle';

                    return (
                        <button
                            key={step.id}
                            type="button"
                            disabled={!canNavigateBack}
                            onClick={() => canNavigateBack && onStepClick(step)}
                            style={{
                                clipPath: steps.length > 1 ? CHEVRON_CLIPS[clipPos] : undefined,
                            }}
                            className={cn(
                                'flex-1 min-w-0 flex items-center justify-center gap-2.5 py-3 text-left transition-all',
                                idx === 0 ? 'pl-4 pr-6' : idx === steps.length - 1 ? 'pl-7 pr-4' : 'pl-7 pr-6',
                                active
                                    ? 'bg-blue-600 text-white shadow-sm'
                                    : completed
                                    ? 'bg-emerald-50 text-emerald-700 hover:bg-emerald-100/80 dark:bg-emerald-500/15 dark:text-emerald-300 dark:hover:bg-emerald-500/25'
                                    : 'bg-slate-100/80 text-slate-500 dark:bg-slate-900/80 dark:text-slate-400',
                                canNavigateBack ? 'cursor-pointer' : 'cursor-default'
                            )}
                        >
                            <span
                                className={cn(
                                    'w-6 h-6 rounded-full text-xs font-bold flex items-center justify-center shrink-0',
                                    active
                                        ? 'bg-white/20 text-white'
                                        : completed
                                        ? 'bg-emerald-500 text-white'
                                        : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                                )}
                            >
                                {completed ? <Check size={13} strokeWidth={3} /> : step.id}
                            </span>
                            <span className="text-sm font-bold truncate">{step.label}</span>
                        </button>
                    );
                })}
            </div>

            {/* Mobile: Compact 2x2 grid */}
            <div className="grid grid-cols-2 gap-2 md:hidden">
                {steps.map((step, idx) => {
                    const active = !isCompletedAll && step.id === currentStep;
                    const completed = isCompletedAll || (currentIndex !== -1 && idx < currentIndex);
                    const canNavigateBack = !disabled && !isCompletedAll && completed && Boolean(onStepClick);

                    return (
                        <button
                            key={step.id}
                            type="button"
                            disabled={!canNavigateBack}
                            onClick={() => canNavigateBack && onStepClick(step)}
                            className={cn(
                                'flex items-center gap-2 p-2.5 rounded-xl text-left transition-all border',
                                active
                                    ? 'bg-blue-600 border-blue-600 text-white'
                                    : completed
                                    ? 'bg-emerald-50 border-emerald-200 text-emerald-700 dark:bg-emerald-500/15 dark:border-emerald-500/30 dark:text-emerald-300'
                                    : 'bg-white border-slate-200 text-slate-500 dark:bg-slate-900/50 dark:border-slate-800 dark:text-slate-400'
                            )}
                        >
                            <span
                                className={cn(
                                    'w-5 h-5 rounded-full text-[11px] font-bold flex items-center justify-center shrink-0',
                                    active
                                        ? 'bg-white/20 text-white'
                                        : completed
                                        ? 'bg-emerald-500 text-white'
                                        : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                                )}
                            >
                                {completed ? <Check size={11} strokeWidth={3} /> : step.id}
                            </span>
                            <span className="text-xs font-bold truncate">{step.label}</span>
                        </button>
                    );
                })}
            </div>
        </div>
    );
};

export default WizardStepper;
