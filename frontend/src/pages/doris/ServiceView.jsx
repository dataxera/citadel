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
import { useProjects } from '../../hooks/useResources';
import apiClient from '../../services/api';
import BackupsTab from './BackupsTab';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    doris
}) => {
    const navigate = useNavigate();
    const { projects } = useProjects();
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
    const [s3Storages, setS3Storages] = useState([]);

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

    useEffect(() => {
        let cancelled = false;
        apiClient.get('/s3_storages')
            .then((res) => {
                if (!cancelled) {
                    setS3Storages(res.data?.data || []);
                }
            })
            .catch(() => {
                if (!cancelled) setS3Storages([]);
            });
        return () => {
            cancelled = true;
        };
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

        const lbIps = platformState?.extra_data?.load_balancer_ips || [];
        ports.push({
            label: 'MySQL Query (LoadBalancer)',
            port: 3306,
            load_balancer_ips: lbIps
        });

        const cliInfo = lbIps.length > 0 ? {
            command: () => `mysql -h ${lbIps[0]} -P 3306 -u root -p`,
            languageButtons: []
        } : null;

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

                {ports.length > 0 && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={ports}
                        clusterNodes={platformState?.cluster_nodes || []}
                        cliInfo={cliInfo}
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

    const extraTabs = [
        {
            id: 'backups',
            label: 'Backups',
            render: ({ setActiveTab }) => (
                <BackupsTab
                    darkMode={darkMode}
                    platformId={selectedPlatformId}
                    selectedPlatform={selectedPlatform}
                    platformState={platformState}
                    isActive={Boolean(platformState?.active)}
                    doris={doris}
                    projects={projects}
                    s3Storages={s3Storages}
                    onOpenConfigure={() => setActiveTab('configure')}
                    onRefreshState={handleRefresh}
                />
            ),
        },
    ];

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
