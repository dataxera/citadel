/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, Loader2, Plus, Server } from 'lucide-react';
import DynamicForm from '../../components/DynamicForm';
import { cn } from '../../utils/cn';
import { getStatusStyle } from '../../utils/statusStyles';
import { getActiveCoreIntegrations, clusterNeedsIntegrationSync } from '../k8s_clusters/coreIntegrations';
import WizardSyncSection from './WizardSyncSection';

/**
 * Sub-step for registering or selecting a Kubernetes cluster and syncing core integrations
 * when creating a new project inside the Quickstart Wizard.
 */
const ClusterSetupStep = ({
    clusters = [],
    selectedClusterId,
    onSelectCluster,
    clusterState,
    clusterStatesById = {},
    loadingClusterState = false,
    isSyncing = false,
    isResuming = false,
    onSyncCoreIntegrations,
    onResumeSyncCoreIntegrations,
    onClusterCreated,
    darkMode,
    onBack,
    backLabel = 'Back',
    onNext,
}) => {
    const [showCreateForm, setShowCreateForm] = useState(false);
    const isCreating = clusters.length === 0 || showCreateForm;

    const syncState = clusterState?.sync_state;
    const isSyncInProgress = Boolean(isSyncing || syncState?.status === 'in_progress');
    const needsSync = Boolean(clusterState && !isSyncInProgress && clusterNeedsIntegrationSync(clusterState));
    const isReady = Boolean(clusterState && clusterState.status === 'online' && !needsSync && !isSyncInProgress);

    return (
        <div className="space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                    <h4 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <Server size={17} className="text-indigo-500" />
                        {isCreating ? 'Register Kubernetes Cluster' : 'Select Kubernetes Cluster'}
                    </h4>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                        {isCreating
                            ? 'Register your Kubernetes cluster so Citadel can install operators and deploy your project.'
                            : 'Choose the Kubernetes cluster for your new project and ensure core integrations are synced.'}
                    </p>
                </div>
                {clusters.length > 0 && !isCreating && (
                    <button
                        id="wizard-new-cluster-btn"
                        type="button"
                        onClick={() => setShowCreateForm(true)}
                        className="dxc-btn-secondary px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5 shrink-0"
                    >
                        <Plus size={14} />
                        Register New Cluster
                    </button>
                )}
            </div>

            {isCreating ? (
                <div className="p-4 sm:p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40">
                    <DynamicForm
                        entityPath="/k8s_clusters"
                        mode="create"
                        darkMode={darkMode}
                        onSuccess={async (responseData) => {
                            setShowCreateForm(false);
                            await onClusterCreated?.(responseData?.data);
                        }}
                        onCancel={clusters.length > 0 ? () => setShowCreateForm(false) : undefined}
                    />
                </div>
            ) : (
                <div className="space-y-4">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {clusters.map((cluster) => {
                            const isSelected = String(cluster.id) === String(selectedClusterId);
                            const itemState = clusterStatesById[String(cluster.id)] || (isSelected ? clusterState : null);
                            const statusText = itemState?.status || null;
                            const { dot } = getStatusStyle(statusText);
                            return (
                                <button
                                    key={cluster.id}
                                    id={`wizard-cluster-${cluster.id}`}
                                    type="button"
                                    onClick={() => onSelectCluster(String(cluster.id))}
                                    className={cn(
                                        'p-4 rounded-xl border text-left transition-all',
                                        isSelected
                                            ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                            : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                    )}
                                >
                                    <div className="flex items-center justify-between gap-2">
                                        <span className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                                            {statusText && (
                                                <span
                                                    className={`w-2.5 h-2.5 rounded-full ${dot}`}
                                                    title={`Status: ${statusText}`}
                                                />
                                            )}
                                            {cluster.title}
                                        </span>
                                        <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                            {cluster.type}
                                        </span>
                                    </div>
                                    {cluster.description && (
                                        <p className="text-xs text-slate-500 mt-1 truncate">
                                            {cluster.description}
                                        </p>
                                    )}
                                </button>
                            );
                        })}
                    </div>

                    {selectedClusterId && !clusterState && loadingClusterState && (
                        <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/50 border border-slate-200 dark:border-slate-800 flex items-center gap-2.5 text-xs text-slate-500">
                            <Loader2 size={14} className="animate-spin shrink-0" />
                            <span>Checking cluster status and core integrations...</span>
                        </div>
                    )}

                    {selectedClusterId && clusterState && (
                        <WizardSyncSection
                            idPrefix="wizard-cluster"
                            needsSync={needsSync}
                            isSyncInProgress={isSyncInProgress}
                            isReady={isReady}
                            syncState={syncState}
                            configList={getActiveCoreIntegrations(clusterState)}
                            syncButtonLabel="Sync Core Integrations"
                            needsSyncTitle="Core Integrations Need Sync"
                            needsSyncDescription="Install ArgoCD, Cert Manager, CNPG, Envoy Gateway, and operators on this cluster before deploying services."
                            readyMessage="Cluster is online and core integrations are synced."
                            inProgressFallback="Preparing core integration tasks..."
                            completedTitle="All core integrations synced"
                            errorTitle="Core integrations sync completed with errors"
                            onSync={onSyncCoreIntegrations}
                            onResume={onResumeSyncCoreIntegrations}
                            resuming={isResuming}
                        />
                    )}
                </div>
            )}

            <div className="flex justify-between pt-2">
                <button
                    type="button"
                    onClick={onBack}
                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                >
                    <ArrowLeft size={16} />
                    {backLabel}
                </button>
                <button
                    id="wizard-cluster-next-btn"
                    type="button"
                    disabled={!selectedClusterId || isCreating}
                    onClick={onNext}
                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                >
                    Continue to LDAP
                    <ArrowRight size={16} />
                </button>
            </div>
        </div>
    );
};

export default ClusterSetupStep;
