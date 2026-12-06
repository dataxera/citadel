// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import { RefreshCcw } from 'lucide-react';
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
    kafka
}) => {
    const { getPlatformState, refreshPlatformState, updatePlatformState, fetchPlatforms, fetchActions, executeAction, deletePlatform } = kafka;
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
                showSuccess(force ? 'Kafka cluster force-decommissioned successfully' : 'Kafka cluster decommissioned successfully');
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
            showSuccess('Kafka cluster deleted successfully');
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

        if (platformState?.kafka_url) {
            endpoints.push({
                title: 'Kafka Bootstrap Servers',
                code: platformState.kafka_url,
                description: 'Internal Kafka bootstrap connection string for client applications.'
            });
        } else if (selectedPlatform && platformState?.extra_data?.namespace) {
            const svcName = platformState.extra_data.service_name || selectedPlatform.name;
            const ns = platformState.extra_data.namespace;
            endpoints.push({
                title: 'Kafka Bootstrap Servers',
                code: `${svcName}.${ns}.svc.cluster.local:9092`,
                description: 'Internal Kafka bootstrap connection string for client applications.'
            });
        }

        if (platformState?.kafka_external_url) {
            endpoints.push({
                title: 'External Kafka Bootstrap Servers (LoadBalancer)',
                code: platformState.kafka_external_url,
                description: 'External Kafka bootstrap connection string via LoadBalancer.'
            });
        }

        const externalPorts = [];
        const lbIps = platformState?.extra_data?.load_balancer_ips || [];
        const isLbEnabled = selectedPlatform?.enable_loadbalancer || lbIps.length > 0;

        if (isLbEnabled) {
            externalPorts.push({
                label: 'Kafka SSL LoadBalancer',
                port: 9094,
                load_balancer_ips: lbIps
            });
        }

        const externalPort = platformState?.node_ports?.find(np => np.port === 9094 || np.name?.endsWith('-external-bootstrap'));
        if (externalPort) {
            externalPorts.push({
                label: 'Kafka SSL NodePort',
                node_port: externalPort.node_port
            });
        }

        return (
            <div className="space-y-6">
                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={RefreshCcw}
                        endpoints={endpoints}
                    />
                )}

                {externalPorts.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={externalPorts}
                        clusterNodes={platformState?.cluster_nodes}
                        cliInfo={{
                            command: (node) => {
                                const target = lbIps.length > 0
                                    ? `${lbIps[0]}:9094`
                                    : (externalPort ? `${node?.hostname || platformState?.cluster_nodes?.[0]?.hostname || '[NODE_HOSTNAME]'}:${externalPort.node_port}` : (platformState?.kafka_external_url || '[LOADBALANCER_OR_NODE_HOSTNAME]:9094'));
                                return `kcat -b ${target} -L -X security.protocol=SSL`;
                            },
                            languageButtons: []
                        }}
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
            deleteModalTitle="Delete Apache Kafka"
            deleteWarningText="Permanently delete this Apache Kafka cluster, topics, and all associated configurations. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
            icon={RefreshCcw}
            iconClassName="text-cyan-400"
            entityPath="/platform/kafka"
            fetchPlatforms={fetchPlatforms}
            renderConnectTab={renderConnectTab}
            decommissionWarningText="Permanently delete all associated resources. Ensure no services depend on this cluster before decommissioning."
            notDeployedTitle="Apache Kafka Not Deployed"
            notDeployedDescription="Deploy Apache Kafka to see connection endpoints."
            deployButtonText="DEPLOY KAFKA"
        />
    );
};

export default ServiceView;
