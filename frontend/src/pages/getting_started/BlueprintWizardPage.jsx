/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useOutletContext } from 'react-router-dom';
import {
    AlertCircle,
    ArrowLeft,
    ArrowRight,
    Check,
    CheckCircle2,
    Cpu,
    ExternalLink,
    Layers,
    Loader2,
    MemoryStick,
    Rocket,
    Search,
    Sparkles,
} from 'lucide-react';
import apiClient from '../../services/api';
import PageLayout from '../../components/PageLayout';
import SyncProgressAccordion from '../../components/SyncProgressAccordion';
import { computeDeployProgressPercent } from '../../utils/deployProgress';
import WizardStepper from '../../components/WizardStepper';
import { useGitRepos, useK8sClusters, useLdapConfigs, useProjects, useS3Storages, useSmtpConfigs } from '../../hooks/useResources';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useNotification } from '../../providers/NotificationProvider';
import { cn } from '../../utils/cn';
import { clusterNeedsIntegrationSync } from '../k8s_clusters/coreIntegrations';
import { projectNeedsIntegrationSync } from '../projects/projectIntegrations';
import GitRepoSetupStep from './GitRepoSetupStep';
import ProjectSetupStep from './ProjectSetupStep';
import ResourceAllocationTable from './ResourceAllocationTable';
import S3StorageSetupStep from './S3StorageSetupStep';
import WizardDnsSetupStep from './WizardDnsSetupStep';

/**
 * Multi-step Quickstart Blueprint Wizard for deploying a starter data platform in one click,
 * with inline project, Kubernetes cluster, and optional LDAP setup when creating a new project.
 */
