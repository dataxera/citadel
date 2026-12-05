/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useCallback } from 'react';
import { useOutletContext, useNavigate } from 'react-router-dom';
import {
    Database,
    Boxes,
    Box,
    Wind,
    LayoutDashboard,
    Activity,
    RefreshCcw,
    RefreshCw,
    Network,
    ShieldCheck,
    AlertTriangle,
    AlertOctagon,
    Rocket,
    ChevronRight,
} from 'lucide-react';
import apiClient from '../services/api';
import { useVisibilityPolling } from '../hooks/useStatePolling';
import PageLayout from '../components/PageLayout';
import FleetHealthStrip from '../components/fleet/FleetHealthStrip';
import ActionRequiredPanel from '../components/fleet/ActionRequiredPanel';
import ClusterHealthGrid from '../components/fleet/ClusterHealthGrid';
import FleetAlertsPanel from '../components/fleet/FleetAlertsPanel';

const FLEET_POLL_INTERVAL_MS = 30000;

const PLATFORM_META = {
    pgsql: { icon: Database, color: 'text-blue-500 bg-blue-500/10' },
    doris: { icon: Database, color: 'text-cyan-500 bg-cyan-500/10' },
    hms: { icon: Boxes, color: 'text-purple-500 bg-purple-500/10' },
    kafka: { icon: RefreshCcw, color: 'text-amber-500 bg-amber-500/10' },
    trino: { icon: Wind, color: 'text-sky-500 bg-sky-500/10' },
    airflow: { icon: Activity, color: 'text-teal-500 bg-teal-500/10' },
    nifi: { icon: Network, color: 'text-orange-500 bg-orange-500/10' },
    superset: { icon: LayoutDashboard, color: 'text-pink-500 bg-pink-500/10' },
    custom_app: { icon: Box, color: 'text-indigo-500 bg-indigo-500/10' },
};

const HEALTH_BADGE_CONFIG = {
    healthy: {
        label: 'Fleet Healthy',
        className: 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
        Icon: ShieldCheck,
    },
    degraded: {
        label: 'Degraded',
        className: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30',
        Icon: AlertTriangle,
    },
    critical: {
        label: 'Critical Issues',
        className: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30',
        Icon: AlertOctagon,
    },
};

