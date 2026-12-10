/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, HardDrive, Loader2, Plus } from 'lucide-react';
import DynamicForm from '../../components/DynamicForm';
import S3LocationWidget from '../../components/form_widgets/S3LocationWidget';
import { cn } from '../../utils/cn';

const isValidS3Uri = (val) => {
    const trimmed = String(val || '').trim();
    return trimmed.startsWith('s3://') && trimmed !== 's3://' && Boolean(trimmed.slice(5).split('/', 1)[0]);
};

/**
 * Wizard step for selecting or creating an S3-compatible object storage connection
 * when provisioning a blueprint that requires S3 (e.g., Hive Metastore in SQL Lakehouse or decoupled Doris).
 */
const S3StorageSetupStep = ({
    storages = [],
    loading = false,
    selectedS3StorageId,
    onSelectS3Storage,
    requiresS3Location = false,
    s3Location = '',
    onChangeS3Location,
    onS3StorageCreated,
    darkMode,
    onBack,
    onNext,
}) => {
    const [modeOverride, setModeOverride] = useState(null);
    const mode = modeOverride ?? (storages.length > 0 ? 'select' : 'create');
    const isCreating = mode === 'create';
    const s3LocationValid = !requiresS3Location || isValidS3Uri(s3Location);

    if (loading && storages.length === 0) {
        return (
            <div className="dxc-card p-8 border border-slate-200 dark:border-slate-800 flex items-center justify-center gap-2.5 text-sm text-slate-500">
                <Loader2 size={16} className="animate-spin" />
                <span>Loading S3 storage connections...</span>
            </div>
        );
    }

    return (
        <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <HardDrive size={18} className="text-indigo-500" />
                        {isCreating ? 'Register S3 Storage Connection' : 'Select S3 Storage Connection'}
                    </h3>
                    <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                        {requiresS3Location
                            ? 'Decoupled Apache Doris requires an S3-compatible object storage connection and S3 bucket URI for its storage vault.'
                            : 'Hive Metastore requires an S3-compatible object storage connection for its data warehouse.'}
                    </p>
                </div>
                <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-100/70 dark:bg-slate-900/60 p-1 shrink-0">
                    <button
                        id="wizard-existing-s3-btn"
                        type="button"
                        onClick={() => setModeOverride('select')}
                        className={cn(
                            'px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors',
                            !isCreating
                                ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm'
                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                        )}
                    >
                        Select Existing ({storages.length})
                    </button>
                    <button
                        id="wizard-new-s3-btn"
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
                        entityPath="/s3_storages"
                        mode="create"
                        initialData={{ region: 'us-east-1' }}
                        darkMode={darkMode}
                        onSuccess={async (responseData) => {
                            setModeOverride('select');
                            await onS3StorageCreated?.(responseData?.data);
                        }}
                        onCancel={storages.length > 0 ? () => setModeOverride('select') : undefined}
                    />
                </div>
            ) : storages.length === 0 ? (
                <div className="p-8 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center space-y-2">
                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
                        No S3 storage connections found.
                    </p>
                    <p className="text-xs text-slate-500">
                        Register a new S3 storage connection to continue.
                    </p>
                    <button
                        type="button"
                        onClick={() => setModeOverride('create')}
                        className="dxc-btn-primary px-4 py-2 text-xs font-semibold inline-flex items-center gap-1.5 mt-2"
                    >
                        <Plus size={14} />
                        Register New S3 Storage
                    </button>
                </div>
            ) : requiresS3Location ? (
                <div className="space-y-2">
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-500">
                        S3 Storage Connection &amp; Vault Location
                    </label>
                    <S3LocationWidget
                        name="s3_location"
                        storageField="s3_storage_id"
                        widget={{
                            scheme: 's3',
                            path_label: 'Storage Vault Path',
                            path_placeholder: 'e.g. doris-data',
                        }}
                        value={s3Location || null}
                        storageId={selectedS3StorageId ? Number(selectedS3StorageId) : null}
                        storageOptions={storages}
                        onChange={(fieldName, val) => {
                            if (fieldName === 's3_storage_id') {
                                onSelectS3Storage(val ? String(val) : '');
                            } else if (fieldName === 's3_location') {
                                onChangeS3Location?.(val || '');
                            }
                        }}
                        darkMode={darkMode}
                        required
                    />
                </div>
            ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {storages.map((storage) => {
                        const isSelected = String(storage.id) === String(selectedS3StorageId);
                        return (
                            <button
                                key={storage.id}
                                id={`wizard-s3-${storage.id}`}
                                type="button"
                                onClick={() => onSelectS3Storage(String(storage.id))}
                                className={cn(
                                    'p-4 rounded-xl border text-left transition-all',
                                    isSelected
                                        ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                        : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                )}
                            >
                                <div className="flex items-center justify-between gap-2">
                                    <span className="text-sm font-bold text-slate-900 dark:text-white">
                                        {storage.title || storage.name}
                                    </span>
                                    {storage.region && (
                                        <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                            {storage.region}
                                        </span>
                                    )}
                                </div>
                                <p className="text-xs text-slate-500 mt-1 truncate">
                                    {storage.endpoint_url || 'AWS S3'}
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
                    Back to Target Project
                </button>
                <button
                    id="wizard-next-s3"
                    type="button"
                    disabled={isCreating || !selectedS3StorageId || !s3LocationValid}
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

export default S3StorageSetupStep;
