/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useOutletContext } from 'react-router-dom';
import {
    AlertTriangle,
    ArrowUpCircle,
    CheckCircle2,
    CloudOff,
    Copy,
    FileText,
    Loader2,
    RefreshCw,
    Server,
    ShieldCheck,
    Terminal,
    WifiOff,
} from 'lucide-react';
import PageLayout from '../../components/PageLayout';
import Modal from '../../components/Modal';
import ResourceConfirmModal from '../../components/ResourceConfirmModal';
import { cn } from '../../utils/cn';
import { systemUpdateApi } from '../../services/systemUpdate';
import { useAuth } from '../../providers/AuthProvider';

const CHANNEL_OPTIONS = [
    {
        value: 'stable',
        label: 'Stable (GA)',
        description: 'Recommended. General Availability releases only; excludes pre-releases and intermediate patches.',
    },
    {
        value: 'rc',
        label: 'Release Candidate (rc)',
        description: 'Includes Stable plus Release Candidates and pre-GA patch builds.',
    },
    {
        value: 'beta',
        label: 'Beta',
        description: 'Includes RC/Stable plus Beta testing releases.',
    },
    {
        value: 'alpha',
        label: 'Alpha / All Pre-releases',
        description: 'Includes all development, hotfix, patch, alpha, beta, and RC builds.',
    },
];

const STATUS_BADGE = {
    running: 'bg-blue-500/10 text-blue-500 border-blue-500/30',
    pending: 'bg-amber-500/10 text-amber-500 border-amber-500/30',
    succeeded: 'bg-emerald-500/10 text-emerald-500 border-emerald-500/30',
    failed: 'bg-rose-500/10 text-rose-500 border-rose-500/30',
};

