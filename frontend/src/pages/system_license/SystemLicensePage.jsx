// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    KeyRound,
    Upload,
    ShieldCheck,
    AlertTriangle,
    XCircle,
    Clock,
    Loader2,
    FileText,
    CheckCircle2,
    History,
    Copy,
    Check,
    Trash2,
    Fingerprint,
    Cpu,
} from 'lucide-react';
import apiClient from '../../services/api';
import { useAuth } from '../../providers/AuthProvider';

const STATUS_CONFIG = {
    active: {
        label: 'Active',
        badgeClass: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
        Icon: ShieldCheck,
    },
    expiring_soon: {
        label: 'Expiring Soon',
        badgeClass: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
        Icon: Clock,
    },
    expired: {
        label: 'Expired',
        badgeClass: 'bg-red-500/15 text-red-400 border-red-500/30',
        Icon: XCircle,
    },
    not_yet_valid: {
        label: 'Not Yet Valid',
        badgeClass: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
        Icon: Clock,
    },
    invalid: {
        label: 'Invalid Signature',
        badgeClass: 'bg-red-500/15 text-red-400 border-red-500/30',
        Icon: XCircle,
    },
    missing: {
        label: 'No License Installed',
        badgeClass: 'bg-slate-500/15 text-slate-400 border-slate-500/30',
        Icon: AlertTriangle,
    },
};

const formatDate = (iso) => {
    /**
     * Format an ISO timestamp into a readable local date string.
     */
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleDateString(undefined, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
        });
    } catch {
        return iso;
    }
};

/**
 * Superadmin page for inspecting, uploading, and renewing Ed25519-signed Enterprise licenses.
 */
