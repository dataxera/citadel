import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useOutletContext } from 'react-router-dom';
import {
    Activity, Monitor, Server, RefreshCw, CheckCircle2, AlertCircle, AlertTriangle, Loader2, Clock, Copy, Check,
    Network, SlidersHorizontal, Cpu, Layers, Table2, GitBranch, ExternalLink, Eye, EyeOff, HardDrive, ChevronDown,
    ShieldCheck, Database, BarChart3, Workflow, GitCompare, MoreVertical, Trash2, Maximize2,
    ChevronLeft, ChevronRight
} from 'lucide-react';
import { useNotification } from '../../providers/NotificationProvider';
import Modal from '../../components/Modal';
import ResourceConfirmModal from '../../components/ResourceConfirmModal';
import DriftDetailsModal from '../../components/DriftDetailsModal';
import { cn } from '../../utils/cn';
import { useVisibilityPolling } from '../../hooks/useStatePolling';
import { useResourcePermissions } from '../../hooks/usePermissions';
import NodeConfigModal from './NodeConfigModal';
import RackTopologyModal from './RackTopologyModal';
import TopologyPresetsModal from './TopologyPresetsModal';
import ResizeVolumeModal from './ResizeVolumeModal';
import NodeHierarchyView from './NodeHierarchyView';
import { getActiveCoreIntegrations, clusterNeedsIntegrationSync } from './coreIntegrations';
import StatusBadge from '../../components/StatusBadge';
import ServiceDetailHeader from '../../components/service_tabs/ServiceDetailHeader';
import ServiceViewTabs from '../../components/service_tabs/ServiceViewTabs';
import ConfigurationTab from '../../components/service_tabs/ConfigurationTab';
import AdministrativeTab from '../../components/service_tabs/AdministrativeTab';
import PanelCard from '../../components/PanelCard';
import MultiStepTaskWidget from '../../components/MultiStepTaskWidget';
import BackgroundTaskHistoryCard from '../../components/BackgroundTaskHistoryCard';

const IntegrationStatusBadge = ({ status }) => <StatusBadge status={status} />;

const INTEGRATION_ICONS = {
    argocd: GitBranch,
    'cert-manager': ShieldCheck,
    cnpg: Database,
    'envoy-gateway': Network,
    'kafka-operator': Activity,
    'nifikop-operator': Workflow,
    'doris-operator': Layers,
    'fdb-operator': Database,
    'kube-prometheus-stack': BarChart3,
};

const formatNodeAge = (creationTimestamp) => {
    if (!creationTimestamp) return '—';
    const createdMs = new Date(creationTimestamp).getTime();
    if (Number.isNaN(createdMs)) return '—';
    const diffSec = Math.max(0, Math.floor((Date.now() - createdMs) / 1000));
    if (diffSec < 60) return `${diffSec}s`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 48) return `${diffHr}h`;
    return `${Math.floor(diffHr / 24)}d`;
};

const NodeResourceCell = ({ requested, total, unit, barClass }) => {
    const hasMetrics = typeof total === 'number' && total > 0;
    if (!hasMetrics) {
        return <span className="text-xs text-slate-400">—</span>;
    }
    const reqVal = typeof requested === 'number' ? requested : 0;
    const pct = Math.min(100, Math.round((reqVal / total) * 100));
    return (
        <div className="min-w-[140px] space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {reqVal.toFixed(2)} / {total.toFixed(1)} {unit}
                </span>
                <span className="text-[11px] font-bold text-slate-400 tabular-nums">{pct}%</span>
            </div>
            <div className="h-1.5 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                <div
                    className={cn('h-full transition-all duration-500', barClass)}
                    style={{ width: `${pct}%` }}
                />
            </div>
        </div>
    );
};

const PvStatusBadge = ({ status }) => {
    const normalized = (status || 'unknown').toLowerCase();
    const styles = {
        bound: 'dxc-badge-success',
        available: 'dxc-badge-neutral',
        released: 'dxc-badge-warning',
        pending: 'dxc-badge-warning',
        failed: 'dxc-badge-danger',
        lost: 'dxc-badge-danger',
    };
    return (
        <span className={cn(styles[normalized] || 'dxc-badge-neutral')}>
            {(status || 'Unknown').toUpperCase()}
        </span>
    );
};

const ReclaimPolicyBadge = ({ policy }) => {
    if (!policy) {
        return <span className="text-xs text-slate-400">—</span>;
    }
    if (policy === 'Retain') {
        return (
            <span
                title="Retain policy: deleting this resource keeps underlying storage data on the backend."
                className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30"
            >
                Retain
            </span>
        );
    }
    return (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400">
            {policy}
        </span>
    );
};

const PvUtilizationCell = ({ pv }) => {
    const cap = typeof pv.capacity_gib === 'number' ? pv.capacity_gib : 0;
    const hasTelemetry = typeof pv.used_gib === 'number';
    if (!hasTelemetry) {
        return (
            <div className="min-w-[160px] space-y-0.5">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {cap > 0 ? `${cap.toFixed(1)} GiB` : '—'}
                </span>
                <p className="text-[11px] text-slate-400">No usage telemetry</p>
            </div>
        );
    }
    const pct = typeof pv.utilization_pct === 'number'
        ? Math.min(100, Math.round(pv.utilization_pct))
        : (cap > 0 ? Math.min(100, Math.round((pv.used_gib / cap) * 100)) : 0);
    const barClass = pct >= 90 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500';
    return (
        <div className="min-w-[160px] space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                    {pv.used_gib.toFixed(2)} / {cap.toFixed(1)} GiB
                </span>
                <span className="text-[11px] font-bold text-slate-400 tabular-nums">{pct}%</span>
            </div>
            <div className="h-1.5 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                <div
                    className={cn('h-full transition-all duration-500', barClass)}
                    style={{ width: `${pct}%` }}
                />
            </div>
        </div>
    );
};

