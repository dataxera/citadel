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
    RotateCcw,
    Server,
    ShieldCheck,
    Terminal,
    WifiOff,
} from 'lucide-react';
import PageLayout from '../../components/PageLayout';
import Modal from '../../components/Modal';
import ResourceConfirmModal from '../../components/ResourceConfirmModal';
import StatusBadge from '../../components/StatusBadge';
import DataTable from '../../components/DataTable';
import ChangelogContent from './ChangelogContent';
import { cn } from '../../utils/cn';
import { systemUpdateApi } from '../../services/systemUpdate';
import { useAuth } from '../../providers/AuthProvider';

const SystemUpdatesPage = () => {
    const { darkMode } = useOutletContext() || { darkMode: true };
    const { user } = useAuth();
    const [status, setStatus] = useState(null);
    const [loading, setLoading] = useState(true);
    const [checking, setChecking] = useState(false);
    const [selectedVersion, setSelectedVersion] = useState('');
    const [confirmTarget, setConfirmTarget] = useState('');
    const [logsModal, setLogsModal] = useState({ open: false, jobName: '', logs: '', loading: false });
    const [feedback, setFeedback] = useState(null);
    const [copiedKey, setCopiedKey] = useState('');
    const [changelogCache, setChangelogCache] = useState({});
    const [changelogLoading, setChangelogLoading] = useState(false);

    const loadStatus = useCallback(async (silent = false) => {
        if (!silent) setLoading(true);
        try {
            const data = await systemUpdateApi.getStatus();
            setStatus(data);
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
            const result = await systemUpdateApi.checkNow();
            await loadStatus(true);
            if (result?.update_available && result?.latest_release?.version) {
                setSelectedVersion(result.latest_release.version);
                setFeedback({
                    type: 'success',
                    text: `New version available: v${result.latest_release.version}.`,
                });
            } else if (result?.check_status === 'offline') {
                setFeedback({
                    type: 'error',
                    text: result.error || 'Unable to reach release registry.',
                });
            } else {
                setFeedback({ type: 'success', text: 'Citadel is up to date.' });
            }
        } catch (err) {
            setFeedback({
                type: 'error',
                text: err?.response?.data?.detail || err?.message || 'Failed to check for updates.',
            });
        } finally {
            setChecking(false);
        }
    };

    const handleConfirmUpgrade = async () => {
        const target = confirmTarget || selectedVersion || status?.latest_release?.version;
        if (!target) return;
        const record = await systemUpdateApi.triggerUpgrade(target);
        setConfirmTarget('');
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
    const activeChangelogVersion = status?.update_available
        ? selectedVersion || status?.latest_release?.version || ''
        : status?.current_version || '';
    const activeChangelog = activeChangelogVersion ? changelogCache[activeChangelogVersion] : null;

    useEffect(() => {
        if (!activeChangelogVersion) return undefined;
        if (status?.config?.update_check_enabled === false) return undefined;
        if (changelogCache[activeChangelogVersion]) return undefined;

        let cancelled = false;
        setChangelogLoading(true);
        systemUpdateApi
            .getChangelog(activeChangelogVersion)
            .then((data) => {
                if (cancelled || !data) return;
                setChangelogCache((prev) => ({
                    ...prev,
                    [activeChangelogVersion]: data,
                }));
            })
            .catch((err) => {
                if (cancelled) return;
                setChangelogCache((prev) => ({
                    ...prev,
                    [activeChangelogVersion]: {
                        version: activeChangelogVersion,
                        source: 'none',
                        body: '',
                        status: 'offline',
                        error: err?.response?.data?.detail || err?.message || 'Unable to fetch changelog.',
                    },
                }));
            })
            .finally(() => {
                if (!cancelled) setChangelogLoading(false);
            });

        return () => {
            cancelled = true;
        };
    }, [activeChangelogVersion, changelogCache, status?.config?.update_check_enabled]);

    const buildHelmCmd = (version) =>
        `helm upgrade ${status?.helm_release_name || 'citadel'} ${
            status?.chart_oci || 'oci://ghcr.io/dataxera/citadel/charts/citadel'
        } --namespace ${status?.helm_namespace || 'citadel'} --version ${version} --reuse-values --set image.tag=${version} --wait`;
    const helmCmd = buildHelmCmd(targetVersion);

    const handleCopyCmd = (cmd = helmCmd, key = 'banner') => {
        navigator.clipboard?.writeText(cmd);
        setCopiedKey(key);
        setTimeout(() => setCopiedKey(''), 2000);
    };

    const cardBg = darkMode ? 'bg-slate-900/60 border-slate-800' : 'bg-white border-slate-200 shadow-sm';

    const renderChangelogPanel = (headingLabel) => {
        if (!activeChangelogVersion) return null;
        return (
            <div
                id="selected-upgrade-changelog"
                className={cn(
                    'rounded-xl border p-4 space-y-3',
                    darkMode ? 'bg-slate-950/50 border-slate-800' : 'bg-white border-slate-200'
                )}
            >
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                        <FileText size={16} className="text-blue-400" />
                        <span className="text-sm font-semibold">
                            {headingLabel || `Changelog for v${activeChangelogVersion}`}
                        </span>
                        {activeChangelog?.release_date && (
                            <span className="text-xs text-slate-400">{activeChangelog.release_date}</span>
                        )}
                    </div>
                </div>

                {changelogLoading && !activeChangelog ? (
                    <div className="flex items-center gap-2 py-4 text-xs text-slate-400">
                        <Loader2 size={14} className="animate-spin text-blue-400" />
                        Loading changelog for v{activeChangelogVersion}...
                    </div>
                ) : activeChangelog?.status === 'ok' && activeChangelog?.body ? (
                    <div className="max-h-[420px] overflow-y-auto pr-2">
                        <ChangelogContent markdown={activeChangelog.body} darkMode={darkMode} />
                    </div>
                ) : activeChangelog?.status === 'offline' ? (
                    <div className="flex items-center gap-2 text-xs text-amber-400">
                        <WifiOff size={14} />
                        Unable to fetch changelog from GitHub
                        {activeChangelog.error ? `: ${activeChangelog.error}` : '.'}
                    </div>
                ) : activeChangelog?.status === 'disabled' ? (
                    <div className="text-xs text-slate-400">
                        Changelog fetching is disabled in airgapped mode.
                    </div>
                ) : (
                    <div className="text-xs text-slate-400">
                        No changelog found on GitHub for v{activeChangelogVersion}.
                    </div>
                )}
            </div>
        );
    };

    return (
        <PageLayout
            title="System Updates"
            description="Inspect running Citadel version, check for new releases, and trigger manual in-cluster upgrades."
            headerActions={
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
                                        onClick={() => handleCopyCmd(helmCmd, 'offline')}
                                        className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1 shrink-0"
                                    >
                                        <Copy size={12} /> {copiedKey === 'offline' ? 'Copied' : 'Copy'}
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
                                            <span className="px-2 py-0.5 text-xs font-semibold rounded-full border border-emerald-500/30 bg-emerald-500/10 text-emerald-400 flex items-center gap-1">
                                                <ShieldCheck size={12} /> OCI Chart Available
                                            </span>
                                        </div>
                                        {status?.chart_oci && (
                                            <div className="text-xs font-mono text-slate-400">{status.chart_oci}</div>
                                        )}
                                    </div>

                                    <div className="flex items-center gap-3">
                                        {status.available_releases?.length > 1 && (
                                            <select
                                                id="select-upgrade-version"
                                                aria-label="Select upgrade version"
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
                                                        v{rel.version}
                                                    </option>
                                                ))}
                                            </select>
                                        )}
                                        {user?.is_superadmin && status?.deployment_mode === 'helm' && (
                                            <button
                                                type="button"
                                                id="btn-upgrade-now"
                                                disabled={hasRunningJob}
                                                onClick={() => setConfirmTarget(targetVersion)}
                                                className="px-4 py-2 rounded-xl text-sm font-semibold bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50 flex items-center gap-2"
                                            >
                                                <ArrowUpCircle size={16} />
                                                Upgrade Now
                                            </button>
                                        )}
                                    </div>
                                </div>

                                {renderChangelogPanel(`Changelog for v${activeChangelogVersion}`)}

                                {status?.deployment_mode !== 'helm' && (
                                    <div className="space-y-1">
                                        <div className="text-xs text-slate-400">
                                            Running in standalone mode. Run this command against your Kubernetes cluster to upgrade:
                                        </div>
                                        <div className="flex items-center gap-2 bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 font-mono text-xs text-slate-300 overflow-x-auto">
                                            <code className="flex-1 whitespace-nowrap">{helmCmd}</code>
                                            <button
                                                type="button"
                                                onClick={() => handleCopyCmd(helmCmd, 'standalone')}
                                                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1 shrink-0"
                                            >
                                                <Copy size={12} /> {copiedKey === 'standalone' ? 'Copied' : 'Copy'}
                                            </button>
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}

                        {/* Current Version Changelog (when already up to date) */}
                        {!status?.update_available && activeChangelogVersion && (
                            <div className={cn('p-5 rounded-2xl border', cardBg)}>
                                {renderChangelogPanel(`Current Version Changelog (v${activeChangelogVersion})`)}
                            </div>
                        )}

                        {/* Upgrade History */}
                        <DataTable
                            id="system-updates-history-table"
                            title="Upgrade History"
                            rows={status?.recent_upgrades || []}
                            rowKey={(rec) => rec.id}
                            emptyMessage="No in-cluster upgrades have been triggered yet."
                            columns={[
                                { key: 'from_version', label: 'From', mono: true },
                                { key: 'target_version', label: 'Target', mono: true },
                                {
                                    key: 'status',
                                    label: 'Status',
                                    render: (rec) => <StatusBadge status={rec.status} />,
                                },
                                {
                                    key: 'triggered_by',
                                    label: 'Triggered By',
                                    className: 'text-slate-500 dark:text-slate-400',
                                },
                                {
                                    key: 'started_at',
                                    label: 'Started',
                                    className: 'text-slate-500 dark:text-slate-400',
                                    render: (rec) => (rec.started_at ? new Date(rec.started_at).toLocaleString() : '-'),
                                },
                                {
                                    key: 'logs',
                                    label: 'Logs',
                                    align: 'right',
                                    render: (rec, idx) => {
                                        const isLatestFailed = idx === 0 && rec.status === 'failed';
                                        return (
                                            <div className="inline-flex items-center justify-end gap-2">
                                                {isLatestFailed && user?.is_superadmin && status?.deployment_mode === 'helm' && (
                                                    <button
                                                        type="button"
                                                        id="btn-retry-upgrade"
                                                        disabled={hasRunningJob}
                                                        onClick={() => setConfirmTarget(rec.target_version)}
                                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold disabled:opacity-50"
                                                    >
                                                        <RotateCcw size={12} /> Retry
                                                    </button>
                                                )}
                                                {rec.job_name && (
                                                    <button
                                                        type="button"
                                                        onClick={() => handleOpenLogs(rec.job_name)}
                                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs"
                                                    >
                                                        <FileText size={12} /> View Logs
                                                    </button>
                                                )}
                                            </div>
                                        );
                                    },
                                },
                            ]}
                            footer={
                                status?.recent_upgrades?.[0]?.status === 'failed' ? (
                                    <div className="border-t border-slate-200 dark:border-slate-800 bg-amber-500/5 px-4 py-3 space-y-2">
                                        <div className="text-xs text-slate-400">
                                            Manual upgrade command for v{status.recent_upgrades[0].target_version}:
                                        </div>
                                        <div className="flex items-center gap-2 bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 font-mono text-xs text-slate-300 overflow-x-auto">
                                            <Terminal size={14} className="shrink-0 text-slate-500" />
                                            <code className="flex-1 whitespace-nowrap">
                                                {buildHelmCmd(status.recent_upgrades[0].target_version)}
                                            </code>
                                            <button
                                                type="button"
                                                id="btn-copy-retry-cmd"
                                                onClick={() =>
                                                    handleCopyCmd(
                                                        buildHelmCmd(status.recent_upgrades[0].target_version),
                                                        'retry'
                                                    )
                                                }
                                                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1 shrink-0"
                                            >
                                                <Copy size={12} /> {copiedKey === 'retry' ? 'Copied' : 'Copy'}
                                            </button>
                                        </div>
                                    </div>
                                ) : null
                            }
                        />
                    </>
                )}
            </div>

            <ResourceConfirmModal
                isOpen={Boolean(confirmTarget)}
                onClose={() => setConfirmTarget('')}
                onConfirm={handleConfirmUpgrade}
                resourceName={confirmTarget}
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