const SystemUpdatesPage = () => {
    const { darkMode } = useOutletContext() || { darkMode: true };
    const { user } = useAuth();
    const [status, setStatus] = useState(null);
    const [loading, setLoading] = useState(true);
    const [checking, setChecking] = useState(false);
    const [savingChannel, setSavingChannel] = useState(false);
    const [draftChannel, setDraftChannel] = useState('stable');
    const [selectedVersion, setSelectedVersion] = useState('');
    const [confirmOpen, setConfirmOpen] = useState(false);
    const [logsModal, setLogsModal] = useState({ open: false, jobName: '', logs: '', loading: false });
    const [feedback, setFeedback] = useState(null);
    const [copiedCmd, setCopiedCmd] = useState(false);

    const loadStatus = useCallback(async (silent = false) => {
        if (!silent) setLoading(true);
        try {
            const data = await systemUpdateApi.getStatus();
            setStatus(data);
            if (data?.config?.channel) {
                setDraftChannel(data.config.channel);
            }
            if (data?.latest_release?.version) {
                setSelectedVersion((prev) => prev || data.latest_release.version);
            }
        } catch (err) {
            setFeedback({
                type: 'error',
                text: err?.response?.data?.detail || err?.message || 'Failed to load update status.',
            });
        } finally {
            if (!silent) setLoading(false);
        }
    }, []);

    useEffect(() => {
        loadStatus(false);
    }, [loadStatus]);

    const hasRunningJob = useMemo(
        () => (status?.recent_upgrades || []).some((r) => r.status === 'running'),
        [status]
    );

    useEffect(() => {
        if (!hasRunningJob) return undefined;
        const timer = setInterval(() => {
            loadStatus(true);
        }, 5000);
        return () => clearInterval(timer);
    }, [hasRunningJob, loadStatus]);

    const handleCheckNow = async () => {
        setChecking(true);
        setFeedback(null);
        try {
            await systemUpdateApi.checkNow();
            await loadStatus(true);
            setFeedback({ type: 'success', text: 'Release check completed.' });
        } catch (err) {
            setFeedback({
                type: 'error',
                text: err?.response?.data?.detail || err?.message || 'Failed to check for updates.',
            });
        } finally {
            setChecking(false);
        }
    };

    const handleSaveChannel = async () => {
        if (!draftChannel || draftChannel === status?.config?.channel || savingChannel) return;
        setSavingChannel(true);
        setFeedback(null);
        try {
            const updated = await systemUpdateApi.updateSettings(draftChannel);
            setStatus((prev) =>
                prev
                    ? {
                          ...prev,
                          check_status: updated.check_status ?? prev.check_status,
                          update_available: updated.update_available ?? prev.update_available,
                          latest_release: updated.latest_release ?? null,
                          available_releases: updated.available_releases ?? [],
                          checked_at: updated.checked_at ?? prev.checked_at,
                          error: updated.error ?? null,
                          config: {
                              ...prev.config,
                              channel: updated.channel,
                              update_check_enabled: updated.update_check_enabled,
                              auto_update_enabled: updated.auto_update_enabled,
                          },
                      }
                    : prev
            );
            setDraftChannel(updated.channel || draftChannel);
            setSelectedVersion(updated.latest_release?.version || '');
            setFeedback({ type: 'success', text: `Release channel updated to ${updated.channel || draftChannel}.` });
        } catch (err) {
            setFeedback({
                type: 'error',
                text: err?.response?.data?.detail || err?.message || 'Failed to update channel.',
            });
        } finally {
            setSavingChannel(false);
        }
    };

    const handleConfirmUpgrade = async () => {
        const target = selectedVersion || status?.latest_release?.version;
        if (!target) return;
        const record = await systemUpdateApi.triggerUpgrade(target);
        setFeedback({
            type: 'success',
            text: `Launched detached upgrade job ${record.job_name} for v${record.target_version}.`,
        });
        await loadStatus(true);
    };

    const handleOpenLogs = async (jobName) => {
        setLogsModal({ open: true, jobName, logs: '', loading: true });
        try {
            const data = await systemUpdateApi.getJobLogs(jobName);
            setLogsModal({ open: true, jobName, logs: data?.logs || '(no output yet)', loading: false });
        } catch (err) {
            setLogsModal({
                open: true,
                jobName,
                logs: err?.response?.data?.detail || err?.message || 'Unable to fetch job logs.',
                loading: false,
            });
        }
    };

    const targetVersion = selectedVersion || status?.latest_release?.version || '<VERSION>';
    const helmCmd = `helm upgrade ${status?.helm_release_name || 'citadel'} ${
        status?.chart_oci || 'oci://ghcr.io/dataxera/citadel/charts/citadel'
    } --namespace ${status?.helm_namespace || 'citadel'} --version ${targetVersion} --reuse-values --set image.tag=${targetVersion} --wait`;

    const handleCopyCmd = () => {
        navigator.clipboard?.writeText(helmCmd);
        setCopiedCmd(true);
        setTimeout(() => setCopiedCmd(false), 2000);
    };

    const cardBg = darkMode ? 'bg-slate-900/60 border-slate-800' : 'bg-white border-slate-200 shadow-sm';

    return (
        <PageLayout
            title="System Updates"
            subtitle="Inspect running Citadel version, check release channels, and trigger manual in-cluster upgrades."
            darkMode={darkMode}
            actions={
                user?.is_superadmin && (
                    <button
                        type="button"
                        id="btn-check-updates"
                        onClick={handleCheckNow}
                        disabled={checking || status?.config?.update_check_enabled === false}
                        className="dxc-btn-primary flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50 transition-all"
                    >
                        {checking ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />}
                        Check for Updates
                    </button>
                )
            }
        >
            <div className="space-y-6">
                {feedback && (
                    <div
                        className={cn(
                            'px-4 py-3 rounded-xl border text-sm flex items-center justify-between',
                            feedback.type === 'error'
                                ? 'bg-rose-500/10 border-rose-500/30 text-rose-400'
                                : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
                        )}
                    >
                        <span>{feedback.text}</span>
                        <button type="button" onClick={() => setFeedback(null)} className="text-xs underline ml-4">
                            Dismiss
                        </button>
                    </div>
                )}

                {loading && !status ? (
                    <div className={cn('p-12 rounded-2xl border flex items-center justify-center gap-3', cardBg)}>
                        <Loader2 className="animate-spin text-blue-500" size={20} />
                        <span className="text-slate-400">Loading version status...</span>
                    </div>
                ) : (
                    <>
                        {/* Version & Environment Overview */}
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                            <div className={cn('p-5 rounded-2xl border', cardBg)}>
                                <div className="text-xs uppercase tracking-wider text-slate-500 mb-1">Running Version</div>
                                <div className="text-2xl font-bold font-mono">{status?.current_version || 'unknown'}</div>
                                {status?.chart_version && (
                                    <div className="text-xs text-slate-400 mt-1">Helm Chart: {status.chart_version}</div>
                                )}
                            </div>

                            <div className={cn('p-5 rounded-2xl border', cardBg)}>
                                <div className="text-xs uppercase tracking-wider text-slate-500 mb-1">Deployment Mode</div>
                                <div className="flex items-center gap-2 text-lg font-semibold mt-1">
                                    <Server size={18} className="text-blue-500" />
                                    <span>{status?.deployment_mode === 'helm' ? 'Kubernetes (Helm)' : 'Standalone'}</span>
                                </div>
                                {status?.helm_release_name && (
                                    <div className="text-xs text-slate-400 mt-1">
                                        Release: {status.helm_release_name} ({status.helm_namespace})
                                    </div>
                                )}
                            </div>

                            <div className={cn('p-5 rounded-2xl border', cardBg)}>
                                <div className="text-xs uppercase tracking-wider text-slate-500 mb-1">Update Check Status</div>
                                <div className="flex items-center gap-2 text-lg font-semibold mt-1">
                                    {status?.check_status === 'ok' && (
                                        <>
                                            <CheckCircle2 size={18} className="text-emerald-500" />
                                            <span>Online (OCI Registry)</span>
                                        </>
                                    )}
                                    {status?.check_status === 'offline' && (
                                        <>
                                            <WifiOff size={18} className="text-amber-500" />
                                            <span>Offline / Airgapped</span>
                                        </>
                                    )}
                                    {status?.check_status === 'disabled' && (
                                        <>
                                            <CloudOff size={18} className="text-slate-400" />
                                            <span>Checks Disabled (Airgapped)</span>
                                        </>
                                    )}
                                </div>
                                {status?.checked_at && (
                                    <div className="text-xs text-slate-400 mt-1">
                                        Last checked: {new Date(status.checked_at).toLocaleString()}
                                    </div>
                                )}
                            </div>
                        </div>

                        {/* Airgapped / Offline Notice */}
                        {(status?.check_status === 'disabled' || status?.check_status === 'offline') && (
                            <div className={cn('p-5 rounded-2xl border border-amber-500/30 bg-amber-500/5 space-y-3')}>
                                <div className="flex items-center gap-2 text-amber-400 font-semibold">
                                    <AlertTriangle size={18} />
                                    <span>
                                        {status.check_status === 'disabled'
                                            ? 'Outbound Update Checks Disabled (Airgapped Mode)'
                                            : 'Online Release Registry Unreachable'}
                                    </span>
                                </div>
                                <p className="text-sm text-slate-400">
                                    {status.check_status === 'disabled'
                                        ? 'Citadel is configured not to contact external registries. You can still upgrade manually using Helm with a local chart archive or an internal OCI mirror.'
                                        : `Unable to reach OCI chart registry (${status.error || 'network unreachable'}). If running in an airgapped cluster, set config.updateCheck.enabled=false or point config.updateCheck.chartOci to your internal OCI mirror.`}
                                </p>
                                <div className="flex items-center gap-2 bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 font-mono text-xs text-slate-300 overflow-x-auto">
                                    <Terminal size={14} className="shrink-0 text-slate-500" />
                                    <code className="flex-1 whitespace-nowrap">{helmCmd}</code>
                                    <button
                                        type="button"
                                        onClick={handleCopyCmd}
                                        className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1 shrink-0"
                                    >
                                        <Copy size={12} /> {copiedCmd ? 'Copied' : 'Copy'}
                                    </button>
                                </div>
                            </div>
                        )}

                        {/* Available Update Card */}
                        {status?.update_available && status?.latest_release && (
                            <div className={cn('p-6 rounded-2xl border border-blue-500/30 bg-blue-500/5 space-y-4')}>
                                <div className="flex flex-wrap items-center justify-between gap-4">
                                    <div className="space-y-1">
                                        <div className="flex items-center gap-2">
                                            <ArrowUpCircle size={20} className="text-blue-400" />
                                            <h3 className="text-lg font-bold">
                                                New Release Available: v{status.latest_release.version}
                                            </h3>
                                            <span className="px-2 py-0.5 text-xs font-semibold rounded-full border border-blue-500/30 bg-blue-500/10 text-blue-400 uppercase">
                                                {status.latest_release.channel}
                                            </span>
                                            <span className="px-2 py-0.5 text-xs font-semibold rounded-full border border-emerald-500/30 bg-emerald-500/10 text-emerald-400 flex items-center gap-1">
                                                <ShieldCheck size={12} /> OCI Chart Available
                                            </span>
                                        </div>
                                        {status?.chart_oci && (
                                            <div className="text-xs font-mono text-slate-400">{status.chart_oci}</div>
                                        )}
                                    </div>

                                    {user?.is_superadmin && status?.deployment_mode === 'helm' && (
                                        <div className="flex items-center gap-3">
                                            {status.available_releases?.length > 1 && (
                                                <select
                                                    value={targetVersion}
                                                    onChange={(e) => setSelectedVersion(e.target.value)}
                                                    className={cn(
                                                        'px-3 py-2 rounded-xl border text-sm font-mono',
                                                        darkMode
                                                            ? 'bg-slate-900 border-slate-700 text-slate-200'
                                                            : 'bg-white border-slate-300 text-slate-800'
                                                    )}
                                                >
                                                    {status.available_releases.map((rel) => (
                                                        <option key={rel.version} value={rel.version}>
                                                            {rel.version} ({rel.channel})
                                                        </option>
                                                    ))}
                                                </select>
                                            )}
                                            <button
                                                type="button"
                                                id="btn-upgrade-now"
                                                disabled={hasRunningJob}
                                                onClick={() => setConfirmOpen(true)}
                                                className="px-4 py-2 rounded-xl text-sm font-semibold bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50 flex items-center gap-2"
                                            >
                                                <ArrowUpCircle size={16} />
                                                Upgrade Now
                                            </button>
                                        </div>
                                    )}
                                </div>

                                {status?.deployment_mode !== 'helm' && (
                                    <div className="space-y-1">
                                        <div className="text-xs text-slate-400">
                                            Running in standalone mode. Run this command against your Kubernetes cluster to upgrade:
                                        </div>
                                        <div className="flex items-center gap-2 bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 font-mono text-xs text-slate-300 overflow-x-auto">
                                            <code className="flex-1 whitespace-nowrap">{helmCmd}</code>
                                            <button
                                                type="button"
                                                onClick={handleCopyCmd}
                                                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1 shrink-0"
                                            >
                                                <Copy size={12} /> {copiedCmd ? 'Copied' : 'Copy'}
                                            </button>
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}

                        {/* Release Channel Settings */}
                        <div className={cn('p-6 rounded-2xl border space-y-4', cardBg)}>
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <div>
                                    <h3 className="text-base font-bold">Release Channel</h3>
                                    <p className="text-xs text-slate-400 mt-0.5">
                                        Upgrades are always manual. Intermediate non-GA patches and pre-releases are excluded from Stable (GA).
                                    </p>
                                </div>
                                {user?.is_superadmin && (
                                    <div className="flex items-center gap-2">
                                        {draftChannel !== status?.config?.channel && (
                                            <button
                                                type="button"
                                                disabled={savingChannel}
                                                onClick={() => setDraftChannel(status?.config?.channel || 'stable')}
                                                className={cn(
                                                    'px-3 py-1.5 rounded-xl border text-xs font-semibold transition-all',
                                                    darkMode
                                                        ? 'border-slate-700 text-slate-300 hover:bg-slate-800'
                                                        : 'border-slate-300 text-slate-700 hover:bg-slate-100'
                                                )}
                                            >
                                                Reset
                                            </button>
                                        )}
                                        <button
                                            type="button"
                                            id="btn-save-channel"
                                            disabled={savingChannel || draftChannel === status?.config?.channel}
                                            onClick={handleSaveChannel}
                                            className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1.5 transition-all"
                                        >
                                            {savingChannel && <Loader2 size={14} className="animate-spin" />}
                                            Save Channel
                                        </button>
                                    </div>
                                )}
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3" role="radiogroup" aria-label="Release Channel">
                                {CHANNEL_OPTIONS.map((opt) => {
                                    const selected = draftChannel === opt.value;
                                    const isSaved = status?.config?.channel === opt.value;
                                    return (
                                        <button
                                            key={opt.value}
                                            type="button"
                                            role="radio"
                                            aria-checked={selected}
                                            disabled={!user?.is_superadmin || savingChannel}
                                            onClick={() => setDraftChannel(opt.value)}
                                            className={cn(
                                                'flex flex-col items-start justify-start text-left p-4 rounded-xl border transition-all cursor-pointer select-none',
                                                selected
                                                    ? 'border-blue-500 bg-blue-500/10 ring-1 ring-blue-500/30'
                                                    : darkMode
                                                        ? 'border-slate-800 hover:border-slate-600 bg-slate-950/40'
                                                        : 'border-slate-200 hover:border-slate-300 bg-slate-50',
                                                'disabled:opacity-60 disabled:cursor-not-allowed'
                                            )}
                                        >
                                            <div className="w-full font-semibold text-sm flex items-center justify-between gap-2">
                                                <span className="flex items-center gap-2">
                                                    {opt.label}
                                                    {isSaved && (
                                                        <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                                                            Current
                                                        </span>
                                                    )}
                                                </span>
                                                <span
                                                    className={cn(
                                                        'w-4 h-4 rounded-full border flex items-center justify-center shrink-0',
                                                        selected ? 'border-blue-500 bg-blue-500' : 'border-slate-600'
                                                    )}
                                                >
                                                    {selected && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                                                </span>
                                            </div>
                                            <p className="text-xs text-slate-400 mt-1.5 leading-relaxed">{opt.description}</p>
                                        </button>
                                    );
                                })}
                            </div>
                        </div>

                        {/* Upgrade History */}
                        <div className={cn('p-6 rounded-2xl border space-y-4', cardBg)}>
                            <h3 className="text-base font-bold">Upgrade History</h3>
                            {!status?.recent_upgrades?.length ? (
                                <p className="text-sm text-slate-400">No in-cluster upgrades have been triggered yet.</p>
                            ) : (
                                <div className="overflow-x-auto">
                                    <table className="w-full text-sm text-left">
                                        <thead>
                                            <tr className="border-b border-slate-800 text-xs uppercase text-slate-500">
                                                <th className="py-2 pr-4">From</th>
                                                <th className="py-2 pr-4">Target</th>
                                                <th className="py-2 pr-4">Status</th>
                                                <th className="py-2 pr-4">Triggered By</th>
                                                <th className="py-2 pr-4">Started</th>
                                                <th className="py-2 text-right">Logs</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {status.recent_upgrades.map((rec) => (
                                                <tr key={rec.id} className="border-b border-slate-800/50">
                                                    <td className="py-2.5 pr-4 font-mono">{rec.from_version}</td>
                                                    <td className="py-2.5 pr-4 font-mono">{rec.target_version}</td>
                                                    <td className="py-2.5 pr-4">
                                                        <span
                                                            className={cn(
                                                                'px-2 py-0.5 text-xs font-semibold rounded-full border uppercase',
                                                                STATUS_BADGE[rec.status] || STATUS_BADGE.pending
                                                            )}
                                                        >
                                                            {rec.status}
                                                        </span>
                                                    </td>
                                                    <td className="py-2.5 pr-4 text-slate-400">{rec.triggered_by}</td>
                                                    <td className="py-2.5 pr-4 text-slate-400">
                                                        {rec.started_at ? new Date(rec.started_at).toLocaleString() : '-'}
                                                    </td>
                                                    <td className="py-2.5 text-right">
                                                        {rec.job_name && (
                                                            <button
                                                                type="button"
                                                                onClick={() => handleOpenLogs(rec.job_name)}
                                                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs"
                                                            >
                                                                <FileText size={12} /> View Logs
                                                            </button>
                                                        )}
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>
                    </>
                )}
            </div>

            <ResourceConfirmModal
                isOpen={confirmOpen}
                onClose={() => setConfirmOpen(false)}
                onConfirm={handleConfirmUpgrade}
                resourceName={targetVersion}
                darkMode={darkMode}
                variant="warning"
                icon={ArrowUpCircle}
                title="Confirm Manual Helm Upgrade"
                message="This will launch a detached Kubernetes Job to run helm upgrade --reuse-values. Citadel API, worker, and beat pods will perform a rolling restart."
                confirmText="UPGRADE"
            />

            <Modal
                isOpen={logsModal.open}
                onClose={() => setLogsModal({ open: false, jobName: '', logs: '', loading: false })}
                title={`Upgrade Job Logs: ${logsModal.jobName}`}
                darkMode={darkMode}
                maxWidth="max-w-3xl"
            >
                {logsModal.loading ? (
                    <div className="flex items-center justify-center py-8 gap-2 text-slate-400">
                        <Loader2 size={18} className="animate-spin" /> Loading pod logs...
                    </div>
                ) : (
                    <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-xs font-mono text-slate-300 max-h-[60vh] overflow-auto whitespace-pre-wrap">
                        {logsModal.logs}
                    </pre>
                )}
            </Modal>
        </PageLayout>
    );
};

export default SystemUpdatesPage;
