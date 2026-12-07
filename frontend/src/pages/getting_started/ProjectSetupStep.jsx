/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useMemo, useState } from 'react';
import { AlertCircle, ArrowLeft, ArrowRight, Briefcase, Check, Globe, Loader2, Plus } from 'lucide-react';
import DynamicForm from '../../components/DynamicForm';
import { cn } from '../../utils/cn';
import { CORE_INTEGRATIONS_CONFIG, clusterNeedsIntegrationSync } from '../k8s_clusters/coreIntegrations';
import { PROJECT_INTEGRATIONS_CONFIG, projectNeedsIntegrationSync } from '../projects/projectIntegrations';
import ClusterSetupStep from './ClusterSetupStep';
import LdapSetupStep from './LdapSetupStep';
import ProjectBasicsStep from './ProjectBasicsStep';
import SmtpSetupStep from './SmtpSetupStep';
import StackSetupStep from './StackSetupStep';
import WizardSyncSection from './WizardSyncSection';
import { DOMAIN_PATTERN, extractLoadBalancerTargets } from './wizardUtils';

const CREATE_SUBSTEPS = [
    { id: 'basics', num: 1, label: 'Main Details' },
    { id: 'cluster', num: 2, label: 'K8s Cluster' },
    { id: 'ldap', num: 3, label: 'LDAP (Optional)' },
    { id: 'smtp', num: 4, label: 'SMTP (Optional)' },
    { id: 'stack', num: 5, label: 'Stack' },
    { id: 'project', num: 6, label: 'Extra Fields' },
];

/**
 * Wizard step for selecting an existing target project (and syncing integrations)
 * or walking through new project creation (K8s Cluster -> optional LDAP -> Project Details).
 */
