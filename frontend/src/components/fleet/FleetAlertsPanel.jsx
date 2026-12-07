/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { Bell, AlertOctagon, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import StatusBadge from '../StatusBadge';

/**
 * Displays active firing Alertmanager/Prometheus alerts across the fleet.
 */
const FleetAlertsPanel = ({ alerts = [], alertmanagerAvailable = false, className = '' }) => {
    const [severityFilter, setSeverityFilter] = useState('all');

    const filteredAlerts = alerts.filter((a) => {
        if (severityFilter === 'all') return true;
        return a.severity === severityFilter;
    });

    return (
        <section
            id="fleet-alerts-panel"
            className={`dxc-card p-5 flex flex-col gap-3 overflow-hidden ${className}`}
        >
            <div className="flex flex-wrap items-center justify-between gap-2 shrink-0">
                <div className="flex items-center gap-2">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Cluster Alerts
                    </h3>
                    {alerts.length > 0 && (
                        <span className="dxc-badge dxc-badge-danger text-[10px]">{alerts.length}</span>
                    )}
                </div>

                {alerts.length > 0 && (
                    <div className="flex items-center gap-1.5">
                        {['all', 'critical', 'warning'].map((sev) => (
                            <button
                                key={sev}
                                type="button"
                                onClick={() => setSeverityFilter(sev)}
                                className={`px-2.5 py-1 rounded-lg text-xs font-semibold capitalize border transition-colors ${
                                    severityFilter === sev
                                        ? 'bg-slate-900 text-white border-slate-900 dark:bg-white dark:text-slate-900 dark:border-white'
                                        : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50 dark:bg-slate-800/80 dark:text-slate-200 dark:border-slate-700 dark:hover:bg-slate-700'
                                }`}
                            >
                                {sev}
                            </button>
                        ))}
                    </div>
                )}
            </div>

            {!alertmanagerAvailable && alerts.length === 0 ? (
                <div className="flex items-start gap-3 pt-2 text-sm text-slate-500 dark:text-slate-400">
                    <Bell size={18} className="shrink-0 text-slate-400 mt-0.5" />
                    <span>
                        Alertmanager / Prometheus is not detected on online clusters. Install{' '}
                        <strong className="text-slate-700 dark:text-slate-200">Kube Prometheus Stack</strong>{' '}
                        in cluster integrations to enable live alert monitoring.
                    </span>
                </div>
            ) : alerts.length === 0 ? (
                <div className="flex items-center gap-3 pt-2 text-sm text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 size={18} className="shrink-0 text-emerald-500" />
                    <span>No active alerts firing across monitored clusters.</span>
                </div>
            ) : filteredAlerts.length === 0 ? (
                <div className="flex items-center gap-3 pt-2 text-sm text-slate-500 dark:text-slate-400">
                    <CheckCircle2 size={18} className="shrink-0 text-slate-400" />
                    <span>No {severityFilter} alerts firing.</span>
                </div>
            ) : (
                <div className="flex-1 min-h-0 max-h-[320px] xl:max-h-none overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800/80 -mx-5 px-5">
                    {filteredAlerts.map((alert, idx) => {
                        const sev = (alert.severity || 'none').toLowerCase();
                        const isCrit = sev === 'critical';
                        const isWarn = sev === 'warning';
                        const iconBoxClass = isCrit
                            ? 'bg-rose-500/15 text-rose-500'
                            : isWarn
                                ? 'bg-amber-500/15 text-amber-500'
                                : 'bg-slate-500/10 text-slate-400';

                        return (
                            <div
                                key={`${alert.cluster_id}-${alert.name}-${alert.namespace}-${idx}`}
                                className="py-3 first:pt-1 last:pb-1 flex items-start gap-3 hover:bg-slate-50/70 dark:hover:bg-slate-900/50 transition-colors"
                            >
                                <div className={`p-1.5 rounded-lg shrink-0 mt-0.5 ${iconBoxClass}`}>
                                    {isCrit ? (
                                        <AlertOctagon size={15} />
                                    ) : isWarn ? (
                                        <AlertTriangle size={15} />
                                    ) : (
                                        <Info size={15} />
                                    )}
                                </div>
                                <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <span className="text-sm font-bold text-slate-900 dark:text-white">
                                            {alert.name}
                                        </span>
                                        <StatusBadge status={sev} />
                                        {alert.cluster_name && (
                                            <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                {alert.cluster_name}
                                            </span>
                                        )}
                                        {alert.namespace && (
                                            <span className="text-xs font-mono text-slate-500 dark:text-slate-400">
                                                ns/{alert.namespace}
                                            </span>
                                        )}
                                    </div>
                                    {alert.summary && (
                                        <p className="text-xs text-slate-600 dark:text-slate-300 mt-1">
                                            {alert.summary}
                                        </p>
                                    )}
                                </div>
                            </div>
                        );
                    })}
                </div>
            )}
        </section>
    );
};

export default FleetAlertsPanel;
