/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useCallback } from 'react';
import { Box } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    customApp
}) => {
    const {
        getPlatformState,
        refreshPlatformState,
        updatePlatformState,
        fetchPlatforms,
        fetchActions,
        executeAction,
        deletePlatform
    } = customApp;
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

    useVisibilityPolling(pollPlatformState, Boolean(selectedPlatformId));

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
            showSuccess('Status refreshed');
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
                showSuccess(force ? 'Custom App force-decommissioned successfully' : 'Custom App decommissioned successfully');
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
                showError(`Failed to decommission instance: ${errorMsg}`);
            }
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDelete = async (name) => {
        if (!selectedPlatformId) return;
        try {
            await deletePlatform(selectedPlatformId, name);
            showSuccess('Custom App deleted successfully');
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
                showError(`Failed to delete instance: ${errorMsg}`);
            }
        }
    };

    const renderConnectTab = () => {
        const endpoints = [];
        if (selectedPlatform && platformState?.extra_data?.namespace) {
            endpoints.push({
                title: 'Internal ClusterIP Service',
                code: `http://${selectedPlatform.name}.${platformState.extra_data.namespace}.svc.cluster.local:${selectedPlatform.http_port}`,
                description: 'Internal endpoint for connecting to this app within the Kubernetes cluster.'
            });
        }

        const ports = [];
        let isIngressUsed = false;
        const ingressDomain = platformState?.extra_data?.ingress_domain;

        if (platformState?.app_uri && ingressDomain) {
            try {
                const uriObj = new URL(platformState.app_uri);
                if (uriObj.hostname.endsWith(ingressDomain)) {
                    const scheme = uriObj.protocol.replace(':', '');
                    const port = uriObj.port ? parseInt(uriObj.port, 10) : (scheme === 'https' ? 443 : 80);
                    ports.push({
                        label: 'HTTP Ingress (Envoy)',
                        url: uriObj.origin,
                        port,
                        scheme
                    });
                    isIngressUsed = true;
                }
            } catch (e) {
                console.error('Failed to parse app_uri:', e);
            }
        }

        const lbIps = platformState?.load_balancer_ips || platformState?.extra_data?.load_balancer_ips || [];
        if (selectedPlatform?.enable_load_balancer && Array.isArray(selectedPlatform.load_balancer_ports)) {
            lbIps.forEach((ip) => {
                selectedPlatform.load_balancer_ports.forEach((mapping) => {
                    const proto = (mapping.protocol || 'TCP').toLowerCase();
                    ports.push({
                        label: `LoadBalancer (${mapping.name || `port-${mapping.port}`})`,
                        url: `${proto}://${ip}:${mapping.port}`,
                        port: mapping.port,
                        scheme: proto
                    });
                });
            });
        }

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={Box}
                        endpoints={endpoints}
                    />
                )}

                {ports.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={ports}
                        clusterNodes={platformState?.cluster_nodes}
                        isIngressUsed={isIngressUsed}
                        icon={Box}
                        iconColorClass="text-cyan-500"
                    />
                )}
            </div>
        );
    };

    return (
        <PlatformServiceView
            darkMode={darkMode}
            selectedPlatformId={selectedPlatformId}
            selectedPlatform={selectedPlatform}
            platformState={platformState}
            onBack={onBack}
            initialTab={initialTab}
            onRefresh={handleRefresh}
            fetchActions={fetchActions}
            executeAction={executeAction}
            isRefreshing={isRefreshing}
            onToggleActive={toggleActive}
            onDecommission={handleDecommission}
            onDelete={handleDelete}
            deleteTitle="Delete Custom App"
            deleteButtonText="DELETE APP"
            deleteModalTitle="Delete Custom App Instance"
            deleteWarningText="Permanently delete this Custom App instance and all associated configurations. The instance must be decommissioned before it can be deleted. This action cannot be undone."
            icon={Box}
            iconClassName="text-cyan-500"
            entityPath="/platform/custom-app"
            fetchPlatforms={fetchPlatforms}
            renderConnectTab={renderConnectTab}
            decommissionWarningText="Permanently delete all associated Kubernetes resources. This cannot be undone."
            notDeployedTitle="Custom App Not Deployed"
            notDeployedDescription="Deploy this Custom App to see connection info and access endpoints."
            deployButtonText="DEPLOY CUSTOM APP"
        />
    );
};

export default ServiceView;
