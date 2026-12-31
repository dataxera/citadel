/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { Database, ExternalLink, RotateCcw } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    doris
}) => {
    const navigate = useNavigate();
    const {
        getPlatformState,
        refreshPlatformState,
        updatePlatformState,
        fetchPlatforms,
        fetchActions,
        executeAction,
        deletePlatform,
    } = doris;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);

    const { showSuccess, showError } = useNotification();

    const pollPlatformState = useCallback(() => {
        if (!selectedPlatformId) return;
        getPlatformState(selectedPlatformId).then(setPlatformState).catch(console.error);
    }, [selectedPlatformId, getPlatformState]);

    useEffect(() => {
        if (!selectedPlatformId) {
            setPlatformState(null);
        }
    }, [selectedPlatformId]);

    const restoreStatus = platformState?.extra_data?.restore_state?.status;
    useEffect(() => {
        if (restoreStatus === 'completed' || restoreStatus === 'error') {
            fetchPlatforms();
        }
    }, [restoreStatus, fetchPlatforms]);

    useVisibilityPolling(pollPlatformState, Boolean(selectedPlatformId));

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
            showSuccess("Status refreshed");
        } finally {
            setIsRefreshing(false);
        }
    };

    const toggleActive = async () => {
        if (!selectedPlatformId || !platformState) return;
        setPlatformState({ ...platformState, active: true, status: 'pending', message: 'Triggering deployment...' });
        try {
            const response = await updatePlatformState(selectedPlatformId, { active: true });
            if (response) setPlatformState(response);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to trigger deployment: ${err.message}`);
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDecommission = async (name, options = {}) => {
        if (!selectedPlatformId) return;
        const force = Boolean(options?.force);
        setPlatformState({
            ...platformState,
            active: !force,
            status: force ? 'offline' : 'decommissioning',
            message: force ? 'Force decommissioning...' : 'Decommissioning...'
        });
        try {
            const response = await updatePlatformState(
                selectedPlatformId,
                { active: false, force },
                { 'X-RESOURCE-NAME': name }
            );
            if (response) setPlatformState(response);
            if (response?.status === 'decommissioning' || response?.active) {
                showSuccess('Decommissioning initiated. Waiting for resources to terminate...');
            } else {
                showSuccess(force ? 'Doris cluster force-decommissioned successfully' : 'Doris cluster decommissioned successfully');
            }
            await handleRefresh();
        } catch (err) {
            let errorMsg = err.message;
            if (err.response?.data?.detail) {
                const detail = err.response.data.detail;
                if (Array.isArray(detail) && detail.length > 0) {
                    errorMsg = detail[0].msg || errorMsg;
                } else if (typeof detail === 'string') {
                    errorMsg = detail;
                }
            } else if (err.response?.data?.message) {
                errorMsg = err.response.data.message;
            }
            if (err.response?.status !== 422) {
                showError(`Failed to decommission: ${errorMsg}`);
            }
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDelete = async (name) => {
        if (!selectedPlatformId) return;
        try {
            await deletePlatform(selectedPlatformId, name);
            showSuccess('Doris cluster deleted successfully');
            if (onBack) onBack();
        } catch (err) {
            let errorMsg = err.message;
            if (err.response?.data?.detail) {
                const detail = err.response.data.detail;
                if (Array.isArray(detail) && detail.length > 0) {
                    errorMsg = detail[0].msg || errorMsg;
                } else if (typeof detail === 'string') {
                    errorMsg = detail;
                }
            } else if (err.response?.data?.message) {
                errorMsg = err.response.data.message;
            }
            if (err.response?.status !== 422) {
                showError(`Failed to delete cluster: ${errorMsg}`);
            }
        }
    };

    const renderConnectTab = () => {
        const endpoints = [];
        const ns = platformState?.extra_data?.namespace || 'default';
        if (selectedPlatform) {
            const feServiceName = `${selectedPlatform.name}-fe-service`;
            endpoints.push({
                title: 'MySQL Protocol (Direct)',
                subtitle: 'Internal Only',
                code: `${feServiceName}.${ns}.svc.cluster.local:9030`,
                description: 'Internal MySQL query port (9030) for connecting applications and analytics engines.'
            });
            endpoints.push({
                title: 'Frontend Web UI / REST',
                subtitle: 'Internal Only',
                code: `http://${feServiceName}.${ns}.svc.cluster.local:8030`,
                description: 'Internal HTTP endpoint for Web Console and Stream Load operations.'
            });
        }

        const ports = [];
        let isIngressUsed = false;
        const ingressDomain = platformState?.extra_data?.ingress_domain;

        if (ingressDomain) {
            ports.push({
                label: 'Web UI (Ingress)',
                port: 443,
                scheme: 'https',
                url: `https://${selectedPlatform.name}.${ingressDomain}`
            });
            isIngressUsed = true;
        }

        const adminPassword = platformState?.db_pass || platformState?.admin_password || selectedPlatform.admin_password;

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={Database}
                        endpoints={endpoints}
                    />
                )}

                <div
                    id="doris-vpn-access-notice"
                    className="rounded-xl border border-blue-500/25 bg-blue-500/5 p-4 text-xs text-slate-600 dark:text-slate-300"
                >
                    <p className="text-sm font-semibold text-slate-900 dark:text-white mb-1">
                        Private Network / WireGuard VPN Access for MySQL Protocol
                    </p>
                    <p>
                        Direct MySQL query access (port <code className="font-mono">9030</code>) is restricted to cluster-internal traffic and WireGuard VPN clients. Only the HTTPS Web UI is exposed through the cluster Envoy Gateway.
                    </p>
                </div>

                {ports.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={ports}
                        clusterNodes={platformState?.cluster_nodes || []}
                        isIngressUsed={isIngressUsed}
                        icon={Database}
                    />
                )}

                {adminPassword && (
                    <CredentialBlock
                        darkMode={darkMode}
                        credentials={[
                            { label: 'Admin Username', value: platformState?.db_user || platformState?.admin_user || 'root' },
                            { label: 'Admin Password', value: adminPassword, isMasked: true },
                        ]}
                    />
                )}
            </div>
        );
    };

    const restoredSourceCluster = selectedPlatform?.restored_from_id
        ? (doris?.platforms || []).find((p) => String(p.id) === String(selectedPlatform.restored_from_id))
        : null;

    const restoredHeaderMeta = selectedPlatform?.restored_from_id ? (
        <button
            id="doris-header-restored-source-btn"
            type="button"
            onClick={() => navigate(`/platform/doris/${selectedPlatform.restored_from_id}`)}
            className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-700 dark:text-cyan-300 border border-cyan-500/25 shrink-0"
        >
            <RotateCcw size={12} />
            <span>
                Restored from{' '}
                <span className="font-bold">
                    {restoredSourceCluster?.title ||
                        restoredSourceCluster?.name ||
                        `#${selectedPlatform.restored_from_id}`}
                </span>
            </span>
            <ExternalLink size={11} className="opacity-70" />
        </button>
    ) : null;

    const extraTabs = [];

    return (
        <PlatformServiceView
            darkMode={darkMode}
            selectedPlatformId={selectedPlatformId}
            selectedPlatform={selectedPlatform}
            platformState={platformState}
            onBack={onBack}
            onRefresh={handleRefresh}
            fetchActions={fetchActions}
            executeAction={executeAction}
            isRefreshing={isRefreshing}
            onToggleActive={toggleActive}
            onDecommission={handleDecommission}
            onDelete={handleDelete}
            deleteModalTitle="Delete Doris Cluster"
            deleteWarningText="Permanently delete this Doris cluster, all FE/BE nodes, and associated storage. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
            icon={Database}
            iconClassName="text-cyan-400"
            entityPath="/platform/doris"
            fetchPlatforms={fetchPlatforms}
            headerMetaContent={restoredHeaderMeta}
            extraTabs={extraTabs}
            renderConnectTab={renderConnectTab}
            initialTab={initialTab}
            decommissionWarningText="Permanently delete all associated Kubernetes resources and data for this Doris cluster. This action cannot be undone."
            notDeployedTitle="Apache Doris Not Deployed"
            notDeployedDescription="Deploy the Apache Doris cluster to start querying and access the web console."
            deployButtonText="DEPLOY DORIS"
        />
    );
};

export default ServiceView;
