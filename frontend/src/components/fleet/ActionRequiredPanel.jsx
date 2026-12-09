/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    AlertOctagon,
    AlertTriangle,
    ArrowRight,
    ArrowUpCircle,
    Bell,
    CheckCircle2,
    HardDrive,
    RefreshCw,
    Rocket,
    Server,
    Layers,
} from 'lucide-react';

const CATEGORY_ICON = {
    cluster: Server,
    node: HardDrive,
    integration_sync: RefreshCw,
    platform_service: Layers,
    alert: Bell,
    system_update: ArrowUpCircle,
};

const ACTION_CTA = {
    cluster: 'Inspect Cluster',
    node: 'Inspect Cluster',
    integration_sync: 'Review Sync',
    platform_service: 'View Service',
    alert: 'Inspect Cluster',
    system_update: 'View Updates',
};

/**
 * Prioritized sysadmin triage queue showing items requiring immediate attention.
 */
const ActionRequiredPanel = ({ actions = [], hasClusters = true, onLaunchWizard }) => {
    const navigate = useNavigate();
    const [severityFilter, setSeverityFilter] = useState('all');

    const criticalCount = actions.filter((a) => a.severity === 'critical').length;
    const warningCount = actions.filter((a) => a.severity === 'warning').length;

    const filteredActions = actions.filter((a) => {
        if (severityFilter === 'all') return true;
        return a.severity === severityFilter;
    });

    if (actions.length === 0 && !hasClusters) {
        return (
            <div
                id="fleet-onboarding-banner"
                className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-5 rounded-2xl bg-blue-500/10 border border-blue-500/25 text-slate-900 dark:text-slate-100"
            >
                <div className="flex items-start sm:items-center gap-3.5">
                    <div className="p-2.5 rounded-xl bg-blue-500/20 text-blue-600 dark:text-blue-400 shrink-0">
                        <Rocket size={22} />
                    </div>
                    <div>
                        <h3 className="text-base font-bold text-blue-900 dark:text-blue-300">
                            Welcome to Citadel — Ready to Get Started
                        </h3>
                        <p className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">
                            No Kubernetes clusters are registered yet. Register a cluster, create a project, and deploy your first data platform using the Quickstart Wizard.
                        </p>
                    </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                        id="onboarding-register-cluster-btn"
                        type="button"
                        onClick={() => navigate('/k8s-clusters')}
                        className="dxc-btn-secondary px-3.5 py-2 text-sm font-semibold flex items-center gap-1.5"
                    >
                        <Server size={15} />
                        Register Cluster
                    </button>
                    <button
                        id="onboarding-launch-wizard-btn"
                        type="button"
                        onClick={() => (onLaunchWizard ? onLaunchWizard() : navigate('/getting-started'))}
                        className="dxc-btn-primary px-4 py-2 text-sm font-semibold flex items-center gap-1.5"
                    >
                        <Rocket size={15} />
                        Quickstart Wizard
                    </button>
                </div>
            </div>
        );
    }

    if (actions.length === 0) {
        return (
            <div
                id="fleet-all-operational-banner"
                className="flex items-center justify-between gap-4 p-4 rounded-2xl bg-emerald-500/10 border border-emerald-500/25 text-emerald-900 dark:text-emerald-200"
            >
                <div className="flex items-center gap-3">
                    <div className="p-2 rounded-xl bg-emerald-500/20 text-emerald-600 dark:text-emerald-400 shrink-0">
                        <CheckCircle2 size={20} />
                    </div>
                    <div>
                        <h3 className="text-sm font-bold text-emerald-800 dark:text-emerald-300">
                            All Systems Operational
                        </h3>
                        <p className="text-xs text-emerald-700/90 dark:text-emerald-200/80">
                            No clusters, nodes, integrations, alerts, or platform services require administrator action.
                        </p>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <section id="fleet-action-required-panel" className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                    <h3 className="text-lg font-bold tracking-tight text-slate-950 dark:text-white">
                        Action Required
                    </h3>
                    <span className="dxc-badge dxc-badge-danger">{actions.length}</span>
                </div>

                <div className="flex items-center gap-1.5">
                    <button
                        id="action-filter-all"
                        type="button"
                        onClick={() => setSeverityFilter('all')}
                        className={`px-3 py-1 rounded-lg text-xs font-semibold transition-colors ${
                            severityFilter === 'all'
                                ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900'
                                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
                        }`}
                    >
                        All ({actions.length})
                    </button>
                    {criticalCount > 0 && (
                        <button
                            id="action-filter-critical"
                            type="button"
                            onClick={() => setSeverityFilter('critical')}
                            className={`px-3 py-1 rounded-lg text-xs font-semibold transition-colors ${
                                severityFilter === 'critical'
                                    ? 'bg-red-600 text-white'
                                    : 'bg-red-500/10 text-red-600 dark:text-red-400 hover:bg-red-500/20'
                            }`}
                        >
                            Critical ({criticalCount})
                        </button>
                    )}
                    {warningCount > 0 && (
                        <button
                            id="action-filter-warning"
                            type="button"
                            onClick={() => setSeverityFilter('warning')}
                            className={`px-3 py-1 rounded-lg text-xs font-semibold transition-colors ${
                                severityFilter === 'warning'
                                    ? 'bg-amber-500 text-white'
                                    : 'bg-amber-500/10 text-amber-600 dark:text-amber-400 hover:bg-amber-500/20'
                            }`}
                        >
                            Warnings ({warningCount})
                        </button>
                    )}
                </div>
            </div>

            <div className="space-y-2.5">
                {filteredActions.map((item) => {
                    const isCritical = item.severity === 'critical';
                    const CategoryIcon = CATEGORY_ICON[item.category] || AlertTriangle;
                    const ctaLabel = ACTION_CTA[item.category] || 'Inspect';

                    return (
                        <div
                            key={item.id}
                            className={`fleet-action-item flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl border transition-colors ${
                                isCritical
                                    ? 'bg-red-500/5 border-red-500/30 hover:border-red-500/50'
                                    : 'bg-amber-500/5 border-amber-500/30 hover:border-amber-500/50'
                            }`}
                        >
                            <div className="flex items-start sm:items-center gap-3.5 min-w-0">
                                <div
                                    className={`p-2 rounded-xl shrink-0 ${
                                        isCritical
                                            ? 'bg-red-500/15 text-red-600 dark:text-red-400'
                                            : 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                                    }`}
                                >
                                    {isCritical ? <AlertOctagon size={18} /> : <CategoryIcon size={18} />}
                                </div>
                                <div className="min-w-0">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <span
                                            className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded ${
                                                isCritical
                                                    ? 'bg-red-500/20 text-red-700 dark:text-red-300'
                                                    : 'bg-amber-500/20 text-amber-700 dark:text-amber-300'
                                            }`}
                                        >
                                            {item.severity}
                                        </span>
                                        <h4 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                                            {item.title}
                                        </h4>
                                    </div>
                                    <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5 line-clamp-2">
                                        {item.detail}
                                    </p>
                                </div>
                            </div>

                            {item.target_route && (
                                <button
                                    type="button"
                                    onClick={() => navigate(item.target_route)}
                                    className="dxc-btn-secondary px-3.5 py-1.5 text-xs font-semibold flex items-center gap-1.5 shrink-0 self-start sm:self-center"
                                >
                                    {ctaLabel}
                                    <ArrowRight size={13} />
                                </button>
                            )}
                        </div>
                    );
                })}
            </div>
        </section>
    );
};

export default ActionRequiredPanel;
