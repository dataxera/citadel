// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useState } from 'react';
import { Loader2, Maximize2, Info } from 'lucide-react';
import Modal from '../../components/Modal';

/**
 * Modal for increasing the size (GiB) of a Bound Kubernetes volume or claim.
 * Volume expansion is strictly increase-only and requires a StorageClass with allowVolumeExpansion.
 */
const ResizeVolumeModal = ({
    isOpen,
    onClose,
    onSubmit,
    target,
    darkMode = true,
}) => {
    const currentGib = typeof target?.capacity_gib === 'number' ? target.capacity_gib : 0;
    const minNextGib = Math.floor(currentGib) + 1;

    const [sizeInput, setSizeInput] = useState(String(minNextGib));
    const [error, setError] = useState(null);
    const [isSubmitting, setIsSubmitting] = useState(false);

    useEffect(() => {
        if (isOpen && target) {
            const cap = typeof target.capacity_gib === 'number' ? target.capacity_gib : 0;
            setSizeInput(String(Math.floor(cap) + 1));
            setError(null);
            setIsSubmitting(false);
        }
    }, [isOpen, target]);

    const handleSubmit = async (e) => {
        e.preventDefault();
        const parsed = Number(sizeInput);
        if (!Number.isFinite(parsed) || parsed <= currentGib) {
            setError(`New size must be greater than the current size (${currentGib.toFixed(2)} GiB).`);
            return;
        }
        if (!Number.isInteger(parsed)) {
            setError('Please enter a whole number in GiB.');
            return;
        }

        setIsSubmitting(true);
        setError(null);
        try {
            await onSubmit(parsed);
            onClose();
        } catch (err) {
            const detail = err?.response?.data?.detail;
            setError(typeof detail === 'string' ? detail : err?.message || 'Failed to resize volume.');
        } finally {
            setIsSubmitting(false);
        }
    };

    const claimLabel = target?.type === 'pvc'
        ? `${target.namespace}/${target.name}`
        : (target?.claim_namespace && target?.claim_name
            ? `${target.claim_namespace}/${target.claim_name}`
            : '—');

    return (
        <Modal
            isOpen={isOpen}
            onClose={onClose}
            title={target?.type === 'pvc' ? 'Resize Persistent Volume Claim' : 'Resize Persistent Volume'}
            darkMode={darkMode}
            maxWidth="max-w-md"
        >
            <form id="resize-volume-modal" onSubmit={handleSubmit} className="space-y-4">
                <div className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/50 p-3 space-y-1.5 text-xs">
                    {target?.type === 'pv' && (
                        <div className="flex justify-between gap-2">
                            <span className="text-slate-500 dark:text-slate-400">Volume</span>
                            <span className="font-mono font-semibold text-slate-800 dark:text-slate-100 truncate">
                                {target?.name}
                            </span>
                        </div>
                    )}
                    <div className="flex justify-between gap-2">
                        <span className="text-slate-500 dark:text-slate-400">Claim</span>
                        <span className="font-mono font-semibold text-slate-800 dark:text-slate-100 truncate">
                            {claimLabel}
                        </span>
                    </div>
                    <div className="flex justify-between gap-2">
                        <span className="text-slate-500 dark:text-slate-400">StorageClass</span>
                        <span className="font-mono text-slate-700 dark:text-slate-200">
                            {target?.storage_class || '—'}
                        </span>
                    </div>
                    <div className="flex justify-between gap-2">
                        <span className="text-slate-500 dark:text-slate-400">Current Size</span>
                        <span className="font-semibold text-slate-800 dark:text-slate-100 tabular-nums">
                            {currentGib.toFixed(1)} GiB
                        </span>
                    </div>
                </div>

                <div className="space-y-1.5">
                    <label
                        htmlFor="resize-volume-size-input"
                        className="block text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
                    >
                        New Size (GiB)
                    </label>
                    <input
                        id="resize-volume-size-input"
                        type="number"
                        step="1"
                        min={minNextGib}
                        value={sizeInput}
                        onChange={(e) => {
                            setSizeInput(e.target.value);
                            if (error) setError(null);
                        }}
                        disabled={isSubmitting}
                        className="w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 font-mono focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                        required
                    />
                    <p className="flex items-start gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                        <Info size={13} className="shrink-0 mt-0.5 text-indigo-400" />
                        <span>
                            Kubernetes volume expansion is increase-only. Actual capacity updates once the CSI driver finishes resizing (some drivers require pod restart).
                        </span>
                    </p>
                </div>

                {error && (
                    <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-500">
                        {error}
                    </div>
                )}

                <div className="flex items-center justify-end gap-2 pt-2">
                    <button
                        type="button"
                        onClick={onClose}
                        disabled={isSubmitting}
                        className="px-3.5 py-2 rounded-lg text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                    >
                        Cancel
                    </button>
                    <button
                        id="resize-volume-submit-btn"
                        type="submit"
                        disabled={isSubmitting}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white disabled:opacity-60 transition-colors"
                    >
                        {isSubmitting ? <Loader2 size={14} className="animate-spin" /> : <Maximize2 size={14} />}
                        {isSubmitting ? 'Resizing...' : 'Resize Volume'}
                    </button>
                </div>
            </form>
        </Modal>
    );
};

export default ResizeVolumeModal;
