/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Check,
    CheckCircle2,
    Clock,
    Copy,
    ExternalLink,
    Server,
} from 'lucide-react';
import { cn } from '../../../utils/cn';
import PanelCard from '../../../components/PanelCard';
import StatusBadge from '../../../components/StatusBadge';
import SyncProgressAccordion from '../../../components/SyncProgressAccordion';
import { computeDeployProgressPercent } from '../../../utils/deployProgress';

const DEPLOY_STEP_STYLE = {
    pending: 'bg-slate-500/10 text-slate-500 border-slate-500/20',
    waiting_ready: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30',
    creating: 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/30',
    provisioning: 'bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30',
    deploying: 'bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30',
    completed: 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
    failed: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30',
};

const DEPLOY_STEP_LABEL = {
    pending: 'Queued',
    waiting_ready: 'Waiting on dependency',
    creating: 'Creating resource',
    provisioning: 'Provisioning',
    deploying: 'Provisioning',
    completed: 'Online',
    failed: 'Failed',
};

const ENDPOINT_LABELS = {
    load_balancer: 'Load Balancer',
    kafka_external_url: 'Kafka Load Balancer',
    query_uri: 'MySQL Load Balancer',
};

/**
 * Generic Overview tab content for a deployed Data Platform suite,
 * showing live deployment progress, service cards, and quick-access endpoints.
 */
const GenericDataPlatformOverview = ({
    statusData,
    canExecute,
    actionLoading,
    onResumeDeploy,
    darkMode = true,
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
    const progressPercent = computeDeployProgressPercent(deploySteps, totalSteps);

    const progressTitle =
        deployState.status === 'in_progress'
            ? 'Deployment in Progress'
            : deployState.status === 'completed'
                ? 'Deployment Completed'
                : 'Deployment Failed';

    const accordionSteps = services.map((svc) => {
        const stepDeploy = deploySteps[svc.step_key];
        return {
            key: svc.step_key,
            id: `dp-deploy-step-chip-${svc.step_key}`,
            label: svc.label || svc.step_key,
            status: stepDeploy?.status || 'pending',
        };
    });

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
        <div className="space-y-5 animate-in fade-in slide-in-from-top-4 duration-500">
            {hasDeployState && (
                <SyncProgressAccordion
                    id="dp-deploy-progress-panel"
                    toggleId="dp-deploy-progress-toggle"
                    status={deployState.status}
                    title={progressTitle}
                    subtitle={deployState.message}
                    completedCount={completedSteps}
                    totalCount={totalSteps}
                    progressPercent={progressPercent}
                    steps={accordionSteps}
                    onResume={canExecute && onResumeDeploy ? onResumeDeploy : undefined}
                    resuming={actionLoading}
                    resumeId="dp-resume-deploy-btn"
                />
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {services.map((svc, idx) => {
                    const endpointEntries = Object.entries(svc.endpoints || {});
                    const stepDeploy = deploySteps[svc.step_key];
                    const stepStyle = stepDeploy
                        ? DEPLOY_STEP_STYLE[stepDeploy.status] || DEPLOY_STEP_STYLE.pending
                        : null;

                    return (
                        <PanelCard
                            key={`${svc.step_key}-${svc.id}`}
                            id={`dp-service-card-${svc.step_key}`}
                            darkMode={darkMode}
                            icon={Server}
                            iconColorClass="text-indigo-400"
                            iconBgClass="bg-indigo-500/10"
                            title={svc.title}
                            subtitle={
                                <>
                                    Step {idx + 1} &bull; {svc.label} &bull;{' '}
                                    <span className="font-mono">{svc.name}</span>
                                </>
                            }
                            headerRight={
                                <div className="flex items-center gap-1.5">
                                    {stepDeploy && (
                                        <span
                                            className={cn(
                                                'inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-semibold',
                                                stepStyle
                                            )}
                                        >
                                            {(stepDeploy.status === 'creating' ||
                                                stepDeploy.status === 'provisioning' ||
                                                stepDeploy.status === 'deploying' ||
                                                stepDeploy.status === 'waiting_ready') && (
                                                <Clock size={11} />
                                            )}
                                            {DEPLOY_STEP_LABEL[stepDeploy.status] || stepDeploy.status}
                                        </span>
                                    )}
                                    <StatusBadge status={svc.status || 'offline'} />
                                </div>
                            }
                            className="flex flex-col h-full"
                            headerClassName="flex-nowrap"
                            bodyClassName="p-4 flex-1 flex flex-col justify-between gap-3"
                        >
                            <div className="space-y-2.5">
                                {(svc.message || stepDeploy?.message) && (
                                    <p className="text-xs text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900/60 px-3 py-2 rounded-lg border border-slate-200/70 dark:border-slate-800">
                                        {svc.message || stepDeploy?.message}
                                    </p>
                                )}

                                {endpointEntries.length > 0 ? (
                                    <div className="space-y-1.5">
                                        {endpointEntries.map(([field, val]) => {
                                            const copyId = `${svc.step_key}-${field}`;
                                            const label = ENDPOINT_LABELS[field] || field;
                                            return (
                                                <div
                                                    key={copyId}
                                                    className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-slate-100/80 dark:bg-slate-900 text-xs"
                                                >
                                                    <div className="min-w-0 truncate" title={String(val)}>
                                                        <span className="text-slate-500 mr-2">{label}:</span>
                                                        <code className="font-mono text-slate-800 dark:text-slate-200">
                                                            {String(val)}
                                                        </code>
                                                    </div>
                                                    <button
                                                        type="button"
                                                        onClick={() => handleCopy(copyId, val)}
                                                        title="Copy value"
                                                        className="p-1 rounded-md hover:bg-slate-200 dark:hover:bg-slate-800 text-slate-500 shrink-0"
                                                    >
                                                        {copiedKey === copyId ? (
                                                            <Check size={13} className="text-emerald-500" />
                                                        ) : (
                                                            <Copy size={13} />
                                                        )}
                                                    </button>
                                                </div>
                                            );
                                        })}
                                    </div>
                                ) : !svc.external_url ? (
                                    <p className="text-xs text-slate-400 dark:text-slate-500 italic">
                                        No Load Balancer endpoints exposed
                                    </p>
                                ) : null}
                            </div>

                            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
                                {svc.external_url ? (
                                    <a
                                        href={svc.external_url}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="dxc-btn-primary px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
                                    >
                                        <ExternalLink size={13} />
                                        Open Service UI
                                    </a>
                                ) : (
                                    <span className="inline-flex items-center gap-1.5 text-xs text-slate-400">
                                        <CheckCircle2 size={13} />
                                        Internal service
                                    </span>
                                )}

                                <button
                                    type="button"
                                    onClick={() => navigate(svc.route)}
                                    className="text-xs font-semibold text-blue-500 hover:text-blue-600"
                                >
                                    Manage Service &rarr;
                                </button>
                            </div>
                        </PanelCard>
                    );
                })}
            </div>
        </div>
    );
};

export default GenericDataPlatformOverview;
