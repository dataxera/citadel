import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Briefcase, Database, Server, Activity, ArrowLeft, Monitor, Users, UserPlus, Edit, Trash2, Shield, RefreshCw, Download, Search, Key, CheckCircle2, AlertCircle, AlertTriangle, Eye, RefreshCcw, Network, Copy, Check, Loader2, Clock, ChevronDown, GitCompare
} from 'lucide-react';
import { useProjectLocalUsers } from '../../hooks/useResources';
import Modal from '../../components/Modal';
import DriftDetailsModal from '../../components/DriftDetailsModal';
import DynamicForm from '../../components/DynamicForm';
import ResourceConfirmModal from '../../components/ResourceConfirmModal';
import { useNotification } from '../../providers/NotificationProvider';
import { ExternalNetworkAccessBlock } from '../../components/ServiceBlocks';
import apiClient from '../../services/api';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useResourcePermissions } from '../../hooks/usePermissions';
import { cn } from '../../utils/cn';
import { getActiveProjectIntegrations, projectNeedsIntegrationSync } from './projectIntegrations';
import StatusBadge from '../../components/StatusBadge';
import DataTable from '../../components/DataTable';
import ServiceDetailHeader from '../../components/service_tabs/ServiceDetailHeader';
import ServiceViewTabs from '../../components/service_tabs/ServiceViewTabs';
import ConfigurationTab from '../../components/service_tabs/ConfigurationTab';
import AdministrativeTab from '../../components/service_tabs/AdministrativeTab';
import PanelCard from '../../components/PanelCard';
import MultiStepTaskWidget from '../../components/MultiStepTaskWidget';
import BackgroundTaskHistoryCard from '../../components/BackgroundTaskHistoryCard';
import ProjectNetworkRulesTab from './ProjectNetworkRulesTab';
import ProjectVpnTab from './ProjectVpnTab';

const IntegrationStatusBadge = ({ status }) => <StatusBadge status={status} />;

