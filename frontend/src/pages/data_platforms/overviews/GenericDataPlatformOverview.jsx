/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    AlertOctagon,
    Check,
    CheckCircle2,
    Clock,
    Copy,
    ExternalLink,
    Loader2,
    RotateCcw,
} from 'lucide-react';
import { getStatusStyle } from '../../../utils/statusStyles';
import { cn } from '../../../utils/cn';

const DEPLOY_STEP_STYLE = {
    pending: 'bg-slate-500/10 text-slate-500 border-slate-500/20',
    waiting_ready: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30',
    deploying: 'bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30',
    completed: 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
    failed: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30',
};

const DEPLOY_STEP_LABEL = {
    pending: 'Queued',
    waiting_ready: 'Waiting on dependency',
    deploying: 'Deploying',
    completed: 'Triggered',
    failed: 'Failed',
};

/**
 * Generic Overview tab content for a deployed Data Platform suite,
 * showing live background deployment progress, service cards, and quick-access endpoints.
 */
const GenericDataPlatformOverview = ({
    statusData,
    canExecute,
    actionLoading,
    onResumeDeploy,
}) => {
    const navigate = useNavigate();
    const [copiedKey, setCopiedKey] = useState(null);

    const services = statusData?.services || [];
    const deployState = statusData?.deploy_state || {};
    const deploySteps = deployState.steps || {};
    const hasDeployState = Boolean(deployState.status);

    const stepEntries = Object.values(deploySteps);
    const completedSteps = stepEntries.filter((s) => s.status === 'completed').length;
    const totalSteps = stepEntries.length || services.length;
    const progressPct = totalSteps > 0 ? Math.round((completedSteps / totalSteps) * 100) : 0;

    const handleCopy = async (key, value) => {
        try {
            await navigator.clipboard.writeText(String(value));
            setCopiedKey(key);
            setTimeout(() => setCopiedKey(null), 1800);
        } catch (err) {
            console.error('Failed to copy endpoint:', err);
        }
    };

    return (
        <div className="space-y-6 animate-in fade-in slide-in-from-top-4 duration-500">
            {hasDeployState && (
                <div
                    id="dp-deploy-progress-panel"
                    className={cn(
                        'dxc-card p-5 border space-y-3',
                        deployState.status === 'error'
                            ? 'border-red-500/30 bg-red-500/5'
                            : deployState.status === 'completed'
                            ? 'border-emerald-500/30 bg-emerald-500/5'
                            : 'border-blue-500/30 bg-blue-500/5'
                    )}
                >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                            {deployState.status === 'in_progress' && (
                                <Loader2 size={20} className="text-blue-500 animate-spin shrink-0" />
                            )}
                            {deployState.status === 'completed' && (
                                <CheckCircle2 size={20} className="text-emerald-500 shrink-0" />
                            )}
                            {deployState.status === 'error' && (
                                <AlertOctagon size={20} className="text-red-500 shrink-0" />
                            )}
                            <div className="min-w-0">
                                <div className="text-sm font-bold text-slate-900 dark:text-white">
                                    {deployState.status === 'in_progress'
                                        ? 'Background Deployment in Progress'
                                        : deployState.status === 'completed'
                                        ? 'Background Deployment Completed'
                                        : 'Background Deployment Failed'}
                                    {totalSteps > 0 && ` (${completedSteps}/${totalSteps} steps)`}
                                </div>
                                {deployState.message && (
                                    <p className="text-sm text-slate-600 dark:text-slate-300 truncate">
                                        {deployState.message}
                                    </p>
                                )}
                            </div>
                        </div>

                        {deployState.status === 'in_progress' && canExecute && onResumeDeploy && (
                            <button
                                id="dp-resume-deploy-btn"
                                type="button"
                                onClick={onResumeDeploy}
                                disabled={actionLoading}
                                className="dxc-btn-secondary px-3.5 py-2 text-xs font-bold flex items-center gap-1.5 shrink-0"
                            >
                                <RotateCcw size={14} />
                                RESUME
                            </button>
                        )}
                    </div>

                    {totalSteps > 0 && (
                        <div className="w-full h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                            <div
                                className={cn(
                                    'h-full transition-all duration-500',
                                    deployState.status === 'error'
                                        ? 'bg-red-500'
                                        : deployState.status === 'completed'
                                        ? 'bg-emerald-500'
                                        : 'bg-blue-500'
                                )}
                                style={{ width: `${progressPct}%` }}
                            />
                        </div>
                    )}
                </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {services.map((svc, idx) => {
                    const { badge: svcBadge } = getStatusStyle(svc.status);
                    const endpointEntries = Object.entries(svc.endpoints || {});
                    const stepDeploy = deploySteps[svc.step_key];
                    const stepStyle = stepDeploy
                        ? DEPLOY_STEP_STYLE[stepDeploy.status] || DEPLOY_STEP_STYLE.pending
                        : null;

                    return (
                        <div
                            key={`${svc.step_key}-${svc.id}`}
                            id={`dp-service-card-${svc.step_key}`}
                            className="dxc-card p-6 border border-slate-200 dark:border-slate-800 flex flex-col justify-between gap-4"
                        >
                            <div className="space-y-3">
                                <div className="flex items-start justify-between gap-3">
                                    <div>
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">
                                            Step {idx + 1} &bull; {svc.label}
                                        </span>
                                        <h3 className="text-lg font-bold text-slate-900 dark:text-white mt-0.5">
                                            {svc.title}
                                        </h3>
                                        <p className="text-sm font-mono text-slate-500">{svc.name}</p>
                                    </div>
                                    <div className="flex flex-col items-end gap-1.5 shrink-0">
                                        <span className={cn(svcBadge)}>
                                            {(svc.status || 'offline').toUpperCase()}
                                        </span>
                                        {stepDeploy && (
                                            <span
                                                className={cn(
                                                    'inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-xs font-semibold',
                                                    stepStyle
                                                )}
                                            >
                                                {(stepDeploy.status === 'deploying' ||
                                                    stepDeploy.status === 'waiting_ready') && (
                                                    <Clock size={11} />
                                                )}
                                                {DEPLOY_STEP_LABEL[stepDeploy.status] || stepDeploy.status}
                                            </span>
                                        )}
                                    </div>
                                </div>

                                {(svc.message || stepDeploy?.message) && (
                                    <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900/60 px-3 py-2 rounded-xl border border-slate-200/70 dark:border-slate-800">
                                        {svc.message || stepDeploy?.message}
                                    </p>
                                )}

                                {endpointEntries.length > 0 ? (
                                    <div className="space-y-2 pt-1">
                                        {endpointEntries.map(([field, val]) => {
                                            const copyId = `${svc.step_key}-${field}`;
                                            return (
                                                <div
                                                    key={copyId}
                                                    className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-slate-100/80 dark:bg-slate-900 text-sm"
                                                >
                                                    <div className="min-w-0 truncate" title={String(val)}>
                                                        <span className="text-slate-500 mr-2">{field}:</span>
                                                        <code className="font-mono text-slate-800 dark:text-slate-200">
                                                            {String(val)}
                                                        </code>
                                                    </div>
                                                    <button
                                                        type="button"
                                                        onClick={() => handleCopy(copyId, val)}
                                                        title="Copy value"
                                                        className="p-1.5 rounded-lg hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 shrink-0"
                                                    >
                                                        {copiedKey === copyId ? (
                                                            <Check size={14} className="text-emerald-500" />
                                                        ) : (
                                                            <Copy size={14} />
                                                        )}
                                                    </button>
                                                </div>
                                            );
                                        })}
                                    </div>
                                ) : (
                                    <p className="text-xs text-slate-400 dark:text-slate-500 italic pt-1">
                                        No exposed endpoints
                                    </p>
                                )}
                            </div>

                            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
                                {svc.external_url ? (
                                    <a
                                        href={svc.external_url}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="dxc-btn-primary px-4 py-2 text-sm inline-flex items-center gap-1.5"
                                    >
                                        <ExternalLink size={14} />
                                        Open Service UI
                                    </a>
                                ) : (
                                    <span className="inline-flex items-center gap-1.5 text-xs text-slate-400">
                                        <CheckCircle2 size={14} />
                                        Internal service
                                    </span>
                                )}

                                <button
                                    type="button"
                                    onClick={() => navigate(svc.route)}
                                    className="text-sm font-semibold text-blue-500 hover:text-blue-600"
                                >
                                    Manage Service &rarr;
                                </button>
                            </div>
                        </div>
                    );
                })}
            </div>
        </div>
    );
};

export default GenericDataPlatformOverview;
