// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useMemo, useState } from 'react';
import { ScrollText, Terminal } from 'lucide-react';
import Modal from './Modal';
import { cn } from '../utils/cn';

const SHELL_OPTIONS = [
    { value: 'auto', label: 'Auto (bash / sh)' },
    { value: '/bin/bash', label: '/bin/bash' },
    { value: '/bin/sh', label: '/bin/sh' },
];

/**
 * Reusable dialog allowing the user to select a pod container (and optional shell
 * when launching an interactive terminal) before opening logs or a terminal console.
 */
const ContainerSelectModal = ({
    isOpen,
    mode = 'logs', // 'logs' | 'terminal'
    pod = null,
    onClose,
    onConfirm,
}) => {
    const containerOptions = useMemo(() => {
        if (!pod) return [];
        const items = [];
        (Array.isArray(pod.containers) ? pod.containers : []).forEach((name) => {
            if (name) items.push({ name, isInit: false });
        });
        (Array.isArray(pod.init_containers) ? pod.init_containers : []).forEach((name) => {
            if (name) items.push({ name, isInit: true });
        });
        return items;
    }, [pod]);

    const [selectedContainer, setSelectedContainer] = useState('');
    const [selectedShell, setSelectedShell] = useState('auto');

    const effectiveContainer = containerOptions.some((opt) => opt.name === selectedContainer)
        ? selectedContainer
        : (containerOptions[0]?.name || '');

    const isTerminal = mode === 'terminal';
    const title = isTerminal ? 'Open Container Terminal' : 'View Container Logs';
    const confirmLabel = isTerminal ? 'Open Terminal' : 'View Logs';

    const handleClose = () => {
        setSelectedContainer('');
        setSelectedShell('auto');
        if (typeof onClose === 'function') {
            onClose();
        }
    };

    const handleSubmit = (event) => {
        event.preventDefault();
        if (!effectiveContainer || typeof onConfirm !== 'function') return;
        const shellToUse = selectedShell;
        setSelectedContainer('');
        setSelectedShell('auto');
        onConfirm(effectiveContainer, isTerminal ? { shell: shellToUse } : {});
    };

    return (
        <Modal isOpen={isOpen} onClose={handleClose} title={title} maxWidth="max-w-lg">
            <form onSubmit={handleSubmit} className="space-y-5">
                <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/60 text-xs space-y-1">
                    <div className="flex items-center gap-2 text-slate-500 dark:text-slate-400">
                        {isTerminal ? <Terminal size={14} className="text-blue-500" /> : <ScrollText size={14} className="text-blue-500" />}
                        <span>Target Pod</span>
                    </div>
                    <p className="font-mono font-semibold text-slate-800 dark:text-slate-100 break-all">
                        {pod?.namespace ? `${pod.namespace} / ` : ''}{pod?.name || '—'}
                    </p>
                </div>

                {containerOptions.length === 0 ? (
                    <div className="p-4 rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300 text-sm">
                        No containers were reported for this pod.
                    </div>
                ) : (
                    <div className="space-y-2">
                        <span className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                            Container
                        </span>
                        <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                            {containerOptions.map(({ name, isInit }) => {
                                const active = effectiveContainer === name;
                                return (
                                    <label
                                        key={`${isInit ? 'init' : 'app'}-${name}`}
                                        className={cn(
                                            'flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl border cursor-pointer transition-colors',
                                            active
                                                ? 'border-blue-500 bg-blue-500/10 text-slate-900 dark:text-white'
                                                : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50 text-slate-700 dark:text-slate-300',
                                        )}
                                    >
                                        <span className="inline-flex items-center gap-2.5 min-w-0">
                                            <input
                                                type="radio"
                                                name="pod-container"
                                                value={name}
                                                checked={active}
                                                onChange={() => setSelectedContainer(name)}
                                                className="accent-blue-500"
                                            />
                                            <span className="font-mono text-xs font-semibold truncate">{name}</span>
                                        </span>
                                        {isInit && (
                                            <span className="px-2 py-0.5 rounded text-[10px] font-bold uppercase bg-slate-200 dark:bg-slate-800 text-slate-500 dark:text-slate-400 shrink-0">
                                                init
                                            </span>
                                        )}
                                    </label>
                                );
                            })}
                        </div>
                    </div>
                )}

                {isTerminal && (
                    <div className="space-y-1.5">
                        <label
                            htmlFor="pod-terminal-shell-select"
                            className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
                        >
                            Shell
                        </label>
                        <select
                            id="pod-terminal-shell-select"
                            value={selectedShell}
                            onChange={(e) => setSelectedShell(e.target.value)}
                            className="w-full h-10 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs font-mono text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                        >
                            {SHELL_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                    {opt.label}
                                </option>
                            ))}
                        </select>
                    </div>
                )}

                <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200 dark:border-slate-800">
                    <button
                        type="button"
                        onClick={handleClose}
                        className="dxc-btn-secondary px-4 py-2 text-xs font-semibold"
                    >
                        Cancel
                    </button>
                    <button
                        id="container-select-confirm-btn"
                        type="submit"
                        disabled={!effectiveContainer}
                        className="dxc-btn-primary px-4 py-2 text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
                    >
                        {isTerminal ? <Terminal size={14} /> : <ScrollText size={14} />}
                        <span>{confirmLabel}</span>
                    </button>
                </div>
            </form>
        </Modal>
    );
};

export default ContainerSelectModal;
