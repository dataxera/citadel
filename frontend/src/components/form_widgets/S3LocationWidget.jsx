/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useRef, useMemo } from 'react';
import Select from 'react-select';
import { Folder, Loader2, HardDrive, Database } from 'lucide-react';
import { getSelectStyles } from './widgetStyles';
import apiClient from '../../services/api';
import { cn } from '../../utils/cn';

const parseUri = (uri, scheme = 's3') => {
    const prefix = `${scheme}://`;
    if (!uri || typeof uri !== 'string' || !uri.startsWith(prefix)) {
        return { bucket: '', path: '' };
    }
    const rest = uri.slice(prefix.length);
    const slashIdx = rest.indexOf('/');
    if (slashIdx === -1) {
        return { bucket: rest, path: '' };
    }
    return {
        bucket: rest.slice(0, slashIdx),
        path: rest.slice(slashIdx + 1),
    };
};

const buildUri = (bucket, path, scheme = 's3') => {
    if (!bucket) return null;
    const cleanPath = (path || '').replace(/^\/+/, '');
    return cleanPath ? `${scheme}://${bucket}/${cleanPath}` : `${scheme}://${bucket}`;
};

/**
 * S3LocationWidget - Composite widget merging S3 storage selection,
 * bucket selection, and path prefix input with directory autocomplete.
 */