const SystemLicensePage = () => {
    const auth = useAuth();
    const [statusData, setStatusData] = useState(null);
    const [history, setHistory] = useState([]);
    const [utilization, setUtilization] = useState(null);
    const [loading, setLoading] = useState(true);
    const [pasteMode, setPasteMode] = useState(false);
    const [licenseText, setLicenseText] = useState('');
    const [selectedFile, setSelectedFile] = useState(null);
    const [uploading, setUploading] = useState(false);
    const [uploadError, setUploadError] = useState(null);
    const [uploadSuccess, setUploadSuccess] = useState(null);
    const [copiedInstId, setCopiedInstId] = useState(false);
    const [confirmDelete, setConfirmDelete] = useState(false);
    const [deleting, setDeleting] = useState(false);

    const loadLicenseData = useCallback(async () => {
        /**
         * Fetch current license status and renewal history.
         */
        setLoading(true);
        try {
            const [statusRes, historyRes, utilRes] = await Promise.all([
                apiClient.get('/system/license'),
                apiClient.get('/system/license/history'),
                apiClient.get('/system/license/utilization').catch(() => ({ data: null })),
            ]);
            setStatusData(statusRes.data);
            setHistory(Array.isArray(historyRes.data) ? historyRes.data : []);
            setUtilization(utilRes?.data || null);
        } catch (err) {
            console.error('Failed to load license data:', err);
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        loadLicenseData();
    }, [loadLicenseData]);

    const handleUploadSubmit = async (e) => {
        /**
         * Submit uploaded .lic file or pasted JSON to /system/license.
         */
        e.preventDefault();
        setUploadError(null);
        setUploadSuccess(null);

        if (!pasteMode && !selectedFile) {
            setUploadError('Please select a .lic or .json license file.');
            return;
        }
        if (pasteMode && !licenseText.trim()) {
            setUploadError('Please paste the signed license JSON content.');
            return;
        }

        setUploading(true);
        try {
            let response;
            if (pasteMode) {
                response = await apiClient.post('/system/license', {
                    license_content: licenseText.trim(),
                });
            } else {
                const formData = new FormData();
                formData.append('file', selectedFile);
                response = await apiClient.post('/system/license', formData, {
                    headers: { 'Content-Type': 'multipart/form-data' },
                });
            }
            setStatusData(response.data);
            setSelectedFile(null);
            setLicenseText('');
            setUploadSuccess(`License ${response.data.license_id} verified and activated.`);
            await loadLicenseData();
            await auth?.fetchEdition?.();
            await auth?.checkAuth?.();
        } catch (err) {
            console.error('License upload failed:', err);
            setUploadError(err.response?.data?.detail || 'License validation failed.');
        } finally {
            setUploading(false);
        }
    };

    const handleCopyInstallationId = async () => {
        /**
         * Copy this installation's unique ID to clipboard.
         */
        if (!statusData?.installation_id) return;
        try {
            await navigator.clipboard?.writeText(statusData.installation_id);
            setCopiedInstId(true);
            setTimeout(() => setCopiedInstId(false), 2000);
        } catch {
            // Clipboard API may be unavailable in some contexts
        }
    };

    const handleDeleteLicense = async () => {
        /**
         * Delete the currently active enterprise license.
         */
        setDeleting(true);
        setUploadError(null);
        setUploadSuccess(null);
        try {
            const response = await apiClient.delete('/system/license');
            setStatusData(response.data);
            setConfirmDelete(false);
            setUploadSuccess('Active enterprise license removed.');
            await loadLicenseData();
            await auth?.fetchEdition?.();
            await auth?.checkAuth?.();
        } catch (err) {
            console.error('Failed to delete license:', err);
            setUploadError(err.response?.data?.detail || 'Failed to delete license.');
        } finally {
            setDeleting(false);
        }
    };

    const statusKey = statusData?.status || 'missing';
    const statusCfg = STATUS_CONFIG[statusKey] || STATUS_CONFIG.missing;
    const StatusIcon = statusCfg.Icon;

    return (
        <div id="system-license-page" className="max-w-5xl mx-auto space-y-6">
            {/* Header */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                    <div className="w-11 h-11 rounded-2xl bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-400">
                        <KeyRound size={22} />
                    </div>
                    <div>
                        <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight">
                            Enterprise License
                        </h1>
                        <p className="text-sm text-slate-500 dark:text-slate-400">
                            Manage and renew your enterprise license.
                        </p>
                    </div>
                </div>
                {statusData && (
                    <span
                        id="license-status-badge"
                        className={`inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold border self-start sm:self-auto ${statusCfg.badgeClass}`}
                    >
                        <StatusIcon size={14} />
                        {statusCfg.label}
                    </span>
                )}
            </div>

            {loading ? (
                <div className="flex items-center justify-center py-20 text-slate-400 gap-3">
                    <Loader2 size={24} className="animate-spin text-blue-500" />
                    <span className="text-sm">Verifying enterprise license...</span>
                </div>
            ) : (
                <>
                    {statusKey === 'expiring_soon' && (
                        <div
                            id="license-expiring-alert"
                            role="alert"
                            className="rounded-2xl bg-amber-500/10 border border-amber-500/30 p-4 text-sm text-amber-200 flex items-center gap-3"
                        >
                            <AlertTriangle size={18} className="text-amber-400 shrink-0" />
                            <span>
                                Your Enterprise License expires in <strong>{statusData?.days_remaining}</strong> day(s) ({formatDate(statusData?.expires_at)}). Please upload a renewed license below before expiration.
                            </span>
                        </div>
                    )}
                    {statusKey === 'expired' && (
                        <div
                            id="license-expired-alert"
                            role="alert"
                            className="rounded-2xl bg-red-500/10 border border-red-500/30 p-4 text-sm text-red-300 flex items-center gap-3"
                        >
                            <XCircle size={18} className="text-red-400 shrink-0" />
                            <span>
                                Your Enterprise License expired on {formatDate(statusData?.expires_at)}. Upload a renewed license immediately to maintain commercial support and avoid AGPLv3 fallback.
                            </span>
                        </div>
                    )}
                    {/* Installation ID */}
                    {statusData?.installation_id && (
                        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                            <div className="flex items-start gap-3">
                                <div className="w-9 h-9 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-blue-400 shrink-0 mt-0.5">
                                    <Fingerprint size={18} />
                                </div>
                                <div>
                                    <div className="text-sm font-semibold text-slate-900 dark:text-white">
                                        Installation ID
                                    </div>
                                    <p className="text-xs text-slate-500 dark:text-slate-400">
                                        Share this unique identifier with your license issuer to request or renew a license for this deployment.
                                    </p>
                                </div>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                                <code
                                    id="license-installation-id"
                                    className="px-3 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs font-mono text-slate-800 dark:text-slate-200 select-all"
                                >
                                    {statusData.installation_id}
                                </code>
                                <button
                                    id="copy-installation-id-btn"
                                    type="button"
                                    onClick={handleCopyInstallationId}
                                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 transition-colors"
                                >
                                    {copiedInstId ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
                                    {copiedInstId ? 'Copied' : 'Copy'}
                                </button>
                            </div>
                        </div>
                    )}

                    {/* Current License Details */}
                    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm">
                        <div className="flex items-center justify-between gap-4 mb-4">
                            <h2 className="text-base font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                                <FileText size={18} className="text-blue-500" />
                                Current License Details
                            </h2>
                            {statusKey !== 'missing' && (
                                <div className="flex items-center gap-2">
                                    {confirmDelete ? (
                                        <>
                                            <button
                                                id="license-delete-confirm-btn"
                                                type="button"
                                                onClick={handleDeleteLicense}
                                                disabled={deleting}
                                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-500 text-white text-xs font-semibold transition-colors disabled:opacity-50"
                                            >
                                                {deleting ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                                                Confirm Remove
                                            </button>
                                            <button
                                                id="license-delete-cancel-btn"
                                                type="button"
                                                onClick={() => setConfirmDelete(false)}
                                                disabled={deleting}
                                                className="px-3 py-1.5 rounded-lg bg-slate-200 hover:bg-slate-300 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-medium transition-colors"
                                            >
                                                Cancel
                                            </button>
                                        </>
                                    ) : (
                                        <button
                                            id="license-delete-btn"
                                            type="button"
                                            onClick={() => setConfirmDelete(true)}
                                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-red-500/30 hover:bg-red-500/10 text-red-500 dark:text-red-400 text-xs font-medium transition-colors"
                                        >
                                            <Trash2 size={14} />
                                            Remove License
                                        </button>
                                    )}
                                </div>
                            )}
                        </div>

                        {statusKey === 'missing' ? (
                            <div className="rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 p-5 text-sm text-slate-600 dark:text-slate-400">
                                No enterprise license has been uploaded yet. Upload a signed <code className="text-xs px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-800">.lic</code> file below to activate your commercial subscription.
                            </div>
                        ) : (
                            <>
                                {statusData?.error && (
                                    <div className="mb-4 rounded-xl bg-red-500/10 border border-red-500/30 p-3 text-sm text-red-400 flex items-center gap-2">
                                        <XCircle size={16} className="shrink-0" />
                                        <span>Verification error: {statusData.error}</span>
                                    </div>
                                )}
                                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">Customer</div>
                                        <div className="text-sm font-semibold text-slate-900 dark:text-white mt-0.5">
                                            {statusData?.customer_name || '—'}
                                        </div>
                                    </div>
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">License ID</div>
                                        <div className="text-sm font-mono font-semibold text-slate-900 dark:text-white mt-0.5">
                                            {statusData?.license_id || '—'}
                                        </div>
                                    </div>
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">Licensed vCPU Capacity</div>
                                        <div className="text-sm font-semibold text-slate-900 dark:text-white mt-0.5">
                                            {statusData?.licensed_vcpu ?? '—'} vCPUs
                                        </div>
                                    </div>
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">Order Reference</div>
                                        <div className="text-sm font-medium text-slate-900 dark:text-white mt-0.5">
                                            {statusData?.order_ref || '—'}
                                        </div>
                                    </div>
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">Validity Period</div>
                                        <div className="text-sm font-medium text-slate-900 dark:text-white mt-0.5">
                                            {formatDate(statusData?.not_before)} – {formatDate(statusData?.expires_at)}
                                        </div>
                                    </div>
                                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800/80">
                                        <div className="text-xs text-slate-500 dark:text-slate-400">Days Remaining</div>
                                        <div className="text-sm font-semibold text-slate-900 dark:text-white mt-0.5">
                                            {statusData?.days_remaining ?? '—'} days
                                        </div>
                                    </div>
                                </div>
                            </>
                        )}
                    </div>

                    {/* License Utilization by Environment */}
                    {utilization?.environments?.length > 0 && (
                        <div
                            id="license-utilization-card"
                            className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm"
                        >
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
                                <h2 className="text-base font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                                    <Cpu size={18} className="text-blue-500" />
                                    License Utilization by Environment
                                </h2>
                                <span className="text-xs text-slate-500 dark:text-slate-400">
                                    Allocation policy: 100% Production &bull; 30% Development &bull; 100% Disaster Recovery
                                </span>
                            </div>

                            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                                {utilization.environments.map((env) => {
                                    const pct = Math.min(100, Math.round(env.utilization_pct || 0));
                                    const barColor = env.exceeded
                                        ? 'bg-red-500'
                                        : env.utilization_pct >= 80
                                            ? 'bg-amber-500'
                                            : 'bg-emerald-500';
                                    const ratioPct = Math.round((env.allocation_ratio || 0) * 100);
                                    return (
                                        <div
                                            key={env.environment}
                                            id={`license-util-${env.environment}`}
                                            className={`p-4 rounded-xl border ${
                                                env.exceeded
                                                    ? 'bg-red-500/5 border-red-500/30'
                                                    : 'bg-slate-50 dark:bg-slate-950/50 border-slate-200/70 dark:border-slate-800/80'
                                            }`}
                                        >
                                            <div className="flex items-center justify-between gap-2 mb-2">
                                                <span className="text-sm font-semibold text-slate-900 dark:text-white">
                                                    {env.label}
                                                </span>
                                                <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-slate-200/80 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                                                    {ratioPct}% Allowance
                                                </span>
                                            </div>

                                            <div className="flex items-baseline justify-between gap-2 mb-2">
                                                <div className="text-lg font-bold text-slate-900 dark:text-white">
                                                    {env.used_vcpu}{' '}
                                                    <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
                                                        / {env.allocated_vcpu} vCPU
                                                    </span>
                                                </div>
                                                <span
                                                    className={`text-xs font-semibold ${
                                                        env.exceeded
                                                            ? 'text-red-400'
                                                            : 'text-slate-500 dark:text-slate-400'
                                                    }`}
                                                >
                                                    {env.allocated_vcpu > 0 ? `${env.utilization_pct}%` : '—'}
                                                </span>
                                            </div>

                                            <div className="w-full h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden mb-2.5">
                                                <div
                                                    className={`h-full rounded-full transition-all ${barColor}`}
                                                    style={{ width: `${env.allocated_vcpu > 0 ? pct : 0}%` }}
                                                />
                                            </div>

                                            <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                                                <span>
                                                    {env.cluster_count} {env.cluster_count === 1 ? 'cluster' : 'clusters'}
                                                </span>
                                                <span>
                                                    Pod Req: {env.allocated_pod_vcpu} vCPU
                                                </span>
                                            </div>

                                            {env.exceeded && (
                                                <div className="mt-2 text-xs text-red-400 font-medium flex items-center gap-1">
                                                    <AlertTriangle size={12} />
                                                    Exceeds {env.label.toLowerCase()} vCPU allowance
                                                </div>
                                            )}
                                        </div>
                                    );
                                })}
                            </div>
                        </div>
                    )}

                    {/* Upload / Renew Form */}
                    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm">
                        <div className="flex items-center justify-between gap-4 mb-4">
                            <h2 className="text-base font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                                <Upload size={18} className="text-blue-500" />
                                Upload or Renew License
                            </h2>
                            <button
                                id="license-toggle-paste-btn"
                                type="button"
                                onClick={() => {
                                    setPasteMode((p) => !p);
                                    setUploadError(null);
                                }}
                                className="text-xs font-medium text-blue-500 hover:text-blue-400"
                            >
                                {pasteMode ? 'Switch to File Upload' : 'Paste License JSON Instead'}
                            </button>
                        </div>

                        <form onSubmit={handleUploadSubmit} className="space-y-4">
                            {pasteMode ? (
                                <textarea
                                    id="license-paste-input"
                                    rows={6}
                                    value={licenseText}
                                    onChange={(e) => setLicenseText(e.target.value)}
                                    placeholder='{"format": "citadel-enterprise-license-v1", "alg": "Ed25519", "payload": {...}, "signature": "..."}'
                                    className="w-full rounded-xl bg-slate-50 dark:bg-slate-950/80 border border-slate-300 dark:border-slate-700 p-3 text-xs font-mono text-slate-900 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500"
                                />
                            ) : (
                                <label
                                    htmlFor="license-file-input"
                                    className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 dark:border-slate-700 hover:border-blue-500 rounded-2xl p-6 cursor-pointer transition-colors bg-slate-50/50 dark:bg-slate-950/40"
                                >
                                    <Upload size={24} className="text-slate-400 mb-2" />
                                    <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                                        {selectedFile ? selectedFile.name : 'Choose a signed .lic or .json license file'}
                                    </span>
                                    <input
                                        id="license-file-input"
                                        type="file"
                                        accept=".lic,.json,application/json"
                                        className="hidden"
                                        onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                                    />
                                </label>
                            )}

                            {uploadError && (
                                <div
                                    id="license-upload-error"
                                    role="alert"
                                    className="rounded-xl bg-red-500/10 border border-red-500/30 p-3 text-sm text-red-400 flex items-center gap-2"
                                >
                                    <XCircle size={16} className="shrink-0" />
                                    <span>{uploadError}</span>
                                </div>
                            )}

                            {uploadSuccess && (
                                <div
                                    id="license-upload-success"
                                    role="status"
                                    className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-sm text-emerald-400 flex items-center gap-2"
                                >
                                    <CheckCircle2 size={16} className="shrink-0" />
                                    <span>{uploadSuccess}</span>
                                </div>
                            )}

                            <div className="flex justify-end">
                                <button
                                    id="license-upload-submit-btn"
                                    type="submit"
                                    disabled={uploading}
                                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold shadow-sm transition-all disabled:opacity-50"
                                >
                                    {uploading ? <Loader2 size={16} className="animate-spin" /> : <ShieldCheck size={16} />}
                                    Verify &amp; Activate License
                                </button>
                            </div>
                        </form>
                    </div>

                    {/* Renewal History */}
                    {history.length > 0 && (
                        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm">
                            <h2 className="text-base font-semibold text-slate-900 dark:text-white mb-4 flex items-center gap-2">
                                <History size={18} className="text-blue-500" />
                                Renewal History
                            </h2>
                            <div className="overflow-x-auto">
                                <table className="w-full text-left text-sm">
                                    <thead>
                                        <tr className="border-b border-slate-200 dark:border-slate-800 text-xs text-slate-500 uppercase">
                                            <th className="py-2.5 pr-4">License ID</th>
                                            <th className="py-2.5 pr-4">Customer</th>
                                            <th className="py-2.5 pr-4">vCPUs</th>
                                            <th className="py-2.5 pr-4">Expires</th>
                                            <th className="py-2.5 pr-4">Uploaded By</th>
                                            <th className="py-2.5">Status</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
                                        {history.map((item) => (
                                            <tr key={item.id}>
                                                <td className="py-2.5 pr-4 font-mono text-xs text-slate-900 dark:text-slate-200">
                                                    {item.license_id}
                                                </td>
                                                <td className="py-2.5 pr-4 text-slate-700 dark:text-slate-300">
                                                    {item.customer_name}
                                                </td>
                                                <td className="py-2.5 pr-4 text-slate-700 dark:text-slate-300">
                                                    {item.licensed_vcpu}
                                                </td>
                                                <td className="py-2.5 pr-4 text-slate-600 dark:text-slate-400">
                                                    {formatDate(item.expires_at)}
                                                </td>
                                                <td className="py-2.5 pr-4 text-slate-600 dark:text-slate-400">
                                                    {item.uploaded_by || '—'}
                                                </td>
                                                <td className="py-2.5">
                                                    <span
                                                        className={`px-2 py-0.5 rounded-full text-xs font-medium ${
                                                            item.is_active
                                                                ? 'bg-emerald-500/15 text-emerald-400'
                                                                : 'bg-slate-500/15 text-slate-400'
                                                        }`}
                                                    >
                                                        {item.is_active ? 'Active' : 'Superseded'}
                                                    </span>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </div>
                    )}
                </>
            )}
        </div>
    );
};

export default SystemLicensePage;