const HomePage = () => {
    const { selectedProject } = useOutletContext() || {};
    const navigate = useNavigate();

    const [overview, setOverview] = useState(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState(null);
    const [lastUpdated, setLastUpdated] = useState(null);

    const fetchOverview = useCallback(
        async (forceRefresh = false) => {
            if (forceRefresh) {
                setRefreshing(true);
            }
            try {
                const params = {};
                if (selectedProject?.id) {
                    params.project_id = selectedProject.id;
                }
                if (forceRefresh) {
                    params.refresh = true;
                }
                const res = await apiClient.get('/fleet/_overview', { params });
                setOverview(res.data?.data || null);
                setError(null);
                setLastUpdated(new Date());
            } catch (err) {
                console.error('Failed to fetch fleet overview:', err);
                setError(err?.response?.data?.detail || 'Failed to load fleet overview');
            } finally {
                setLoading(false);
                setRefreshing(false);
            }
        },
        [selectedProject?.id]
    );

    const pollOverview = useCallback(() => {
        fetchOverview(false);
    }, [fetchOverview]);

    useVisibilityPolling(pollOverview, true, FLEET_POLL_INTERVAL_MS);

    const summary = overview?.summary || {};
    const actionsRequired = overview?.actions_required || [];
    const clusters = overview?.clusters || [];
    const alerts = overview?.alerts || [];
    const platforms = overview?.platforms || [];

    const healthState = HEALTH_BADGE_CONFIG[summary.health] || HEALTH_BADGE_CONFIG.healthy;
    const HealthIcon = healthState.Icon;

    const showQuickstartBtn = clusters.length === 0 || (summary.services_total ?? 0) === 0;

    const headerActions = (
        <div className="flex flex-wrap items-center gap-3">
            {showQuickstartBtn && (
                <button
                    id="fleet-quickstart-wizard-btn"
                    type="button"
                    onClick={() => navigate('/getting-started')}
                    className="dxc-btn-primary px-4 py-2 text-xs sm:text-sm flex items-center gap-2"
                >
                    <Rocket size={15} />
                    Quickstart Wizard
                </button>
            )}
            {overview && (
                <span
                    id="fleet-overall-health-badge"
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-bold ${healthState.className}`}
                >
                    <HealthIcon size={14} />
                    {healthState.label}
                </span>
            )}
            {lastUpdated && (
                <span className="text-xs text-slate-400 hidden sm:inline">
                    Updated {lastUpdated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                </span>
            )}
            <button
                id="fleet-refresh-btn"
                type="button"
                onClick={() => fetchOverview(true)}
                disabled={refreshing}
                className="dxc-btn-secondary px-4 py-2 text-xs sm:text-sm flex items-center gap-2"
            >
                <RefreshCw size={15} className={refreshing ? 'animate-spin' : ''} />
                {refreshing ? 'Refreshing...' : 'Refresh'}
            </button>
        </div>
    );

    return (
        <PageLayout
            title={selectedProject ? `Stack: ${selectedProject.title}` : 'Fleet Overview'}
            description={
                selectedProject
                    ? `Operational health, cluster capacity, and alerts scoped to ${selectedProject.title}.`
                    : 'Cluster health, action-required triage, capacity, and platform status across your fleet.'
            }
            headerActions={headerActions}
            isLoading={loading && !overview}
        >
            <div className="space-y-8">
                {error && (
                    <div
                        id="fleet-error-banner"
                        className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 text-sm text-red-700 dark:text-red-300"
                    >
                        {error}
                    </div>
                )}

                {/* 1. Top-Level KPI Health Strip */}
                <FleetHealthStrip summary={summary} />

                {/* 2. Action Required / Triage Queue */}
                <ActionRequiredPanel
                    actions={actionsRequired}
                    hasClusters={clusters.length > 0}
                    onLaunchWizard={() => navigate('/getting-started')}
                />

                {/* 3. Cluster Health & Active Alerts */}
                <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 items-start">
                    <ClusterHealthGrid clusters={clusters} />
                    <FleetAlertsPanel
                        alerts={alerts}
                        alertmanagerAvailable={Boolean(summary.alertmanager_available)}
                    />
                </div>

                {/* 4. Platform Services Health Matrix */}
                <section id="fleet-platform-health-matrix" className="space-y-4">
                    <div className="flex items-center justify-between">
                        <h3 className="text-lg font-bold tracking-tight text-slate-950 dark:text-white">
                            Platform Services Health
                        </h3>
                        <span className="text-xs text-slate-500 dark:text-slate-400">
                            {summary.services_online ?? 0} of {summary.services_total ?? 0} online
                        </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                        {platforms.map((pf) => {
                            const meta = PLATFORM_META[pf.key] || {
                                icon: Box,
                                color: 'text-slate-500 bg-slate-500/10',
                            };
                            const IconComponent = meta.icon;
                            const unhealthyCount = pf.error + pf.offline;

                            return (
                                <div
                                    key={pf.key}
                                    onClick={() => navigate(pf.route)}
                                    className="fleet-platform-card dxc-card-interactive group flex items-center justify-between gap-3 p-4 sm:p-5"
                                >
                                    <div className="flex items-center gap-3.5 min-w-0">
                                        <div className={`w-11 h-11 rounded-xl flex items-center justify-center shrink-0 ${meta.color}`}>
                                            <IconComponent className="w-5 h-5" />
                                        </div>
                                        <div className="min-w-0">
                                            <h4 className="text-sm font-bold truncate text-slate-900 dark:text-white">
                                                {pf.label}
                                            </h4>
                                            <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[11px] font-semibold">
                                                {pf.total === 0 ? (
                                                    <span className="text-slate-400 dark:text-slate-500">
                                                        0 deployed
                                                    </span>
                                                ) : (
                                                    <>
                                                        {pf.online > 0 && (
                                                            <span className="text-emerald-600 dark:text-emerald-400">
                                                                {pf.online} online
                                                            </span>
                                                        )}
                                                        {pf.pending > 0 && (
                                                            <span className="text-amber-600 dark:text-amber-400">
                                                                {pf.pending} pending
                                                            </span>
                                                        )}
                                                        {unhealthyCount > 0 && (
                                                            <span className="text-rose-600 dark:text-rose-400">
                                                                {unhealthyCount} error/offline
                                                            </span>
                                                        )}
                                                    </>
                                                )}
                                            </div>
                                        </div>
                                    </div>
                                    <div className="flex items-center gap-2 shrink-0">
                                        <span className={`dxc-badge tabular-nums ${pf.total > 0 ? 'dxc-badge-info' : 'dxc-badge-neutral'}`}>
                                            {pf.total}
                                        </span>
                                        <ChevronRight size={16} className="text-slate-400 opacity-0 group-hover:opacity-100 group-hover:translate-x-0.5 transition-all" />
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                </section>
            </div>
        </PageLayout>
    );
};

export default HomePage;
