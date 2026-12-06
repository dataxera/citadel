/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useCallback } from 'react';
import { useOutletContext, useNavigate } from 'react-router-dom';
import {
    RefreshCw,
    ShieldCheck,
    AlertTriangle,
    AlertOctagon,
    Rocket,
} from 'lucide-react';
import apiClient from '../services/api';
import { useVisibilityPolling } from '../hooks/useStatePolling';
import PageLayout from '../components/PageLayout';
import FleetHealthStrip from '../components/fleet/FleetHealthStrip';
import ActionRequiredPanel from '../components/fleet/ActionRequiredPanel';
import ClusterHealthGrid from '../components/fleet/ClusterHealthGrid';
import FleetAlertsPanel from '../components/fleet/FleetAlertsPanel';

const FLEET_POLL_INTERVAL_MS = 30000;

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
            <div className="space-y-6">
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
            </div>
        </PageLayout>
    );
};

export default HomePage;
