// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { Network } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';

/**
 * ServiceView displays detail, status, and connection options for a single Apache NiFi platform instance.
 */
const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    nifi
}) => {
    const { getPlatformState, refreshPlatformState, updatePlatformState, fetchPlatforms, fetchActions, executeAction, deletePlatform } = nifi;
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
                showSuccess(force ? 'NiFi cluster force-decommissioned successfully' : 'NiFi cluster decommissioned successfully');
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
            showSuccess('NiFi cluster deleted successfully');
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

        // Internal Service Access
        if (selectedPlatform && platformState?.extra_data?.namespace) {
            const svcName = platformState.extra_data.service_name || `${selectedPlatform.name}-nifi-service`;
            const ns = platformState.extra_data.namespace;
            endpoints.push({
                title: 'NiFi Service endpoint',
                code: `http://${svcName}.${ns}.svc.cluster.local:8080`,
                description: 'Internal NiFi UI endpoint for in-cluster client applications.'
            });
        }

        // External access — build ports array from nifi_uri (ingress) or node_ports
        const ports = [];
        let nifiUriObj = null;
        if (platformState?.nifi_uri) {
            try {
                nifiUriObj = new URL(platformState.nifi_uri);
            } catch (e) {
                console.error('Failed to parse nifi_uri:', e);
            }
        }

        const ingressDomain = platformState?.extra_data?.ingress_domain;
        let isIngressUsed = false;

        if (nifiUriObj && ingressDomain && nifiUriObj.hostname.endsWith(ingressDomain)) {
            ports.push({
                label: 'NiFi Web UI (Envoy Ingress)',
                load_balancer_ips: [nifiUriObj.hostname],
                port: nifiUriObj.port ? parseInt(nifiUriObj.port) : (nifiUriObj.protocol === 'https:' ? 443 : 80),
                scheme: nifiUriObj.protocol.replace(':', '')
            });
            isIngressUsed = true;
        }

        const httpPort = platformState?.node_ports?.find(np => np.port === 8080);
        if (httpPort) {
            ports.push({
                label: 'NiFi Web UI (NodePort)',
                node_port: httpPort.node_port,
                scheme: nifiUriObj ? nifiUriObj.protocol.replace(':', '') : 'http'
            });
        } else if (!isIngressUsed && nifiUriObj) {
            ports.push({
                label: 'NiFi Web UI (NodePort)',
                node_port: nifiUriObj.port ? parseInt(nifiUriObj.port) : 8080,
                scheme: nifiUriObj.protocol.replace(':', '')
            });
        }

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={Network}
                        endpoints={endpoints}
                    />
                )}
                {ports.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={ports}
                        clusterNodes={platformState?.cluster_nodes}
                        isIngressUsed={isIngressUsed}
                        icon={Network}
                        iconColorClass="text-orange-400"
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
            deleteModalTitle="Delete Apache NiFi"
            deleteWarningText="Permanently delete this Apache NiFi cluster, all flow configurations, and associated resources. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
            icon={Network}
            iconClassName="text-orange-400"
            entityPath="/platform/nifi"
            fetchPlatforms={fetchPlatforms}
            renderConnectTab={renderConnectTab}
            decommissionWarningText="Permanently delete all associated resources. Ensure no services depend on this cluster before decommissioning."
            notDeployedTitle="Apache NiFi Not Deployed"
            notDeployedDescription="Deploy Apache NiFi to see connection endpoints."
            deployButtonText="DEPLOY NIFI"
        />
    );
};

export default ServiceView;