const ProjectSetupStep = ({
    projects = [],
    targetProjectId,
    onSelectProject,
    projectState,
    clusters = [],
    selectedClusterId,
    onSelectCluster,
    clusterState,
    clusterStatesById = {},
    loadingClusterState = false,
    isSyncingCluster = false,
    isResumingClusterSync = false,
    onSyncCoreIntegrations,
    onResumeSyncCoreIntegrations,
    onClusterCreated,
    ldapConfigs = [],
    loadingLdap = false,
    selectedLdapId,
    onSelectLdap,
    onLdapCreated,
    smtpConfigs = [],
    loadingSmtp = false,
    selectedSmtpId,
    onSelectSmtp,
    onSmtpCreated,
    stacks = [],
    selectedStackId,
    onSelectStack,
    projectBasics = {},
    onProjectBasicsChange,
    selectedBlueprintTitle,
    isSyncingProject = false,
    isResumingProjectSync = false,
    onSyncProjectIntegrations,
    onResumeSyncProjectIntegrations,
    onSaveIngressDomain,
    savingIngressDomain = false,
    onProjectCreated,
    createStage,
    onCreateStageChange,
    darkMode,
    onBack,
    onNext,
    nextLabel = 'Next: DNS Setup',
}) => {
    const [showCreateFlow, setShowCreateFlow] = useState(false);
    const [inlineIngressDomain, setInlineIngressDomain] = useState('');
    const [inlineIngressAttempted, setInlineIngressAttempted] = useState(false);
    const isCreating = projects.length === 0 || showCreateFlow;

    const targetProject = projects.find((p) => String(p.id) === String(targetProjectId)) || null;
    const targetClusterId = targetProject?.k8s_cluster_id ? String(targetProject.k8s_cluster_id) : '';
    const targetClusterState = targetClusterId ? (clusterStatesById[targetClusterId] || null) : null;
    const clusterSyncState = targetClusterState?.sync_state;
    const isClusterSyncInProgress = Boolean(isSyncingCluster || clusterSyncState?.status === 'in_progress');
    const clusterNeedsSync = Boolean(
        targetClusterState && !isClusterSyncInProgress && clusterNeedsIntegrationSync(targetClusterState)
    );
    const isClusterOnline = Boolean(targetClusterState && targetClusterState.status === 'online');
    const isClusterReady = Boolean(
        targetClusterState && isClusterOnline && !clusterNeedsSync && !isClusterSyncInProgress
    );

    const hasIngressDomain = Boolean(targetProject?.ingress_domain?.trim());
    const syncState = projectState?.sync_state;
    const isSyncInProgress = Boolean(isSyncingProject || syncState?.status === 'in_progress');
    const needsSync = Boolean(
        targetProject && projectState && !isSyncInProgress && projectNeedsIntegrationSync(targetProject, projectState)
    );
    const isReady = Boolean(
        targetProject && projectState && projectState.cluster?.status === 'online' && !needsSync && !isSyncInProgress
    );
    const lbTargets = useMemo(() => extractLoadBalancerTargets(projectState), [projectState]);
    const canProceed = Boolean(
        targetProject && isClusterReady && hasIngressDomain && isReady && lbTargets.length > 0
    );
    const isInlineIngressValid = DOMAIN_PATTERN.test(inlineIngressDomain.trim());
    const showInlineIngressError = (inlineIngressAttempted || Boolean(inlineIngressDomain.trim())) && !isInlineIngressValid;

    const handleSaveInlineIngress = async () => {
        if (!isInlineIngressValid) {
            setInlineIngressAttempted(true);
            return;
        }
        await onSaveIngressDomain?.(inlineIngressDomain.trim());
    };

    const projectInitialData = useMemo(() => {
        const data = {};
        if (projectBasics?.name?.trim()) {
            data.name = projectBasics.name.trim();
        }
        if (projectBasics?.title?.trim()) {
            data.title = projectBasics.title.trim();
        }
        if (projectBasics?.description?.trim()) {
            data.description = projectBasics.description.trim();
        }
        if (projectBasics?.k8s_namespace?.trim()) {
            data.k8s_namespace = projectBasics.k8s_namespace.trim();
        }
        if (projectBasics?.ingress_domain?.trim()) {
            data.ingress_domain = projectBasics.ingress_domain.trim();
        }
        if (selectedClusterId) {
            data.k8s_cluster_id = Number(selectedClusterId);
        }
        if (selectedLdapId) {
            data.ldap_config_id = Number(selectedLdapId);
        }
        if (selectedSmtpId) {
            data.smtp_config_id = Number(selectedSmtpId);
        }
        if (selectedStackId) {
            data.stack_id = Number(selectedStackId);
        }
        return data;
    }, [projectBasics, selectedClusterId, selectedLdapId, selectedSmtpId, selectedStackId]);

    const currentStageIndex = CREATE_SUBSTEPS.findIndex((s) => s.id === createStage);

    const exitCreateFlow = () => {
        setShowCreateFlow(false);
        onCreateStageChange?.('basics');
    };

    return (
        <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <Briefcase size={18} className="text-emerald-500" />
                        {isCreating ? 'New Project Setup' : 'Select Target Project'}
                    </h3>
                    <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                        {isCreating
                            ? `Configure the Kubernetes cluster, optional LDAP/SMTP, stack, and project details for ${selectedBlueprintTitle || 'your blueprint'}.`
                            : `All services in ${selectedBlueprintTitle || 'this blueprint'} will be created inside the selected project and deployed to its bound Kubernetes cluster.`}
                    </p>
                </div>
                {projects.length > 0 && !isCreating && (
                    <button
                        id="wizard-new-project-btn"
                        type="button"
                        onClick={() => {
                            onCreateStageChange?.('basics');
                            setShowCreateFlow(true);
                        }}
                        className="dxc-btn-secondary px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5 shrink-0"
                    >
                        <Plus size={14} />
                        Create New Project
                    </button>
                )}
            </div>

            {isCreating ? (
                <div className="space-y-5">
                    {/* Sub-stepper for New Project creation */}
                    <div className="flex flex-wrap items-center gap-2 p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800">
                        {CREATE_SUBSTEPS.map((sub, idx) => {
                            const active = sub.id === createStage;
                            const completed = idx < currentStageIndex;
                            return (
                                <React.Fragment key={sub.id}>
                                    <button
                                        type="button"
                                        disabled={!completed}
                                        onClick={() => completed && onCreateStageChange?.(sub.id)}
                                        className={cn(
                                            'flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-bold transition-colors',
                                            active
                                                ? 'bg-blue-600 text-white'
                                                : completed
                                                ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 cursor-pointer'
                                                : 'text-slate-500 dark:text-slate-400 cursor-default'
                                        )}
                                    >
                                        <span className={cn(
                                            'w-5 h-5 rounded-full flex items-center justify-center text-[11px]',
                                            active
                                                ? 'bg-white/20 text-white'
                                                : completed
                                                ? 'bg-emerald-500 text-white'
                                                : 'bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400'
                                        )}>
                                            {completed ? <Check size={11} strokeWidth={3} /> : sub.num}
                                        </span>
                                        {sub.label}
                                    </button>
                                    {idx < CREATE_SUBSTEPS.length - 1 && (
                                        <span className="text-slate-400 text-xs">&rarr;</span>
                                    )}
                                </React.Fragment>
                            );
                        })}
                    </div>

                    {createStage === 'basics' && (
                        <ProjectBasicsStep
                            projectBasics={projectBasics}
                            onChange={onProjectBasicsChange}
                            backLabel={projects.length > 0 ? 'Back to Projects' : 'Back to Blueprint'}
                            onBack={() => {
                                if (projects.length > 0) {
                                    exitCreateFlow();
                                } else {
                                    onBack();
                                }
                            }}
                            onNext={() => onCreateStageChange?.('cluster')}
                        />
                    )}

                    {createStage === 'cluster' && (
                        <ClusterSetupStep
                            clusters={clusters}
                            selectedClusterId={selectedClusterId}
                            onSelectCluster={onSelectCluster}
                            clusterState={clusterState}
                            clusterStatesById={clusterStatesById}
                            loadingClusterState={loadingClusterState}
                            isSyncing={isSyncingCluster}
                            isResuming={isResumingClusterSync}
                            onSyncCoreIntegrations={onSyncCoreIntegrations}
                            onResumeSyncCoreIntegrations={onResumeSyncCoreIntegrations}
                            onClusterCreated={onClusterCreated}
                            darkMode={darkMode}
                            backLabel="Back to Main Details"
                            onBack={() => onCreateStageChange?.('basics')}
                            onNext={() => onCreateStageChange?.('ldap')}
                        />
                    )}

                    {createStage === 'ldap' && (
                        <LdapSetupStep
                            ldapConfigs={ldapConfigs}
                            loading={loadingLdap}
                            selectedLdapId={selectedLdapId}
                            onSelectLdap={onSelectLdap}
                            onLdapCreated={onLdapCreated}
                            darkMode={darkMode}
                            onBack={() => onCreateStageChange?.('cluster')}
                            onNext={() => onCreateStageChange?.('smtp')}
                        />
                    )}

                    {createStage === 'smtp' && (
                        <SmtpSetupStep
                            smtpConfigs={smtpConfigs}
                            loading={loadingSmtp}
                            selectedSmtpId={selectedSmtpId}
                            onSelectSmtp={onSelectSmtp}
                            onSmtpCreated={onSmtpCreated}
                            darkMode={darkMode}
                            onBack={() => onCreateStageChange?.('ldap')}
                            onNext={() => onCreateStageChange?.('stack')}
                        />
                    )}

                    {createStage === 'stack' && (
                        <StackSetupStep
                            stacks={stacks}
                            selectedStackId={selectedStackId}
                            onSelectStack={onSelectStack}
                            onBack={() => onCreateStageChange?.('smtp')}
                            onNext={() => onCreateStageChange?.('project')}
                        />
                    )}

                    {createStage === 'project' && (
                        <div className="space-y-4">
                            <div>
                                <h4 className="text-base font-bold text-slate-900 dark:text-white">
                                    Extra Project Fields &amp; Create
                                </h4>
                                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                                    Review your pre-filled settings and configure any extra fields (such as container registries or trusted certificates) before creating the project.
                                </p>
                            </div>
                            <div className="p-4 sm:p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40">
                                <DynamicForm
                                    key={`wizard-project-form-${projectBasics?.name || 'none'}-${selectedClusterId || 'none'}-${selectedLdapId || 'none'}-${selectedSmtpId || 'none'}-${selectedStackId || 'none'}`}
                                    entityPath="/projects"
                                    mode="create"
                                    initialData={projectInitialData}
                                    darkMode={darkMode}
                                    onSuccess={async (responseData) => {
                                        exitCreateFlow();
                                        await onProjectCreated?.(responseData?.data);
                                    }}
                                    onCancel={projects.length > 0 ? exitCreateFlow : undefined}
                                />
                            </div>
                            <div className="flex justify-start">
                                <button
                                    type="button"
                                    onClick={() => onCreateStageChange?.('stack')}
                                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                                >
                                    <ArrowLeft size={16} />
                                    Back to Stack
                                </button>
                            </div>
                        </div>
                    )}
                </div>
            ) : (
                <>
                    <div className="space-y-4">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            {projects.map((proj) => {
                                const isSelected = String(proj.id) === String(targetProjectId);
                                const boundCluster = clusters.find((c) => c.id === proj.k8s_cluster_id);
                                return (
                                    <button
                                        key={proj.id}
                                        id={`wizard-project-${proj.id}`}
                                        type="button"
                                        onClick={() => {
                                            setInlineIngressDomain('');
                                            setInlineIngressAttempted(false);
                                            onSelectProject(String(proj.id));
                                        }}
                                        className={cn(
                                            'p-4 rounded-xl border text-left transition-all',
                                            isSelected
                                                ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                        )}
                                    >
                                        <div className="flex items-center justify-between gap-2">
                                            <span className="text-sm font-bold text-slate-900 dark:text-white">
                                                {proj.title}
                                            </span>
                                            <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                {proj.name}
                                            </span>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 mt-1">
                                            {boundCluster && (
                                                <span>Cluster: {boundCluster.title}</span>
                                            )}
                                            {proj.ingress_domain && (
                                                <span className="truncate">Ingress: {proj.ingress_domain}</span>
                                            )}
                                        </div>
                                    </button>
                                );
                            })}
                        </div>

                        {targetProject && targetClusterId && !targetClusterState && loadingClusterState && (
                            <div
                                id="wizard-target-cluster-loading"
                                className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/50 border border-slate-200 dark:border-slate-800 flex items-center gap-2.5 text-xs text-slate-500"
                            >
                                <Loader2 size={14} className="animate-spin shrink-0" />
                                <span>Checking cluster status and core integrations...</span>
                            </div>
                        )}

                        {targetProject && targetClusterId && targetClusterState && !isClusterOnline && !isClusterSyncInProgress && (
                            <div
                                id="wizard-target-cluster-offline-alert"
                                className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-start gap-3"
                            >
                                <AlertCircle size={18} className="text-amber-500 shrink-0 mt-0.5" />
                                <div>
                                    <div className="text-sm font-bold text-amber-800 dark:text-amber-300">
                                        Kubernetes Cluster Not Online
                                    </div>
                                    <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                                        The bound Kubernetes cluster is currently{' '}
                                        <span className="font-semibold">{targetClusterState.status || 'offline'}</span>.
                                        Ensure the cluster is online and core integrations are synced before proceeding.
                                    </p>
                                </div>
                            </div>
                        )}

                        {targetProject && targetClusterId && targetClusterState && (isClusterOnline || isClusterSyncInProgress) && (
                            <WizardSyncSection
                                idPrefix="wizard-target-cluster"
                                needsSync={clusterNeedsSync}
                                isSyncInProgress={isClusterSyncInProgress}
                                isReady={isClusterReady}
                                syncState={clusterSyncState}
                                configList={CORE_INTEGRATIONS_CONFIG}
                                syncButtonLabel="Sync Core Integrations"
                                needsSyncTitle="Cluster Core Integrations Need Sync"
                                needsSyncDescription="This project's Kubernetes cluster has unsynchronized core integrations. Sync them before deploying services."
                                readyMessage="Cluster is online and core integrations are synced."
                                inProgressFallback="Preparing core integration tasks..."
                                completedTitle="All core integrations synced"
                                errorTitle="Core integrations sync completed with errors"
                                onSync={() => onSyncCoreIntegrations?.(targetClusterId)}
                                onResume={() => onResumeSyncCoreIntegrations?.(targetClusterId)}
                                resuming={isResumingClusterSync}
                            />
                        )}

                        {targetProject && !hasIngressDomain && (
                            <div
                                id="wizard-missing-ingress-card"
                                className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 space-y-3"
                            >
                                <div className="flex items-start gap-2.5">
                                    <Globe size={18} className="text-amber-500 shrink-0 mt-0.5" />
                                    <div>
                                        <div className="text-sm font-bold text-amber-800 dark:text-amber-300">
                                            Ingress Domain Required
                                        </div>
                                        <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                                            This project does not have an ingress domain configured. Enter one below to provision the Envoy Gateway and generate your DNS CNAME instructions.
                                        </p>
                                    </div>
                                </div>
                                <div className="flex flex-col sm:flex-row items-stretch sm:items-start gap-2.5">
                                    <div className="flex-1 space-y-1">
                                        <input
                                            id="wizard-inline-ingress-input"
                                            type="text"
                                            value={inlineIngressDomain}
                                            onChange={(e) => setInlineIngressDomain(e.target.value)}
                                            placeholder="e.g. apps.example.com"
                                            aria-label="Project Ingress Domain"
                                            aria-invalid={showInlineIngressError}
                                            className={cn(
                                                'dxc-input w-full text-sm',
                                                showInlineIngressError && 'border-red-500 ring-1 ring-red-500/40 focus:border-red-500'
                                            )}
                                        />
                                        {showInlineIngressError && (
                                            <p className="text-xs text-red-500">
                                                {!inlineIngressDomain.trim()
                                                    ? 'Ingress domain is required.'
                                                    : 'Enter a valid domain name (e.g. apps.example.com) without protocol or wildcards.'}
                                            </p>
                                        )}
                                    </div>
                                    <button
                                        id="wizard-save-ingress-domain-btn"
                                        type="button"
                                        disabled={savingIngressDomain}
                                        onClick={handleSaveInlineIngress}
                                        className="shrink-0 bg-amber-500 hover:bg-amber-600 disabled:opacity-60 text-white text-xs font-bold px-4 py-2.5 rounded-xl flex items-center justify-center gap-1.5 transition-colors"
                                    >
                                        {savingIngressDomain ? (
                                            <>
                                                <Loader2 size={14} className="animate-spin" />
                                                Saving &amp; Syncing...
                                            </>
                                        ) : (
                                            'Save & Sync Project'
                                        )}
                                    </button>
                                </div>
                            </div>
                        )}

                        {targetProject && projectState && (
                            <WizardSyncSection
                                idPrefix="wizard-project"
                                needsSync={needsSync}
                                isSyncInProgress={isSyncInProgress}
                                isReady={isReady}
                                syncState={syncState}
                                configList={PROJECT_INTEGRATIONS_CONFIG}
                                syncButtonLabel="Sync Project Integrations"
                                needsSyncTitle="Project Integrations Need Sync"
                                needsSyncDescription="Provision the Kubernetes namespace, ArgoCD AppProject, issuers, and gateway before deploying services."
                                readyMessage="Project integrations are synced and ready for deployment."
                                inProgressFallback="Preparing project integration tasks..."
                                completedTitle="All project integrations synced"
                                errorTitle="Project integrations sync completed with errors"
                                onSync={onSyncProjectIntegrations}
                                onResume={onResumeSyncProjectIntegrations}
                                resuming={isResumingProjectSync}
                            />
                        )}

                        {targetProject && hasIngressDomain && isReady && lbTargets.length === 0 && (
                            <div
                                id="wizard-waiting-lb-banner"
                                className="p-3.5 rounded-xl bg-blue-500/10 border border-blue-500/30 flex items-center gap-2.5 text-xs font-semibold text-blue-700 dark:text-blue-300"
                            >
                                <Loader2 size={15} className="animate-spin shrink-0" />
                                <span>
                                    Waiting for Kubernetes to assign a LoadBalancer IP/hostname for{' '}
                                    <code className="font-mono">*.{targetProject.ingress_domain}</code> so DNS CNAME instructions can be prepared...
                                </span>
                            </div>
                        )}
                    </div>

                    <div className="flex justify-between pt-2">
                        <button
                            type="button"
                            onClick={onBack}
                            className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                        >
                            <ArrowLeft size={16} />
                            Back
                        </button>
                        <button
                            id="wizard-next-step2"
                            type="button"
                            disabled={!canProceed}
                            onClick={onNext}
                            className={cn(
                                'px-5 py-2.5 text-sm font-semibold flex items-center gap-2',
                                canProceed
                                    ? 'dxc-btn-primary'
                                    : 'rounded-xl min-h-[38px] bg-slate-200 dark:bg-slate-800 text-slate-400 dark:text-slate-500 border border-slate-300 dark:border-slate-700 cursor-not-allowed'
                            )}
                        >
                            {nextLabel}
                            <ArrowRight size={16} />
                        </button>
                    </div>
                </>
            )}
        </div>
    );
};

export default ProjectSetupStep;