const BlueprintWizardPage = () => {
    const navigate = useNavigate();
    const outletContext = useOutletContext() || {};
    const { darkMode, selectedProject, setSelectedProject, refreshProjects } = outletContext;
    const { showSuccess, showError } = useNotification();

    const {
        clusters,
        fetchClusters,
        getClusterState,
        executeAction: executeClusterAction,
    } = useK8sClusters();
    const {
        configs: ldapConfigs,
        loading: loadingLdap,
        fetchConfigs: fetchLdapConfigs,
    } = useLdapConfigs();
    const {
        configs: smtpConfigs,
        loading: loadingSmtp,
        fetchConfigs: fetchSmtpConfigs,
    } = useSmtpConfigs();
    const {
        storages: s3Storages,
        loading: loadingS3Storages,
        fetchStorages: fetchS3Storages,
    } = useS3Storages();
    const {
        repos: gitRepos,
        loading: loadingGitRepos,
        fetchRepos: fetchGitRepos,
    } = useGitRepos();
    const {
        projects: hookProjects,
        fetchProjects: fetchHookProjects,
        updateProject,
        getProjectState,
        executeAction: executeProjectAction,
    } = useProjects();

    const projects = useMemo(
        () => (outletContext.projects && outletContext.projects.length > 0 ? outletContext.projects : hookProjects),
        [outletContext.projects, hookProjects]
    );

    const refreshAllProjects = useCallback(async () => {
        await Promise.all([
            refreshProjects?.(),
            fetchHookProjects?.(),
        ]);
    }, [refreshProjects, fetchHookProjects]);

    const [currentStepKey, setCurrentStepKey] = useState('blueprint');
    const [blueprints, setBlueprints] = useState([]);
    const [loadingBlueprints, setLoadingBlueprints] = useState(true);
    const [fetchError, setFetchError] = useState(null);
    const [blueprintSearch, setBlueprintSearch] = useState('');
    const [selectedCategory, setSelectedCategory] = useState('all');

    const [selectedBlueprintId, setSelectedBlueprintId] = useState('');
    const [createStage, setCreateStage] = useState('basics');
    const [projectBasics, setProjectBasics] = useState({
        name: '',
        title: '',
        k8s_namespace: '',
        ingress_domain: '',
        description: '',
    });
    const [selectedClusterId, setSelectedClusterId] = useState('');
    const [clusterStatesById, setClusterStatesById] = useState({});
    const [loadingClusterState, setLoadingClusterState] = useState(false);
    const [syncingCluster, setSyncingCluster] = useState(false);
    const [resumingClusterSync, setResumingClusterSync] = useState(false);

    const clusterState = selectedClusterId ? clusterStatesById[String(selectedClusterId)] || null : null;

    const [selectedLdapId, setSelectedLdapId] = useState('');
    const [selectedSmtpId, setSelectedSmtpId] = useState('');
    const [selectedS3StorageId, setSelectedS3StorageId] = useState('');
    const [selectedGitRepoId, setSelectedGitRepoId] = useState('');
    const [dagsGitBranch, setDagsGitBranch] = useState('main');
    const [dagsGitSubpath, setDagsGitSubpath] = useState('dags');

    const [targetProjectId, setTargetProjectId] = useState(() =>
        selectedProject?.id ? String(selectedProject.id) : projects[0]?.id ? String(projects[0].id) : ''
    );
    const [projectState, setProjectState] = useState(null);
    const [syncingProject, setSyncingProject] = useState(false);
    const [resumingProjectSync, setResumingProjectSync] = useState(false);
    const [savingIngressDomain, setSavingIngressDomain] = useState(false);

    const [namePrefix, setNamePrefix] = useState(
        () => `bp-${Math.random().toString(36).slice(2, 6)}`
    );
    const [sizePreset, setSizePreset] = useState('dev');
    const [stepOverrides, setStepOverrides] = useState({});

    const [provisioning, setProvisioning] = useState(false);
    const [provisionError, setProvisionError] = useState(null);
    const [provisionResult, setProvisionResult] = useState(null);
    const [platformStatus, setPlatformStatus] = useState(null);
    const [resumingDeploy, setResumingDeploy] = useState(false);

    useEffect(() => {
        refreshProjects?.();
    }, [refreshProjects]);

    useEffect(() => {
        if (!selectedClusterId && clusters.length > 0) {
            setSelectedClusterId(String(clusters[0].id));
        }
    }, [clusters, selectedClusterId]);

    useEffect(() => {
        if (!selectedS3StorageId && s3Storages.length > 0) {
            setSelectedS3StorageId(String(s3Storages[0].id));
        }
    }, [s3Storages, selectedS3StorageId]);

    useEffect(() => {
        if (!selectedGitRepoId && gitRepos.length > 0) {
            setSelectedGitRepoId(String(gitRepos[0].id));
        }
    }, [gitRepos, selectedGitRepoId]);

    useEffect(() => {
        if (!targetProjectId && projects.length > 0) {
            setTargetProjectId(String(selectedProject?.id || projects[0].id));
        }
    }, [projects, selectedProject?.id, targetProjectId]);

    useEffect(() => {
        let mounted = true;
        const loadBlueprints = async () => {
            try {
                const res = await apiClient.get('/fleet/_blueprints');
                if (mounted) {
                    const list = res.data?.data || [];
                    setBlueprints(list);
                    if (list.length > 0) {
                        setSelectedBlueprintId((prev) =>
                            prev && list.some((b) => b.id === prev) ? prev : list[0].id
                        );
                    }
                }
            } catch (err) {
                if (mounted) {
                    setFetchError(err?.response?.data?.detail || 'Failed to load blueprint catalog');
                }
            } finally {
                if (mounted) {
                    setLoadingBlueprints(false);
                }
            }
        };
        loadBlueprints();
        return () => {
            mounted = false;
        };
    }, []);

    const selectedBlueprint = blueprints.find((b) => b.id === selectedBlueprintId) || null;
    const requiresS3Storage = Boolean(selectedBlueprint?.requires_s3_storage);
    const requiresGitRepo = Boolean(selectedBlueprint?.requires_git_repo);
    const wizardSteps = useMemo(() => {
        const list = [
            { key: 'blueprint', label: 'Choose Blueprint' },
            { key: 'project', label: 'Target Project' },
            { key: 'dns', label: 'DNS Setup' },
        ];
        if (requiresS3Storage) {
            list.push({ key: 's3', label: 'S3 Connection' });
        }
        if (requiresGitRepo) {
            list.push({ key: 'git', label: 'Git Repository' });
        }
        list.push(
            { key: 'configure', label: 'Configure' },
            { key: 'provision', label: 'Provision & Deploy' },
        );
        return list.map((step, index) => ({ ...step, id: index + 1 }));
    }, [requiresS3Storage, requiresGitRepo]);

    const activeStep = wizardSteps.find((s) => s.key === currentStepKey) || wizardSteps[0];
    const selectedS3Storage = s3Storages.find((s) => String(s.id) === String(selectedS3StorageId)) || null;
    const selectedGitRepo = gitRepos.find((r) => String(r.id) === String(selectedGitRepoId)) || null;
    const targetProject = projects.find((p) => String(p.id) === String(targetProjectId)) || null;
    const targetClusterId = targetProject?.k8s_cluster_id ? String(targetProject.k8s_cluster_id) : '';
    const targetClusterState = targetClusterId ? (clusterStatesById[targetClusterId] || null) : null;
    const isTargetClusterReady = Boolean(
        targetClusterState &&
        targetClusterState.status === 'online' &&
        targetClusterState.sync_state?.status !== 'in_progress' &&
        !syncingCluster &&
        !clusterNeedsIntegrationSync(targetClusterState)
    );
    const autoTriggeredClusterSyncRef = useRef(new Set());
    const autoTriggeredProjectSyncRef = useRef(new Set());
    const isNameValid = /^[a-z0-9][a-z0-9-]{0,20}$/.test(namePrefix.trim().toLowerCase());

    const updateStepOverride = useCallback((stepKey, field, value) => {
        setStepOverrides((prev) => ({
            ...prev,
            [stepKey]: {
                ...(prev[stepKey] || {}),
                [field]: value,
            },
        }));
    }, []);

    const hasAllocationErrors = useMemo(() => {
        return (selectedBlueprint?.steps || []).some((step) => {
            const cfg = { ...(step.presets?.[sizePreset] || {}), ...(stepOverrides[step.step_key] || {}) };
            if (cfg.cpu_request != null && cfg.cpu_limit != null && Number(cfg.cpu_request) > Number(cfg.cpu_limit)) {
                return true;
            }
            if (cfg.mem_request != null && cfg.mem_limit != null && Number(cfg.mem_request) > Number(cfg.mem_limit)) {
                return true;
            }
            if (cfg.fe_cpu_request != null && cfg.fe_cpu_limit != null && Number(cfg.fe_cpu_request) > Number(cfg.fe_cpu_limit)) {
                return true;
            }
            if (cfg.be_cpu_request != null && cfg.be_cpu_limit != null && Number(cfg.be_cpu_request) > Number(cfg.be_cpu_limit)) {
                return true;
            }
            if (cfg.fe_mem_request != null && cfg.fe_mem_limit != null && Number(cfg.fe_mem_request) > Number(cfg.fe_mem_limit)) {
                return true;
            }
            if (cfg.be_mem_request != null && cfg.be_mem_limit != null && Number(cfg.be_mem_request) > Number(cfg.be_mem_limit)) {
                return true;
            }
            for (const prefix of ['web', 'worker', 'scheduler']) {
                const cReq = cfg[`${prefix}_cpu_request`];
                const cLim = cfg[`${prefix}_cpu_limit`];
                const mReq = cfg[`${prefix}_mem_request`];
                const mLim = cfg[`${prefix}_mem_limit`];
                if (cReq != null && cLim != null && Number(cReq) > Number(cLim)) {
                    return true;
                }
                if (mReq != null && mLim != null && Number(mReq) > Number(mLim)) {
                    return true;
                }
            }
            return false;
        });
    }, [selectedBlueprint?.steps, sizePreset, stepOverrides]);

    const pollClusterState = useCallback((clusterId) => {
        if (!clusterId || !getClusterState) return;
        const clusterKey = String(clusterId);
        setLoadingClusterState(true);
        getClusterState(clusterId)
            .then((state) => {
                setClusterStatesById((prev) => ({ ...prev, [clusterKey]: state }));
            })
            .catch(console.error)
            .finally(() => {
                setLoadingClusterState(false);
            });
    }, [getClusterState]);

    const pollSelectedClusterState = useCallback(() => {
        pollClusterState(selectedClusterId);
    }, [pollClusterState, selectedClusterId]);

    const pollTargetClusterState = useCallback(() => {
        pollClusterState(targetClusterId);
    }, [pollClusterState, targetClusterId]);

    useEffect(() => {
        if (activeStep.key !== 'project' || createStage !== 'cluster' || !getClusterState || clusters.length === 0) {
            return;
        }
        clusters.forEach((c) => {
            const key = String(c.id);
            getClusterState(c.id)
                .then((state) => {
                    setClusterStatesById((prev) => ({ ...prev, [key]: state }));
                })
                .catch(console.error);
        });
    }, [activeStep.key, createStage, clusters, getClusterState]);

    useVisibilityPolling(
        pollSelectedClusterState,
        Boolean(activeStep.key === 'project' && createStage === 'cluster' && selectedClusterId && getClusterState)
    );

    useEffect(() => {
        if (activeStep.key === 'project' && targetClusterId) {
            pollTargetClusterState();
        }
    }, [activeStep.key, targetClusterId, pollTargetClusterState]);

    useVisibilityPolling(
        pollTargetClusterState,
        Boolean(activeStep.key === 'project' && targetClusterId && getClusterState)
    );

    const pollSelectedProjectState = useCallback(() => {
        if (!targetProjectId || !getProjectState) return;
        getProjectState(targetProjectId)
            .then((state) => setProjectState(state))
            .catch(console.error);
    }, [targetProjectId, getProjectState]);

    useEffect(() => {
        if (activeStep.key === 'project' && targetProjectId) {
            pollSelectedProjectState();
        }
    }, [activeStep.key, targetProjectId, pollSelectedProjectState]);

    useVisibilityPolling(
        pollSelectedProjectState,
        Boolean(activeStep.key === 'project' && targetProjectId && getProjectState)
    );

    const handleSyncCluster = useCallback(async (clusterIdOverride) => {
        const clusterId =
            typeof clusterIdOverride === 'string' || typeof clusterIdOverride === 'number'
                ? String(clusterIdOverride)
                : selectedClusterId;
        if (!clusterId || !executeClusterAction) return;
        setSyncingCluster(true);
        try {
            await executeClusterAction(clusterId, 'sync_core_integrations');
            showSuccess('Core integrations synchronization triggered');
            pollClusterState(clusterId);
        } catch (err) {
            console.error(err);
            const detail = err?.response?.data?.detail;
            showError(detail || 'Failed to trigger core integrations sync');
        } finally {
            setSyncingCluster(false);
        }
    }, [selectedClusterId, executeClusterAction, showSuccess, showError, pollClusterState]);

    const handleResumeClusterSync = async (clusterIdOverride) => {
        const clusterId =
            typeof clusterIdOverride === 'string' || typeof clusterIdOverride === 'number'
                ? String(clusterIdOverride)
                : selectedClusterId;
        if (!clusterId) return;
        setResumingClusterSync(true);
        try {
            await executeClusterAction(clusterId, 'resume_sync_core_integrations');
            showSuccess('Core integrations synchronization resumed');
            pollClusterState(clusterId);
        } catch (err) {
            console.error(err);
            showError('Failed to resume core integrations sync');
        } finally {
            setResumingClusterSync(false);
        }
    };

    const handleSyncProject = useCallback(async () => {
        if (!targetProjectId || !executeProjectAction) return;
        setSyncingProject(true);
        try {
            await executeProjectAction(targetProjectId, 'sync_project_integrations');
            showSuccess('Project integrations sync triggered');
            pollSelectedProjectState();
        } catch (err) {
            console.error(err);
            showError('Failed to trigger project integrations sync');
        } finally {
            setSyncingProject(false);
        }
    }, [targetProjectId, executeProjectAction, showSuccess, showError, pollSelectedProjectState]);

    useEffect(() => {
        if (activeStep.key !== 'project') return;

        const candidateClusterId = createStage === 'cluster' ? selectedClusterId : targetClusterId;
        if (!candidateClusterId) return;

        const candidateState = clusterStatesById[String(candidateClusterId)] || null;
        if (!candidateState || candidateState.status !== 'online') return;

        const syncStatus = candidateState.sync_state?.status;
        if (
            syncingCluster ||
            syncStatus === 'in_progress' ||
            syncStatus === 'error' ||
            syncStatus === 'completed_with_errors'
        ) {
            return;
        }

        if (
            clusterNeedsIntegrationSync(candidateState) &&
            !autoTriggeredClusterSyncRef.current.has(String(candidateClusterId))
        ) {
            autoTriggeredClusterSyncRef.current.add(String(candidateClusterId));
            handleSyncCluster(candidateClusterId);
        }
    }, [
        activeStep.key,
        createStage,
        selectedClusterId,
        targetClusterId,
        clusterStatesById,
        syncingCluster,
        handleSyncCluster,
    ]);

    useEffect(() => {
        if (activeStep.key !== 'project' || !targetProject || !targetProjectId) return;
        if (!isTargetClusterReady) return;
        if (!targetProject.ingress_domain?.trim()) return;
        if (!projectState) return;

        const syncStatus = projectState.sync_state?.status;
        if (syncingProject || syncStatus === 'in_progress' || syncStatus === 'error') {
            return;
        }

        if (
            projectNeedsIntegrationSync(targetProject, projectState) &&
            !autoTriggeredProjectSyncRef.current.has(String(targetProjectId))
        ) {
            autoTriggeredProjectSyncRef.current.add(String(targetProjectId));
            handleSyncProject();
        }
    }, [
        activeStep.key,
        targetProject,
        targetProjectId,
        isTargetClusterReady,
        projectState,
        syncingProject,
        handleSyncProject,
    ]);

    const handleResumeProjectSync = async () => {
        if (!targetProjectId) return;
        setResumingProjectSync(true);
        try {
            await executeProjectAction(targetProjectId, 'resume_sync_project_integrations');
            showSuccess('Project integrations sync resumed');
            pollSelectedProjectState();
        } catch (err) {
            console.error(err);
            showError('Failed to resume project integrations sync');
        } finally {
            setResumingProjectSync(false);
        }
    };

    const handleSaveProjectIngressDomain = async (ingressDomain) => {
        if (!targetProjectId) return;
        setSavingIngressDomain(true);
        try {
            await updateProject(targetProjectId, { ingress_domain: ingressDomain });
            if (isTargetClusterReady) {
                await executeProjectAction(targetProjectId, 'sync_project_integrations');
                autoTriggeredProjectSyncRef.current.add(String(targetProjectId));
                showSuccess('Ingress domain saved and project sync triggered');
            } else {
                showSuccess('Ingress domain saved. Sync cluster core integrations first.');
            }
            await refreshAllProjects();
            pollSelectedProjectState();
        } catch (err) {
            console.error(err);
            showError(err?.response?.data?.detail || 'Failed to update ingress domain');
        } finally {
            setSavingIngressDomain(false);
        }
    };

    const categories = useMemo(() => {
        const unique = Array.from(
            new Set(blueprints.map((b) => b.category).filter(Boolean))
        );
        return ['all', ...unique];
    }, [blueprints]);

    const filteredBlueprints = useMemo(() => {
        const q = blueprintSearch.trim().toLowerCase();
        return blueprints.filter((bp) => {
            const matchesCategory =
                selectedCategory === 'all' || bp.category === selectedCategory;
            if (!matchesCategory) return false;
            if (!q) return true;
            const inSteps = (bp.steps || []).some((s) =>
                (s.label || '').toLowerCase().includes(q)
            );
            return (
                (bp.title || '').toLowerCase().includes(q) ||
                (bp.description || '').toLowerCase().includes(q) ||
                (bp.category || '').toLowerCase().includes(q) ||
                inSteps
            );
        });
    }, [blueprints, blueprintSearch, selectedCategory]);

    const pollProvisionedPlatformStatus = useCallback(() => {
        const dpId = provisionResult?.data_platform_id;
        if (!dpId) return;
        apiClient
            .get(`/data-platforms/${dpId}/_status`)
            .then((res) => {
                if (res.data?.data) {
                    setPlatformStatus(res.data.data);
                }
            })
            .catch(console.error);
    }, [provisionResult?.data_platform_id]);

    const liveDeployState = platformStatus?.deploy_state || provisionResult?.deploy_state || {};
    const liveServices = platformStatus?.services || provisionResult?.services || [];
    const isPlatformDeployInProgress = liveDeployState?.status === 'in_progress';

    useVisibilityPolling(
        pollProvisionedPlatformStatus,
        Boolean(activeStep.key === 'provision' && provisionResult?.data_platform_id),
        isPlatformDeployInProgress ? 3000 : 10000
    );

    const handleResumePlatformDeploy = async () => {
        const dpId = provisionResult?.data_platform_id;
        if (!dpId) return;
        setResumingDeploy(true);
        try {
            await apiClient.post(`/data-platforms/${dpId}/_resume-deploy`);
            showSuccess('Deployment recovery triggered');
            pollProvisionedPlatformStatus();
        } catch (err) {
            showError(err?.response?.data?.detail || 'Failed to resume deployment');
        } finally {
            setResumingDeploy(false);
        }
    };

    const handleProvision = async () => {
        setProvisioning(true);
        setProvisionError(null);
        setPlatformStatus(null);
        try {
            const payload = {
                blueprint_id: selectedBlueprintId,
                project_id: Number(targetProjectId),
                name_prefix: namePrefix.trim().toLowerCase(),
                size_preset: sizePreset,
                deploy_immediately: true,
            };
            if (requiresS3Storage && selectedS3StorageId) {
                payload.s3_storage_id = Number(selectedS3StorageId);
            }
            if (requiresGitRepo && selectedGitRepoId) {
                payload.git_repo_id = Number(selectedGitRepoId);
                payload.dags_git_branch = dagsGitBranch.trim() || 'main';
                payload.dags_git_subpath = dagsGitSubpath.trim();
            }
            if (Object.keys(stepOverrides).length > 0) {
                payload.step_overrides = stepOverrides;
            }
            const res = await apiClient.post(
                '/fleet/_provision-blueprint',
                payload,
                {
                    headers: { 'X-Project-ID': String(targetProjectId) },
                }
            );
            setProvisionResult(res.data?.data || null);
        } catch (err) {
            const detail = err?.response?.data?.detail;
            const formattedDetail = Array.isArray(detail)
                ? detail.map((d) => d.msg || String(d)).join('; ')
                : detail;
            setProvisionError(
                typeof formattedDetail === 'string' && formattedDetail
                    ? formattedDetail
                    : 'Failed to provision blueprint. Check cluster & project configuration.'
            );
        } finally {
            setProvisioning(false);
        }
    };

    return (
        <PageLayout
            title="Quickstart Blueprint Wizard"
            description="Deploy a pre-wired data platform stack in a few guided steps."
            isLoading={loadingBlueprints}
        >
            <div className="max-w-6xl mx-auto space-y-6">
                {fetchError && (
                    <div className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 text-sm text-red-600 dark:text-red-300">
                        {fetchError}
                    </div>
                )}

                {/* Stepper (hidden on Choose Blueprint since different blueprints have different stages) */}
                {activeStep.key !== 'blueprint' && (
                    <WizardStepper
                        steps={wizardSteps}
                        currentStep={activeStep.id}
                        isCompletedAll={Boolean(
                            provisionResult && liveDeployState?.status === 'completed'
                        )}
                        disabled={provisioning}
                        onStepClick={(step) => setCurrentStepKey(step.key)}
                    />
                )}

                {/* Step 1: Choose Blueprint */}
                {activeStep.key === 'blueprint' && (
                    <div className="space-y-5">
                        {/* Search & Category Filter Bar */}
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                            <div className="dxc-search-box flex-1 sm:max-w-sm">
                                <Search size={16} className="text-slate-400 shrink-0" />
                                <input
                                    type="text"
                                    value={blueprintSearch}
                                    onChange={(e) => setBlueprintSearch(e.target.value)}
                                    placeholder="Search blueprints or services..."
                                    aria-label="Search blueprints or services"
                                    className="bg-transparent text-sm focus:outline-none w-full"
                                />
                            </div>
                            {categories.length > 2 && (
                                <div className="flex flex-wrap items-center gap-1.5">
                                    {categories.map((cat) => (
                                        <button
                                            key={cat}
                                            type="button"
                                            onClick={() => setSelectedCategory(cat)}
                                            className={cn(
                                                'min-h-[36px] px-3.5 py-1.5 rounded-xl text-sm font-semibold capitalize border transition-colors',
                                                selectedCategory === cat
                                                    ? 'bg-slate-900 text-white border-slate-900 dark:bg-white dark:text-slate-900 dark:border-white'
                                                    : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50 dark:bg-slate-900/60 dark:text-slate-200 dark:border-slate-800 dark:hover:bg-slate-800'
                                            )}
                                        >
                                            {cat === 'all' ? 'All' : cat}
                                        </button>
                                    ))}
                                </div>
                            )}
                        </div>

                        {filteredBlueprints.length === 0 ? (
                            <div className="dxc-card p-10 text-center space-y-2">
                                <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
                                    No blueprints match your filter.
                                </p>
                                <button
                                    type="button"
                                    onClick={() => {
                                        setBlueprintSearch('');
                                        setSelectedCategory('all');
                                    }}
                                    className="text-xs font-semibold text-blue-500 hover:text-blue-600"
                                >
                                    Reset filters
                                </button>
                            </div>
                        ) : (
                            <div className={cn(
                                'grid auto-rows-fr gap-4',
                                filteredBlueprints.length <= 4
                                    ? 'grid-cols-1 md:grid-cols-2'
                                    : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3'
                            )}>
                                {filteredBlueprints.map((bp) => {
                                    const selected = bp.id === selectedBlueprintId;
                                    const est = bp.estimated_resources?.[sizePreset] || bp.estimated_resources?.dev;
                                    return (
                                        <button
                                            key={bp.id}
                                            id={`blueprint-card-${bp.id}`}
                                            type="button"
                                            onClick={() => {
                                                setSelectedBlueprintId(bp.id);
                                                setStepOverrides({});
                                            }}
                                            className={cn(
                                                'h-full text-left p-5 rounded-2xl border transition-all flex flex-col justify-between gap-4',
                                                selected
                                                    ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                    : 'bg-white border-slate-200 hover:border-slate-300 dark:bg-slate-900/50 dark:border-slate-800 dark:hover:border-slate-700'
                                            )}
                                        >
                                            <div className="space-y-2">
                                                <div className="flex items-center justify-between gap-2">
                                                    <span className="dxc-badge dxc-badge-neutral text-xs">
                                                        {bp.category}
                                                    </span>
                                                    {bp.recommended && (
                                                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                                                            <Sparkles size={12} />
                                                            Recommended
                                                        </span>
                                                    )}
                                                </div>
                                                <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                                    {bp.title}
                                                </h3>
                                                <p className="text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
                                                    {bp.description}
                                                </p>
                                            </div>

                                            <div className="space-y-2.5 pt-3 border-t border-slate-200/70 dark:border-slate-800">
                                                <div className="flex flex-wrap items-center gap-1.5">
                                                    {bp.steps.map((st, idx) => (
                                                        <React.Fragment key={st.step_key}>
                                                            <span className="px-2.5 py-1 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                                                                {st.label}
                                                            </span>
                                                            {idx < bp.steps.length - 1 && (
                                                                <span className="text-slate-400 text-sm">&rarr;</span>
                                                            )}
                                                        </React.Fragment>
                                                    ))}
                                                </div>
                                                {est && (
                                                    <div className="flex items-center gap-4 text-xs text-slate-500">
                                                        <span className="flex items-center gap-1.5">
                                                            <Cpu size={14} /> {est.cpu}
                                                        </span>
                                                        <span className="flex items-center gap-1.5">
                                                            <MemoryStick size={14} /> {est.ram}
                                                        </span>
                                                    </div>
                                                )}
                                            </div>
                                        </button>
                                    );
                                })}
                            </div>
                        )}

                        <div className="flex justify-end">
                            <button
                                id="wizard-next-step1"
                                type="button"
                                disabled={!selectedBlueprint}
                                onClick={() => setCurrentStepKey('project')}
                                className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                            >
                                Next: Target Project
                                <ArrowRight size={16} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Step 2: Target Project (or New Project -> Cluster -> LDAP -> Project) */}
                {activeStep.key === 'project' && (
                    <ProjectSetupStep
                        projects={projects}
                        targetProjectId={targetProjectId}
                        onSelectProject={(id) => {
                            setTargetProjectId(id);
                            setProjectState(null);
                        }}
                        projectState={projectState}
                        clusters={clusters}
                        selectedClusterId={selectedClusterId}
                        onSelectCluster={(id) => {
                            setSelectedClusterId(id);
                        }}
                        clusterState={clusterState}
                        clusterStatesById={clusterStatesById}
                        loadingClusterState={loadingClusterState}
                        isSyncingCluster={syncingCluster}
                        isResumingClusterSync={resumingClusterSync}
                        onSyncCoreIntegrations={handleSyncCluster}
                        onResumeSyncCoreIntegrations={handleResumeClusterSync}
                        onClusterCreated={async (created) => {
                            await fetchClusters();
                            if (created?.id) {
                                setSelectedClusterId(String(created.id));
                            }
                            showSuccess('Kubernetes cluster registered');
                        }}
                        ldapConfigs={ldapConfigs}
                        loadingLdap={loadingLdap}
                        selectedLdapId={selectedLdapId}
                        onSelectLdap={setSelectedLdapId}
                        onLdapCreated={async (created) => {
                            await fetchLdapConfigs();
                            if (created?.id) {
                                setSelectedLdapId(String(created.id));
                            }
                            showSuccess('LDAP configuration created');
                        }}
                        smtpConfigs={smtpConfigs}
                        loadingSmtp={loadingSmtp}
                        selectedSmtpId={selectedSmtpId}
                        onSelectSmtp={setSelectedSmtpId}
                        onSmtpCreated={async (created) => {
                            await fetchSmtpConfigs();
                            if (created?.id) {
                                setSelectedSmtpId(String(created.id));
                            }
                            showSuccess('SMTP configuration created');
                        }}
                        projectBasics={projectBasics}
                        onProjectBasicsChange={setProjectBasics}
                        selectedBlueprintTitle={selectedBlueprint?.title}
                        isSyncingProject={syncingProject}
                        isResumingProjectSync={resumingProjectSync}
                        onSyncProjectIntegrations={handleSyncProject}
                        onResumeSyncProjectIntegrations={handleResumeProjectSync}
                        onSaveIngressDomain={handleSaveProjectIngressDomain}
                        savingIngressDomain={savingIngressDomain}
                        onProjectCreated={async (created) => {
                            await refreshAllProjects();
                            if (created?.id) {
                                setTargetProjectId(String(created.id));
                                setProjectState(null);
                            }
                            showSuccess('Project created');
                        }}
                        createStage={createStage}
                        onCreateStageChange={setCreateStage}
                        darkMode={darkMode}
                        onBack={() => setCurrentStepKey('blueprint')}
                        onNext={() => setCurrentStepKey('dns')}
                        nextLabel="Next: DNS Setup"
                    />
                )}

                {/* Step 3: DNS CNAME Setup */}
                {activeStep.key === 'dns' && (
                    <WizardDnsSetupStep
                        project={targetProject}
                        projectState={projectState}
                        onBack={() => setCurrentStepKey('project')}
                        onNext={() =>
                            setCurrentStepKey(
                                requiresS3Storage ? 's3' : requiresGitRepo ? 'git' : 'configure'
                            )
                        }
                        nextLabel={
                            requiresS3Storage
                                ? 'Next: S3 Connection'
                                : requiresGitRepo
                                    ? 'Next: Git Repository'
                                    : 'Next: Configure'
                        }
                    />
                )}

                {/* Optional Blueprint Step: Compulsory S3 Connection (e.g. Lakehouse Hive Metastore) */}
                {activeStep.key === 's3' && (
                    <S3StorageSetupStep
                        storages={s3Storages}
                        loading={loadingS3Storages}
                        selectedS3StorageId={selectedS3StorageId}
                        onSelectS3Storage={setSelectedS3StorageId}
                        onS3StorageCreated={async (created) => {
                            await fetchS3Storages();
                            if (created?.id) {
                                setSelectedS3StorageId(String(created.id));
                            }
                            showSuccess('S3 storage connection created');
                        }}
                        darkMode={darkMode}
                        onBack={() => setCurrentStepKey('dns')}
                        onNext={() => setCurrentStepKey(requiresGitRepo ? 'git' : 'configure')}
                    />
                )}

                {/* Optional Blueprint Step: Compulsory Git Repository (e.g. Airflow DAGs git-sync) */}
                {activeStep.key === 'git' && (
                    <GitRepoSetupStep
                        repos={gitRepos}
                        loading={loadingGitRepos}
                        selectedGitRepoId={selectedGitRepoId}
                        onSelectGitRepo={setSelectedGitRepoId}
                        dagsGitBranch={dagsGitBranch}
                        onChangeDagsGitBranch={setDagsGitBranch}
                        dagsGitSubpath={dagsGitSubpath}
                        onChangeDagsGitSubpath={setDagsGitSubpath}
                        onGitRepoCreated={async (created) => {
                            await fetchGitRepos();
                            if (created?.id) {
                                setSelectedGitRepoId(String(created.id));
                            }
                            showSuccess('Git repository created');
                        }}
                        darkMode={darkMode}
                        backLabel={requiresS3Storage ? 'Back to S3 Connection' : 'Back to DNS Setup'}
                        onBack={() => setCurrentStepKey(requiresS3Storage ? 's3' : 'dns')}
                        onNext={() => setCurrentStepKey('configure')}
                    />
                )}

                {/* Configure */}
                {activeStep.key === 'configure' && (
                    <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-6">
                        <div>
                            <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                Configure Blueprint Parameters
                            </h3>
                            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                                Choose a resource name prefix and sizing preset.
                            </p>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label
                                    htmlFor="wizard-name-prefix"
                                    className="block text-sm font-bold uppercase tracking-wider text-slate-500"
                                >
                                    Resource Name Prefix
                                </label>
                                <input
                                    id="wizard-name-prefix"
                                    type="text"
                                    value={namePrefix}
                                    onChange={(e) => setNamePrefix(e.target.value)}
                                    placeholder="e.g. demo"
                                    className="dxc-input w-full text-base"
                                />
                                {!isNameValid ? (
                                    <p className="text-sm text-red-500">
                                        Use 1–21 lowercase letters, numbers, or hyphens (must start with a letter or digit).
                                    </p>
                                ) : (
                                    <p className="text-sm text-slate-500">
                                        Services will be named{' '}
                                        <code className="font-mono">
                                            {namePrefix.trim().toLowerCase()}
                                            {selectedBlueprint?.steps?.[0]?.name_suffix}
                                        </code>
                                        , etc.
                                    </p>
                                )}
                            </div>

                            <div className="space-y-2">
                                <span className="block text-sm font-bold uppercase tracking-wider text-slate-500">
                                    Sizing Preset
                                </span>
                                <div className="grid grid-cols-2 gap-3">
                                    {['dev', 'standard'].map((preset) => {
                                        const est = selectedBlueprint?.estimated_resources?.[preset];
                                        return (
                                            <button
                                                key={preset}
                                                id={`wizard-preset-${preset}`}
                                                type="button"
                                                onClick={() => {
                                                    setSizePreset(preset);
                                                    setStepOverrides({});
                                                }}
                                                className={cn(
                                                    'p-4 rounded-xl border text-left transition-all',
                                                    sizePreset === preset
                                                        ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                        : 'border-slate-200 dark:border-slate-800'
                                                )}
                                            >
                                                <div className="text-sm font-bold uppercase">
                                                    {preset === 'dev' ? 'Dev / Evaluation' : 'Standard'}
                                                </div>
                                                {est && (
                                                    <>
                                                        <div className="text-xs text-slate-500 mt-1">
                                                            {est.cpu} &bull; {est.ram}
                                                        </div>
                                                        {est.summary && (
                                                            <div className="text-[11px] text-slate-400 mt-1 leading-snug">
                                                                {est.summary}
                                                            </div>
                                                        )}
                                                    </>
                                                )}
                                            </button>
                                        );
                                    })}
                                </div>
                            </div>
                        </div>

                        <ResourceAllocationTable
                            steps={selectedBlueprint?.steps || []}
                            namePrefix={namePrefix}
                            sizePreset={sizePreset}
                            stepOverrides={stepOverrides}
                            hasAllocationErrors={hasAllocationErrors}
                            onUpdateOverride={updateStepOverride}
                            onResetOverrides={() => setStepOverrides({})}
                        />

                        <div className="flex justify-between pt-2">
                            <button
                                type="button"
                                onClick={() =>
                                    setCurrentStepKey(
                                        requiresGitRepo ? 'git' : requiresS3Storage ? 's3' : 'dns'
                                    )
                                }
                                className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                            >
                                <ArrowLeft size={16} />
                                Back
                            </button>
                            <button
                                id="wizard-next-step3"
                                type="button"
                                disabled={!isNameValid || hasAllocationErrors}
                                onClick={() => setCurrentStepKey('provision')}
                                className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                            >
                                Review &amp; Provision
                                <ArrowRight size={16} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Review & One-Off Provision */}
                {activeStep.key === 'provision' && (
                    <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-6">
                        {!provisionResult ? (
                            <>
                                <div>
                                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                        Review &amp; Provision Blueprint
                                    </h3>
                                    <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                                        Clicking <strong>Provision &amp; Deploy</strong> will atomically create and wire all services below in dependency order.
                                    </p>
                                </div>

                                <div className={cn(
                                    'grid grid-cols-1 gap-4 p-4 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 text-sm',
                                    requiresS3Storage || requiresGitRepo ? 'sm:grid-cols-4' : 'sm:grid-cols-3'
                                )}>
                                    <div>
                                        <span className="text-slate-500 block text-xs">Blueprint</span>
                                        <span className="font-bold text-base">{selectedBlueprint?.title}</span>
                                    </div>
                                    <div>
                                        <span className="text-slate-500 block text-xs">Target Project</span>
                                        <span className="font-bold text-base">{targetProject?.title}</span>
                                    </div>
                                    {requiresS3Storage && (
                                        <div>
                                            <span className="text-slate-500 block text-xs">S3 Connection</span>
                                            <span className="font-bold text-base">
                                                {selectedS3Storage?.title || selectedS3Storage?.name}
                                            </span>
                                        </div>
                                    )}
                                    {requiresGitRepo && (
                                        <div>
                                            <span className="text-slate-500 block text-xs">Git Repository (DAGs)</span>
                                            <span className="font-bold text-base">
                                                {selectedGitRepo?.title || selectedGitRepo?.name}
                                            </span>
                                            <span className="block text-xs text-slate-500 font-mono">
                                                {dagsGitBranch.trim() || 'main'}
                                                {dagsGitSubpath.trim() ? `:${dagsGitSubpath.trim()}` : ''}
                                            </span>
                                        </div>
                                    )}
                                    <div>
                                        <span className="text-slate-500 block text-xs">Preset &amp; Action</span>
                                        <span className="font-bold text-base capitalize">
                                            {sizePreset} &bull; Create + Deploy
                                        </span>
                                    </div>
                                </div>

                                <div className="space-y-2">
                                    <h4 className="text-sm font-bold uppercase tracking-wider text-slate-500">
                                        Services to be Provisioned
                                    </h4>
                                    <div className="divide-y divide-slate-200 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl">
                                        {selectedBlueprint?.steps.map((step, index) => (
                                            <div key={step.step_key} className="p-4 flex items-center justify-between text-sm">
                                                <div className="flex items-center gap-3">
                                                    <span className="w-7 h-7 rounded-full bg-blue-500/15 text-blue-500 font-bold flex items-center justify-center">
                                                        {index + 1}
                                                    </span>
                                                    <div>
                                                        <div className="font-bold text-slate-900 dark:text-white">
                                                            {step.label}
                                                        </div>
                                                        <div className="text-xs text-slate-500 font-mono">
                                                            {namePrefix.trim().toLowerCase()}
                                                            {step.name_suffix}
                                                        </div>
                                                    </div>
                                                </div>
                                                <Layers size={16} className="text-slate-400" />
                                            </div>
                                        ))}
                                    </div>
                                </div>

                                {provisionError && (
                                    <div
                                        id="wizard-provision-error"
                                        className="p-4 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-600 dark:text-red-300"
                                    >
                                        {provisionError}
                                    </div>
                                )}

                                <div className="flex justify-between pt-2">
                                    <button
                                        type="button"
                                        disabled={provisioning}
                                        onClick={() => setCurrentStepKey('configure')}
                                        className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                                    >
                                        <ArrowLeft size={16} />
                                        Back
                                    </button>
                                    <button
                                        id="wizard-provision-submit-btn"
                                        type="button"
                                        disabled={provisioning}
                                        onClick={handleProvision}
                                        className="dxc-btn-primary px-6 py-2.5 text-sm font-semibold flex items-center gap-2"
                                    >
                                        {provisioning ? (
                                            <>
                                                <Loader2 size={16} className="animate-spin" />
                                                Provisioning...
                                            </>
                                        ) : (
                                            <>
                                                <Rocket size={16} />
                                                Provision &amp; Deploy
                                            </>
                                        )}
                                    </button>
                                </div>
                            </>
                        ) : (
                            (() => {
                                const deploySteps = liveDeployState?.steps || {};
                                const hasDeployState = Boolean(liveDeployState?.status);
                                const stepEntries = Object.values(deploySteps);
                                const completedSteps = stepEntries.filter((s) => s.status === 'completed').length;
                                const totalSteps = stepEntries.length || liveServices.length;
                                const progressPercent = computeDeployProgressPercent(deploySteps, totalSteps);
                                const deployStatus = liveDeployState?.status;
                                const isFailed = deployStatus === 'error' || deployStatus === 'failed';
                                const isCompleted = deployStatus === 'completed';

                                const accordionSteps = liveServices.map((svc) => ({
                                    key: svc.step_key,
                                    id: `wizard-deploy-step-chip-${svc.step_key}`,
                                    label: svc.label || svc.step_key,
                                    status: deploySteps[svc.step_key]?.status || 'pending',
                                }));

                                const progressTitle =
                                    deployStatus === 'in_progress'
                                        ? 'Deployment in Progress'
                                        : isCompleted
                                        ? 'Deployment Completed'
                                        : 'Deployment Failed';

                                return (
                                    <div id="wizard-provision-success" className="space-y-5">
                                        <div
                                            className={cn(
                                                'flex items-center gap-3 p-4 rounded-xl border',
                                                isFailed
                                                    ? 'bg-red-500/10 border-red-500/30'
                                                    : deployStatus === 'in_progress'
                                                    ? 'bg-blue-500/10 border-blue-500/30'
                                                    : 'bg-emerald-500/10 border-emerald-500/30'
                                            )}
                                        >
                                            {isFailed ? (
                                                <AlertCircle size={24} className="text-red-500 shrink-0" />
                                            ) : deployStatus === 'in_progress' ? (
                                                <Loader2 size={24} className="text-blue-500 animate-spin shrink-0" />
                                            ) : (
                                                <CheckCircle2 size={24} className="text-emerald-500 shrink-0" />
                                            )}
                                            <div>
                                                <h3
                                                    className={cn(
                                                        'text-base font-bold',
                                                        isFailed
                                                            ? 'text-red-700 dark:text-red-300'
                                                            : deployStatus === 'in_progress'
                                                            ? 'text-blue-800 dark:text-blue-300'
                                                            : 'text-emerald-800 dark:text-emerald-300'
                                                    )}
                                                >
                                                    {deployStatus === 'in_progress'
                                                        ? 'Deploying Data Platform Services...'
                                                        : isCompleted
                                                        ? 'Data Platform Deployed Successfully'
                                                        : isFailed
                                                        ? 'Data Platform Deployment Failed'
                                                        : 'Blueprint Provisioned Successfully'}
                                                </h3>
                                                <p className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">
                                                    {liveDeployState?.message ||
                                                        (deployStatus === 'in_progress'
                                                            ? 'Services are being deployed sequentially in the background as each upstream dependency becomes ready.'
                                                            : isCompleted
                                                            ? 'All services have been deployed and wired together.'
                                                            : 'All services were created and wired together. Select any service below or open the Data Platform Dashboard.')}
                                                </p>
                                            </div>
                                        </div>

                                        {hasDeployState && (
                                            <SyncProgressAccordion
                                                id="wizard-deploy-progress-panel"
                                                toggleId="wizard-deploy-progress-toggle"
                                                status={deployStatus}
                                                title={progressTitle}
                                                subtitle={liveDeployState.message}
                                                completedCount={completedSteps}
                                                totalCount={totalSteps}
                                                progressPercent={progressPercent}
                                                steps={accordionSteps}
                                                onResume={handleResumePlatformDeploy}
                                                resuming={resumingDeploy}
                                                resumeId="wizard-resume-deploy-btn"
                                            />
                                        )}

                                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                            {liveServices.map((svc, index) => {
                                                const stepInfo = deploySteps[svc.step_key];
                                                const stepState = stepInfo?.status;
                                                const isSvcCompleted =
                                                    stepState === 'completed' ||
                                                    (!stepState && (svc.status === 'online' || svc.deployed));
                                                const isSvcRunning =
                                                    stepState === 'running' ||
                                                    stepState === 'creating' ||
                                                    stepState === 'provisioning' ||
                                                    stepState === 'deploying' ||
                                                    stepState === 'waiting_ready';
                                                const isSvcFailed = stepState === 'error' || stepState === 'failed';
                                                const stepStatusLabel = isSvcCompleted
                                                    ? svc.status === 'online'
                                                        ? 'Online'
                                                        : 'Deployed'
                                                    : stepState === 'creating'
                                                    ? 'Creating resource...'
                                                    : stepState === 'provisioning' || stepState === 'deploying'
                                                    ? 'Provisioning...'
                                                    : stepState === 'waiting_ready'
                                                    ? 'Waiting on dependency...'
                                                    : isSvcRunning
                                                    ? 'Deploying...'
                                                    : isSvcFailed
                                                    ? 'Failed'
                                                    : stepState === 'pending'
                                                    ? 'Queued'
                                                    : 'Created (not deployed)';
                                                return (
                                                    <button
                                                        key={svc.id}
                                                        type="button"
                                                        onClick={() => navigate(svc.route)}
                                                        className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 hover:border-blue-500/50 text-left flex items-center justify-between gap-3 transition-all"
                                                    >
                                                        <div className="flex items-center gap-3 min-w-0">
                                                            <span
                                                                id={`wizard-service-badge-${svc.step_key}`}
                                                                data-status={
                                                                    isSvcCompleted
                                                                        ? 'completed'
                                                                        : isSvcRunning
                                                                        ? 'running'
                                                                        : isSvcFailed
                                                                        ? 'failed'
                                                                        : 'pending'
                                                                }
                                                                className={cn(
                                                                    'w-7 h-7 rounded-full font-bold text-xs flex items-center justify-center shrink-0 transition-colors',
                                                                    isSvcCompleted
                                                                        ? 'bg-emerald-500 text-white'
                                                                        : isSvcRunning
                                                                        ? 'bg-blue-500/15 text-blue-500'
                                                                        : isSvcFailed
                                                                        ? 'bg-red-500/15 text-red-500'
                                                                        : 'bg-blue-500/15 text-blue-500'
                                                                )}
                                                            >
                                                                {isSvcCompleted ? (
                                                                    <Check size={14} strokeWidth={3} />
                                                                ) : isSvcRunning ? (
                                                                    <Loader2 size={14} className="animate-spin" />
                                                                ) : isSvcFailed ? (
                                                                    <AlertCircle size={14} />
                                                                ) : (
                                                                    index + 1
                                                                )}
                                                            </span>
                                                            <div className="min-w-0">
                                                                <div className="text-sm font-bold text-slate-900 dark:text-white truncate">
                                                                    {svc.title}
                                                                </div>
                                                                <div className="text-xs text-slate-500 mt-0.5">
                                                                    {svc.label} &bull; {stepStatusLabel}
                                                                </div>
                                                            </div>
                                                        </div>
                                                        <ExternalLink size={15} className="text-blue-500 shrink-0" />
                                                    </button>
                                                );
                                            })}
                                        </div>

                                        <div className="flex flex-wrap justify-end gap-3">
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    if (targetProject) setSelectedProject?.(targetProject);
                                                    navigate('/');
                                                }}
                                                className="dxc-btn-secondary px-5 py-2.5 text-sm font-semibold"
                                            >
                                                Go to Fleet Overview
                                            </button>
                                            {provisionResult.data_platform_route && (
                                                <button
                                                    id="wizard-open-data-platform-btn"
                                                    type="button"
                                                    onClick={() => {
                                                        if (targetProject) setSelectedProject?.(targetProject);
                                                        navigate(provisionResult.data_platform_route);
                                                    }}
                                                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                                                >
                                                    Open Data Platform Dashboard
                                                    <ArrowRight size={16} />
                                                </button>
                                            )}
                                        </div>
                                    </div>
                                );
                            })()
                        )}
                    </div>
                )}
            </div>
        </PageLayout>
    );
};

export default BlueprintWizardPage;
