/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, Loader2, Plus, SkipForward } from 'lucide-react';
import DynamicForm from '../../components/DynamicForm';
import { cn } from '../../utils/cn';

/**
 * Reusable optional configuration sub-step (used for LDAP and SMTP)
 * when creating a new project inside the Quickstart Wizard.
 */
const OptionalConfigSetupStep = ({
    idPrefix,
    entityPath,
    icon: Icon,
    iconClassName,
    createTitle,
    selectTitle,
    createDescription,
    selectDescription,
    skipCardTitle,
    skipCardDescription,
    skipButtonLabel,
    backLabel,
    nextLabel,
    initialFormData = {},
    configs = [],
    loading = false,
    selectedId,
    onSelect,
    onCreated,
    getBadgeText,
    getSubtitleText,
    darkMode,
    onBack,
    onNext,
}) => {
    const [modeOverride, setModeOverride] = useState(null);
    const mode = modeOverride ?? (configs.length > 0 ? 'select' : 'create');
    const isCreating = mode === 'create';

    if (loading && configs.length === 0) {
        return (
            <div className="p-8 flex items-center justify-center gap-2.5 text-sm text-slate-500">
                <Loader2 size={16} className="animate-spin" />
                <span>Loading configurations...</span>
            </div>
        );
    }

    return (
        <div className="space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                    <h4 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        {Icon && <Icon size={17} className={iconClassName} />}
                        {isCreating ? createTitle : selectTitle}
                    </h4>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                        {isCreating ? createDescription : selectDescription}
                    </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-100/70 dark:bg-slate-900/60 p-1">
                        <button
                            id={`wizard-existing-${idPrefix}-btn`}
                            type="button"
                            onClick={() => setModeOverride('select')}
                            className={cn(
                                'px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors',
                                !isCreating
                                    ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm'
                                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                            )}
                        >
                            Select Existing ({configs.length})
                        </button>
                        <button
                            id={`wizard-new-${idPrefix}-btn`}
                            type="button"
                            onClick={() => setModeOverride('create')}
                            className={cn(
                                'px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors',
                                isCreating
                                    ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm'
                                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                            )}
                        >
                            <Plus size={13} />
                            Register New
                        </button>
                    </div>
                    {isCreating && (
                        <button
                            id={`wizard-header-skip-${idPrefix}-btn`}
                            type="button"
                            onClick={() => {
                                onSelect('');
                                setModeOverride(null);
                                onNext();
                            }}
                            className="dxc-btn-secondary px-3 py-1.5 text-xs font-semibold flex items-center gap-1.5"
                        >
                            {skipButtonLabel}
                            <SkipForward size={13} />
                        </button>
                    )}
                </div>
            </div>

            {isCreating ? (
                <div className="p-4 sm:p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40">
                    <DynamicForm
                        entityPath={entityPath}
                        mode="create"
                        initialData={initialFormData}
                        darkMode={darkMode}
                        onSuccess={async (responseData) => {
                            setModeOverride('select');
                            await onCreated?.(responseData?.data);
                        }}
                        onCancel={configs.length > 0 ? () => setModeOverride('select') : undefined}
                    />
                </div>
            ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {configs.map((cfg) => {
                        const isSelected = String(cfg.id) === String(selectedId);
                        const badge = getBadgeText?.(cfg);
                        const subtitle = getSubtitleText?.(cfg);
                        return (
                            <button
                                key={cfg.id}
                                id={`wizard-${idPrefix}-${cfg.id}`}
                                type="button"
                                onClick={() => onSelect(String(cfg.id))}
                                className={cn(
                                    'p-4 rounded-xl border text-left transition-all',
                                    isSelected
                                        ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                        : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                )}
                            >
                                <div className="flex items-center justify-between gap-2">
                                    <span className="text-sm font-bold text-slate-900 dark:text-white">
                                        {cfg.title || cfg.name}
                                    </span>
                                    {badge && (
                                        <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                            {badge}
                                        </span>
                                    )}
                                </div>
                                {subtitle && (
                                    <p className="text-xs text-slate-500 mt-1 truncate">
                                        {subtitle}
                                    </p>
                                )}
                            </button>
                        );
                    })}

                    <button
                        id={`wizard-${idPrefix}-none`}
                        type="button"
                        onClick={() => onSelect('')}
                        className={cn(
                            'p-4 rounded-xl border text-left transition-all',
                            !selectedId
                                ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                        )}
                    >
                        <div className="text-sm font-bold text-slate-900 dark:text-white">
                            {skipCardTitle}
                        </div>
                        <p className="text-xs text-slate-500 mt-1">
                            {skipCardDescription}
                        </p>
                    </button>
                </div>
            )}

            <div className="flex justify-between pt-2">
                <button
                    type="button"
                    onClick={onBack}
                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                >
                    <ArrowLeft size={16} />
                    {backLabel}
                </button>
                {isCreating ? (
                    <button
                        id={`wizard-skip-${idPrefix}-btn`}
                        type="button"
                        onClick={() => {
                            onSelect('');
                            setModeOverride(null);
                            onNext();
                        }}
                        className="dxc-btn-secondary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                    >
                        {skipButtonLabel}
                        <SkipForward size={16} />
                    </button>
                ) : (
                    <button
                        id={`wizard-${idPrefix}-next-btn`}
                        type="button"
                        onClick={onNext}
                        className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                    >
                        {nextLabel}
                        <ArrowRight size={16} />
                    </button>
                )}
            </div>
        </div>
    );
};

export default OptionalConfigSetupStep;