const ServiceView = ({
    context,
    selectedProjectId,
    selectedProject,
    onBack,
    projectsHook
}) => {
    const { getProjectState, refreshProjectState, getProjectCertManager, getProjectIssuerCert, getProjectCertDetails, renewProjectCertificate, fetchProjects, deleteProject, decommissionProject } = projectsHook;
    const { canUpdate: canUpdateProject, canDelete: canDeleteProject, canExecute: canExecuteProject } = useResourcePermissions('/projects', {
        resourceId: selectedProjectId,
    });
    const navigate = useNavigate();
    const darkMode = context?.darkMode ?? true;
    const [projectState, setProjectState] = useState(null);
    const [driftModalState, setDriftModalState] = useState(null);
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

    const handleDecommissionProject = async (confirmName, options = {}) => {
        const force = Boolean(options?.force);
        try {
            await decommissionProject(selectedProjectId, confirmName, { force });
            showSuccess(force ? 'Project force-decommissioned successfully' : 'Project decommissioned successfully');
            const updatedState = await getProjectState(selectedProjectId);
            setProjectState(updatedState);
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
                showError(`Failed to decommission project: ${errorMsg}`);
            }
            throw err;
        }
    };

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
            });
        }
    }, [selectedProjectId]);

    useVisibilityPolling(pollProjectState, Boolean(selectedProjectId));

    const projectUsers = localUsers.filter(u => u.project_id === selectedProjectId);

    const resourceCards = [
        {
            name: "PostgreSQL",
            route: "/platform/pgsql",
            icon: Database,
            count: projectState?.pgsql || 0,
            color: "text-blue-500",
            bg: "bg-blue-500/10"
        },
        {
            name: "Trino",
            route: "/platform/trino",
            icon: Server,
            count: projectState?.trino || 0,
            color: "text-purple-500",
            bg: "bg-purple-500/10"
        },
        {
            name: "Hive Metastore",
            route: "/platform/hive-metastore",
            icon: Database,
            count: projectState?.hive_metastore || 0,
            color: "text-amber-500",
            bg: "bg-amber-500/10"
        },
        {
            name: "Superset",
            route: "/platform/superset",
            icon: Activity,
            count: projectState?.superset || 0,
            color: "text-rose-500",
            bg: "bg-rose-500/10"
        },
        {
            name: "Airflow",
            route: "/platform/airflow",
            icon: Activity,
            count: projectState?.airflow || 0,
            color: "text-cyan-500",
            bg: "bg-cyan-500/10"
        },
        {
            name: "Kafka",
            route: "/platform/kafka",
            icon: RefreshCcw,
            count: projectState?.kafka || 0,
            color: "text-amber-500",
            bg: "bg-amber-500/10"
        },
        {
            name: "NiFi",
            route: "/platform/nifi",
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

    const overviewTabContent = (
        <div className="space-y-5">
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3.5">
                {resourceCards.map((card) => {
                    const Icon = card.icon;
                    return (
                        <button
                            key={card.name}
                            type="button"
                            onClick={() => navigate(card.route)}
                            className="dxc-card-interactive p-4 flex items-center justify-between gap-3 text-left min-w-0"
                        >
                            <div className="flex items-center gap-3 min-w-0">
                                <div className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${card.bg} ${card.color}`}>
                                    <Icon size={18} />
                                </div>
                                <div className="min-w-0">
                                    <h3 className="text-sm font-semibold text-slate-900 dark:text-white truncate">{card.name}</h3>
                                    <p className="text-xs text-slate-500 dark:text-slate-400">
                                        {card.count === 1 ? '1 instance' : `${card.count} instances`}
                                    </p>
                                </div>
                            </div>
                            <span className="text-xl font-bold tabular-nums text-slate-900 dark:text-white shrink-0">
                                {card.count}
                            </span>
                        </button>
                    );
                })}
            </div>

            {/* Project Integrations Status */}
            {(() => {
                const hasSyncState = Boolean(
                    syncState &&
                    syncState.total > 0
                );
                const activeProjectIntegrations = getActiveProjectIntegrations(projectState);
                const completedCount = syncState?.completed || 0;
                const totalCount = syncState?.total || activeProjectIntegrations.length;

                return (
                    <PanelCard
                        darkMode={darkMode}
                        icon={Activity}
                        iconColorClass="text-indigo-400"
                        iconBgClass="bg-indigo-500/10"
                        title="Project Integrations"
                        subtitle="Namespace, ArgoCD, certificate issuers, and ingress gateway status"
                        className="animate-in slide-in-from-bottom duration-700"
                        bodyClassName="p-4 sm:p-5 space-y-4"
                    >
                        <div id="project-integrations-widget" className="space-y-4">

                        {/* Persistent Sync Progress Bar (Collapsible Accordion) */}
                        {hasSyncState && (
                            <MultiStepTaskWidget
                                id="project-integrations-sync-progress"
                                toggleId="project-integrations-sync-accordion-toggle"
                                status={syncState.status}
                                title={
                                    (() => {
                                        const orderedRunning = activeProjectIntegrations
                                            .map(({ key, name }) => ({ key, name, task: syncTasks[key] }))
                                            .filter(({ task }) => task?.status === 'running');
                                        const nextPending = activeProjectIntegrations
                                            .map(({ key, name }) => ({ key, name, task: syncTasks[key] }))
                                            .find(({ task }) => task?.status === 'pending');
                                        if (syncState.status === 'in_progress') {
                                            if (orderedRunning.length > 0) {
                                                return `Syncing: ${orderedRunning.map(t => t.name).join(', ')}`;
                                            }
                                            return nextPending
                                                ? `Queued: ${nextPending.name}`
                                                : 'Finalizing project integration sync...';
                                        }
                                        return syncState.status === 'completed'
                                            ? 'All project integrations synced'
                                            : 'Project integrations sync completed with errors';
                                    })()
                                }
                                completedCount={completedCount}
                                totalCount={totalCount}
                                steps={activeProjectIntegrations.reduce((acc, { key, name }) => {
                                    const task = syncTasks[key];
                                    if (!task) return acc;
                                    acc.push({
                                        key,
                                        id: `project-sync-task-chip-${key}`,
                                        label: name,
                                        status: task.status,
                                        title: 'Click to view task details & logs',
                                        onClick: () => {
                                            shouldAutoScrollRef.current = true;
                                            setSelectedSyncTaskRef({ key, name });
                                        },
                                    });
                                    return acc;
                                }, [])}
                                onResume={handleResumeSyncIntegrations}
                                resuming={isResuming}
                                resumeId="resume-sync-project-integrations-btn"
                            />
                        )}

                        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
                            {activeProjectIntegrations.map((item) => {
                                const info = projectState?.integrations_status?.[item.key];
                                const status = info?.status || 'offline';
                                const version = info?.version;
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
                                                    <p className="text-sm font-semibold text-slate-700 dark:text-white truncate">{item.name}</p>
                                                    <p className="text-xs font-mono text-slate-500 dark:text-slate-400 truncate">
                                                        {[item.resource, version].filter(Boolean).join(' • ')}
                                                    </p>
                                                </div>
                                            </div>
                                            <IntegrationStatusBadge status={status} />
                                        </div>
                                        <div className="flex items-center justify-between gap-2">
                                            <p className="text-xs text-slate-500 dark:text-slate-400 truncate" title={message}>
                                                {message}
                                            </p>
                                            {Array.isArray(info?.drift_details) && info.drift_details.length > 0 && (
                                                <button
                                                    id={`project-integration-${item.key}-drift-btn`}
                                                    type="button"
                                                    onClick={() => setDriftModalState({
                                                        title: `Configuration Drift Audit — ${item.name}`,
                                                        driftDetails: info.drift_details,
                                                    })}
                                                    className="inline-flex items-center gap-1 text-xs font-semibold text-amber-600 dark:text-amber-400 hover:underline shrink-0"
                                                >
                                                    <GitCompare size={12} />
                                                    <span>View Changes</span>
                                                </button>
                                            )}
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                        <DriftDetailsModal
                            isOpen={Boolean(driftModalState)}
                            onClose={() => setDriftModalState(null)}
                            driftDetails={driftModalState?.driftDetails || []}
                            title={driftModalState?.title || 'Configuration Drift Audit'}
                            canSync={Boolean(canExecuteProject && needsProjectSync)}
                            isSyncing={isSyncInProgress}
                            onSync={handleSyncIntegrations}
                        />
                        </div>
                    </PanelCard>
                );
            })()}
        </div>
    );

    const ingressTabContent = projectState?.ingress_ports && projectState.ingress_ports.length > 0 ? (
        <ExternalNetworkAccessBlock
            darkMode={darkMode}
            icon={Activity}
            iconColorClass="text-indigo-400"
            iconBgClass="bg-indigo-500/10"
            title="Envoy Gateway"
            subtitle="Ingress Gateway controller for project routing"
            headerRight={
                <div className="flex items-center gap-2.5">
                    <StatusBadge status="active" />
                    <button
                        type="button"
                        onClick={handleDownloadCert}
                        className="dxc-btn-secondary px-4 py-2 gap-2"
                        id="download-haproxy-cert-btn"
                        title="Download HAProxy SSL PEM Certificate"
                    >
                        <Download size={15} />
                        Download PEM Cert
                    </button>
                </div>
            }
            ports={projectState.ingress_ports.map(port => ({
                label: port.name,
                port: port.port,
                load_balancer_ips: port.load_balancer_ips || [],
                scheme: 'https'
            }))}
            guideTitle="DNS Ingress Domain Setup"
            guideText={`To route external HTTPS traffic to your project, configure a CNAME or A record for <strong>*.${selectedProject.ingress_domain}</strong> pointing to the cluster's shared Envoy Gateway LoadBalancer IP/hostname.`}
        />
    ) : (
        <PanelCard
            darkMode={darkMode}
            icon={Activity}
            iconColorClass="text-indigo-400"
            iconBgClass="bg-indigo-500/10"
            title="Envoy Gateway"
            subtitle="Ingress Gateway controller for project routing"
            headerRight={<StatusBadge status="inactive" />}
        >
            <p className="text-sm text-slate-500 dark:text-slate-400">
                Envoy Gateway ingress ports are not active for this project yet.
            </p>
        </PanelCard>
    );

    const certificatesTabContent = certData ? (() => {
        const grouped = {};
        const issuers = certData.issuers || [];
        const certificates = certData.certificates || [];

        issuers.forEach((issuer) => {
            grouped[`${issuer.kind}/${issuer.name}`] = {
                issuer,
                certs: [],
            };
        });

        const orphanCerts = [];
        certificates.forEach((cert) => {
            const key = `${cert.issuer_kind}/${cert.issuer_name}`;
            if (grouped[key]) {
                grouped[key].certs.push(cert);
            } else {
                orphanCerts.push(cert);
            }
        });

        const hasResources = issuers.length > 0 || certificates.length > 0;

        const renderCertTable = (certs, idPrefix) => (
            <DataTable
                bordered={false}
                tableClassName="table-fixed"
                rows={certs}
                rowKey={(cert) => cert.name}
                columns={[
                    {
                        key: 'name',
                        label: 'Certificate',
                        headerClassName: 'w-[28%]',
                        className: 'font-medium text-slate-900 dark:text-white',
                        render: (cert) => (
                            <div className="flex items-center gap-2 min-w-0">
                                <Key size={14} className="text-indigo-400 shrink-0" />
                                <span className="truncate" title={cert.name}>{cert.name}</span>
                            </div>
                        ),
                    },
                    {
                        key: 'namespace',
                        label: 'Namespace',
                        headerClassName: 'w-[13%]',
                        mono: true,
                        className: 'truncate',
                        render: (cert) => <span title={cert.namespace || '—'}>{cert.namespace || '—'}</span>,
                    },
                    {
                        key: 'secret_name',
                        label: 'Secret',
                        headerClassName: 'w-[27%]',
                        mono: true,
                        className: 'truncate',
                        render: (cert) => <span title={cert.secret_name || '—'}>{cert.secret_name || '—'}</span>,
                    },
                    {
                        key: 'status',
                        label: 'Status',
                        headerClassName: 'w-[10%]',
                        render: (cert) => (
                            <span title={cert.status_reason || cert.status}>
                                <StatusBadge status={cert.status} />
                            </span>
                        ),
                    },
                    {
                        key: 'actions',
                        label: 'Actions',
                        align: 'right',
                        headerClassName: 'w-[22%]',
                        render: (cert) => (
                            <div className="inline-flex items-center gap-2">
                                <button
                                    type="button"
                                    onClick={() => handleViewCertDetails(cert)}
                                    className="dxc-btn-secondary dxc-btn-sm"
                                    title="View Details"
                                    id={`${idPrefix}-details-${cert.name}`}
                                >
                                    <Eye size={13} />
                                    Details
                                </button>
                                <button
                                    type="button"
                                    onClick={() => handleRenewCert(cert)}
                                    disabled={renewingCertName === cert.name}
                                    className="dxc-btn-secondary dxc-btn-sm disabled:opacity-50 text-indigo-500 hover:text-indigo-600 dark:text-indigo-400"
                                    title="Renew Certificate"
                                    id={`${idPrefix}-renew-${cert.name}`}
                                >
                                    <RefreshCw size={13} className={renewingCertName === cert.name ? "animate-spin" : ""} />
                                    {renewingCertName === cert.name ? "Renewing..." : "Renew"}
                                </button>
                            </div>
                        ),
                    },
                ]}
            />
        );

        return (
            <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400">
                        <Shield size={16} className="text-indigo-400" />
                        <span>
                            {issuers.length} {issuers.length === 1 ? 'Issuer' : 'Issuers'} &bull;{' '}
                            {certificates.length} {certificates.length === 1 ? 'Certificate' : 'Certificates'}
                        </span>
                    </div>
                    <button
                        type="button"
                        onClick={handleRefreshCertManager}
                        disabled={refreshingCertManager}
                        className="dxc-btn-secondary px-4 py-2 gap-2"
                        title="Refresh Certificates & Check Validity"
                        id="refresh-cert-manager-btn"
                    >
                        <RefreshCw size={14} className={refreshingCertManager ? "animate-spin text-indigo-500" : ""} />
                        Refresh
                    </button>
                </div>

                {!hasResources ? (
                    <PanelCard
                        darkMode={darkMode}
                        icon={Shield}
                        iconColorClass="text-indigo-400"
                        iconBgClass="bg-indigo-500/10"
                        title="Cert Manager Resources"
                    >
                        <div className="text-center py-6 text-sm text-slate-500">
                            No Cert Manager resources found in this project.
                        </div>
                    </PanelCard>
                ) : (
                    <>
                        {Object.entries(grouped).map(([key, group]) => (
                            <PanelCard
                                key={key}
                                darkMode={darkMode}
                                icon={Shield}
                                iconColorClass="text-indigo-400"
                                iconBgClass="bg-indigo-500/10"
                                title={group.issuer.name}
                                subtitle={`${group.issuer.kind}${group.issuer.namespace ? ` • ns/${group.issuer.namespace}` : ''} • ${group.certs.length} issued`}
                                bodyClassName="p-0"
                                headerRight={
                                    <div className="flex items-center gap-2.5">
                                        <StatusBadge status={group.issuer.status} />
                                        <button
                                            type="button"
                                            onClick={() => handleDownloadIssuerCert(group.issuer.name, group.issuer.kind, group.issuer.namespace)}
                                            className="dxc-btn-secondary dxc-btn-sm"
                                            title="Download CA Certificate"
                                        >
                                            <Download size={13} />
                                            CA Cert
                                        </button>
                                    </div>
                                }
                            >
                                {group.certs.length === 0 ? (
                                    <p className="p-4 text-sm text-slate-500 italic">
                                        No certificates issued by this issuer.
                                    </p>
                                ) : (
                                    renderCertTable(group.certs, 'view-cert')
                                )}
                            </PanelCard>
                        ))}

                        {orphanCerts.length > 0 && (
                            <PanelCard
                                darkMode={darkMode}
                                icon={Key}
                                iconColorClass="text-amber-400"
                                iconBgClass="bg-amber-500/10"
                                title="Other Certificates"
                                subtitle="External or unmatched issuer certificates"
                                bodyClassName="p-0"
                            >
                                {renderCertTable(orphanCerts, 'view-orphan-cert')}
                            </PanelCard>
                        )}
                    </>
                )}
            </div>
        );
    })() : null;

    const localUsersTabContent = enableDex ? (
        <PanelCard
            darkMode={darkMode}
            icon={Users}
            iconColorClass="text-indigo-400"
            iconBgClass="bg-indigo-500/10"
            title="Local User Management"
            subtitle="Manage project-scoped credentials for OIDC integration"
            headerRight={
                canCreateLocalUser ? (
                    <button
                        type="button"
                        onClick={() => setIsCreateOpen(true)}
                        className="dxc-btn-primary px-4 py-2 gap-2"
                    >
                        <UserPlus size={15} />
                        Add Local User
                    </button>
                ) : null
            }
        >
            {loadingUsers ? (
                <div className="text-center py-8 text-slate-500 text-sm">
                    Loading users...
                </div>
            ) : projectUsers.length === 0 ? (
                <div className="text-center py-8 text-slate-500 text-sm">
                    No local users configured for this project.
                </div>
            ) : (
                <DataTable
                    bordered={false}
                    paginated
                    rows={projectUsers}
                    columns={[
                        { key: 'username', label: 'Username', className: 'font-medium text-slate-900 dark:text-white' },
                        { key: 'email', label: 'Email Address', render: (usr) => usr.email || '—' },
                        {
                            key: 'actions',
                            label: 'Actions',
                            align: 'right',
                            render: (usr) => (
                                <div className="inline-flex items-center gap-1">
                                    {canUpdateLocalUser && (
                                        <button
                                            type="button"
                                            onClick={() => setEditItem(usr)}
                                            className="dxc-btn-icon-sm"
                                            title="Edit user"
                                            aria-label="Edit user"
                                        >
                                            <Edit size={15} />
                                        </button>
                                    )}
                                    {canDeleteLocalUser && (
                                        <button
                                            type="button"
                                            onClick={() => setDeleteItem(usr)}
                                            className="dxc-btn-icon-sm-danger"
                                            title="Delete user"
                                            aria-label="Delete user"
                                        >
                                            <Trash2 size={15} />
                                        </button>
                                    )}
                                </div>
                            ),
                        },
                    ]}
                />
            )}
        </PanelCard>
    ) : null;

    return (
        <div className="space-y-5 animate-in fade-in duration-500">
            <ServiceDetailHeader
                icon={Monitor}
                iconClassName="text-indigo-400"
                title={`${selectedProject.title} Fleet Overview`}
                metaContent={
                    <span className="flex items-center gap-1.5 text-sm text-slate-400">
                        Project ID: <span className="text-slate-500 font-mono font-bold uppercase tracking-tight">{selectedProject.id}</span>
                    </span>
                }
                onRefresh={handleRefresh}
                isRefreshing={isRefreshing}
                onBack={onBack}
                extraActions={
                    (needsProjectSync || isSyncInProgress) ? (
                        <button
                            onClick={handleSyncIntegrations}
                            disabled={isSyncInProgress || !selectedProject.k8s_cluster_id}
                            className="px-4 py-2 text-sm flex items-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold rounded-xl transition-all"
                            id="project-sync-integrations-btn"
                        >
                            <RefreshCw size={16} className={isSyncInProgress ? "animate-spin" : ""} />
                            {isSyncInProgress ? 'Syncing...' : 'Sync Integrations'}
                        </button>
                    ) : null
                }
            />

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
                        className="bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold px-5 py-2.5 rounded-xl text-xs flex items-center gap-2 shrink-0 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                        <RefreshCw size={14} className={isSyncInProgress ? "animate-spin" : ""} />
                        {isSyncInProgress ? 'Syncing...' : 'Sync Integrations'}
                    </button>
                </div>
            )}

            <ServiceViewTabs
                darkMode={darkMode}
                tabs={[
                    {
                        id: 'overview',
                        label: 'Overview',
                        content: overviewTabContent,
                    },
                    {
                        id: 'ingress',
                        label: 'Ingress',
                        content: ingressTabContent,
                    },
                    {
                        id: 'certificates',
                        label: 'Certificates',
                        hidden: !certData,
                        content: certificatesTabContent,
                    },
                    {
                        id: 'users',
                        label: 'Local Users',
                        hidden: !enableDex,
                        content: localUsersTabContent,
                    },
                    {
                        id: 'vpn',
                        label: 'VPN',
                        content: (
                            <ProjectVpnTab
                                projectId={selectedProjectId}
                                projectName={selectedProject?.name}
                                darkMode={darkMode}
                                onSyncIntegrations={handleSyncIntegrations}
                            />
                        ),
                    },
                    {
                        id: 'network-rules',
                        label: 'Network Rules',
                        content: (
                            <ProjectNetworkRulesTab
                                projectId={selectedProjectId}
                                darkMode={darkMode}
                            />
                        ),
                    },
                    {
                        id: 'sync-history',
                        label: 'Sync History',
                        content: (
                            <BackgroundTaskHistoryCard
                                id="project-sync-history-card"
                                taskType="project_sync"
                                resourceType="project"
                                resourceId={selectedProjectId}
                                title="Project Sync History"
                                subtitle="Historical project integration synchronization runs"
                                emptyText="No project sync runs recorded yet."
                                refreshKey={syncState?.updated_at || syncState?.status}
                            />
                        ),
                    },
                    {
                        id: 'configure',
                        label: 'Configuration',
                        hidden: !canUpdateProject,
                        content: (
                            <ConfigurationTab
                                darkMode={darkMode}
                                entityPath="/projects"
                                initialData={selectedProject}
                                onSuccess={async () => {
                                    await fetchProjects?.();
                                    await handleRefresh();
                                }}
                            />
                        ),
                    },
                    {
                        id: 'admin',
                        label: 'Administrative',
                        hidden: !canDeleteProject && !canExecuteProject,
                        content: (
                            <AdministrativeTab
                                darkMode={darkMode}
                                resourceName={selectedProject.name}
                                isActive={Boolean(projectState?.active)}
                                icon={Briefcase}
                                onDecommission={canExecuteProject ? handleDecommissionProject : undefined}
                                decommissionTitle="Decommission Project"
                                decommissionButtonText="Decommission Project"
                                decommissionModalTitle="Confirm Project Decommissioning"
                                decommissionWarningText="Decommissioning this project will permanently remove its ArgoCD application, ArgoCD AppProject, Kubernetes namespace, and all project integrations from the cluster. This action cannot be undone."
                                onDelete={canDeleteProject ? async (confirmName) => {
                                    await deleteProject(selectedProjectId, confirmName);
                                    onBack();
                                } : undefined}
                                deleteTitle="Delete Project"
                                deleteButtonText="Delete Project"
                                deleteModalTitle="Confirm Deletion"
                                deleteWarningText="Permanently delete this project and all associated configurations. The project must be decommissioned before it can be deleted. This action cannot be undone."
                            />
                        ),
                    },
                ]}
            />

            {/* Create Local User Modal */}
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

            {/* Edit Local User Modal */}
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
                                            className="dxc-btn-primary dxc-btn-sm"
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
                                                className={`text-xs font-bold px-2 py-0.5 rounded uppercase tracking-wider ${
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
                                            <span className="text-slate-400 uppercase font-bold text-xs block">CA Common Name</span>
                                            <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                {certDetails.ca.subject?.common_name || certDetails.ca.name || 'N/A'}
                                            </span>
                                        </div>
                                        <div>
                                            <span className="text-slate-400 uppercase font-bold text-xs block">CA Secret</span>
                                            <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                {certDetails.ca.name || 'N/A'}
                                            </span>
                                        </div>
                                        {certDetails.ca.not_before && (
                                            <div>
                                                <span className="text-slate-400 uppercase font-bold text-xs block">CA Validity Window</span>
                                                <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono">
                                                    {new Date(certDetails.ca.not_before).toLocaleDateString()} — {new Date(certDetails.ca.not_after).toLocaleDateString()}
                                                </span>
                                            </div>
                                        )}
                                        {certDetails.ca.serial_number && (
                                            <div>
                                                <span className="text-slate-400 uppercase font-bold text-xs block">CA Serial Number</span>
                                                <span className="font-semibold text-slate-700 dark:text-slate-200 font-mono truncate block" title={certDetails.ca.serial_number}>
                                                    {certDetails.ca.serial_number}
                                                </span>
                                            </div>
                                        )}
                                        {certDetails.ca.subject_key_identifier && (
                                            <div className="sm:col-span-2">
                                                <span className="text-slate-400 uppercase font-bold text-xs block">Subject Key Identifier (SKI)</span>
                                                <span className="font-mono text-xs text-slate-600 dark:text-slate-300 break-all block">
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
                                            className="dxc-btn-secondary dxc-btn-sm"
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
                                            className="w-full text-xs font-mono p-3 rounded-xl bg-slate-900 text-slate-200 border border-slate-800 focus:outline-none resize-none"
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
                                    <span className="text-xs font-medium text-indigo-500 flex items-center gap-1">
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
                                    className="dxc-btn-secondary dxc-btn-sm"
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

