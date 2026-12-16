import React, { useState, useEffect, useCallback } from 'react';
import { Database } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import BackupsTab from './BackupsTab';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    pgsql
}) => {
    const { getPlatformState, refreshPlatformState, updatePlatformState, fetchPlatforms, fetchActions, executeAction, deletePlatform } = pgsql;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [availableActions, setAvailableActions] = useState([]);
    const [isExecutingAction, setIsExecutingAction] = useState(null);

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

    useEffect(() => {
        if (selectedPlatformId && platformState?.active && platformState?.status !== 'decommissioning') {
            fetchActions(selectedPlatformId).then(setAvailableActions);
        } else {
            setAvailableActions([]);
        }
    }, [selectedPlatformId, platformState?.active, platformState?.status, fetchActions]);

    const handleRefresh = async () => {
        if (!selectedPlatformId) return;
        setIsRefreshing(true);
        try {
            const updated = await refreshPlatformState(selectedPlatformId);
            setPlatformState(updated);
        } finally {
            setIsRefreshing(false);
        }
    };

    const toggleActive = async () => {
        if (!selectedPlatformId || !platformState) return;
        setPlatformState({ ...platformState, active: true, status: 'pending', message: 'Triggering deployment...' });
        try {
            const response = await updatePlatformState(selectedPlatformId, { active: true });
            if (response) {
                setPlatformState(response);
            }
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
            if (response) {
                setPlatformState(response);
            }
            if (response?.status === 'decommissioning' || response?.active) {
                showSuccess('Decommissioning initiated. Waiting for resources to terminate...');
            } else {
                showSuccess(force ? 'Cluster force-decommissioned successfully' : 'Cluster decommissioned successfully');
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
                showError(`Failed to decommission cluster: ${errorMsg}`);
            }
            const original = await getPlatformState(selectedPlatformId);
            setPlatformState(original);
        }
    };

    const handleDelete = async (name) => {
        if (!selectedPlatformId) return;
        try {
            await deletePlatform(selectedPlatformId, name);
            showSuccess('PostgreSQL cluster deleted successfully');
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

    const handleExecuteAction = async (actionName) => {
        if (!selectedPlatformId) return;
        setIsExecutingAction(actionName);
        try {
            await executeAction(selectedPlatformId, actionName);
            showSuccess(`Action ${actionName} triggered successfully`);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to trigger action ${actionName}: ${err.message}`);
        } finally {
            setIsExecutingAction(null);
        }
    };

    const renderConnectTab = () => {
        const lbIps = platformState?.extra_data?.load_balancer_ips || [];
        const isLbEnabled = selectedPlatform?.enable_loadbalancer || lbIps.length > 0;

        return (
            <div className="space-y-6">
                {platformState?.extra_data?.namespace && (
                    <InternalNetworkAccessBlock 
                        darkMode={darkMode}
                        endpoints={[
                            ...(platformState.extra_data.pgbouncer_host ? [{
                                title: 'PgBouncer (Read-Write)',
                                subtitle: 'Connection Pooler',
                                code: `${platformState.extra_data.pgbouncer_host}:5432`
                            }] : []),
                            { title: 'Read-Write (Direct)', subtitle: 'Internal Only', code: `${selectedPlatform.name}-rw.${platformState.extra_data.namespace}.svc.cluster.local:5432` },
                            { title: 'Read-Only (Direct)', subtitle: 'Internal Only', code: `${selectedPlatform.name}-ro.${platformState.extra_data.namespace}.svc.cluster.local:5432` },
                        ]}
                    />
                )}

                {isLbEnabled && (
                    <ExternalNetworkAccessBlock
                        darkMode={darkMode}
                        ports={[{
                            label: 'PgBouncer (LoadBalancer)',
                            port: 5432,
                            load_balancer_ips: lbIps
                        }]}
                        clusterNodes={platformState?.cluster_nodes || []}
                        cliInfo={lbIps.length > 0 ? {
                            command: () => `psql "host=${lbIps[0]} port=5432 user=${platformState?.db_user || 'pending'} dbname=${platformState?.db_name || 'pending'}"`,
                            languageButtons: ['python']
                        } : null}
                    />
                )}

                {platformState?.db_user && platformState?.db_pass && (
                    <CredentialBlock
                        darkMode={darkMode}
                        credentials={[
                            { label: 'Username', value: platformState?.db_user },
                            { label: 'Password', value: platformState?.db_pass, isMasked: true },
                            { label: 'Database', value: platformState?.db_name }
                        ]}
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
            isRefreshing={isRefreshing}
            onToggleActive={toggleActive}
            onDecommission={handleDecommission}
            onDelete={handleDelete}
            deleteModalTitle="Delete PostgreSQL Cluster"
            deleteWarningText="Permanently delete this PostgreSQL cluster and all associated database data. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
            availableActions={availableActions}
            isExecutingAction={isExecutingAction}
            onExecuteAction={handleExecuteAction}
            icon={Database}
            iconClassName="text-blue-400"
            entityPath="/platform/pgsql"
            fetchPlatforms={fetchPlatforms}
            renderConnectTab={renderConnectTab}
            extraTabs={[
                {
                    id: 'backups',
                    label: 'Backups',
                    render: ({ setActiveTab }) => (
                        <BackupsTab
                            darkMode={darkMode}
                            platformId={selectedPlatformId}
                            selectedPlatform={selectedPlatform}
                            isActive={Boolean(platformState?.active)}
                            pgsql={pgsql}
                            onOpenConfigure={() => setActiveTab('configure')}
                        />
                    ),
                },
            ]}
            decommissionWarningText="Decommissioning this cluster will permanently delete all associated Kubernetes resources and database data. This action cannot be undone."
            notDeployedTitle="Cluster Not Deployed"
            notDeployedDescription="This PostgreSQL cluster is currently not deployed. Deploy the cluster to see connection details and access endpoints."
            deployButtonText="DEPLOY CLUSTER"
        />
    );
};

export default ServiceView;