const S3LocationWidget = React.memo(({
    name,
    storageField = 's3_storage_id',
    widget,
    value,
    storageId,
    projectId,
    storageOptions = [],
    onChange,
    darkMode,
    isImmutable,
    isStorageImmutable,
    hasError,
    storageError,
    destinationError,
    required,
}) => {
    const scheme = widget?.scheme || 's3';
    const pathLabel = widget?.path_label || 'Path';
    const pathPlaceholder = widget?.path_placeholder || 'e.g. data/prefix';
    const parsed = parseUri(value, scheme);
    const [bucket, setBucket] = useState(parsed.bucket);
    const [path, setPath] = useState(parsed.path);
    const [buckets, setBuckets] = useState([]);
    const [loadingBuckets, setLoadingBuckets] = useState(false);
    const [bucketError, setBucketError] = useState(null);
    const [suggestions, setSuggestions] = useState([]);
    const [loadingSuggestions, setLoadingSuggestions] = useState(false);
    const [showSuggestions, setShowSuggestions] = useState(false);

    const suggestionRef = useRef(null);

    // Sync local bucket/path when external value changes (e.g., initial edit load)
    useEffect(() => {
        const next = parseUri(value, scheme);
        setBucket(prev => (prev !== next.bucket ? next.bucket : prev));
        setPath(prev => (prev !== next.path ? next.path : prev));
    }, [value, scheme]);

    // Filter S3 storage options by project_id, matching RelationshipWidget behavior
    const filteredStorageOptions = useMemo(() => {
        let opts = Array.isArray(storageOptions) ? storageOptions : [];
        if (projectId) {
            opts = opts.filter(opt => {
                if (opt.project_id !== undefined && opt.project_id !== null) {
                    return opt.project_id == projectId;
                }
                return true;
            });
        }
        return opts.map(opt => ({
            label: opt.title || opt.name || opt.id,
            value: opt.id,
        }));
    }, [storageOptions, projectId]);

    const selectedStorageOption = useMemo(
        () => filteredStorageOptions.find(opt => opt.value == storageId) || null,
        [filteredStorageOptions, storageId]
    );

    // Fetch buckets when storageId changes
    useEffect(() => {
        if (!storageId) {
            setBuckets([]);
            setBucketError(null);
            return;
        }

        let cancelled = false;
        const fetchBuckets = async () => {
            setLoadingBuckets(true);
            setBucketError(null);
            try {
                const response = await apiClient.get(`/s3_storages/${storageId}/_fs?action=ls`);
                if (cancelled) return;
                const items = response.data?.items || [];
                setBuckets(items.map(b => ({ label: b.name, value: b.name })));
            } catch (err) {
                if (cancelled) return;
                console.error('Failed to fetch S3 buckets:', err);
                setBuckets([]);
                setBucketError('Could not load buckets from selected S3 storage.');
            } finally {
                if (!cancelled) {
                    setLoadingBuckets(false);
                }
            }
        };

        fetchBuckets();
        return () => {
            cancelled = true;
        };
    }, [storageId]);

    // Fetch directory suggestions when typing path
    useEffect(() => {
        if (!storageId || !bucket || !showSuggestions) {
            setSuggestions([]);
            return;
        }

        const timer = setTimeout(async () => {
            setLoadingSuggestions(true);
            try {
                const response = await apiClient.get(
                    `/s3_storages/${storageId}/_fs?action=ls&bucket=${encodeURIComponent(bucket)}&prefix=${encodeURIComponent(path)}`
                );
                const items = response.data?.items || [];
                setSuggestions(items.filter(i => i.type === 'directory'));
            } catch (err) {
                console.error('Failed to fetch S3 path suggestions:', err);
                setSuggestions([]);
            } finally {
                setLoadingSuggestions(false);
            }
        }, 400);

        return () => clearTimeout(timer);
    }, [storageId, bucket, path, showSuggestions]);

    // Close suggestions on click outside
    useEffect(() => {
        const handleClickOutside = (event) => {
            if (suggestionRef.current && !suggestionRef.current.contains(event.target)) {
                setShowSuggestions(false);
            }
        };
        document.addEventListener('mousedown', handleClickOutside);
        return () => document.removeEventListener('mousedown', handleClickOutside);
    }, []);

    const handleStorageChange = (selected) => {
        const nextStorageId = selected ? selected.value : null;
        onChange(storageField, nextStorageId);
        if (nextStorageId !== storageId) {
            setBucket('');
            setPath('');
            setSuggestions([]);
            setShowSuggestions(false);
            onChange(name, null);
        }
    };

    const handleBucketChange = (selected) => {
        const nextBucket = selected ? selected.value : '';
        setBucket(nextBucket);
        setSuggestions([]);
        onChange(name, buildUri(nextBucket, path, scheme));
    };

    const handlePathChange = (e) => {
        const nextPath = e.target.value;
        setPath(nextPath);
        setShowSuggestions(true);
        onChange(name, buildUri(bucket, nextPath, scheme));
    };

    const handleSelectSuggestion = (suggestion) => {
        setPath(suggestion.path);
        setShowSuggestions(false);
        onChange(name, buildUri(bucket, suggestion.path, scheme));
    };

    const inputBg = darkMode
        ? 'bg-slate-950 border-slate-800 text-slate-200'
        : 'bg-slate-100 border-slate-200 text-slate-900';
    const disabledBg = darkMode
        ? 'bg-slate-900 border-slate-800 text-slate-500'
        : 'bg-slate-200 border-slate-300 text-slate-400';

    const selectedBucketOption =
        buckets.find(b => b.value === bucket) ||
        (bucket ? { label: bucket, value: bucket } : null);

    const previewUri = buildUri(bucket, path, scheme);

    return (
        <div
            className={cn(
                'dxc-s3-location-widget space-y-3 rounded-xl border p-4',
                darkMode ? 'border-slate-800 bg-slate-950/40' : 'border-slate-200 bg-slate-50/70',
                hasError && 'border-rose-500/60'
            )}
        >
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                {/* 1. S3 Storage Selector */}
                <div className="space-y-1.5">
                    <label
                        htmlFor={`s3-location-storage-${name}`}
                        className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
                    >
                        <HardDrive size={12} />
                        S3 Storage
                    </label>
                    <Select
                        inputId={`s3-location-storage-${name}`}
                        options={filteredStorageOptions}
                        value={selectedStorageOption}
                        onChange={handleStorageChange}
                        isDisabled={isStorageImmutable}
                        isClearable={!required}
                        styles={getSelectStyles(darkMode, Boolean(storageError))}
                        placeholder="Select S3 storage..."
                        classNamePrefix="react-select"
                    />
                </div>

                {/* 2. Bucket Selector */}
                <div className="space-y-1.5">
                    <label
                        htmlFor={`s3-location-bucket-${name}`}
                        className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
                    >
                        <Database size={12} />
                        Bucket
                    </label>
                    <Select
                        inputId={`s3-location-bucket-${name}`}
                        isLoading={loadingBuckets}
                        options={buckets}
                        value={selectedBucketOption}
                        onChange={handleBucketChange}
                        isDisabled={isImmutable || !storageId}
                        isClearable
                        styles={getSelectStyles(darkMode, Boolean(destinationError))}
                        placeholder={storageId ? 'Select bucket...' : 'Select storage first'}
                        classNamePrefix="react-select"
                    />
                </div>

                {/* 3. Path Input with Autocomplete */}
                <div className="space-y-1.5 relative" ref={suggestionRef}>
                    <label
                        htmlFor={`s3-location-path-${name}`}
                        className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
                    >
                        <Folder size={12} />
                        {pathLabel}
                    </label>
                    <div className="relative">
                        <input
                            id={`s3-location-path-${name}`}
                            type="text"
                            value={path}
                            onChange={handlePathChange}
                            onFocus={() => setShowSuggestions(true)}
                            disabled={isImmutable || !storageId || !bucket}
                            placeholder={pathPlaceholder}
                            className={cn(
                                'w-full px-3.5 h-[42px] rounded-xl border text-sm outline-none focus:ring-2 focus:ring-blue-500/20 transition-all',
                                isImmutable || !storageId || !bucket ? disabledBg : inputBg,
                                destinationError && 'border-rose-500 ring-1 ring-rose-500/50'
                            )}
                        />
                        {loadingSuggestions && (
                            <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                <Loader2 size={16} className="animate-spin text-blue-500" />
                            </div>
                        )}
                    </div>

                    {showSuggestions && suggestions.length > 0 && (
                        <div
                            className={cn(
                                'absolute left-0 right-0 top-[70px] z-[110] border rounded-xl overflow-hidden shadow-xl max-h-60 overflow-y-auto',
                                darkMode ? 'bg-slate-950 border-slate-800' : 'bg-white border-slate-200 shadow-2xl'
                            )}
                        >
                            {suggestions.map((s, i) => (
                                <button
                                    key={i}
                                    type="button"
                                    onClick={() => handleSelectSuggestion(s)}
                                    className={cn(
                                        'w-full px-4 py-2.5 flex items-center gap-3 text-sm transition-colors text-left',
                                        darkMode
                                            ? 'hover:bg-slate-800 text-slate-300 border-b border-slate-900'
                                            : 'hover:bg-slate-50 text-slate-600 border-b border-slate-50'
                                    )}
                                >
                                    <Folder size={14} className="text-amber-500 shrink-0" />
                                    <span className="truncate">{s.path}</span>
                                </button>
                            ))}
                        </div>
                    )}
                </div>
            </div>

            {bucketError && (
                <p className="text-xs text-amber-500 px-1">{bucketError}</p>
            )}

            {!storageId ? (
                <p className="text-xs text-slate-500 dark:text-slate-400 italic px-1">
                    Select an S3 storage to choose a bucket and {pathLabel.toLowerCase()}.
                </p>
            ) : previewUri ? (
                <p className="text-xs text-slate-600 dark:text-slate-400 px-1">
                    Destination URI:{' '}
                    <code className="font-mono text-blue-600 dark:text-blue-400">{previewUri}</code>
                </p>
            ) : null}
        </div>
    );
});

S3LocationWidget.displayName = 'S3LocationWidget';

export default S3LocationWidget;
