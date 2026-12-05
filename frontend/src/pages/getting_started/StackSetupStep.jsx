/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { AlertCircle, ArrowLeft, ArrowRight, Layers } from 'lucide-react';
import { cn } from '../../utils/cn';

/**
 * Sub-step for selecting a required Citadel Stack version
 * when creating a new project inside the Quickstart Wizard.
 */
const StackSetupStep = ({
    stacks = [],
    selectedStackId,
    onSelectStack,
    onBack,
    onNext,
}) => {
    return (
        <div className="space-y-5">
            <div>
                <h4 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                    <Layers size={17} className="text-purple-500" />
                    Select Stack Version
                </h4>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    Choose the Citadel stack defining component versions and Helm charts for your new project.
                </p>
            </div>

            {stacks.length === 0 ? (
                <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-start gap-3 text-xs text-amber-800 dark:text-amber-300">
                    <AlertCircle size={18} className="text-amber-500 shrink-0 mt-0.5" />
                    <div>
                        <div className="font-bold">No Stacks Available</div>
                        <p className="mt-0.5 text-slate-600 dark:text-slate-300">
                            No stack definitions were found. Ensure stacks are synced or seeded before creating a project.
                        </p>
                    </div>
                </div>
            ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {stacks.map((stack) => {
                        const isSelected = String(stack.id) === String(selectedStackId);
                        const componentCount = Object.keys(stack.configuration?.components || {}).length;
                        return (
                            <button
                                key={stack.id}
                                id={`wizard-stack-${stack.id}`}
                                type="button"
                                onClick={() => onSelectStack(String(stack.id))}
                                className={cn(
                                    'p-4 rounded-xl border text-left transition-all',
                                    isSelected
                                        ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                        : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                )}
                            >
                                <div className="flex items-center justify-between gap-2">
                                    <span className="text-sm font-bold text-slate-900 dark:text-white">
                                        {stack.title || stack.name}
                                    </span>
                                    {stack.version && (
                                        <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                            v{stack.version}
                                        </span>
                                    )}
                                </div>
                                <p className="text-xs text-slate-500 mt-1">
                                    {componentCount > 0
                                        ? `${componentCount} platform components configured`
                                        : stack.name}
                                </p>
                            </button>
                        );
                    })}
                </div>
            )}

            <div className="flex justify-between pt-2">
                <button
                    type="button"
                    onClick={onBack}
                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                >
                    <ArrowLeft size={16} />
                    Back to SMTP
                </button>
                <button
                    id="wizard-stack-next-btn"
                    type="button"
                    disabled={!selectedStackId}
                    onClick={onNext}
                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                >
                    Continue to Project Details
                    <ArrowRight size={16} />
                </button>
            </div>
        </div>
    );
};

export default StackSetupStep;