const ServiceView = ({
    selectedClusterId,
    selectedCluster,
    onBack,
    clustersHook
}) => {
    const { darkMode = true } = useOutletContext() || {};
    const {
        getClusterState, refreshClusterState, updateNodeLabels, getClusterTopology, updateClusterTopology,
        fetchClusters, deleteCluster, deleteClusterVolume, resizeClusterVolume, deleteClusterPvc, resizeClusterPvc
    } = clustersHook;
    const { canUpdate, canDelete, canExecute } = useResourcePermissions('/k8s_clusters', {
        resourceId: selectedClusterId,
    });
    const canConfigureNodes = canUpdate || canExecute;
    const [clusterState, setClusterState] = useState(null);
    const [driftModalState, setDriftModalState] = useState(null);
    const [isRefreshing, setIsRefreshing] = useState(false);
    const [installingActions, setInstallingActions] = useState({});
    const [selectedSyncTaskRef, setSelectedSyncTaskRef] = useState(null);
    const [copiedLogs, setCopiedLogs] = useState(false);
    const logContainerRef = useRef(null);
    const shouldAutoScrollRef = useRef(true);
    const [showArgoPassword, setShowArgoPassword] = useState(false);
    const [copiedArgoField, setCopiedArgoField] = useState(null);
    const [selectedNodeForConfig, setSelectedNodeForConfig] = useState(null);
    const [isRackTopologyOpen, setIsRackTopologyOpen] = useState(false);
    const [isTopologyPresetsOpen, setIsTopologyPresetsOpen] = useState(false);
    const [topologyData, setTopologyData] = useState(null);
    const [nodeTopologyTab, setNodeTopologyTab] = useState('table');
    const [nodePageSize, setNodePageSize] = useState(10);
    const [nodePage, setNodePage] = useState(1);
    const [storageSubTab, setStorageSubTab] = useState('pvcs');
    const [storagePageSize, setStoragePageSize] = useState(10);
    const [pvPage, setPvPage] = useState(1);
    const [pvcPage, setPvcPage] = useState(1);
    const [openStorageMenu, setOpenStorageMenu] = useState(null);
    const [volumeToDelete, setVolumeToDelete] = useState(null);
    const [volumeToResize, setVolumeToResize] = useState(null);
    const { showSuccess, showError } = useNotification();

    useEffect(() => {
        if (!openStorageMenu) return undefined;
        const closeMenu = () => setOpenStorageMenu(null);
        const handleKeyDown = (e) => {
            if (e.key === 'Escape') closeMenu();
        };
        document.addEventListener('click', closeMenu);
        document.addEventListener('keydown', handleKeyDown);
        window.addEventListener('scroll', closeMenu, true);
        return () => {
            document.removeEventListener('click', closeMenu);
            document.removeEventListener('keydown', handleKeyDown);
            window.removeEventListener('scroll', closeMenu, true);
        };
    }, [openStorageMenu]);

    const handleToggleStorageMenu = (event, itemKey, item, itemType) => {
        event.stopPropagation();
        if (openStorageMenu?.key === itemKey) {
            setOpenStorageMenu(null);
            return;
        }
        const rect = event.currentTarget.getBoundingClientRect();
        setOpenStorageMenu({
            key: itemKey,
            type: itemType,
            item,
            top: rect.bottom + 6,
            right: Math.max(8, window.innerWidth - rect.right),
        });
    };

    const refreshAfterStorageChange = async () => {
        if (refreshClusterState) {
            try {
                const updated = await refreshClusterState(selectedClusterId);
                if (updated && 'k8s_version' in updated) {
                    setClusterState(updated);
                } else {
                    pollClusterState();
                }
                return;
            } catch (e) {
                console.error(e);
            }
        }
        pollClusterState();
    };

    const handleConfirmDeleteStorage = async () => {
        if (!volumeToDelete) return;
        if (volumeToDelete.type === 'pvc') {
            await deleteClusterPvc(selectedClusterId, volumeToDelete.namespace, volumeToDelete.name);
            showSuccess(`Deleted PVC ${volumeToDelete.namespace}/${volumeToDelete.name}`);
        } else {
            await deleteClusterVolume(selectedClusterId, volumeToDelete.name);
            showSuccess(`Deleted PersistentVolume ${volumeToDelete.name}`);
        }
        await refreshAfterStorageChange();
    };

    const handleSubmitResizeStorage = async (newSizeGib) => {
        if (!volumeToResize) return;
        if (volumeToResize.type === 'pvc') {
            await resizeClusterPvc(
                selectedClusterId,
                volumeToResize.namespace,
                volumeToResize.name,
                { new_size_gib: newSizeGib }
            );
            showSuccess(`Requested resize of PVC ${volumeToResize.namespace}/${volumeToResize.name} to ${newSizeGib} GiB`);
        } else {
            await resizeClusterVolume(
                selectedClusterId,
                volumeToResize.name,
                { new_size_gib: newSizeGib }
            );
            showSuccess(`Requested resize of volume ${volumeToResize.name} to ${newSizeGib} GiB`);
        }
        await refreshAfterStorageChange();
    };


    const syncState = clusterState?.sync_state;
    const syncTasksMap = syncState?.tasks || {};
    const selectedSyncTask = selectedSyncTaskRef
        ? {
              key: selectedSyncTaskRef.key,
              name: selectedSyncTaskRef.name,
              ...(syncTasksMap[selectedSyncTaskRef.key] || {}),
          }
        : null;

    useEffect(() => {
        if (selectedSyncTask?.logs && shouldAutoScrollRef.current && logContainerRef.current) {
            logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
        }
    }, [selectedSyncTask?.logs]);

    const pollClusterState = useCallback(() => {
        if (!selectedClusterId || !getClusterState) return;
        getClusterState(selectedClusterId)
            .then((state) => {
                setClusterState(state);
            })
            .catch(console.error);
    }, [selectedClusterId, getClusterState]);

    useEffect(() => {
        if (!selectedClusterId) {
            Promise.resolve().then(() => {
                setClusterState(null);
            });
        }
    }, [selectedClusterId]);

    useVisibilityPolling(pollClusterState, Boolean(selectedClusterId && getClusterState));

    const handleRefresh = async () => {
        if (!refreshClusterState) return;
        setIsRefreshing(true);
        try {
            const newState = await refreshClusterState(selectedClusterId);
            if (newState && typeof newState === 'object' && 'status' in newState && !('k8s_version' in newState) && Object.keys(newState).length === 1) {
                // Defensive guard: never overwrite state with bare action ack
                const fetched = getClusterState ? await getClusterState(selectedClusterId) : null;
                if (fetched) setClusterState(fetched);
            } else if (newState) {
                setClusterState(newState);
            }
            showSuccess("Cluster state refreshed");
        } catch (e) {
            console.error(e);
            showError("Failed to refresh cluster state");
        } finally {
            setIsRefreshing(false);
        }
    };

    const handleInstallAction = async (actionId) => {
        setInstallingActions(prev => ({ ...prev, [actionId]: true }));
        try {
            await clustersHook.executeAction(selectedClusterId, actionId);
            showSuccess("Core integrations synchronization triggered");
            pollClusterState();
        } catch (e) {
            console.error(e);
            const detail = e?.response?.data?.detail;
            showError(detail || "Failed to trigger core integrations sync");
        } finally {
            setInstallingActions(prev => ({ ...prev, [actionId]: false }));
        }
    };

    const loadTopology = useCallback(async () => {
        if (!selectedClusterId || !getClusterTopology) return;
        try {
            const data = await getClusterTopology(selectedClusterId);
            setTopologyData(data);
        } catch (e) {
            console.error("Failed to load cluster topology", e);
        }
    }, [selectedClusterId, getClusterTopology]);

    useEffect(() => {
        loadTopology();
    }, [loadTopology]);

    const handleOpenRackTopology = async () => {
        await loadTopology();
        setIsRackTopologyOpen(true);
    };

    const handleOpenTopologyPresets = async () => {
        await loadTopology();
        setIsTopologyPresetsOpen(true);
    };

    const handleSaveNodeConfig = async (nodeName, payload) => {
        try {
            await updateNodeLabels(selectedClusterId, nodeName, payload);
            showSuccess(`Updated configuration for node ${nodeName}`);
            pollClusterState();
            loadTopology();
        } catch (e) {
            const detail = e?.response?.data?.detail || "Failed to update node configuration";
            showError(detail);
            throw e;
        }
    };

    const handleSaveRackTopology = async (payload) => {
        try {
            const updated = await updateClusterTopology(selectedClusterId, payload);
            setTopologyData(updated);
            showSuccess("Rack hierarchy topology updated");
            pollClusterState();
        } catch (e) {
            const detail = e?.response?.data?.detail || "Failed to update rack topology";
            showError(detail);
            throw e;
        }
    };

    const handleCopyArgoValue = (field, value) => {
        if (!value) return;
        navigator.clipboard?.writeText(value);
        setCopiedArgoField(field);
        setTimeout(() => setCopiedArgoField(null), 2000);
    };

    if (!clusterState) {
        return (
            <div className="space-y-8 animate-in fade-in duration-500">
                <ServiceDetailHeader
                    icon={Monitor}
                    iconClassName="text-slate-400"
                    title="Loading Cluster State..."
                    onBack={onBack}
                />
            </div>
        );
    }

    const isSyncInProgress = Boolean(
        installingActions['sync_core_integrations'] ||
        syncState?.status === 'in_progress'
    );
    const needsIntegrationSync = !isSyncInProgress && clusterNeedsIntegrationSync(clusterState);

    const nodeRows = Array.isArray(clusterState.nodes_details) && clusterState.nodes_details.length > 0
        ? clusterState.nodes_details
        : Object.entries(clusterState.nodes_status || {}).map(([hostname, status]) => ({
            hostname,
            status,
        }));

    const totalNodePages = Math.max(1, Math.ceil(nodeRows.length / nodePageSize));
    const currentNodePage = Math.min(nodePage, totalNodePages);
    const nodeStartIndex = (currentNodePage - 1) * nodePageSize;
    const pagedNodeRows = nodeRows.slice(nodeStartIndex, nodeStartIndex + nodePageSize);

    const pvRows = Array.isArray(clusterState.pvs_details) ? clusterState.pvs_details : [];
    const pvcRows = Array.isArray(clusterState.pvcs_details) ? clusterState.pvcs_details : [];
    const totalPvPages = Math.max(1, Math.ceil(pvRows.length / storagePageSize));
    const currentPvPage = Math.min(pvPage, totalPvPages);
    const pvStartIndex = (currentPvPage - 1) * storagePageSize;
    const pagedPvRows = pvRows.slice(pvStartIndex, pvStartIndex + storagePageSize);

    const totalPvcPages = Math.max(1, Math.ceil(pvcRows.length / storagePageSize));
    const currentPvcPage = Math.min(pvcPage, totalPvcPages);
    const pvcStartIndex = (currentPvcPage - 1) * storagePageSize;
    const pagedPvcRows = pvcRows.slice(pvcStartIndex, pvcStartIndex + storagePageSize);

    const renderTablePagination = ({
        idPrefix,
        pageSize,
        onPageSizeChange,
        totalCount,
        currentPage,
        totalPages,
        startIndex,
        onPageChange,
    }) => {
        if (totalCount === 0) return null;
        const endIndex = Math.min(startIndex + pageSize, totalCount);
        return (
            <div
                id={`${idPrefix}-pagination-bar`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-t border-slate-200 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400"
            >
                <div className="flex items-center gap-3">
                    <span>
                        Showing <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">{startIndex + 1}</span>
                        –
                        <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">{endIndex}</span>
                        {' '}of{' '}
                        <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">{totalCount}</span>
                    </span>
                    <label htmlFor={`${idPrefix}-page-size-select`} className="inline-flex items-center gap-1.5">
                        <span>Rows per page:</span>
                        <select
                            id={`${idPrefix}-page-size-select`}
                            value={pageSize}
                            onChange={(e) => onPageSizeChange(Number(e.target.value))}
                            className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                        >
                            <option value={10}>10</option>
                            <option value={20}>20</option>
                            <option value={50}>50</option>
                            <option value={100}>100</option>
                        </select>
                    </label>
                </div>
                <div className="flex items-center gap-2">
                    <button
                        id={`${idPrefix}-page-prev-btn`}
                        type="button"
                        disabled={currentPage <= 1}
                        onClick={() => onPageChange(Math.max(1, currentPage - 1))}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                    >
                        <ChevronLeft size={14} />
                        Prev
                    </button>
                    <span className="tabular-nums font-medium">
                        Page {currentPage} / {totalPages}
                    </span>
                    <button
                        id={`${idPrefix}-page-next-btn`}
                        type="button"
                        disabled={currentPage >= totalPages}
                        onClick={() => onPageChange(Math.min(totalPages, currentPage + 1))}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                    >
                        Next
                        <ChevronRight size={14} />
                    </button>
                </div>
            </div>
        );
    };

    const renderStoragePagination = (totalCount, currentPage, totalPages, startIndex, onPageChange) =>
        renderTablePagination({
            idPrefix: 'storage',
            pageSize: storagePageSize,
            onPageSizeChange: (nextSize) => {
                setStoragePageSize(nextSize);
                setPvPage(1);
                setPvcPage(1);
                setOpenStorageMenu(null);
            },
            totalCount,
            currentPage,
            totalPages,
            startIndex,
            onPageChange: (nextPage) => {
                setOpenStorageMenu(null);
                onPageChange(nextPage);
            },
        });
    const totalCapacityGib = pvRows.reduce(
        (sum, pv) => sum + (typeof pv.capacity_gib === 'number' ? pv.capacity_gib : 0),
        0
    );
    const pvsWithUsage = pvRows.filter((pv) => typeof pv.used_gib === 'number');
    const totalUsedGib = pvsWithUsage.reduce((sum, pv) => sum + pv.used_gib, 0);
    const totalPvcCapacityGib = pvcRows.reduce(
        (sum, pvc) => sum + (typeof pvc.capacity_gib === 'number' ? pvc.capacity_gib : 0),
        0
    );

    return (
        <div className="space-y-5 animate-in fade-in duration-500">
            <ServiceDetailHeader
                icon={Monitor}
                iconClassName="text-indigo-400"
                title={`${selectedCluster.title} Health`}
                status={clusterState.status}
                metaContent={
                    <span className="flex flex-wrap items-center gap-2 text-xs sm:text-sm text-slate-400">
                        <span>
                            Cluster ID: <span className="text-slate-500 dark:text-slate-300 font-mono font-semibold">{selectedCluster.id}</span>
                        </span>
                        <span aria-hidden="true">&bull;</span>
                        <span
                            id="cluster-environment-badge"
                            className={cn(
                                "text-xs font-semibold px-2 py-0.5 rounded-md",
                                selectedCluster.environment === 'disaster_recovery'
                                    ? "bg-amber-500/15 text-amber-400 border border-amber-500/30"
                                    : selectedCluster.environment === 'development'
                                        ? "bg-blue-500/15 text-blue-400 border border-blue-500/30"
                                        : selectedCluster.environment === 'testing'
                                            ? "bg-purple-500/15 text-purple-400 border border-purple-500/30"
                                            : "bg-emerald-500/15 text-emerald-400 border border-emerald-500/30"
                            )}
                        >
                            {selectedCluster.environment === 'disaster_recovery'
                                ? 'Disaster Recovery'
                                : selectedCluster.environment === 'development'
                                    ? 'Development'
                                    : selectedCluster.environment === 'testing'
                                        ? 'Testing'
                                        : 'Production'}
                        </span>
                        {clusterState.k8s_version && (
                            <>
                                <span aria-hidden="true">&bull;</span>
                                <span className="font-mono text-xs px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                                    K8s {clusterState.k8s_version}
                                </span>
                            </>
                        )}
                    </span>
                }
                onRefresh={handleRefresh}
                isRefreshing={isRefreshing}
                onBack={onBack}
                extraActions={
                    (needsIntegrationSync || isSyncInProgress) ? (
                        <button
                            id="sync-core-integrations-btn"
                            onClick={() => handleInstallAction('sync_core_integrations')}
                            disabled={isSyncInProgress}
                            className="px-4 py-2 text-sm flex items-center gap-2 disabled:opacity-60 bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold rounded-xl transition-all"
                        >
                            <RefreshCw size={16} className={isSyncInProgress ? "animate-spin" : ""} />
                            {isSyncInProgress ? 'Syncing...' : 'Sync Integrations'}
                        </button>
                    ) : null
                }
            />

            {clusterState.stack_k8s_compatible === false && (
                <div
                    id="cluster-stack-k8s-incompatible-notice"
                    role="alert"
                    className="flex items-start sm:items-center gap-4 p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200"
                >
                    <div className="p-2 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                        <AlertTriangle size={20} />
                    </div>
                    <div className="text-sm">
                        <p className="font-bold">Incompatible Stack Kubernetes Version</p>
                        <p className="opacity-90">
                            {clusterState.stack_k8s_compatibility_message ||
                                `Cluster Kubernetes ${clusterState.k8s_version} is not in the assigned stack's supported versions (${(clusterState.stack_supported_k8s_versions || []).join(', ')}).`}
                        </p>
                    </div>
                </div>
            )}

            {selectedCluster.environment === 'disaster_recovery' && (
                <div
                    id="cluster-dr-ingress-notice"
                    role="status"
                    className="flex items-start sm:items-center gap-4 p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200"
                >
                    <div className="p-2 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                        <Shield size={20} />
                    </div>
                    <div className="text-sm">
                        <span className="font-bold">Disaster Recovery Cluster:</span>{' '}
                        Service ingress (HTTPRoute) and LoadBalancer Services are disabled on this cluster until failover.
                    </div>
                </div>
            )}

            {needsIntegrationSync && (
                <div
                    id="cluster-integration-sync-alert"
                    className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200 animate-in fade-in duration-300"
                >
                    <div className="flex items-start sm:items-center gap-4">
                        <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                            <AlertTriangle size={22} />
                        </div>
                        <div>
                            <h4 className="text-sm font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                                Core Integrations Require Sync
                            </h4>
                            <p className="text-sm text-amber-700 dark:text-amber-200/80 mt-0.5">
                                One or more core integrations need to be installed or updated on this cluster.
                            </p>
                        </div>
                    </div>
                    <button
                        id="alert-sync-core-integrations-btn"
                        onClick={() => handleInstallAction('sync_core_integrations')}
                        disabled={isSyncInProgress}
                        className="bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold px-5 py-2.5 rounded-xl text-xs flex items-center gap-2 shrink-0 transition-all disabled:opacity-60"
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
                        content: (
                            <div className="space-y-4">
                                {clusterState.message && clusterState.status === 'error' && (
                                    <div className="p-4 bg-red-500/10 border border-red-500/20 text-red-500 rounded-xl text-sm font-mono whitespace-pre-wrap">
                                        {clusterState.message}
                                    </div>
                                )}

                                {/* Resource Utilization */}
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div className="dxc-card p-4 space-y-2.5">
                                        <div className="flex justify-between items-center gap-2">
                                            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">CPU Requests / Capacity</span>
                                            <span className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                                                {(clusterState.cpu_allocated || 0).toFixed(2)} / {(clusterState.cpu_total || 0).toFixed(1)} Cores
                                            </span>
                                        </div>
                                        <div className="h-2 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                                            <div
                                                className="h-full bg-blue-500 transition-all duration-1000"
                                                style={{
                                                    width: `${clusterState.cpu_total > 0 ? Math.min(100, Math.round(((clusterState.cpu_allocated || 0) / clusterState.cpu_total) * 100)) : 0}%`
                                                }}
                                            />
                                        </div>
                                    </div>
                                    <div className="dxc-card p-4 space-y-2.5">
                                        <div className="flex justify-between items-center gap-2">
                                            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">RAM Requests / Capacity</span>
                                            <span className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                                                {(clusterState.ram_allocated || 0).toFixed(2)} / {(clusterState.ram_total || 0).toFixed(1)} GiB
                                            </span>
                                        </div>
                                        <div className="h-2 w-full bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                                            <div
                                                className="h-full bg-purple-500 transition-all duration-1000"
                                                style={{
                                                    width: `${clusterState.ram_total > 0 ? Math.min(100, Math.round(((clusterState.ram_allocated || 0) / clusterState.ram_total) * 100)) : 0}%`
                                                }}
                                            />
                                        </div>
                                    </div>
                                </div>

                                {/* Core Integrations */}
                                {(() => {
                                    const hasSyncState = Boolean(
                                        syncState &&
                                        syncState.total > 0
                                    );
                                    const syncStatus = syncState?.status;
                                    const syncTasks = syncState?.tasks || {};
                                    const activeCoreIntegrations = getActiveCoreIntegrations(clusterState);
                                    const completedCount = syncState?.completed || 0;
                                    const totalCount = syncState?.total || activeCoreIntegrations.length;
                                    const runningTasks = Object.values(syncTasks).filter(t => t.status === 'running');
                                    const syncTitle =
                                        syncStatus === 'in_progress'
                                            ? runningTasks.length > 0
                                                ? `Syncing: ${runningTasks.map(t => t.label).join(', ')}`
                                                : 'Preparing core integration tasks...'
                                            : syncStatus === 'completed'
                                                ? 'All core integrations synced'
                                                : 'Core integrations sync completed with errors';
                                    const syncSteps = activeCoreIntegrations.reduce((acc, { key, name }) => {
                                        const task = syncTasks[key];
                                        if (!task) return acc;
                                        acc.push({
                                            key,
                                            id: `sync-task-chip-${key}`,
                                            label: name,
                                            status: task.status,
                                            title: 'Click to view task details & live logs',
                                            onClick: () => {
                                                shouldAutoScrollRef.current = true;
                                                setSelectedSyncTaskRef({ key, name });
                                            },
                                        });
                                        return acc;
                                    }, []);

                                    return (
                                        <PanelCard
                                            darkMode={darkMode}
                                            icon={Activity}
                                            iconColorClass="text-blue-400"
                                            iconBgClass="bg-blue-500/10"
                                            title="Core Integrations"
                                            subtitle="Cluster-wide operators and platform dependencies"
                                        >
                                            <div id="core-integrations-widget" className="space-y-4">

                            {/* Persistent Sync Progress Bar (Collapsible Accordion) */}
                            {hasSyncState && (
                                <MultiStepTaskWidget
                                    id="core-integrations-sync-progress"
                                    toggleId="core-integrations-sync-accordion-toggle"
                                    status={syncState.status}
                                    title={syncTitle}
                                    completedCount={completedCount}
                                    totalCount={totalCount}
                                    steps={syncSteps}
                                    onResume={() => handleInstallAction('resume_sync_core_integrations')}
                                    resuming={Boolean(installingActions['resume_sync_core_integrations'])}
                                    resumeId="resume-sync-core-integrations-btn"
                                />
                            )}

                            <BackgroundTaskHistoryCard
                                id="k8s-cluster-sync-history-card"
                                taskType="k8s_cluster_sync"
                                resourceType="k8s_cluster"
                                resourceId={selectedClusterId}
                                title="Cluster Sync History"
                                subtitle="Historical core integration synchronization runs"
                                emptyText="No cluster sync runs recorded yet."
                                refreshKey={syncState?.updated_at || syncState?.status}
                            />

                            {/* Integration Cards Grid */}
                            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
                                {activeCoreIntegrations.map((item) => {
                                    const info = clusterState.integrations_status?.[item.key];
                                    const isInstalled = Boolean(clusterState[item.installedField]);
                                    const status = info?.status || (isInstalled ? 'online' : 'offline');
                                    const version = info?.version || clusterState[item.versionField];
                                    const message = info?.message || (isInstalled ? 'Installed' : 'Not installed');
                                    const taskStatus = syncTasks[item.key]?.status;
                                    const isActiveIcon = status === 'online' || status === 'pending' || taskStatus === 'running';

                                    const isArgoCard = item.key === 'argocd';
                                    const IntegrationIcon = INTEGRATION_ICONS[item.key] || Activity;
                                    const argoUrl = info?.url;
                                    const argoLogin = info?.username || (isInstalled ? 'admin' : null);
                                    const argoPassword = info?.initial_admin_password;

                                    return (
                                        <div
                                            key={item.key}
                                            id={`core-integration-${item.key}`}
                                            className={cn(
                                                "flex flex-col justify-between gap-2.5 p-3.5 bg-slate-50/80 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700/80 min-w-0",
                                                isArgoCard && "col-span-full"
                                            )}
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
                                                            <IntegrationIcon size={16} />
                                                        )}
                                                    </div>
                                                    <div className="min-w-0">
                                                        <p className="text-sm font-semibold text-slate-700 dark:text-white truncate">{item.name}</p>
                                                        {(version || (isArgoCard && message)) && (
                                                            <p className="text-xs font-mono text-slate-400 truncate">
                                                                {[version, isArgoCard ? message : null].filter(Boolean).join(' • ')}
                                                            </p>
                                                        )}
                                                    </div>
                                                </div>
                                                <IntegrationStatusBadge status={status} />
                                            </div>
                                            {!isArgoCard && (
                                                <div className="flex items-center justify-between gap-2">
                                                    <p className="text-xs text-slate-500 dark:text-slate-400 truncate" title={message}>
                                                        {message}
                                                    </p>
                                                    {Array.isArray(info?.drift_details) && info.drift_details.length > 0 && (
                                                        <button
                                                            id={`core-integration-${item.key}-drift-btn`}
                                                            type="button"
                                                            onClick={() => setDriftModalState({
                                                                title: `Configuration Drift Audit — ${item.name}`,
                                                                driftDetails: info.drift_details,
                                                            })}
                                                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-600 dark:text-amber-400 hover:underline shrink-0"
                                                        >
                                                            <GitCompare size={12} />
                                                            <span>View Changes</span>
                                                        </button>
                                                    )}
                                                </div>
                                            )}

                                            {isArgoCard && isInstalled && Array.isArray(info?.drift_details) && info.drift_details.length > 0 && (
                                                <div className="flex justify-end">
                                                    <button
                                                        id="core-integration-argocd-drift-btn"
                                                        type="button"
                                                        onClick={() => setDriftModalState({
                                                            title: 'Configuration Drift Audit — ArgoCD',
                                                            driftDetails: info.drift_details,
                                                        })}
                                                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-600 dark:text-amber-400 hover:underline"
                                                    >
                                                        <GitCompare size={12} />
                                                        <span>View Changes</span>
                                                    </button>
                                                </div>
                                            )}

                                            {isArgoCard && isInstalled && (
                                                <div
                                                    id="argocd-access-details"
                                                    className="grid grid-cols-1 md:grid-cols-[1.4fr_0.8fr_1fr] gap-2.5 pt-2.5 border-t border-slate-200/70 dark:border-slate-700/70"
                                                >
                                                    <div className="px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900/60 border border-slate-200/70 dark:border-slate-700/60 space-y-0.5">
                                                        <p className="text-xs font-semibold text-slate-400">
                                                            LoadBalancer URL
                                                        </p>
                                                        <div className="flex items-center justify-between gap-2 min-w-0">
                                                            {argoUrl ? (
                                                                <a
                                                                    id="argocd-lb-url"
                                                                    href={argoUrl}
                                                                    target="_blank"
                                                                    rel="noopener noreferrer"
                                                                    className="text-xs font-mono font-semibold text-indigo-600 dark:text-indigo-400 hover:underline flex items-center gap-1.5 truncate"
                                                                    title={argoUrl}
                                                                >
                                                                    <span className="truncate">{argoUrl}</span>
                                                                    <ExternalLink size={12} className="shrink-0" />
                                                                </a>
                                                            ) : (
                                                                <span id="argocd-lb-url" className="text-xs font-mono text-slate-400">
                                                                    Pending LoadBalancer IP...
                                                                </span>
                                                            )}
                                                            {argoUrl && (
                                                                <button
                                                                    id="argocd-copy-url-btn"
                                                                    type="button"
                                                                    onClick={() => handleCopyArgoValue('url', argoUrl)}
                                                                    className="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors shrink-0"
                                                                    title="Copy URL"
                                                                >
                                                                    {copiedArgoField === 'url' ? (
                                                                        <Check size={13} className="text-green-500" />
                                                                    ) : (
                                                                        <Copy size={13} />
                                                                    )}
                                                                </button>
                                                            )}
                                                        </div>
                                                    </div>

                                                    <div className="px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900/60 border border-slate-200/70 dark:border-slate-700/60 space-y-0.5">
                                                        <p className="text-xs font-semibold text-slate-400">
                                                            Login
                                                        </p>
                                                        <div className="flex items-center justify-between gap-2 min-w-0">
                                                            <span
                                                                id="argocd-login"
                                                                className="text-xs font-mono font-semibold text-slate-700 dark:text-slate-200 truncate"
                                                            >
                                                                {argoLogin || '—'}
                                                            </span>
                                                            {argoLogin && (
                                                                <button
                                                                    id="argocd-copy-login-btn"
                                                                    type="button"
                                                                    onClick={() => handleCopyArgoValue('username', argoLogin)}
                                                                    className="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors shrink-0"
                                                                    title="Copy Login"
                                                                >
                                                                    {copiedArgoField === 'username' ? (
                                                                        <Check size={13} className="text-green-500" />
                                                                    ) : (
                                                                        <Copy size={13} />
                                                                    )}
                                                                </button>
                                                            )}
                                                        </div>
                                                    </div>

                                                    <div className="px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900/60 border border-slate-200/70 dark:border-slate-700/60 space-y-0.5">
                                                        <p className="text-xs font-semibold text-slate-400">
                                                            Initial Admin Password
                                                        </p>
                                                        <div className="flex items-center justify-between gap-2 min-w-0">
                                                            <span
                                                                id="argocd-initial-password"
                                                                className="text-xs font-mono font-semibold text-slate-700 dark:text-slate-200 truncate"
                                                            >
                                                                {argoPassword
                                                                    ? (showArgoPassword ? argoPassword : '••••••••••••')
                                                                    : 'Unavailable'}
                                                            </span>
                                                            {argoPassword && (
                                                                <div className="flex items-center gap-1 shrink-0">
                                                                    <button
                                                                        id="argocd-toggle-password-btn"
                                                                        type="button"
                                                                        onClick={() => setShowArgoPassword((prev) => !prev)}
                                                                        className="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
                                                                        title={showArgoPassword ? 'Hide Password' : 'Show Password'}
                                                                    >
                                                                        {showArgoPassword ? <EyeOff size={13} /> : <Eye size={13} />}
                                                                    </button>
                                                                    <button
                                                                        id="argocd-copy-password-btn"
                                                                        type="button"
                                                                        onClick={() => handleCopyArgoValue('password', argoPassword)}
                                                                        className="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
                                                                        title="Copy Password"
                                                                    >
                                                                        {copiedArgoField === 'password' ? (
                                                                            <Check size={13} className="text-green-500" />
                                                                        ) : (
                                                                            <Copy size={13} />
                                                                        )}
                                                                    </button>
                                                                </div>
                                                            )}
                                                        </div>
                                                    </div>
                                                </div>
                                            )}
                                        </div>
                                    );
                                })}
                                                </div>
                                                <DriftDetailsModal
                                                    isOpen={Boolean(driftModalState)}
                                                    onClose={() => setDriftModalState(null)}
                                                    driftDetails={driftModalState?.driftDetails || []}
                                                    title={driftModalState?.title || 'Configuration Drift Audit'}
                                                    canSync={Boolean(canExecute && needsIntegrationSync)}
                                                    isSyncing={isSyncInProgress}
                                                    onSync={() => handleInstallAction('sync_core_integrations')}
                                                />
                                            </div>
                                        </PanelCard>
                                    );
                                })()}
                            </div>
                        ),
                    },
                    {
                        id: 'nodes',
                        label: 'Nodes & Topology',
                        content: (
                            <PanelCard
                                darkMode={darkMode}
                                icon={Server}
                                iconColorClass="text-indigo-400"
                                iconBgClass="bg-indigo-500/10"
                                title={`Node Topology (${clusterState.node_count || nodeRows.length || 0})`}
                                subtitle="Compute nodes, roles, topology labels, and resource requests"
                                bodyClassName={nodeRows.length > 0 && nodeTopologyTab === 'table' ? 'p-0' : 'p-4'}
                                headerRight={
                                    <div className="flex flex-wrap items-center gap-2">
                                        <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                                            <button
                                                id="node-topology-tab-table"
                                                type="button"
                                                onClick={() => setNodeTopologyTab('table')}
                                                className={cn(
                                                    "min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all",
                                                    nodeTopologyTab === 'table'
                                                        ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm"
                                                        : "text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                                                )}
                                            >
                                                <Table2 size={12} />
                                                Table
                                            </button>
                                            <button
                                                id="node-topology-tab-hierarchy"
                                                type="button"
                                                onClick={() => setNodeTopologyTab('hierarchy')}
                                                className={cn(
                                                    "min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all",
                                                    nodeTopologyTab === 'hierarchy'
                                                        ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm"
                                                        : "text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                                                )}
                                            >
                                                <GitBranch size={12} />
                                                Hierarchy
                                            </button>
                                        </div>
                                        {canConfigureNodes && (
                                            <>
                                                <button
                                                    id="configure-topology-presets-btn"
                                                    type="button"
                                                    onClick={handleOpenTopologyPresets}
                                                    className="dxc-btn-secondary min-h-[34px] px-3 py-1 text-xs flex items-center gap-1.5"
                                                >
                                                    <Layers size={14} />
                                                    Topology Presets
                                                </button>
                                                <button
                                                    id="configure-rack-topology-btn"
                                                    type="button"
                                                    onClick={handleOpenRackTopology}
                                                    className="dxc-btn-secondary min-h-[34px] px-3 py-1 text-xs flex items-center gap-1.5"
                                                >
                                                    <Network size={14} />
                                                    Rack Topology
                                                </button>
                                            </>
                                        )}
                                    </div>
                                }
                            >
                                <div id="node-topology-widget">
                                    {nodeRows.length === 0 ? (
                                        <p className="text-sm text-slate-500">No nodes reported.</p>
                                    ) : nodeTopologyTab === 'hierarchy' ? (
                                        <NodeHierarchyView
                                            nodes={nodeRows}
                                            assignments={topologyData?.assignments || {}}
                                            onConfigureNode={(node) => {
                                                loadTopology();
                                                setSelectedNodeForConfig(node);
                                            }}
                                        />
                                    ) : (
                                        <>
                                        <div className="overflow-x-auto">
                                    <table className="dxc-table">
                                        <thead>
                                            <tr>
                                                <th className="dxc-table-th whitespace-nowrap">Hostname</th>
                                                <th className="dxc-table-th whitespace-nowrap">IP</th>
                                                <th className="dxc-table-th whitespace-nowrap">Status</th>
                                                <th className="dxc-table-th whitespace-nowrap">Roles</th>
                                                <th className="dxc-table-th whitespace-nowrap">GPU</th>
                                                <th className="dxc-table-th whitespace-nowrap">Topology</th>
                                                <th className="dxc-table-th whitespace-nowrap">Age</th>
                                                <th className="dxc-table-th whitespace-nowrap">Version</th>
                                                <th className="dxc-table-th whitespace-nowrap">CPU (Req / Total)</th>
                                                <th className="dxc-table-th whitespace-nowrap">RAM (Req / Total)</th>
                                                <th className="dxc-table-th whitespace-nowrap">Ephemeral Storage</th>
                                                <th className="dxc-table-th whitespace-nowrap text-right">Actions</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {pagedNodeRows.map((node) => (
                                                    <tr
                                                        key={node.hostname}
                                                        className="dxc-table-tr"
                                                    >
                                                        <td className="dxc-table-td font-mono text-xs font-semibold text-slate-800 dark:text-slate-100 whitespace-nowrap">
                                                            {node.hostname}
                                                        </td>
                                                        <td className="dxc-table-td font-mono text-xs text-slate-600 dark:text-slate-300 whitespace-nowrap">
                                                            {node.ip || '—'}
                                                        </td>
                                                        <td className="dxc-table-td whitespace-nowrap">
                                                            <StatusBadge status={node.status || 'Unknown'} />
                                                        </td>
                                                        <td className="dxc-table-td whitespace-nowrap">
                                                            {Array.isArray(node.roles) && node.roles.length > 0 ? (
                                                                <div className="flex flex-wrap gap-1">
                                                                    {node.roles.map((role) => (
                                                                        <span
                                                                            key={role}
                                                                            className="px-2 py-0.5 rounded-md text-xs font-semibold bg-slate-200/70 dark:bg-slate-800 text-slate-700 dark:text-slate-300"
                                                                        >
                                                                            {role}
                                                                        </span>
                                                                    ))}
                                                                </div>
                                                            ) : (
                                                                <span className="text-xs text-slate-400">—</span>
                                                            )}
                                                        </td>
                                                        <td className="dxc-table-td whitespace-nowrap">
                                                            {node.gpu_vendor ? (
                                                                <span
                                                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-bold bg-emerald-500/10 border border-emerald-500/20 text-emerald-500 uppercase"
                                                                    title={node.gpu_product || `${node.gpu_vendor.toUpperCase()} GPU`}
                                                                >
                                                                    <Cpu size={11} />
                                                                    {node.gpu_count > 0 ? `${node.gpu_count}x ` : ''}{node.gpu_vendor}
                                                                </span>
                                                            ) : (
                                                                <span className="text-xs text-slate-400">—</span>
                                                            )}
                                                        </td>
                                                        <td className="dxc-table-td whitespace-nowrap">
                                                            {node.topology && Object.keys(node.topology).length > 0 ? (
                                                                <div className="flex flex-wrap gap-1">
                                                                    {Object.entries(node.topology).map(([tier, val]) => (
                                                                        <span
                                                                            key={tier}
                                                                            className="px-2 py-0.5 rounded-md text-xs font-mono bg-indigo-500/10 border border-indigo-500/20 text-indigo-500 dark:text-indigo-400"
                                                                        >
                                                                            {tier}:{val}
                                                                        </span>
                                                                    ))}
                                                                </div>
                                                            ) : (
                                                                <span className="text-xs text-slate-400">—</span>
                                                            )}
                                                        </td>
                                                        <td
                                                            className="dxc-table-td text-xs font-medium text-slate-600 dark:text-slate-300 whitespace-nowrap tabular-nums"
                                                            title={node.creation_timestamp || ''}
                                                        >
                                                            {formatNodeAge(node.creation_timestamp)}
                                                        </td>
                                                        <td className="dxc-table-td font-mono text-xs text-slate-600 dark:text-slate-300 whitespace-nowrap">
                                                            {node.version || '—'}
                                                        </td>
                                                        <td className="dxc-table-td">
                                                            <NodeResourceCell
                                                                requested={node.cpu_requested}
                                                                total={node.cpu_total}
                                                                unit="Cores"
                                                                barClass="bg-blue-500"
                                                            />
                                                        </td>
                                                        <td className="dxc-table-td">
                                                            <NodeResourceCell
                                                                requested={node.ram_requested}
                                                                total={node.ram_total}
                                                                unit="GiB"
                                                                barClass="bg-purple-500"
                                                            />
                                                        </td>
                                                        <td className="dxc-table-td">
                                                            <NodeResourceCell
                                                                requested={node.ephemeral_storage_requested}
                                                                total={node.ephemeral_storage_total}
                                                                unit="GiB"
                                                                barClass="bg-amber-500"
                                                            />
                                                        </td>
                                                        <td className="dxc-table-td text-right whitespace-nowrap">
                                                            {canConfigureNodes && (
                                                                <button
                                                                    id={`configure-node-${node.hostname}-btn`}
                                                                    type="button"
                                                                    onClick={() => {
                                                                        loadTopology();
                                                                        setSelectedNodeForConfig(node);
                                                                    }}
                                                                    className="dxc-btn-icon-sm"
                                                                    title="Configure Node Labels, Roles & GPU"
                                                                    aria-label="Configure Node Labels, Roles & GPU"
                                                                >
                                                                    <SlidersHorizontal size={15} />
                                                                </button>
                                                            )}
                                                        </td>
                                                    </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                        </div>
                                        {renderTablePagination({
                                            idPrefix: 'node-topology',
                                            pageSize: nodePageSize,
                                            onPageSizeChange: (nextSize) => {
                                                setNodePageSize(nextSize);
                                                setNodePage(1);
                                            },
                                            totalCount: nodeRows.length,
                                            currentPage: currentNodePage,
                                            totalPages: totalNodePages,
                                            startIndex: nodeStartIndex,
                                            onPageChange: setNodePage,
                                        })}
                                        </>
                                    )}
                                </div>
                            </PanelCard>
                        ),
                    },
                    {
                        id: 'storage',
                        label: 'Storage',
                        content: (
                            <PanelCard
                                darkMode={darkMode}
                                icon={HardDrive}
                                iconColorClass="text-emerald-400"
                                iconBgClass="bg-emerald-500/10"
                                title={
                                    storageSubTab === 'pvs'
                                        ? `Persistent Volumes (${pvRows.length})`
                                        : `Persistent Volume Claims (${pvcRows.length})`
                                }
                                subtitle={
                                    storageSubTab === 'pvs'
                                        ? `Total Allocated: ${totalCapacityGib.toFixed(1)} GiB${pvsWithUsage.length > 0 ? ` • Used: ${totalUsedGib.toFixed(2)} GiB` : ''}`
                                        : `Total Requested / Bound: ${totalPvcCapacityGib.toFixed(1)} GiB`
                                }
                                headerRight={
                                    <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                                        <button
                                            id="storage-subtab-pvcs"
                                            type="button"
                                            onClick={() => {
                                                setOpenStorageMenu(null);
                                                setStorageSubTab('pvcs');
                                            }}
                                            className={cn(
                                                "min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all",
                                                storageSubTab === 'pvcs'
                                                    ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm"
                                                    : "text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                                            )}
                                        >
                                            PVCs ({pvcRows.length})
                                        </button>
                                        <button
                                            id="storage-subtab-pvs"
                                            type="button"
                                            onClick={() => {
                                                setOpenStorageMenu(null);
                                                setStorageSubTab('pvs');
                                            }}
                                            className={cn(
                                                "min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all",
                                                storageSubTab === 'pvs'
                                                    ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm"
                                                    : "text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
                                            )}
                                        >
                                            PVs ({pvRows.length})
                                        </button>
                                    </div>
                                }
                                bodyClassName={
                                    (storageSubTab === 'pvs' ? pvRows.length : pvcRows.length) > 0
                                        ? 'p-0'
                                        : 'p-4'
                                }
                            >
                                {storageSubTab === 'pvs' ? (
                                    <div id="pvs-utilization-widget">
                                        {pvRows.length === 0 ? (
                                            <p className="text-sm text-slate-500 dark:text-slate-400">
                                                No persistent volumes found in this cluster.
                                            </p>
                                        ) : (
                                            <div className="overflow-x-auto">
                                                <table id="pvs-table" className="dxc-table">
                                                    <thead>
                                                        <tr>
                                                            <th className="dxc-table-th">Volume</th>
                                                            <th className="dxc-table-th">Status</th>
                                                            <th className="dxc-table-th">Reclaim</th>
                                                            <th className="dxc-table-th">StorageClass</th>
                                                            <th className="dxc-table-th">Node</th>
                                                            <th className="dxc-table-th">Claim</th>
                                                            <th className="dxc-table-th">Disk Utilization</th>
                                                            <th className="dxc-table-th text-right">Actions</th>
                                                        </tr>
                                                    </thead>
                                                    <tbody>
                                                        {pagedPvRows.map((pv) => {
                                                            const claimLabel = pv.claim_namespace && pv.claim_name
                                                                ? `${pv.claim_namespace}/${pv.claim_name}`
                                                                : 'Unbound';
                                                            return (
                                                                <tr
                                                                    key={pv.name}
                                                                    data-pv-name={pv.name}
                                                                    className="dxc-table-tr"
                                                                >
                                                                    <td className="dxc-table-td">
                                                                        <div className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">
                                                                            {pv.name}
                                                                        </div>
                                                                        <div className="text-xs text-slate-400 mt-0.5">
                                                                            {Array.isArray(pv.access_modes) && pv.access_modes.length > 0
                                                                                ? pv.access_modes.join(', ')
                                                                                : '—'}
                                                                        </div>
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <PvStatusBadge status={pv.status} />
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <ReclaimPolicyBadge policy={pv.reclaim_policy} />
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                            {pv.storage_class || '—'}
                                                                        </span>
                                                                    </td>
                                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                        {pv.node_name || '—'}
                                                                    </td>
                                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                        {claimLabel}
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <PvUtilizationCell pv={pv} />
                                                                    </td>
                                                                    <td className="py-3 px-4 text-right">
                                                                        <button
                                                                            type="button"
                                                                            data-pv-actions-btn={pv.name}
                                                                            aria-label={`Actions for volume ${pv.name}`}
                                                                            onClick={(e) => handleToggleStorageMenu(e, `pv:${pv.name}`, pv, 'pv')}
                                                                            className="inline-flex items-center justify-center w-8 h-8 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                                                                        >
                                                                            <MoreVertical size={15} />
                                                                        </button>
                                                                    </td>
                                                                </tr>
                                                            );
                                                        })}
                                                    </tbody>
                                                </table>
                                            </div>
                                        )}
                                        {renderStoragePagination(pvRows.length, currentPvPage, totalPvPages, pvStartIndex, setPvPage)}
                                    </div>
                                ) : (
                                    <div id="pvcs-utilization-widget">
                                        {pvcRows.length === 0 ? (
                                            <p className="text-sm text-slate-500 dark:text-slate-400">
                                                No persistent volume claims found in this cluster.
                                            </p>
                                        ) : (
                                            <div className="overflow-x-auto">
                                                <table id="pvcs-table" className="dxc-table">
                                                    <thead>
                                                        <tr>
                                                            <th className="dxc-table-th">Claim</th>
                                                            <th className="dxc-table-th">Status</th>
                                                            <th className="dxc-table-th">Reclaim</th>
                                                            <th className="dxc-table-th">StorageClass</th>
                                                            <th className="dxc-table-th">Volume</th>
                                                            <th className="dxc-table-th">Attached Pods</th>
                                                            <th className="dxc-table-th">Disk Utilization</th>
                                                            <th className="dxc-table-th text-right">Actions</th>
                                                        </tr>
                                                    </thead>
                                                    <tbody>
                                                        {pagedPvcRows.map((pvc) => {
                                                            const pvcKey = `${pvc.namespace}/${pvc.name}`;
                                                            const attachedPods = Array.isArray(pvc.attached_pods) ? pvc.attached_pods : [];
                                                            return (
                                                                <tr
                                                                    key={pvcKey}
                                                                    data-pvc-key={pvcKey}
                                                                    className="dxc-table-tr"
                                                                >
                                                                    <td className="dxc-table-td">
                                                                        <div className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">
                                                                            {pvc.name}
                                                                        </div>
                                                                        <div className="text-xs font-mono text-slate-400 mt-0.5">
                                                                            {pvc.namespace}
                                                                        </div>
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <PvStatusBadge status={pvc.status} />
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <ReclaimPolicyBadge policy={pvc.reclaim_policy} />
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                            {pvc.storage_class || '—'}
                                                                        </span>
                                                                    </td>
                                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                        {pvc.volume_name || '—'}
                                                                    </td>
                                                                    <td className="py-3 px-4 text-xs font-mono text-slate-600 dark:text-slate-300">
                                                                        {attachedPods.length > 0 ? (
                                                                            <div className="flex flex-wrap gap-1 max-w-[200px]">
                                                                                {attachedPods.map((podName) => (
                                                                                    <span
                                                                                        key={podName}
                                                                                        className="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-600 dark:text-indigo-300 text-[11px]"
                                                                                    >
                                                                                        {podName}
                                                                                    </span>
                                                                                ))}
                                                                            </div>
                                                                        ) : (
                                                                            <span className="text-slate-400">None</span>
                                                                        )}
                                                                    </td>
                                                                    <td className="py-3 px-4">
                                                                        <PvUtilizationCell pv={pvc} />
                                                                    </td>
                                                                    <td className="py-3 px-4 text-right">
                                                                        <button
                                                                            type="button"
                                                                            data-pvc-actions-btn={pvcKey}
                                                                            aria-label={`Actions for PVC ${pvcKey}`}
                                                                            onClick={(e) => handleToggleStorageMenu(e, `pvc:${pvcKey}`, pvc, 'pvc')}
                                                                            className="inline-flex items-center justify-center w-8 h-8 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                                                                        >
                                                                            <MoreVertical size={15} />
                                                                        </button>
                                                                    </td>
                                                                </tr>
                                                            );
                                                        })}
                                                    </tbody>
                                                </table>
                                            </div>
                                        )}
                                        {renderStoragePagination(pvcRows.length, currentPvcPage, totalPvcPages, pvcStartIndex, setPvcPage)}
                                    </div>
                                )}
                            </PanelCard>
                        ),
                    },
                    {
                        id: 'configure',
                        label: 'Configuration',
                        hidden: !canUpdate,
                        content: (
                            <ConfigurationTab
                                darkMode={darkMode}
                                entityPath="/k8s_clusters"
                                initialData={selectedCluster}
                                onSuccess={async () => {
                                    await fetchClusters?.();
                                    await handleRefresh();
                                }}
                            />
                        ),
                    },
                    {
                        id: 'admin',
                        label: 'Administrative',
                        hidden: !canDelete,
                        content: (
                            <AdministrativeTab
                                darkMode={darkMode}
                                resourceName={selectedCluster.name}
                                isActive={false}
                                onDelete={async (confirmName) => {
                                    await deleteCluster(selectedClusterId, confirmName);
                                    onBack();
                                }}
                                deleteTitle="Delete Cluster"
                                deleteButtonText="Delete Cluster"
                                deleteModalTitle="Confirm Deletion"
                                deleteWarningText="Permanently delete this Kubernetes cluster and all associated configurations. This action cannot be undone."
                            />
                        ),
                    },
                ]}
            />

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

            <NodeConfigModal
                isOpen={Boolean(selectedNodeForConfig)}
                onClose={() => setSelectedNodeForConfig(null)}
                node={selectedNodeForConfig}
                availableRoles={topologyData?.roles || []}
                onSave={handleSaveNodeConfig}
            />

            <RackTopologyModal
                isOpen={isRackTopologyOpen}
                onClose={() => setIsRackTopologyOpen(false)}
                topologyData={topologyData}
                nodes={Array.isArray(clusterState.nodes_details) ? clusterState.nodes_details : []}
                onSave={handleSaveRackTopology}
                onOpenPresets={handleOpenTopologyPresets}
            />

            <TopologyPresetsModal
                isOpen={isTopologyPresetsOpen}
                onClose={() => setIsTopologyPresetsOpen(false)}
                topologyData={topologyData}
                onSave={handleSaveRackTopology}
            />

            {openStorageMenu && (() => {
                const { item, type, top, right } = openStorageMenu;
                const isPv = type === 'pv';
                const canResizeItem = canUpdate
                    && item.status === 'Bound'
                    && item.allow_volume_expansion === true
                    && (isPv ? Boolean(item.claim_namespace && item.claim_name) : true);
                const canDeleteItem = canDelete
                    && !item.is_attached
                    && (isPv ? item.status !== 'Bound' : true);

                let unavailableHint = null;
                if (!canResizeItem && !canDeleteItem) {
                    if (isPv && item.status === 'Bound') {
                        unavailableHint = 'Bound PV — delete its PVC first to remove.';
                    } else if (item.is_attached && Array.isArray(item.attached_pods) && item.attached_pods.length > 0) {
                        unavailableHint = `In use by pod(s): ${item.attached_pods.join(', ')}`;
                    } else if (!item.allow_volume_expansion) {
                        unavailableHint = 'No actions available for this volume.';
                    } else {
                        unavailableHint = 'Insufficient permissions.';
                    }
                }

                return (
                    <div
                        id="storage-row-actions-menu"
                        onClick={(e) => e.stopPropagation()}
                        style={{ top: `${top}px`, right: `${right}px` }}
                        className="fixed z-50 min-w-[185px] rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl py-1.5 text-xs"
                    >
                        {canResizeItem && (
                            <button
                                id="storage-action-edit-btn"
                                type="button"
                                onClick={() => {
                                    setOpenStorageMenu(null);
                                    setVolumeToResize({ ...item, type });
                                }}
                                className="w-full px-3 py-2 flex items-center gap-2 text-left font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                            >
                                <Maximize2 size={14} className="text-indigo-400" />
                                Edit
                            </button>
                        )}
                        {canDeleteItem && (
                            <button
                                id="storage-action-delete-btn"
                                type="button"
                                onClick={() => {
                                    setOpenStorageMenu(null);
                                    setVolumeToDelete({ ...item, type });
                                }}
                                className="w-full px-3 py-2 flex items-center gap-2 text-left font-medium text-rose-500 hover:bg-rose-500/10 transition-colors"
                            >
                                <Trash2 size={14} />
                                Delete
                            </button>
                        )}
                        {unavailableHint && (
                            <p className="px-3 py-2 text-[11px] text-slate-400 max-w-[240px]">
                                {unavailableHint}
                            </p>
                        )}
                    </div>
                );
            })()}

            <ResizeVolumeModal
                isOpen={Boolean(volumeToResize)}
                onClose={() => setVolumeToResize(null)}
                onSubmit={handleSubmitResizeStorage}
                target={volumeToResize}
                darkMode={darkMode}
            />

            <ResourceConfirmModal
                isOpen={Boolean(volumeToDelete)}
                onClose={() => setVolumeToDelete(null)}
                onConfirm={handleConfirmDeleteStorage}
                resourceName={volumeToDelete?.name || ''}
                darkMode={darkMode}
                title={volumeToDelete?.type === 'pvc' ? 'Delete Persistent Volume Claim' : 'Delete Persistent Volume'}
                confirmText="DELETE"
                icon={Trash2}
                variant="danger"
                message={
                    volumeToDelete?.reclaim_policy === 'Retain'
                        ? `This ${volumeToDelete?.type === 'pvc' ? 'PVC' : 'PV'} uses the Retain reclaim policy. Deleting it removes the Kubernetes resource, but underlying storage data will remain on the backend and may require manual cleanup.`
                        : `Permanently delete this unused ${volumeToDelete?.type === 'pvc' ? 'PersistentVolumeClaim' : 'PersistentVolume'}. This action cannot be undone.`
                }
            />

        </div>
    );
};

export default ServiceView;
