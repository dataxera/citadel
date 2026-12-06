/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, GitBranch, Loader2, Plus } from 'lucide-react';
import DynamicForm from '../../components/DynamicForm';
import { cn } from '../../utils/cn';

/**
 * Wizard step for selecting or registering a Git repository connection and configuring
 * Airflow DAGs git-sync branch/subpath when provisioning a blueprint that requires Git sync.
 */
const GitRepoSetupStep = ({
    repos = [],
    loading = false,
    selectedGitRepoId,
    onSelectGitRepo,
    dagsGitBranch = 'main',
    onChangeDagsGitBranch,
    dagsGitSubpath = 'dags',
    onChangeDagsGitSubpath,
    onGitRepoCreated,
    darkMode,
    backLabel = 'Back to Target Project',
    onBack,
    onNext,
}) => {
    const [modeOverride, setModeOverride] = useState(null);
    const mode = modeOverride ?? (repos.length > 0 ? 'select' : 'create');
    const isCreating = mode === 'create';

    if (loading && repos.length === 0) {
        return (
            <div className="dxc-card p-8 border border-slate-200 dark:border-slate-800 flex items-center justify-center gap-2.5 text-sm text-slate-500">
                <Loader2 size={16} className="animate-spin" />
                <span>Loading Git repositories...</span>
            </div>
        );
    }

    return (
        <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <GitBranch size={18} className="text-indigo-500" />
                        {isCreating ? 'Register Git Repository' : 'Select Git Repository'}
                    </h3>
                    <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                        Apache Airflow uses git-sync to continuously pull DAGs from your Git repository.
                    </p>
                </div>
                <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-100/70 dark:bg-slate-900/60 p-1 shrink-0">
                    <button
                        id="wizard-existing-git-btn"
                        type="button"
                        onClick={() => setModeOverride('select')}
                        className={cn(
                            'px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors',
                            !isCreating
                                ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                        )}
                    >
                        Select Existing ({repos.length})
                    </button>
                    <button
                        id="wizard-new-git-btn"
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
            </div>

            {isCreating ? (
                <div className="p-4 sm:p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40">
                    <DynamicForm
                        entityPath="/git_repos"
                        mode="create"
                        darkMode={darkMode}
                        onSuccess={async (responseData) => {
                            setModeOverride('select');
                            await onGitRepoCreated?.(responseData?.data);
                        }}
                        onCancel={repos.length > 0 ? () => setModeOverride('select') : undefined}
                    />
                </div>
            ) : repos.length === 0 ? (
                <div className="p-8 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center space-y-2">
                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
                        No Git repositories found.
                    </p>
                    <p className="text-xs text-slate-500">
                        Register a Git repository connection to continue.
                    </p>
                    <button
                        type="button"
                        onClick={() => setModeOverride('create')}
                        className="dxc-btn-primary px-4 py-2 text-xs font-semibold inline-flex items-center gap-1.5 mt-2"
                    >
                        <Plus size={14} />
                        Register New Git Repository
                    </button>
                </div>
            ) : (
                <div className="space-y-4">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {repos.map((repo) => {
                            const isSelected = String(repo.id) === String(selectedGitRepoId);
                            return (
                                <button
                                    key={repo.id}
                                    id={`wizard-git-${repo.id}`}
                                    type="button"
                                    onClick={() => onSelectGitRepo(String(repo.id))}
                                    className={cn(
                                        'p-4 rounded-xl border text-left transition-all',
                                        isSelected
                                            ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                            : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                    )}
                                >
                                    <div className="flex items-center justify-between gap-2">
                                        <span className="text-sm font-bold text-slate-900 dark:text-white">
                                            {repo.title || repo.name}
                                        </span>
                                    </div>
                                    <p className="text-xs text-slate-500 mt-1 truncate font-mono">
                                        {repo.url}
                                    </p>
                                </button>
                            );
                        })}
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-slate-200/70 dark:border-slate-800">
                        <div className="space-y-1.5">
                            <label
                                htmlFor="wizard-dags-git-branch"
                                className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                            >
                                DAGs Branch
                            </label>
                            <input
                                id="wizard-dags-git-branch"
                                type="text"
                                value={dagsGitBranch}
                                onChange={(e) => onChangeDagsGitBranch?.(e.target.value)}
                                placeholder="main"
                                className="dxc-input w-full text-sm font-mono"
                            />
                        </div>
                        <div className="space-y-1.5">
                            <label
                                htmlFor="wizard-dags-git-subpath"
                                className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                            >
                                DAGs Subpath
                            </label>
                            <input
                                id="wizard-dags-git-subpath"
                                type="text"
                                value={dagsGitSubpath}
                                onChange={(e) => onChangeDagsGitSubpath?.(e.target.value)}
                                placeholder="dags"
                                className="dxc-input w-full text-sm font-mono"
                            />
                        </div>
                    </div>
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
                <button
                    id="wizard-next-git"
                    type="button"
                    disabled={isCreating || !selectedGitRepoId}
                    onClick={onNext}
                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                >
                    Next: Configure
                    <ArrowRight size={16} />
                </button>
            </div>
        </div>
    );
};

export default GitRepoSetupStep;
