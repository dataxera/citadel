// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { ShieldCheck, FileText, Loader2, LogOut, RefreshCw, AlertCircle } from 'lucide-react';
import apiClient from '../services/api';
import { useAuth } from '../providers/AuthProvider';

/**
 * Non-dismissible modal requiring first-time users to review and accept
 * the applicable software license (AGPLv3 or Enterprise License Agreement).
 */
const LicenseAgreementModal = () => {
    const { acceptLicense, logout } = useAuth();
    const [licenseInfo, setLicenseInfo] = useState(null);
    const [loading, setLoading] = useState(true);
    const [fetchError, setFetchError] = useState(null);
    const [agreed, setAgreed] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const [submitError, setSubmitError] = useState(null);

    const fetchLicense = useCallback(async () => {
        /**
         * Fetch active license metadata and text from backend.
         */
        setLoading(true);
        setFetchError(null);
        try {
            const response = await apiClient.get('/auth/_license');
            setLicenseInfo(response.data);
        } catch (err) {
            console.error('Failed to fetch license agreement:', err);
            setFetchError('Unable to load the software license agreement. Please try again.');
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        fetchLicense();
    }, [fetchLicense]);

    const handleAccept = async () => {
        /**
         * Record user's license acceptance.
         */
        if (!agreed || submitting) return;
        setSubmitting(true);
        setSubmitError(null);
        try {
            await acceptLicense();
        } catch (err) {
            console.error('Failed to record license acceptance:', err);
            setSubmitError(
                err.response?.data?.detail || 'Failed to record license acceptance. Please try again.'
            );
        } finally {
            setSubmitting(false);
        }
    };

    const isEnterprise = licenseInfo?.edition === 'enterprise';

    return (
        <div
            id="license-agreement-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="license-agreement-title"
            className="fixed inset-0 z-[100] bg-[#08090b]/95 backdrop-blur-md flex items-center justify-center p-4"
        >
            <div className="w-full max-w-3xl bg-slate-900/90 border border-slate-800 rounded-3xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
                {/* Header */}
                <div className="px-6 py-5 border-b border-slate-800 flex items-center justify-between gap-4">
                    <div className="flex items-center gap-3 min-w-0">
                        <div className="w-10 h-10 rounded-xl bg-blue-600/20 border border-blue-500/30 flex items-center justify-center text-blue-400 shrink-0">
                            <FileText size={20} />
                        </div>
                        <div className="min-w-0">
                            <h2
                                id="license-agreement-title"
                                className="text-lg sm:text-xl font-bold text-white truncate"
                            >
                                Software License Agreement
                            </h2>
                            <p className="text-xs sm:text-sm text-slate-400 truncate">
                                {licenseInfo ? `${licenseInfo.title}` : 'Please review and accept the license terms to continue'}
                            </p>
                        </div>
                    </div>

                    {licenseInfo && (
                        <span
                            id="license-edition-badge"
                            className={`px-3 py-1 rounded-full text-xs font-semibold uppercase tracking-wider shrink-0 border ${
                                isEnterprise
                                    ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                                    : 'bg-blue-500/15 text-blue-300 border-blue-500/30'
                            }`}
                        >
                            {isEnterprise ? 'Enterprise Edition' : 'Community Edition'}
                        </span>
                    )}
                </div>

                {/* Body */}
                <div className="p-6 flex-1 overflow-hidden flex flex-col gap-4">
                    {loading ? (
                        <div className="flex flex-col items-center justify-center py-16 text-slate-400 gap-3">
                            <Loader2 size={28} className="animate-spin text-blue-500" />
                            <p className="text-sm">Loading license agreement...</p>
                        </div>
                    ) : fetchError ? (
                        <div className="flex flex-col items-center justify-center py-12 text-center gap-4">
                            <AlertCircle size={32} className="text-red-400" />
                            <p className="text-sm text-red-300">{fetchError}</p>
                            <button
                                id="license-retry-btn"
                                type="button"
                                onClick={fetchLicense}
                                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white text-sm font-medium transition-colors"
                            >
                                <RefreshCw size={16} />
                                Retry
                            </button>
                        </div>
                    ) : (
                        <>
                            <div
                                id="license-content-viewer"
                                className="bg-slate-950/80 border border-slate-800 rounded-2xl p-4 sm:p-5 max-h-[45vh] overflow-y-auto text-xs sm:text-sm text-slate-300 font-mono whitespace-pre-wrap leading-relaxed"
                            >
                                {licenseInfo?.content}
                            </div>

                            {submitError && (
                                <div
                                    role="alert"
                                    className="bg-red-500/10 border border-red-500/30 rounded-xl px-4 py-3 text-sm text-red-300 flex items-center gap-2"
                                >
                                    <AlertCircle size={16} className="shrink-0" />
                                    <span>{submitError}</span>
                                </div>
                            )}

                            <label
                                htmlFor="license-accept-checkbox"
                                className="flex items-start gap-3 p-3 rounded-xl bg-slate-800/40 border border-slate-800 hover:border-slate-700 cursor-pointer select-none transition-colors"
                            >
                                <input
                                    id="license-accept-checkbox"
                                    type="checkbox"
                                    checked={agreed}
                                    onChange={(e) => setAgreed(e.target.checked)}
                                    className="mt-1 h-4 w-4 rounded border-slate-600 bg-slate-900 text-blue-600 focus:ring-blue-500"
                                />
                                <span className="text-sm text-slate-200 leading-snug">
                                    I have read and agree to the terms of the{' '}
                                    <span className="font-semibold text-white">
                                        {licenseInfo?.title}
                                    </span>
                                    .
                                </span>
                            </label>
                        </>
                    )}
                </div>

                {/* Footer */}
                <div className="px-6 py-4 border-t border-slate-800 bg-slate-900/60 flex items-center justify-between gap-3">
                    <button
                        id="license-decline-btn"
                        type="button"
                        onClick={logout}
                        disabled={submitting}
                        className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-slate-700 hover:bg-slate-800 text-slate-300 text-sm font-medium transition-colors disabled:opacity-50"
                    >
                        <LogOut size={16} />
                        Decline &amp; Sign Out
                    </button>

                    <button
                        id="license-accept-btn"
                        type="button"
                        onClick={handleAccept}
                        disabled={loading || !!fetchError || !agreed || submitting}
                        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold shadow-lg shadow-blue-600/20 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {submitting ? (
                            <Loader2 size={16} className="animate-spin" />
                        ) : (
                            <ShieldCheck size={16} />
                        )}
                        Accept &amp; Continue
                    </button>
                </div>
            </div>
        </div>
    );
};

export default LicenseAgreementModal;
