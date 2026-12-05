import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
    Briefcase, Database, Server, Activity, ArrowLeft, Monitor, Users, UserPlus, Edit, Trash2, Shield, RefreshCw, Download, Search, Key, CheckCircle2, AlertCircle, AlertTriangle, Eye, RefreshCcw, Network, Copy, Check, Loader2, Clock, ChevronDown
} from 'lucide-react';
import { useProjectLocalUsers } from '../../hooks/useResources';
import Modal from '../../components/Modal';
import DynamicForm from '../../components/DynamicForm';
import ResourceConfirmModal from '../../components/ResourceConfirmModal';
import { useNotification } from '../../providers/NotificationProvider';
import { ExternalNetworkAccessBlock } from '../../components/ServiceBlocks';
import apiClient from '../../services/api';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useResourcePermissions } from '../../hooks/usePermissions';
import { cn } from '../../utils/cn';
import { PROJECT_INTEGRATIONS_CONFIG, projectNeedsIntegrationSync } from './projectIntegrations';

const IntegrationStatusBadge = ({ status }) => {
    const styles = {
        online: 'dxc-badge-success',
        pending: 'dxc-badge-warning',
        stale: 'dxc-badge-warning',
        offline: 'dxc-badge-neutral',
        error: 'dxc-badge-danger',
    };
    return (
        <span className={cn(styles[status] || 'dxc-badge-neutral')}>
            {(status || 'unknown').toUpperCase()}
        </span>
    );
};

