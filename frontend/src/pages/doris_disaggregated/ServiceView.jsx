/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRightLeft, Database } from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import PlatformServiceView from '../../components/PlatformServiceView';
import Modal from '../../components/Modal';
import { InternalNetworkAccessBlock, ExternalNetworkAccessBlock, CredentialBlock } from '../../components/ServiceBlocks';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import apiClient from '../../services/api';

const ServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    onBack,
    initialTab,
    doris
}) => {
    const {
        getPlatformState,
        refreshPlatformState,
        updatePlatformState,
        fetchPlatforms,
        fetchActions,
        executeAction,
        deletePlatform,
        switchFdb,
    } = doris;
    const [platformState, setPlatformState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [fdbClusters, setFdbClusters] = useState([]);
    const [switchModalOpen, setSwitchModalOpen] = useState(false);
    const [switchTargetId, setSwitchTargetId] = useState('');
    const [switchForce, setSwitchForce] = useState(false);
    const [isSwitchingFdb, setIsSwitchingFdb] = useState(false);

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
        let cancelled = false;
        apiClient.get('/platform/foundationdb')
            .then((res) => {
                if (!cancelled) {
                    setFdbClusters(res.data?.data || []);
                }
            })
            .catch(() => {
                if (!cancelled) setFdbClusters([]);
            });
        return () => {
            cancelled = true;
        };
    }, [selectedPlatformId]);

    const handleOpenSwitchFdb = () => {
        const candidates = fdbClusters.filter(
            (c) => !c.is_replica && String(c.id) !== String(selectedPlatform?.platform_fdb_id)
        );
        setSwitchTargetId(candidates.length > 0 ? String(candidates[0].id) : '');
        setSwitchForce(false);
        setSwitchModalOpen(true);
    };

    const handleSwitchFdbSubmit = async (e) => {
        e.preventDefault();
        if (!selectedPlatformId || !switchTargetId) return;
        setIsSwitchingFdb(true);
        try {
            const res = await switchFdb(selectedPlatformId, {
                target_fdb_id: Number(switchTargetId),
                force: Boolean(switchForce),
            });
            showSuccess(
                `Switched FoundationDB to ${res?.switch?.target_fdb_name || `#${switchTargetId}`}`
            );
            setSwitchModalOpen(false);
            await handleRefresh();
        } catch (err) {
            showError(`Failed to switch FoundationDB: ${err.response?.data?.detail || err.message}`);
        } finally {
            setIsSwitchingFdb(false);
        }
    };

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
                showSuccess(
                    force
                        ? 'Disaggregated Doris cluster force-decommissioned successfully'
                        : 'Disaggregated Doris cluster decommissioned successfully'
                );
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
            showSuccess('Disaggregated Doris cluster deleted successfully');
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
            const feServiceName = `${selectedPlatform.name}-fe`;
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
            endpoints.push({
                title: 'MetaService (MS)',
                subtitle: 'Internal Only',
                code: `${selectedPlatform.name}-ms.${ns}.svc.cluster.local:5000`,
                description: 'Internal MetaService gRPC endpoint backed by FoundationDB.'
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

        const currentFdb = fdbClusters.find(
            (c) => String(c.id) === String(selectedPlatform?.platform_fdb_id)
        );
        const cloudInstanceId = platformState?.cloud_instance_id || selectedPlatform?.cloud_instance_id;

        return (
            <div className="space-y-6">
                <div
                    className={`dxc-doris-disaggregated-info rounded-xl border p-5 ${
                        darkMode
                            ? 'bg-slate-900/60 border-slate-800 text-slate-200'
                            : 'bg-white border-slate-200 text-slate-800'
                    }`}
                >
                    <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                        <h3 className="text-sm font-semibold">Disaggregated Compute-Storage Configuration</h3>
                        <button
                            id="doris-disaggregated-switch-fdb-btn"
                            type="button"
                            onClick={handleOpenSwitchFdb}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-blue-500/30 bg-blue-500/10 hover:bg-blue-500/20 text-blue-600 dark:text-blue-400 text-xs font-semibold transition-colors"
                        >
                            <ArrowRightLeft className="w-3.5 h-3.5" />
                            Switch FoundationDB
                        </button>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 text-sm">
                        <div>
                            <div className="text-xs text-slate-500 dark:text-slate-400">FoundationDB Cluster</div>
                            <div className="font-mono font-medium mt-0.5">
                                {selectedPlatform.platform_fdb_id ? (
                                    <Link
                                        to={`/platform/foundationdb/${selectedPlatform.platform_fdb_id}`}
                                        className="text-blue-600 dark:text-blue-400 hover:underline"
                                    >
                                        {currentFdb?.title || currentFdb?.name || `#${selectedPlatform.platform_fdb_id}`}
                                    </Link>
                                ) : '—'}
                                {currentFdb?.is_replica && (
                                    <span className="ml-2 px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 text-xs font-semibold">
                                        DR Replica
                                    </span>
                                )}
                            </div>
                        </div>
                        <div>
                            <div className="text-xs text-slate-500 dark:text-slate-400">Cloud Instance ID</div>
                            <div className="font-mono font-medium mt-0.5">
                                {cloudInstanceId || 'Pending'}
                            </div>
                        </div>
                        <div>
                            <div className="text-xs text-slate-500 dark:text-slate-400">Compute Group</div>
                            <div className="font-mono font-medium mt-0.5">
                                {selectedPlatform.compute_group_name || 'cg1'}
                            </div>
                        </div>
                        <div>
                            <div className="text-xs text-slate-500 dark:text-slate-400">Default Storage Vault</div>
                            <div className="font-mono font-medium mt-0.5">
                                {selectedPlatform.storage_vault_name || 'default_s3_vault'}
                            </div>
                        </div>
                        <div className="sm:col-span-2">
                            <div className="text-xs text-slate-500 dark:text-slate-400">S3 Location</div>
                            <div className="font-mono font-medium mt-0.5 break-all">
                                {selectedPlatform.s3_location || '—'}
                            </div>
                        </div>
                    </div>
                </div>

                {endpoints.length > 0 && (
                    <InternalNetworkAccessBlock
                        darkMode={darkMode}
                        icon={Database}
                        endpoints={endpoints}
                    />
                )}

                <div
                    id="doris-disaggregated-vpn-access-notice"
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

    const switchCandidates = fdbClusters.filter(
        (c) => !c.is_replica && String(c.id) !== String(selectedPlatform?.platform_fdb_id)
    );

    return (
        <>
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
                deleteModalTitle="Delete Disaggregated Doris Cluster"
                deleteWarningText="Permanently delete this disaggregated Doris cluster, all FE/MetaService/Compute Group nodes, and associated storage. The cluster must be decommissioned before it can be deleted. This action cannot be undone."
                icon={Database}
                iconClassName="text-cyan-400"
                entityPath="/platform/doris-disaggregated"
                fetchPlatforms={fetchPlatforms}
                renderConnectTab={renderConnectTab}
                initialTab={initialTab}
                decommissionWarningText="Permanently delete all associated Kubernetes resources and data for this disaggregated Doris cluster. This action cannot be undone."
                notDeployedTitle="Apache Doris (Disaggregated) Not Deployed"
                notDeployedDescription="Deploy the disaggregated Apache Doris cluster to start querying and access the web console."
                deployButtonText="DEPLOY DORIS"
            />

            <Modal
                isOpen={switchModalOpen}
                onClose={() => !isSwitchingFdb && setSwitchModalOpen(false)}
                title="Switch FoundationDB Cluster"
            >
                <form id="doris-disaggregated-switch-fdb-modal" onSubmit={handleSwitchFdbSubmit} className="space-y-4">
                    <p className="text-xs text-slate-600 dark:text-slate-300">
                        Updates MetaService in-place to point at the selected primary FoundationDB cluster while preserving this Doris cluster&apos;s FE catalog (<code className="font-mono">doris-meta</code> PVCs) and <code className="font-mono">cloud_instance_id</code>.
                    </p>

                    <div>
                        <label
                            htmlFor="doris-disaggregated-switch-fdb-target"
                            className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1"
                        >
                            Target Primary FoundationDB Cluster
                        </label>
                        <select
                            id="doris-disaggregated-switch-fdb-target"
                            value={switchTargetId}
                            onChange={(e) => setSwitchTargetId(e.target.value)}
                            disabled={isSwitchingFdb || switchCandidates.length === 0}
                            className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm text-slate-900 dark:text-slate-100"
                            required
                        >
                            {switchCandidates.length === 0 ? (
                                <option value="">No other primary FoundationDB clusters available</option>
                            ) : (
                                switchCandidates.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {c.title ? `${c.title} (${c.name})` : c.name}
                                    </option>
                                ))
                            )}
                        </select>
                    </div>

                    <label className="flex items-start gap-2.5 text-xs text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/25 rounded-lg p-3 cursor-pointer">
                        <input
                            id="doris-disaggregated-switch-fdb-force"
                            type="checkbox"
                            checked={switchForce}
                            onChange={(e) => setSwitchForce(e.target.checked)}
                            disabled={isSwitchingFdb}
                            className="mt-0.5 rounded border-amber-400"
                        />
                        <span>
                            <strong>Force switch (skip instance presence check)</strong>
                            <span className="block text-xs opacity-90 mt-0.5">
                                Only enable this if you are sure the target FoundationDB cluster contains this Doris instance&apos;s replicated metadata.
                            </span>
                        </span>
                    </label>

                    <div className="flex justify-end gap-2 pt-2">
                        <button
                            type="button"
                            onClick={() => setSwitchModalOpen(false)}
                            disabled={isSwitchingFdb}
                            className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                        >
                            Cancel
                        </button>
                        <button
                            id="doris-disaggregated-switch-fdb-submit"
                            type="submit"
                            disabled={isSwitchingFdb || !switchTargetId}
                            className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold"
                        >
                            {isSwitchingFdb ? 'Switching...' : 'Switch FoundationDB'}
                        </button>
                    </div>
                </form>
            </Modal>
        </>
    );
};

export default ServiceView;
