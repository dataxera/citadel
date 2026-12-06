/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useState } from 'react';
import { useOutletContext } from 'react-router-dom';
import { Layers, Zap } from 'lucide-react';
import apiClient from '../../services/api';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useResourcePermissions } from '../../hooks/usePermissions';
import { useNotification } from '../../providers/NotificationProvider';
import {
    AdministrativeTab,
    ConfigurationTab,
    DEFAULT_SERVICE_TAB,
    ServiceDetailHeader,
    ServiceViewTabs,
} from '../../components/service_tabs';
import { getDataPlatformOverviewComponent } from './overviews';

const ACTIVE_POLL_INTERVAL_MS = 3000;
const IDLE_POLL_INTERVAL_MS = 10000;

/**
 * Detail controller for a deployed Data Platform suite.
 * Uses the shared ServiceDetailHeader, ServiceViewTabs (Overview, Configuration, Administrative),
 * and delegates the Overview tab to the blueprint-specific (or generic) overview component.
 */
const DetailView = ({ platformId, onBack }) => {
    const { darkMode, projects = [] } = useOutletContext() || {};
    const { showSuccess, showError } = useNotification();
    const { canUpdate, canDelete, canExecute } = useResourcePermissions('/data-platforms');

    const [suiteRecord, setSuiteRecord] = useState(null);
    const [statusData, setStatusData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [actionLoading, setActionLoading] = useState(false);
    const [error, setError] = useState(null);

    const fetchSuiteRecord = useCallback(async () => {
        try {
            const res = await apiClient.get(`/data-platforms/${platformId}`);
            setSuiteRecord(res.data?.data || null);
        } catch (err) {
            console.error('Failed to fetch data platform record:', err);
        }
    }, [platformId]);

    const fetchStatus = useCallback(
        async (isManual = false) => {
            if (isManual) setRefreshing(true);
            try {
                const res = await apiClient.get(`/data-platforms/${platformId}/_status`);
                setStatusData(res.data?.data || null);
                setError(null);
            } catch (err) {
                setError(err?.response?.data?.detail || 'Failed to load data platform status');
            } finally {
                setLoading(false);
                setRefreshing(false);
            }
        },
        [platformId]
    );

    useEffect(() => {
        fetchSuiteRecord();
    }, [fetchSuiteRecord]);

    const pollStatus = useCallback(() => {
        fetchStatus(false);
    }, [fetchStatus]);

    const isDeployInProgress = statusData?.deploy_state?.status === 'in_progress';
    useVisibilityPolling(
        pollStatus,
        Boolean(platformId),
        isDeployInProgress ? ACTIVE_POLL_INTERVAL_MS : IDLE_POLL_INTERVAL_MS
    );

    const handleRefresh = useCallback(async () => {
        setRefreshing(true);
        try {
            const res = await apiClient.post(`/data-platforms/${platformId}/_refresh`);
            setStatusData(res.data?.data || null);
            setError(null);
        } catch (err) {
            setError(err?.response?.data?.detail || 'Failed to refresh data platform status');
        } finally {
            setRefreshing(false);
        }
    }, [platformId]);

    const handleDeployAll = async () => {
        setActionLoading(true);
        try {
            await apiClient.post(`/data-platforms/${platformId}/_deploy`);
            showSuccess('Sequential background deployment queued for this Data Platform');
            await fetchStatus(true);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to trigger suite deployment');
        } finally {
            setActionLoading(false);
        }
    };

    const handleResumeDeploy = async () => {
        setActionLoading(true);
        try {
            await apiClient.post(`/data-platforms/${platformId}/_resume-deploy`);
            showSuccess('Deployment recovery triggered');
            await fetchStatus(true);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to resume deployment');
        } finally {
            setActionLoading(false);
        }
    };

    const handleDecommissionAll = async () => {
        setActionLoading(true);
        try {
            await apiClient.post(`/data-platforms/${platformId}/_decommission`);
            showSuccess('Decommission triggered for all services in this Data Platform');
            await fetchStatus(true);
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to decommission suite');
        } finally {
            setActionLoading(false);
        }
    };

    const handleDeleteSuite = async (typedName) => {
        try {
            await apiClient.delete(`/data-platforms/${platformId}`, {
                headers: { 'X-RESOURCE-NAME': typedName },
            });
            showSuccess('Data Platform deleted successfully');
            onBack();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to delete Data Platform');
        }
    };

    if (loading && !statusData) {
        return (
            <div className="py-20 flex flex-col items-center justify-center space-y-4">
                <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
                <p className="text-slate-500 text-base font-medium">Loading data platform...</p>
            </div>
        );
    }

    const summary = statusData?.summary || { total: 0, online: 0, pending: 0, health: 'offline' };
    const isAnyActive = (summary.online ?? 0) > 0 || (summary.pending ?? 0) > 0;
    const isAlreadyDeployed =
        isAnyActive || isDeployInProgress || statusData?.deploy_state?.status === 'completed';
    const overallStatus =
        summary.health === 'healthy'
            ? 'online'
            : summary.health === 'critical'
            ? 'error'
            : summary.health === 'degraded'
            ? 'pending'
            : 'offline';

    const project = projects.find((p) => String(p.id) === String(statusData?.project_id));
    const projectLabel = project
        ? project.title || project.name
        : statusData?.project_id != null
        ? `Project #${statusData.project_id}`
        : null;

    const OverviewComponent = getDataPlatformOverviewComponent(statusData?.blueprint_id);

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <ServiceDetailHeader
                icon={Layers}
                iconClassName="text-blue-400"
                title={statusData?.title || suiteRecord?.title || 'Data Platform'}
                status={overallStatus}
                instanceName={statusData?.name || suiteRecord?.name}
                projectLabel={projectLabel}
                onRefresh={handleRefresh}
                isRefreshing={refreshing}
                onBack={onBack}
                metaContent={
                    <span className="text-sm text-slate-500">
                        Blueprint: <span className="font-mono">{statusData?.blueprint_id}</span> &bull;{' '}
                        {summary.online ?? 0} of {summary.total ?? 0} services online
                    </span>
                }
                extraActions={
                    canExecute && !isAlreadyDeployed ? (
                        <button
                            id="dp-deploy-all-btn"
                            type="button"
                            onClick={handleDeployAll}
                            disabled={actionLoading}
                            className="dxc-btn-primary px-4 py-2 text-sm flex items-center gap-2"
                        >
                            <Zap size={15} />
                            Deploy All
                        </button>
                    ) : null
                }
            />

            {error && (
                <div className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 text-sm text-red-600 dark:text-red-300">
                    {error}
                </div>
            )}

            <ServiceViewTabs
                darkMode={darkMode}
                defaultTab={DEFAULT_SERVICE_TAB}
                tabs={[
                    {
                        id: 'overview',
                        label: 'Overview',
                        render: () => (
                            <OverviewComponent
                                darkMode={darkMode}
                                statusData={statusData}
                                canExecute={canExecute}
                                actionLoading={actionLoading}
                                onDeployAll={handleDeployAll}
                                onResumeDeploy={handleResumeDeploy}
                            />
                        ),
                    },
                    ...(canUpdate && suiteRecord
                        ? [
                              {
                                  id: 'configure',
                                  label: 'Configuration',
                                  render: ({ setActiveTab }) => (
                                      <ConfigurationTab
                                          darkMode={darkMode}
                                          entityPath="/data-platforms"
                                          initialData={suiteRecord}
                                          onCancel={() => setActiveTab(DEFAULT_SERVICE_TAB)}
                                          onSuccess={async () => {
                                              await fetchSuiteRecord();
                                              await fetchStatus(true);
                                              setActiveTab(DEFAULT_SERVICE_TAB);
                                          }}
                                      />
                                  ),
                              },
                          ]
                        : []),
                    ...(canExecute || canDelete
                        ? [
                              {
                                  id: 'admin',
                                  label: 'Administrative',
                                  render: () => (
                                      <AdministrativeTab
                                          darkMode={darkMode}
                                          resourceName={statusData?.name || suiteRecord?.name}
                                          isActive={isAnyActive}
                                          onDecommission={canExecute ? handleDecommissionAll : undefined}
                                          decommissionTitle="Decommission Data Platform"
                                          decommissionButtonText="DECOMMISSION ALL"
                                          decommissionModalTitle="Confirm Suite Decommissioning"
                                          decommissionWarningText="Decommissioning this Data Platform will remove all deployed Kubernetes workloads in reverse dependency order. This action cannot be undone."
                                          onDelete={canDelete ? handleDeleteSuite : undefined}
                                          deleteTitle="Delete Data Platform"
                                          deleteButtonText="DELETE DATA PLATFORM"
                                          deleteModalTitle="Confirm Deletion"
                                          deleteWarningText="Permanently delete this Data Platform grouping record. Services must be decommissioned before deleting."
                                      />
                                  ),
                              },
                          ]
                        : []),
                ]}
            />
        </div>
    );
};

export default DetailView;