const ServiceView = ({
    context,
    selectedProjectId,
    selectedProject,
    onBack,
    projectsHook
}) => {
    const { getProjectState, refreshProjectState, getProjectCertManager, getProjectIssuerCert, getProjectCertDetails, renewProjectCertificate } = projectsHook;
    const darkMode = context?.darkMode ?? true;
    const [projectState, setProjectState] = useState(null);
    const [certData, setCertData] = useState(null);
    const [selectedCert, setSelectedCert] = useState(null);
    const [isCertModalOpen, setIsCertModalOpen] = useState(false);
    const [certDetails, setCertDetails] = useState(null);
    const [loadingCertDetails, setLoadingCertDetails] = useState(false);
    const [certDetailsError, setCertDetailsError] = useState(null);
    const [copiedPem, setCopiedPem] = useState(false);
    const [showPem, setShowPem] = useState(false);
    const [renewingCertName, setRenewingCertName] = useState(null);
    const [refreshingCertManager, setRefreshingCertManager] = useState(false);
    const { showSuccess, showError } = useNotification();

    const handleViewCertDetails = async (cert) => {
        setSelectedCert(cert);
        setCertDetails(null);
        setCertDetailsError(null);
        setShowPem(false);
        setIsCertModalOpen(true);
        setLoadingCertDetails(true);
        try {
            if (getProjectCertDetails) {
                const data = await getProjectCertDetails(selectedProjectId, cert.name, cert.namespace);
                setCertDetails(data);
            }
        } catch (e) {
            console.error("Failed to fetch certificate details:", e);
            setCertDetailsError(e.response?.data?.detail || "Failed to load certificate details.");
        } finally {
            setLoadingCertDetails(false);
        }
    };

    const handleCopyPem = (pem) => {
        if (!pem) return;
        navigator.clipboard.writeText(pem);
        setCopiedPem(true);
        setTimeout(() => setCopiedPem(false), 2000);
    };

    const handleRenewCert = async (cert) => {
        if (!renewProjectCertificate || !cert) return;
        setRenewingCertName(cert.name);
        try {
            await renewProjectCertificate(selectedProjectId, cert.name, cert.namespace);
            showSuccess(`Renewal initiated for certificate '${cert.name}'.`);
            if (isCertModalOpen && selectedCert?.name === cert.name && getProjectCertDetails) {
                setTimeout(async () => {
                    try {
                        const data = await getProjectCertDetails(selectedProjectId, cert.name, cert.namespace);
                        setCertDetails(data);
                    } catch (err) {
                        console.debug("Error refreshing cert details after renewal:", err);
                    }
                }, 2000);
            }
            if (getProjectCertManager) {
                setTimeout(async () => {
                    try {
                        const cmData = await getProjectCertManager(selectedProjectId);
                        setCertData(cmData);
                    } catch (err) {
                        console.debug("Error refreshing cert manager data:", err);
                    }
                }, 2500);
            }
        } catch (e) {
            console.error("Failed to renew certificate:", e);
            showError(e.response?.data?.detail || "Failed to trigger certificate renewal.");
        } finally {
            setRenewingCertName(null);
        }
    };

    const handleRefreshCertManager = async () => {
        if (!getProjectCertManager || !selectedProjectId) return;
        setRefreshingCertManager(true);
        try {
            const data = await getProjectCertManager(selectedProjectId);
            setCertData(data);
            showSuccess("Certificate status & validity refreshed");
        } catch (err) {
            console.error("Failed to refresh certificate status:", err);
            showError("Failed to refresh certificates");
        } finally {
            setRefreshingCertManager(false);
        }
    };

    const handleDownloadCert = async () => {
        try {
            const response = await apiClient.get(`/projects/${selectedProjectId}/_download-haproxy-cert`, {
                responseType: 'blob'
            });
            const blob = new Blob([response.data], { type: 'application/x-pem-file' });
            const url = window.URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.setAttribute('download', `envoy-${selectedProject.name}.pem`);
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.URL.revokeObjectURL(url);
            showSuccess("Certificate downloaded successfully");
        } catch (e) {
            console.error(e);
            showError("Failed to download HAProxy certificate. Ensure Envoy Gateway is active.");
        }
    };


    const localUsersHook = useProjectLocalUsers();
    const { items: localUsers, loading: loadingUsers, fetchItems: fetchUsers, deleteItem: deleteUser } = localUsersHook;
    const {
        canCreate: canCreateLocalUser,
        canUpdate: canUpdateLocalUser,
        canDelete: canDeleteLocalUser,
    } = useResourcePermissions('/project-local-users', {
        headers: selectedProjectId ? { 'X-Project-ID': String(selectedProjectId) } : null,
        enabled: Boolean(selectedProjectId),
    });

    const [isCreateOpen, setIsCreateOpen] = useState(false);
    const [editItem, setEditItem] = useState(null);
    const [deleteItem, setDeleteItem] = useState(null);
    const [isSyncing, setIsSyncing] = useState(false);
    const [isResuming, setIsResuming] = useState(false);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [enableDex, setEnableDex] = useState(false);
    const [selectedSyncTaskRef, setSelectedSyncTaskRef] = useState(null);
    const [copiedLogs, setCopiedLogs] = useState(false);
    const [syncAccordionExpanded, setSyncAccordionExpanded] = useState(null);
    const logContainerRef = useRef(null);
    const shouldAutoScrollRef = useRef(true);

    const syncState = projectState?.sync_state;
    const syncTasks = syncState?.tasks || {};
    const selectedSyncTask = selectedSyncTaskRef
        ? {
              key: selectedSyncTaskRef.key,
              name: selectedSyncTaskRef.name,
              ...(syncTasks[selectedSyncTaskRef.key] || {}),
          }
        : null;

    useEffect(() => {
        if (selectedSyncTask?.logs && shouldAutoScrollRef.current && logContainerRef.current) {
            logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
        }
    }, [selectedSyncTask?.logs]);

    useEffect(() => {
        const fetchFeatureFlags = async () => {
            try {
                const baseUrl = apiClient.defaults.baseURL;
                const rootUrl = baseUrl.replace(/\/api\/v1\/?$/, '');
                const response = await fetch(`${rootUrl}/feature-flags`);
                if (response.ok) {
                    const data = await response.json();
                    setEnableDex(data.enable_dex ?? false);
                }
            } catch (err) {
                console.error("Failed to fetch feature flags in ServiceView:", err);
            }
        };
        fetchFeatureFlags();
    }, []);

    const handleRefresh = async () => {
        if (!selectedProjectId) return;
        setIsRefreshing(true);
        try {
            if (refreshProjectState) {
                await refreshProjectState(selectedProjectId);
            }
            const newState = await getProjectState(selectedProjectId);
            if (newState) {
                setProjectState(newState);
            }
            if (getProjectCertManager) {
                const cmData = await getProjectCertManager(selectedProjectId);
                setCertData(cmData);
            }
            showSuccess("Project state refreshed");
        } catch (e) {
            console.error("Failed to refresh project state:", e);
            showError("Failed to refresh project state");
        } finally {
            setIsRefreshing(false);
        }
    };

    const handleSyncIntegrations = async () => {
        setIsSyncing(true);
        setSyncAccordionExpanded(true);
        try {
            await projectsHook.executeAction(selectedProjectId, 'sync_project_integrations');
            showSuccess("Project integrations sync triggered");
            const newState = await getProjectState(selectedProjectId);
            setProjectState(newState);
        } catch (e) {
            console.error(e);
            showError("Failed to trigger integrations sync");
        } finally {
            setIsSyncing(false);
        }
    };

    const handleResumeSyncIntegrations = async () => {
        setIsResuming(true);
        setSyncAccordionExpanded(true);
        try {
            await projectsHook.executeAction(selectedProjectId, 'resume_sync_project_integrations');
            showSuccess("Project integrations sync resumed");
            const newState = await getProjectState(selectedProjectId);
            setProjectState(newState);
        } catch (e) {
            console.error(e);
            showError("Failed to resume integrations sync");
        } finally {
            setIsResuming(false);
        }
    };

    const handleDownloadIssuerCert = async (name, kind, namespace) => {
        if (!getProjectIssuerCert) return;
        try {
            const data = await getProjectIssuerCert(selectedProjectId, name, kind, namespace);
            if (data && data.pem) {
                const blob = new Blob([data.pem], { type: 'application/x-x509-ca-cert' });
                const url = window.URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = data.filename || `${name}-ca.crt`;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                window.URL.revokeObjectURL(url);
                showSuccess("CA Certificate downloaded");
            } else {
                showError("No certificate data returned");
            }
        } catch (e) {
            console.error(e);
            const errMsg = e.response?.data?.detail || "Failed to download CA certificate";
            showError(errMsg);
        }
    };

    const pollProjectState = useCallback(() => {
        if (!selectedProjectId) return;
        getProjectState(selectedProjectId)
            .then((state) => {
                setProjectState(state);
                if (state?.sync_state?.status === 'in_progress' || state?.sync_state?.status === 'error') {
                    setSyncAccordionExpanded((prev) => (prev === null ? true : prev));
                }
            })
            .catch(console.error);
        if (getProjectCertManager) {
            getProjectCertManager(selectedProjectId).then(setCertData).catch(console.error);
        }
    }, [selectedProjectId, getProjectState, getProjectCertManager]);

    useEffect(() => {
        if (!selectedProjectId) {
            Promise.resolve().then(() => {
                setProjectState(null);
                setCertData(null);
                setSyncAccordionExpanded(null);
            });
        }
    }, [selectedProjectId]);

    useVisibilityPolling(pollProjectState, Boolean(selectedProjectId));

    const projectUsers = localUsers.filter(u => u.project_id === selectedProjectId);

    const resourceCards = [
        {
            name: "PostgreSQL",
            icon: Database,
            count: projectState?.pgsql || 0,
            color: "text-blue-500",
            bg: "bg-blue-500/10"
        },
        {
            name: "Trino",
            icon: Server,
            count: projectState?.trino || 0,
            color: "text-purple-500",
            bg: "bg-purple-500/10"
        },
        {
            name: "Hive Metastore",
            icon: Database,
            count: projectState?.hive_metastore || 0,
            color: "text-amber-500",
            bg: "bg-amber-500/10"
        },
        {
            name: "Superset",
            icon: Activity,
            count: projectState?.superset || 0,
            color: "text-rose-500",
            bg: "bg-rose-500/10"
        },
        {
            name: "Airflow",
            icon: Activity,
            count: projectState?.airflow || 0,
            color: "text-cyan-500",
            bg: "bg-cyan-500/10"
        },
        {
            name: "Kafka",
            icon: RefreshCcw,
            count: projectState?.kafka || 0,
            color: "text-amber-500",
            bg: "bg-amber-500/10"
        },
        {
            name: "NiFi",
            icon: Network,
            count: projectState?.nifi || 0,
            color: "text-orange-500",
            bg: "bg-orange-500/10"
        }
    ];

    const isSyncInProgress = Boolean(
        isSyncing ||
        syncState?.status === 'in_progress'
    );
    const needsProjectSync = !isSyncInProgress && projectNeedsIntegrationSync(selectedProject, projectState, {
        certData,
    });

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <div className="dxc-page-header">
                <div className="flex gap-3 sm:gap-4 items-center min-w-0">
                    <button
                        onClick={onBack}
                        className="p-2.5 sm:p-3 text-slate-400 hover:text-slate-900 dark:hover:text-white transition-all bg-slate-100 dark:bg-slate-800 rounded-xl shrink-0"
                    >
                        <ArrowLeft size={20} />
                    </button>
                    <div className="dxc-icon-box w-12 h-12 sm:w-16 sm:h-16 text-indigo-400 shrink-0">
                        <Monitor size={28} />
                    </div>
                    <div className="min-w-0">
                        <div className="flex items-center gap-3">
                            <h2 className="text-2xl sm:text-3xl md:text-4xl font-bold tracking-tight text-slate-900 dark:text-white break-words">{selectedProject.title} Fleet Overview</h2>
                        </div>
                        <div className="flex items-center gap-4 mt-1 sm:mt-2">
                            <span className="flex items-center gap-1.5 text-sm text-slate-400">
                                Project ID: <span className="text-slate-500 font-mono font-bold uppercase tracking-tight">{selectedProject.id}</span>
                            </span>
                        </div>
                    </div>
                </div>

                <div className="flex flex-wrap gap-2 sm:gap-3">
                    <button
                        id="refresh-project-status"
                        onClick={handleRefresh}
                        disabled={isRefreshing}
                        className="dxc-btn-secondary px-4 py-2 sm:px-6 sm:py-2.5 text-sm sm:text-base flex items-center gap-2"
                    >
                        <RefreshCw size={16} className={isRefreshing ? "animate-spin" : ""} />
                        {isRefreshing ? 'REFRESHING...' : 'REFRESH'}
                    </button>
                    <button
                        onClick={handleSyncIntegrations}
                        disabled={isSyncInProgress || !selectedProject.k8s_cluster_id}
                        className={cn(
                            "px-4 py-2 sm:px-6 sm:py-2.5 text-sm sm:text-base flex items-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed",
                            needsProjectSync
                                ? "bg-amber-500 hover:bg-amber-600 text-white font-bold rounded-xl shadow-lg shadow-amber-500/25 transition-all"
                                : "dxc-btn-secondary"
                        )}
                        id="project-sync-integrations-btn"
                    >
                        <RefreshCw size={16} className={isSyncInProgress ? "animate-spin" : ""} />
                        {isSyncInProgress ? 'SYNCING...' : 'SYNC INTEGRATIONS'}
                    </button>
                </div>
            </div>

            {needsProjectSync && (
                <div
                    id="project-integration-sync-alert"
                    className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200 animate-in fade-in duration-300"
                >
                    <div className="flex items-start sm:items-center gap-4">
                        <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                            <AlertTriangle size={22} />
                        </div>
                        <div>
                            <h4 className="text-sm font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                                Project Integrations Require Sync
                            </h4>
                            <p className="text-sm text-amber-700 dark:text-amber-200/80 mt-0.5">
                                One or more project integrations need to be installed or updated.
                            </p>
                        </div>
                    </div>
                    <button
                        id="alert-sync-project-integrations-btn"
                        onClick={handleSyncIntegrations}
                        disabled={isSyncInProgress || !selectedProject.k8s_cluster_id}
                        className="bg-amber-500 hover:bg-amber-600 text-white font-bold px-5 py-2.5 rounded-xl text-xs flex items-center gap-2 shrink-0 shadow-md shadow-amber-500/20 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                        <RefreshCw size={14} className={isSyncInProgress ? "animate-spin" : ""} />
                        {isSyncInProgress ? 'SYNCING...' : 'SYNC INTEGRATIONS'}
                    </button>
                </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-7 gap-6">
                {resourceCards.map((card, i) => {
                    const Icon = card.icon;
                    return (
                        <div key={i} className="dxc-card p-6 flex flex-col gap-4">
                            <div className="flex items-center gap-4">
                                <div className={`p-4 rounded-xl ${card.bg} ${card.color}`}>
                                    <Icon size={24} />
                                </div>
                                <h3 className="text-xl font-bold text-slate-900 dark:text-white uppercase tracking-wider">{card.name}</h3>
                            </div>
                            <div className="mt-2 text-center bg-slate-50 dark:bg-slate-900 p-4 rounded-xl border border-slate-200 dark:border-slate-800">
                                <p className="text-4xl font-bold text-slate-900 dark:text-white mb-1">{card.count}</p>
                                <p className="text-xs font-bold uppercase tracking-widest text-slate-400">Instances Deployed</p>
                            </div>
                        </div>
                    );
                })}
            </div>

            {/* Project Integrations Status */}
            {(() => {
                const hasSyncState = Boolean(
                    syncState &&
                    syncState.total > 0
                );
                const syncStatus = syncState?.status;
                const isSyncProgressExpanded =
                    syncAccordionExpanded !== null
                        ? syncAccordionExpanded
                        : syncStatus !== 'completed';
                const completedCount = syncState?.completed || 0;
                const totalCount = syncState?.total || PROJECT_INTEGRATIONS_CONFIG.length;
                const progressPercent = totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0;
                const runningTasks = Object.values(syncTasks).filter(t => t.status === 'running');

                return (
                    <div
                        id="project-integrations-widget"
                        className="dxc-card p-8 space-y-6 animate-in slide-in-from-bottom duration-700"
                    >
                        <div className="flex flex-wrap items-center justify-between gap-4">
                            <div className="flex items-center gap-4">
                                <div className="dxc-icon-box text-indigo-500">
                                    <Activity size={24} />
                                </div>
                                <div>
                                    <h3 className="text-2xl font-bold text-slate-900 dark:text-white">Project Integrations</h3>
                                    <p className="text-sm text-slate-500 font-medium uppercase tracking-tight">
                                        Namespace, ArgoCD, certificate issuers, and ingress gateway status
                                    </p>
                                </div>
                            </div>
                        </div>

                        {/* Persistent Sync Progress Bar (Collapsible Accordion) */}
                        {hasSyncState && (
                            <div
                                id="project-integrations-sync-progress"
                                className="p-4 bg-slate-50 dark:bg-slate-800/90 rounded-xl border border-slate-200 dark:border-slate-700 space-y-3"
                            >
                                <div
                                    role="button"
                                    tabIndex={0}
                                    id="project-integrations-sync-accordion-toggle"
                                    onClick={() =>
                                        setSyncAccordionExpanded(!isSyncProgressExpanded)
                                    }
                                    onKeyDown={(e) => {
                                        if (e.key === 'Enter' || e.key === ' ') {
                                            e.preventDefault();
                                            setSyncAccordionExpanded(!isSyncProgressExpanded);
                                        }
                                    }}
                                    aria-expanded={isSyncProgressExpanded}
                                    className="flex flex-wrap items-center justify-between gap-2 cursor-pointer select-none"
                                >
                                    <div className="flex items-center gap-2">
                                        {syncState.status === 'in_progress' && (
                                            <Loader2 size={16} className="text-indigo-500 animate-spin" />
                                        )}
                                        {syncState.status === 'completed' && (
                                            <CheckCircle2 size={16} className="text-green-500" />
                                        )}
                                        {syncState.status === 'error' && (
                                            <AlertCircle size={16} className="text-red-500" />
                                        )}
                                        <span className="text-sm font-bold text-slate-800 dark:text-slate-100">
                                            {syncState.status === 'in_progress'
                                                ? runningTasks.length > 0
                                                    ? `Syncing: ${runningTasks.map(t => t.label).join(', ')}`
                                                    : 'Preparing project integration tasks...'
                                                : syncState.status === 'completed'
                                                    ? 'All project integrations synced'
                                                    : 'Project integrations sync completed with errors'}
                                        </span>
                                    </div>
                                    <div className="flex items-center gap-3">
                                        {syncState.status === 'in_progress' && (
                                            <button
                                                type="button"
                                                id="resume-sync-project-integrations-btn"
                                                onClick={(e) => {
                                                    e.stopPropagation();
                                                    handleResumeSyncIntegrations();
                                                }}
                                                disabled={isResuming}
                                                title="Resume any interrupted sync tasks"
                                                className="dxc-btn-secondary py-1 px-2.5 text-[11px] flex items-center gap-1 disabled:opacity-60"
                                            >
                                                <RefreshCw size={12} className={isResuming ? "animate-spin" : ""} />
                                                {isResuming ? 'RESUMING...' : 'RESUME'}
                                            </button>
                                        )}
                                        <span className="text-xs font-mono font-bold text-slate-500 dark:text-slate-400">
                                            {completedCount}/{totalCount} ({progressPercent}%)
                                        </span>
                                        <ChevronDown
                                            size={16}
                                            className={cn(
                                                "text-slate-400 transition-transform duration-200",
                                                isSyncProgressExpanded ? "rotate-180" : ""
                                            )}
                                        />
                                    </div>
                                </div>

                                {isSyncProgressExpanded && (
                                    <>
                                        <div className="h-2.5 w-full bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
                                            <div
                                                className={cn(
                                                    "h-full transition-all duration-500 rounded-full",
                                                    syncState.status === 'error'
                                                        ? 'bg-red-500'
                                                        : syncState.status === 'completed'
                                                            ? 'bg-green-500'
                                                            : 'bg-indigo-500'
                                                )}
                                                style={{ width: `${progressPercent}%` }}
                                            />
                                        </div>

                                        <div className="flex flex-wrap gap-2 pt-1">
                                            {PROJECT_INTEGRATIONS_CONFIG.map(({ key, name }) => {
                                                const task = syncTasks[key];
                                                if (!task) return null;
                                                return (
                                                    <button
                                                        type="button"
                                                        key={key}
                                                        id={`project-sync-task-chip-${key}`}
                                                        onClick={() => {
                                                            shouldAutoScrollRef.current = true;
                                                            setSelectedSyncTaskRef({ key, name });
                                                        }}
                                                        title="Click to view task details & logs"
                                                        className={cn(
                                                            "px-2.5 py-1 rounded-lg text-[11px] font-semibold border flex items-center gap-1.5 transition-all cursor-pointer hover:brightness-95 dark:hover:brightness-110",
                                                            task.status === 'completed' && "bg-green-500/10 border-green-500/20 text-green-600 dark:text-green-400",
                                                            task.status === 'running' && "bg-indigo-500/10 border-indigo-500/20 text-indigo-600 dark:text-indigo-400",
                                                            task.status === 'failed' && "bg-red-500/10 border-red-500/30 text-red-600 dark:text-red-400 underline decoration-red-400/50 underline-offset-2",
                                                            task.status === 'pending' && "bg-slate-100 dark:bg-slate-700/50 border-slate-200 dark:border-slate-600 text-slate-500 dark:text-slate-400"
                                                        )}
                                                    >
                                                        {task.status === 'running' && <Loader2 size={11} className="animate-spin" />}
                                                        {task.status === 'completed' && <CheckCircle2 size={11} />}
                                                        {task.status === 'failed' && <AlertCircle size={11} />}
                                                        {task.status === 'pending' && <Clock size={11} />}
                                                        <span>{name}</span>
                                                    </button>
                                                );
                                            })}
                                        </div>
                                    </>
                                )}
                            </div>
                        )}

                        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                            {PROJECT_INTEGRATIONS_CONFIG.map((item) => {
                                const info = projectState?.integrations_status?.[item.key];
                                const status = info?.status || 'offline';
                                const message = info?.message || (
                                    item.requiresIngressDomain && !selectedProject.ingress_domain
                                        ? 'Ingress domain not configured'
                                        : 'Not installed'
                                );
                                const taskStatus = syncTasks[item.key]?.status;
                                const isActiveIcon = status === 'online' || status === 'pending' || taskStatus === 'running';

                                return (
                                    <div
                                        key={item.key}
                                        id={`project-integration-${item.key}`}
                                        className="flex flex-col justify-between gap-3 p-4 bg-slate-50/70 dark:bg-slate-800/80 rounded-xl border border-slate-200 dark:border-slate-700"
                                    >
                                        <div className="flex items-start justify-between gap-2">
                                            <div className="flex items-center gap-3 min-w-0">
                                                <div className={cn(
                                                    "p-2 rounded-lg shrink-0",
                                                    isActiveIcon ? "bg-indigo-500 text-white" : "bg-slate-200 dark:bg-slate-700 text-slate-400"
                                                )}>
                                                    {status === 'pending' || taskStatus === 'running' ? (
                                                        <Loader2 size={16} className="animate-spin" />
                                                    ) : (
                                                        <Activity size={16} />
                                                    )}
                                                </div>
                                                <div className="min-w-0">
                                                    <p className="text-sm font-bold text-slate-700 dark:text-white truncate">{item.name}</p>
                                                    <p className="text-[11px] font-mono text-slate-400 truncate">{item.resource}</p>
                                                </div>
                                            </div>
                                            <IntegrationStatusBadge status={status} />
                                        </div>
                                        <p className="text-xs text-slate-500 dark:text-slate-400 truncate" title={message}>
                                            {message}
                                        </p>
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                );
            })()}

            {/* Envoy Gateway Integration */}
            <div className="dxc-card p-8 space-y-6 animate-in slide-in-from-bottom duration-700">
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-4">
                        <div className="dxc-icon-box text-indigo-500">
                            <Activity size={24} />
                        </div>
                        <div>
                            <h3 className="text-2xl font-bold text-slate-900 dark:text-white">Envoy Gateway</h3>
                            <p className="text-sm text-slate-500 font-medium uppercase tracking-tight">Ingress Gateway controller for project routing</p>
                        </div>
                    </div>
                    {projectState?.ingress_ports && projectState.ingress_ports.length > 0 ? (
                        <div className="flex items-center gap-3">
                            <span className="text-sm font-bold bg-green-500/10 text-green-500 px-3 py-1.5 rounded-xl border border-green-500/20 flex items-center gap-1.5">
                                <span className="w-2 h-2 rounded-full bg-green-500" />
                                ACTIVE
                            </span>
                            <button
                                onClick={handleDownloadCert}
                                className="dxc-btn-secondary px-6 py-2.5 flex items-center gap-2"
                                id="download-haproxy-cert-btn"
                                title="Download HAProxy SSL PEM Certificate"
                            >
                                <Download size={16} />
                                DOWNLOAD PEM CERT
                            </button>
                        </div>
                    ) : (
                        <span className="text-sm font-bold bg-slate-500/10 text-slate-500 px-3 py-1.5 rounded-xl border border-slate-500/20 flex items-center gap-1.5">
                            <span className="w-2 h-2 rounded-full bg-slate-500" />
                            INACTIVE
                        </span>
                    )}
                </div>

                {projectState?.ingress_ports && projectState.ingress_ports.length > 0 && (
                    <div className="border-t border-slate-100 dark:border-slate-800/80 pt-6">
                        <ExternalNetworkAccessBlock
                            darkMode={darkMode}
                            ports={projectState.ingress_ports.map(port => ({
                                label: port.name,
                                port: port.port,
                                load_balancer_ips: port.load_balancer_ips || [],
                                scheme: 'https'
                            }))}
                            guideTitle="DNS Ingress Domain Setup"
                            guideText={`To route external traffic to your project, configure a CNAME or A record for your domain <strong>${selectedProject.ingress_domain}</strong> to point to the LoadBalancer IP/hostname.`}
                        />
                    </div>
                )}
            </div>

            {/* Project Local Users Management */}
            {enableDex && (
                <div className="dxc-card p-8 space-y-8 animate-in slide-in-from-bottom duration-700">
                    <div className="flex items-center justify-between">
                        <div className="flex items-center gap-4">
                            <div className="dxc-icon-box text-indigo-500">
                                <Users size={24} />
                            </div>
                            <div>
                                <h3 className="text-2xl font-bold text-slate-900 dark:text-white">Local User Management</h3>
                                <p className="text-sm text-slate-500 font-medium uppercase tracking-tight">Manage project-scoped credentials for OIDC integration</p>
                            </div>
                        </div>
                        {canCreateLocalUser && (
                            <button
                                onClick={() => setIsCreateOpen(true)}
                                className="dxc-btn-primary px-6 py-2.5 flex items-center gap-2"
                            >
                                <UserPlus size={16} />
                                ADD LOCAL USER
                            </button>
                        )}
                    </div>

                    {loadingUsers ? (
                        <div className="text-center py-8 text-slate-500">
                            Loading users...
                        </div>
                    ) : projectUsers.length === 0 ? (
                        <div className="text-center py-8 text-slate-500">
                            No local users configured for this project.
                        </div>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="w-full text-left border-collapse">
                                <thead>
                                    <tr className="border-b border-slate-200 dark:border-slate-800 text-xs font-bold uppercase tracking-widest text-slate-400">
                                        <th className="py-4 px-6">Username</th>
                                        <th className="py-4 px-6">Email Address</th>
                                        <th className="py-4 px-6 text-right">Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {projectUsers.map(user => (
                                        <tr key={user.id} className="border-b border-slate-100 dark:border-slate-800/50 hover:bg-slate-50 dark:hover:bg-slate-900/20 transition-colors">
                                            <td className="py-4 px-6 font-semibold text-slate-900 dark:text-white">{user.username}</td>
                                            <td className="py-4 px-6 text-slate-500 dark:text-slate-400">{user.email}</td>
                                            <td className="py-4 px-6 text-right flex justify-end gap-2">
                                                {canUpdateLocalUser && (
                                                    <button
                                                        onClick={() => setEditItem(user)}
                                                        className="p-2 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg text-slate-400 hover:text-blue-500 transition-colors"
                                                        title="Edit User"
                                                    >
                                                        <Edit size={16} />
                                                    </button>
                                                )}
                                                {canDeleteLocalUser && (
                                                    <button
                                                        onClick={() => setDeleteItem(user)}
                                                        className="p-2 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg text-slate-400 hover:text-rose-500 transition-colors"
                                                        title="Delete User"
                                                    >
                                                        <Trash2 size={16} />
                                                    </button>
                                                )}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </div>
            )}

            {/* Create Modal */}
            <Modal
                isOpen={isCreateOpen}
                onClose={() => setIsCreateOpen(false)}
                title="Add Local User"
                darkMode={darkMode}
            >
                <DynamicForm
                    entityPath="/project-local-users"
                    mode="create"
                    initialData={{ project_id: selectedProjectId }}
                    darkMode={darkMode}
                    onSuccess={async () => {
                        setIsCreateOpen(false);
                        await fetchUsers();
                    }}
                    onCancel={() => setIsCreateOpen(false)}
                />
            </Modal>

            {/* Edit Modal */}
            <Modal
                isOpen={!!editItem}
                onClose={() => setEditItem(null)}
                title="Edit Local User"
                darkMode={darkMode}
            >
                {editItem && (
                    <DynamicForm
                        entityPath="/project-local-users"
                        mode="edit"
                        initialData={editItem}
                        darkMode={darkMode}
                        onSuccess={async () => {
                            setEditItem(null);
                            await fetchUsers();
                        }}
                        onCancel={() => setEditItem(null)}
                    />
                )}
            </Modal>

            {/* Delete Confirmation Modal */}
            {deleteItem && (
                <ResourceConfirmModal
                    isOpen={!!deleteItem}
                    onClose={() => setDeleteItem(null)}
                    onConfirm={async (confirmName) => {
                        await deleteUser(deleteItem.id, confirmName);
                        await fetchUsers();
                    }}
                    resourceName={deleteItem.username}
                    title="Delete Local User"
                    message="Are you sure you want to delete this local user?"
                    darkMode={darkMode}
                />
            )}
            {certData && (
                <div className="dxc-card p-8 space-y-8 animate-in slide-in-from-bottom duration-700">
                    <div className="flex items-center justify-between">
                        <div className="flex items-center gap-4">
                            <div className="dxc-icon-box text-indigo-500">
                                <Shield size={24} />
                            </div>
                            <div>
                                <h3 className="text-2xl font-bold text-slate-900 dark:text-white">Cert Manager Resources</h3>
                                <p className="text-sm text-slate-500 font-medium uppercase tracking-tight">Active Issuers & Issued Certificates</p>
                            </div>
                        </div>
                        <button
                            onClick={handleRefreshCertManager}
                            disabled={refreshingCertManager}
                            className="dxc-btn-secondary py-1.5 px-3 text-xs flex items-center gap-2"
                            title="Refresh Certificates & Check Validity"
                            id="refresh-cert-manager-btn"
                        >
                            <RefreshCw size={14} className={refreshingCertManager ? "animate-spin text-indigo-500" : ""} />
                            REFRESH
                        </button>
                    </div>

                    <div className="space-y-6">
                        {(() => {
                            const grouped = {};
                            const issuers = certData.issuers || [];
                            const certificates = certData.certificates || [];

                            issuers.forEach(issuer => {
                                grouped[`${issuer.kind}/${issuer.name}`] = {
                                    issuer,
                                    certs: []
                                };
                            });

                            const orphanCerts = [];
                            certificates.forEach(cert => {
                                const key = `${cert.issuer_kind}/${cert.issuer_name}`;
                                if (grouped[key]) {
                                    grouped[key].certs.push(cert);
                                } else {
                                    orphanCerts.push(cert);
                                }
                            });

                            const hasResources = issuers.length > 0 || certificates.length > 0;

                            if (!hasResources) {
                                return (
                                    <div className="text-center py-8 text-slate-500">
                                        No Cert Manager resources found in this project.
                                    </div>
                                );
                            }

                            return (
                                <div className="grid grid-cols-1 gap-6">
                                    {Object.entries(grouped).map(([key, group]) => (
                                        <div key={key} className="bg-slate-50/50 dark:bg-slate-900/50 p-6 rounded-2xl border border-slate-200/50 dark:border-slate-800/50 space-y-4">
                                            <div className="flex items-center justify-between">
                                                <div className="flex items-center gap-3">
                                                    <span className="text-xs font-bold uppercase tracking-wider px-2 py-0.5 bg-indigo-500/10 text-indigo-500 rounded">
                                                        {group.issuer.kind}
                                                    </span>
                                                    <h4 className="text-lg font-bold text-slate-900 dark:text-white">{group.issuer.name}</h4>
                                                    {group.issuer.namespace && (
                                                        <span className="text-xs text-slate-400 font-mono">
                                                            namespace: {group.issuer.namespace}
                                                        </span>
                                                    )}
                                                </div>
                                                <div className="flex items-center gap-3">
                                                    <button
                                                        onClick={() => handleDownloadIssuerCert(group.issuer.name, group.issuer.kind, group.issuer.namespace)}
                                                        className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5"
                                                        title="Download CA Certificate"
                                                    >
                                                        <Download size={12} />
                                                        CA CERT
                                                    </button>
                                                    <div className="flex items-center gap-1.5">
                                                        {group.issuer.status === 'Ready' ? (
                                                            <CheckCircle2 size={16} className="text-green-500" />
                                                        ) : (
                                                            <AlertCircle size={16} className="text-red-500" />
                                                        )}
                                                        <span className={`text-xs font-bold uppercase tracking-wider ${group.issuer.status === 'Ready' ? 'text-green-500' : 'text-red-500'}`}>
                                                            {group.issuer.status}
                                                        </span>
                                                    </div>
                                                </div>
                                            </div>

                                            <div className="ml-2 pl-4 border-l border-slate-200 dark:border-slate-800 space-y-3">
                                                <p className="text-xs font-bold uppercase tracking-widest text-slate-400">Issued Certificates ({group.certs.length})</p>
                                                {group.certs.length === 0 ? (
                                                    <p className="text-sm text-slate-500 italic">No certificates issued by this issuer.</p>
                                                ) : (
                                                    <div className="grid grid-cols-1 gap-2">
                                                        {group.certs.map(cert => (
                                                            <div key={cert.name} className="flex items-center justify-between p-3 bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700">
                                                                <div className="flex items-center gap-3">
                                                                    <div className="p-2 rounded-lg bg-indigo-500/10 text-indigo-500">
                                                                        <Key size={16} />
                                                                    </div>
                                                                    <div>
                                                                        <span className="text-sm font-bold text-slate-700 dark:text-white">{cert.name}</span>
                                                                        <div className="flex items-center gap-2 mt-0.5">
                                                                            <span className="text-[10px] text-slate-400 font-mono">ns: {cert.namespace}</span>
                                                                            {cert.secret_name && (
                                                                                <span className="text-[10px] text-slate-400 font-mono">• secret: {cert.secret_name}</span>
                                                                            )}
                                                                        </div>
                                                                    </div>
                                                                </div>
                                                                <div className="flex items-center gap-4">
                                                                    <span
                                                                        title={cert.status_reason || cert.status}
                                                                        className={`text-[10px] font-bold px-2 py-0.5 rounded ${
                                                                            cert.status === 'Ready'
                                                                                ? 'bg-green-500/10 text-green-500'
                                                                                : cert.status === 'Expired'
                                                                                ? 'bg-amber-500/10 text-amber-500'
                                                                                : 'bg-red-500/10 text-red-500'
                                                                        }`}
                                                                    >
                                                                        {cert.status}
                                                                    </span>
                                                                    <div className="flex items-center gap-2">
                                                                        <button
                                                                            onClick={() => handleViewCertDetails(cert)}
                                                                            className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5"
                                                                            title="View Details"
                                                                            id={`view-cert-details-${cert.name}`}
                                                                        >
                                                                            <Eye size={12} />
                                                                            DETAILS
                                                                        </button>
                                                                        <button
                                                                            onClick={() => handleRenewCert(cert)}
                                                                            disabled={renewingCertName === cert.name}
                                                                            className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5 disabled:opacity-50 text-indigo-500 hover:text-indigo-600 dark:text-indigo-400"
                                                                            title="Renew Certificate"
                                                                            id={`renew-cert-${cert.name}`}
                                                                        >
                                                                            <RefreshCw size={12} className={renewingCertName === cert.name ? "animate-spin" : ""} />
                                                                            {renewingCertName === cert.name ? "RENEWING..." : "RENEW"}
                                                                        </button>
                                                                    </div>
                                                                </div>
                                                            </div>
                                                        ))}
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    ))}

                                    {orphanCerts.length > 0 && (
                                        <div className="bg-slate-50/50 dark:bg-slate-900/50 p-6 rounded-2xl border border-slate-200/50 dark:border-slate-800/50 space-y-4">
                                            <div className="flex items-center justify-between">
                                                <div className="flex items-center gap-3">
                                                    <span className="text-xs font-bold uppercase tracking-wider px-2 py-0.5 bg-yellow-500/10 text-yellow-500 rounded">
                                                        External / Orphan
                                                    </span>
                                                    <h4 className="text-lg font-bold text-slate-900 dark:text-white">Other Certificates</h4>
                                                </div>
                                            </div>

                                            <div className="ml-2 pl-4 border-l border-slate-200 dark:border-slate-800 space-y-3">
                                                <div className="grid grid-cols-1 gap-2">
                                                    {orphanCerts.map(cert => (
                                                        <div key={cert.name} className="flex items-center justify-between p-3 bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700">
                                                            <div className="flex items-center gap-3">
                                                                <div className="p-2 rounded-lg bg-indigo-500/10 text-indigo-500">
                                                                    <Key size={16} />
                                                                </div>
                                                                <div>
                                                                    <span className="text-sm font-bold text-slate-700 dark:text-white">{cert.name}</span>
                                                                    <div className="flex items-center gap-2 mt-0.5">
                                                                        <span className="text-[10px] text-slate-400 font-mono">ns: {cert.namespace}</span>
                                                                        <span className="text-[10px] text-slate-400">• issuer: {cert.issuer_kind}/{cert.issuer_name}</span>
                                                                    </div>
                                                                </div>
                                                            </div>
                                                            <div className="flex items-center gap-4">
                                                                <span
                                                                    title={cert.status_reason || cert.status}
                                                                    className={`text-[10px] font-bold px-2 py-0.5 rounded ${
                                                                        cert.status === 'Ready'
                                                                            ? 'bg-green-500/10 text-green-500'
                                                                            : cert.status === 'Expired'
                                                                            ? 'bg-amber-500/10 text-amber-500'
                                                                            : 'bg-red-500/10 text-red-500'
                                                                    }`}
                                                                >
                                                                    {cert.status}
                                                                </span>
                                                                <div className="flex items-center gap-2">
                                                                    <button
                                                                        onClick={() => handleViewCertDetails(cert)}
                                                                        className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5"
                                                                        title="View Details"
                                                                        id={`view-orphan-cert-details-${cert.name}`}
                                                                    >
                                                                        <Eye size={12} />
                                                                        DETAILS
                                                                    </button>
                                                                    <button
                                                                        onClick={() => handleRenewCert(cert)}
                                                                        disabled={renewingCertName === cert.name}
                                                                        className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5 disabled:opacity-50 text-indigo-500 hover:text-indigo-600 dark:text-indigo-400"
                                                                        title="Renew Certificate"
                                                                        id={`renew-orphan-cert-${cert.name}`}
                                                                    >
                                                                        <RefreshCw size={12} className={renewingCertName === cert.name ? "animate-spin" : ""} />
                                                                        {renewingCertName === cert.name ? "RENEWING..." : "RENEW"}
                                                                    </button>
                                                                </div>
                                                            </div>
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                </div>
                            );
                        })()}
                    </div>
                </div>
            )}

            {selectedCert && (
                <Modal
                    isOpen={isCertModalOpen}
                    onClose={() => {
                        setIsCertModalOpen(false);
                        setSelectedCert(null);
                        setCertDetails(null);
                        setCertDetailsError(null);
                    }}
                    title={`Certificate: ${selectedCert.name}`}
                    maxWidth="max-w-3xl"
                    darkMode={darkMode}
                >
                    {loadingCertDetails ? (
                        <div className="flex flex-col items-center justify-center py-12 space-y-3">
                            <RefreshCw size={32} className="animate-spin text-indigo-500" />
                            <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
                                Inspecting certificate & validating against Project CA...
                            </p>
                        </div>
                    ) : certDetailsError ? (
                        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 flex items-start gap-3 text-sm">
                            <AlertCircle size={20} className="shrink-0 mt-0.5" />
                            <div>
                                <h4 className="font-bold">Error Loading Certificate Details</h4>
                                <p className="mt-1 text-xs">{certDetailsError}</p>
                            </div>
                        </div>
                    ) : (
                        <div className="space-y-6">
                            {/* Validation Status Banner */}
                            {certDetails?.validation && (
                                <div
                                    className={`p-4 rounded-2xl border flex items-start justify-between gap-4 ${
                                        certDetails.validation.is_valid
                                            ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-300'
                                            : 'bg-rose-500/10 border-rose-500/30 text-rose-700 dark:text-rose-300'
                                    }`}
                                >
                                    <div className="flex items-start gap-3">
                                        {certDetails.validation.is_valid ? (
                                            <CheckCircle2 size={24} className="text-emerald-500 shrink-0 mt-0.5" />
                                        ) : (
                                            <AlertCircle size={24} className="text-rose-500 shrink-0 mt-0.5" />
                                        )}
                                        <div>
                                            <h4 className="font-bold text-sm">
                                                {certDetails.validation.is_valid
                                                    ? 'Certificate Validated Against Project CA'
                                                    : 'Certificate Validation Failed'}
                                            </h4>
                                            <p className="text-xs mt-1 text-slate-600 dark:text-slate-300 leading-relaxed font-mono">
                                                {certDetails.validation.message}
                                            </p>
                                        </div>
                                    </div>
                                    <div className="flex items-center gap-2 shrink-0">
                                        <span
                                            className={`px-2.5 py-1 text-xs font-bold rounded-lg uppercase tracking-wider ${
                                                certDetails.validation.is_valid
                                                    ? 'bg-emerald-500/20 text-emerald-600 dark:text-emerald-400'
                                                    : 'bg-rose-500/20 text-rose-600 dark:text-rose-400'
                                            }`}
                                        >
                                            {certDetails.validation.status || (certDetails.validation.is_valid ? 'VALID' : 'INVALID')}
                                        </span>
                                        <button
                                            onClick={() => handleRenewCert(selectedCert)}
                                            disabled={renewingCertName === selectedCert.name}
                                            className="dxc-btn-primary py-1 px-3 text-xs flex items-center gap-1.5"
                                            id="modal-renew-cert-btn"
                                            title="Renew Certificate with Project CA"
                                        >
                                            <RefreshCw size={12} className={renewingCertName === selectedCert.name ? "animate-spin" : ""} />
                                            {renewingCertName === selectedCert.name ? "RENEWING..." : "RENEW"}
                                        </button>
                                    </div>
                                </div>
                            )}

                            {/* Project CA Details */}
                            {certDetails?.ca && (
                                <div className="p-4 rounded-2xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 space-y-3">
                                    <div className="flex items-center justify-between">
                                        <div className="flex items-center gap-2">
                                            <Shield size={18} className="text-indigo-500" />
                                            <h4 className="text-sm font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                                                Project CA Details
                                            </h4>
                                        </div>
                                        <div className="flex items-center gap-2">
                                            <span
                                                className={`text-[10px] font-bold px-2 py-0.5 rounded uppercase tracking-wider ${
                                                    certDetails.ca.is_valid
                                                        ? 'bg-emerald-500/10 text-emerald-500'
                                                        : 'bg-rose-500/10 text-rose-500'
                                                }`}
                                            >
                                                {certDetails.ca.is_valid ? 'CA VALID' : 'CA INVALID'}
                                            </span>
                                        </div>
                                    </div>

                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                                        <div>
                                            <span className="text-slate-400 uppercase font-bold text-[10px] block">CA Common Name</span>
                                            <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                {certDetails.ca.subject?.common_name || certDetails.ca.name || 'N/A'}
                                            </span>
                                        </div>
                                        <div>
                                            <span className="text-slate-400 uppercase font-bold text-[10px] block">CA Secret</span>
                                            <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                {certDetails.ca.name || 'N/A'}
                                            </span>
                                        </div>
                                        {certDetails.ca.not_before && (
                                            <div>
                                                <span className="text-slate-400 uppercase font-bold text-[10px] block">CA Validity Window</span>
                                                <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                    {new Date(certDetails.ca.not_before).toLocaleDateString()} — {new Date(certDetails.ca.not_after).toLocaleDateString()}
                                                </span>
                                            </div>
                                        )}
                                        {certDetails.ca.serial_number && (
                                            <div>
                                                <span className="text-slate-400 uppercase font-bold text-[10px] block">CA Serial Number</span>
                                                <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono truncate block" title={certDetails.ca.serial_number}>
                                                    {certDetails.ca.serial_number}
                                                </span>
                                            </div>
                                        )}
                                        {certDetails.ca.subject_key_identifier && (
                                            <div className="sm:col-span-2">
                                                <span className="text-slate-400 uppercase font-bold text-[10px] block">Subject Key Identifier (SKI)</span>
                                                <span className="font-mono text-[11px] text-slate-600 dark:text-slate-300 break-all block">
                                                    {certDetails.ca.subject_key_identifier}
                                                </span>
                                            </div>
                                        )}
                                    </div>

                                    {certDetails.validation?.aki_matches_ski !== null && certDetails.validation?.aki_matches_ski !== undefined && (
                                        <div className="pt-2 border-t border-slate-200/60 dark:border-slate-800/60 flex items-center justify-between text-xs">
                                            <span className="text-slate-500 dark:text-slate-400">Authority Key ID Match:</span>
                                            {certDetails.validation.aki_matches_ski ? (
                                                <span className="text-emerald-500 font-bold flex items-center gap-1">
                                                    <CheckCircle2 size={13} /> Matches Project CA SKI
                                                </span>
                                            ) : (
                                                <span className="text-amber-500 font-bold flex items-center gap-1">
                                                    <AlertCircle size={13} /> Mismatch with Project CA SKI (CA was rotated or reissued)
                                                </span>
                                            )}
                                        </div>
                                    )}
                                </div>
                            )}

                            {/* Certificate Details */}
                            <div className="grid grid-cols-2 gap-4">
                                <div className="space-y-1">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Namespace</span>
                                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">{certDetails?.namespace || selectedCert.namespace}</p>
                                </div>
                                <div className="space-y-1">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Secret Name</span>
                                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">{certDetails?.secret_name || selectedCert.secret_name || 'N/A'}</p>
                                </div>
                                <div className="space-y-1">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Issuer Reference</span>
                                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                                        {certDetails?.issuer_ref?.kind || selectedCert.issuer_kind}: {certDetails?.issuer_ref?.name || selectedCert.issuer_name}
                                    </p>
                                </div>
                                <div className="space-y-1">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Cert-Manager Status</span>
                                    <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">{selectedCert.status}</p>
                                </div>

                                {certDetails?.certificate?.subject?.common_name && (
                                    <div className="space-y-1">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Subject (CN)</span>
                                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">{certDetails.certificate.subject.common_name}</p>
                                    </div>
                                )}
                                {certDetails?.certificate?.signature_algorithm && (
                                    <div className="space-y-1">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Signature Algorithm</span>
                                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">{certDetails.certificate.signature_algorithm}</p>
                                    </div>
                                )}

                                {(certDetails?.certificate?.not_before || selectedCert.not_before) && (
                                    <div className="space-y-1">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Not Before</span>
                                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                            {new Date(certDetails?.certificate?.not_before || selectedCert.not_before).toLocaleString()}
                                        </p>
                                    </div>
                                )}
                                {(certDetails?.certificate?.not_after || selectedCert.not_after) && (
                                    <div className="space-y-1">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Not After (Expiration)</span>
                                        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                            {new Date(certDetails?.certificate?.not_after || selectedCert.not_after).toLocaleString()}
                                        </p>
                                    </div>
                                )}

                                {certDetails?.certificate?.serial_number && (
                                    <div className="space-y-1 col-span-2">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Serial Number</span>
                                        <p className="text-xs font-semibold text-slate-700 dark:text-slate-200 font-mono break-all">{certDetails.certificate.serial_number}</p>
                                    </div>
                                )}
                                {certDetails?.certificate?.authority_key_identifier && (
                                    <div className="space-y-1 col-span-2">
                                        <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Authority Key Identifier (AKI)</span>
                                        <p className="text-xs font-mono text-slate-600 dark:text-slate-300 break-all">{certDetails.certificate.authority_key_identifier}</p>
                                    </div>
                                )}
                            </div>

                            {/* DNS Names */}
                            {((certDetails?.certificate?.dns_names && certDetails.certificate.dns_names.length > 0) || (selectedCert.dns_names && selectedCert.dns_names.length > 0)) && (
                                <div className="space-y-2">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">DNS Names (Domains)</span>
                                    <div className="flex flex-wrap gap-2">
                                        {(certDetails?.certificate?.dns_names || selectedCert.dns_names).map(domain => (
                                            <span key={domain} className="px-2.5 py-1 bg-slate-100 dark:bg-slate-800 rounded-lg text-xs font-mono text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                                                {domain}
                                            </span>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* Conditions */}
                            {((certDetails?.conditions && certDetails.conditions.length > 0) || (selectedCert.conditions && selectedCert.conditions.length > 0)) && (
                                <div className="space-y-3">
                                    <span className="text-xs font-bold uppercase tracking-wider text-slate-400">Cert-Manager Conditions</span>
                                    <div className="space-y-2 max-h-40 overflow-y-auto">
                                        {(certDetails?.conditions || selectedCert.conditions).map((cond, idx) => (
                                            <div key={idx} className="p-3 bg-slate-50 dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 flex items-start justify-between gap-4 text-xs">
                                                <div className="space-y-1">
                                                    <div className="font-bold text-slate-700 dark:text-slate-200">{cond.type}</div>
                                                    {cond.message && <div className="text-slate-500 font-mono">{cond.message}</div>}
                                                </div>
                                                <span className={`font-bold uppercase tracking-wider px-2 py-0.5 rounded ${cond.status === 'True' ? 'bg-green-500/10 text-green-500' : 'bg-red-500/10 text-red-500'}`}>
                                                    {cond.status}
                                                </span>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {/* PEM Certificate Display */}
                            {certDetails?.certificate?.pem && (
                                <div className="space-y-2 pt-2 border-t border-slate-200 dark:border-slate-800">
                                    <div className="flex items-center justify-between">
                                        <button
                                            onClick={() => setShowPem(!showPem)}
                                            className="text-xs font-bold uppercase tracking-wider text-indigo-500 hover:text-indigo-600 transition-colors"
                                        >
                                            {showPem ? 'Hide Raw Certificate (PEM)' : 'View Raw Certificate (PEM)'}
                                        </button>
                                        <button
                                            onClick={() => handleCopyPem(certDetails.certificate.pem)}
                                            className="dxc-btn-secondary py-1 px-2.5 text-xs flex items-center gap-1.5"
                                            title="Copy PEM Certificate"
                                        >
                                            {copiedPem ? <Check size={12} className="text-green-500" /> : <Copy size={12} />}
                                            {copiedPem ? 'COPIED' : 'COPY PEM'}
                                        </button>
                                    </div>
                                    {showPem && (
                                        <textarea
                                            readOnly
                                            rows={6}
                                            value={certDetails.certificate.pem}
                                            className="w-full text-[11px] font-mono p-3 rounded-xl bg-slate-900 text-slate-200 border border-slate-800 focus:outline-none resize-none"
                                        />
                                    )}
                                </div>
                            )}
                        </div>
                    )}
                </Modal>
            )}

            <Modal
                isOpen={Boolean(selectedSyncTask)}
                onClose={() => {
                    setSelectedSyncTaskRef(null);
                    setCopiedLogs(false);
                }}
                title={selectedSyncTask ? `${selectedSyncTask.name} Sync Details` : 'Sync Details'}
                maxWidth="max-w-3xl"
            >
                {selectedSyncTask && (
                    <div className="space-y-4">
                        <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2">
                                <span className="text-xs font-bold uppercase tracking-widest text-slate-400">Status</span>
                                <span className={cn(
                                    "px-2.5 py-0.5 rounded-full text-xs font-bold uppercase inline-flex items-center gap-1.5",
                                    selectedSyncTask.status === 'failed' && "bg-red-500/10 text-red-500",
                                    selectedSyncTask.status === 'completed' && "bg-green-500/10 text-green-500",
                                    selectedSyncTask.status === 'running' && "bg-indigo-500/10 text-indigo-500",
                                    selectedSyncTask.status === 'pending' && "bg-slate-200 dark:bg-slate-700 text-slate-500"
                                )}>
                                    {selectedSyncTask.status === 'running' && <Loader2 size={11} className="animate-spin" />}
                                    {selectedSyncTask.status}
                                </span>
                                {selectedSyncTask.status === 'running' && (
                                    <span className="text-[11px] font-medium text-indigo-500 flex items-center gap-1">
                                        <span className="w-1.5 h-1.5 rounded-full bg-indigo-500 animate-pulse" />
                                        Streaming output
                                    </span>
                                )}
                            </div>
                            {(selectedSyncTask.logs || selectedSyncTask.message) && (
                                <button
                                    type="button"
                                    onClick={() => {
                                        const text = [selectedSyncTask.message, selectedSyncTask.logs].filter(Boolean).join('\n\n');
                                        navigator.clipboard?.writeText(text);
                                        setCopiedLogs(true);
                                        setTimeout(() => setCopiedLogs(false), 2000);
                                    }}
                                    className="dxc-btn-secondary px-3 py-1.5 text-xs flex items-center gap-1.5"
                                >
                                    {copiedLogs ? <Check size={14} className="text-green-500" /> : <Copy size={14} />}
                                    {copiedLogs ? 'COPIED' : 'COPY LOGS'}
                                </button>
                            )}
                        </div>

                        {selectedSyncTask.message && (
                            <div className={cn(
                                "p-4 rounded-xl border text-sm font-mono whitespace-pre-wrap break-words",
                                selectedSyncTask.status === 'failed'
                                    ? "bg-red-500/10 border-red-500/20 text-red-500"
                                    : "bg-slate-100 dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300"
                            )}>
                                {selectedSyncTask.message}
                            </div>
                        )}

                        {selectedSyncTask.logs && (
                            <div className="space-y-2">
                                <p className="text-xs font-bold uppercase tracking-widest text-slate-400">Task Output (stdout / stderr)</p>
                                <pre
                                    ref={logContainerRef}
                                    onScroll={(e) => {
                                        const el = e.currentTarget;
                                        const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
                                        shouldAutoScrollRef.current = nearBottom;
                                    }}
                                    className="p-4 bg-slate-950 text-slate-200 rounded-xl border border-slate-800 text-xs font-mono overflow-x-auto max-h-96 whitespace-pre-wrap break-words"
                                >
                                    {selectedSyncTask.logs}
                                </pre>
                            </div>
                        )}

                        {!selectedSyncTask.message && !selectedSyncTask.logs && (
                            <p className="text-sm text-slate-500">
                                {selectedSyncTask.status === 'running'
                                    ? 'Task is running, waiting for output...'
                                    : selectedSyncTask.status === 'pending'
                                        ? 'Task is queued and waiting to start...'
                                        : 'No additional logs recorded for this task.'}
                            </p>
                        )}
                    </div>
                )}
            </Modal>
        </div>
    );
};

export default ServiceView;

