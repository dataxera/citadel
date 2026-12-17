import React, { useState, useEffect } from 'react';
import { useOutletContext } from 'react-router-dom';
import { Terminal, Zap, Loader2, Activity, Clock, Copy, Check, AlertTriangle, RefreshCw, ExternalLink, GitCompare } from 'lucide-react';
import { cn } from '../utils/cn';
import { useNotification } from '../providers/NotificationProvider';
import { useResourcePermissions } from '../hooks/usePermissions';
import Drawer from './Drawer';
import DriftDetailsModal from './DriftDetailsModal';
import Modal from './Modal';
import {
    ServiceViewTabs,
    DEFAULT_SERVICE_TAB,
    ServiceDetailHeader,
    ServiceStatusBadge,
    ServiceOverviewTab,
    ConnectionTab,
    ConfigurationTab,
    AdministrativeTab,
    VersionHistoryTab,
} from './service_tabs';

const formatActionLabel = (action) =>
    String(action)
        .replace(/_/g, ' ')
        .replace(/\b\w/g, (char) => char.toUpperCase());

const PlatformServiceView = ({
    darkMode,
    selectedPlatformId,
    selectedPlatform,
    platformState,
    projects: projectsProp,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
    onRefresh,
    isRefreshing,
    onToggleActive,
    onDecommission,
    onDelete,
    deleteTitle = "Delete Cluster",
    deleteWarningText = "Permanently delete this cluster and all associated configurations. The cluster must be decommissioned before it can be deleted. This action cannot be undone.",
    deleteModalTitle = "Confirm Deletion",
    deleteButtonText = "Delete Cluster",
    availableActions: availableActionsProp,
    isExecutingAction: isExecutingActionProp,
    onExecuteAction: onExecuteActionProp,
    fetchActions,
    executeAction,
    icon: Icon,
    iconClassName = "text-blue-400",
    entityPath,
    fetchPlatforms,
    renderConnectTab,
    decommissionWarningText = "Decommissioning this cluster will permanently delete all associated Kubernetes resources and data. This action cannot be undone.",
    notDeployedTitle = "Cluster Not Deployed",
    notDeployedDescription = "Deploy the cluster to see connection details and access endpoints.",
    deployButtonText = "DEPLOY CLUSTER",
    extraTabs = [],
    headerBadges = null,
    headerMetaContent = null,
    overviewHeaderContent = null,
}) => {
    const outletContext = useOutletContext() || {};
    const projects = projectsProp ?? outletContext.projects ?? [];
    const instanceName = selectedPlatform.name || selectedPlatform.title || `#${selectedPlatform.id}`;
    const project = projects.find((p) => String(p.id) === String(selectedPlatform.project_id));
    const projectLabel = project
        ? (project.title || project.name)
        : (selectedPlatform.project_id != null ? `Project #${selectedPlatform.project_id}` : null);

    const [isStatusModalOpen, setIsStatusModalOpen] = useState(false);
    const [isDriftModalOpen, setIsDriftModalOpen] = useState(false);
    const [copied, setCopied] = useState(false);
    const [fetchedActions, setFetchedActions] = useState([]);
    const [internalExecutingAction, setInternalExecutingAction] = useState(null);
    const [isSyncing, setIsSyncing] = useState(false);
    const { showSuccess, showError } = useNotification();

    const platformId = selectedPlatformId ?? selectedPlatform?.id;
    const { canUpdate, canDelete, canExecute } = useResourcePermissions(entityPath, {
        resourceId: platformId,
    });

    useEffect(() => {
        if (!fetchActions || availableActionsProp !== undefined) return;
        if (platformId && platformState?.active) {
            fetchActions(platformId).then(setFetchedActions).catch(() => setFetchedActions([]));
        } else {
            setFetchedActions([]);
        }
    }, [platformId, platformState?.active, fetchActions, availableActionsProp]);

    const availableActions = availableActionsProp ?? fetchedActions;
    const isExecutingAction = isExecutingActionProp !== undefined ? isExecutingActionProp : internalExecutingAction;
    const isOutdated = platformState?.status === 'outdated';
    const driftDetails = platformState?.drift_details || platformState?.extra_data?.drift_details || [];
    const driftPaths = driftDetails.flatMap((item) =>
        (item.changes || []).map((c) => c.path)
    );
    const canSync = Boolean(
        canExecute &&
        onToggleActive &&
        platformState?.active &&
        platformState?.status !== 'decommissioning' &&
        (isOutdated || isSyncing)
    );
    const argocdUrl = platformState?.argocd_url;
    const canOpenArgoCd = Boolean(
        argocdUrl &&
        platformState?.active &&
        platformState?.status !== 'decommissioning'
    );
    const hasExecuteActions = Boolean(
        canExecute &&
        availableActions.length > 0 &&
        platformState?.active &&
        platformState?.status !== 'decommissioning'
    );
    const hasActionsDrawer = hasExecuteActions || canOpenArgoCd;

    const handleSyncConfig = async () => {
        if (!onToggleActive || isSyncing) return;
        setIsSyncing(true);
        try {
            await onToggleActive();
        } finally {
            setIsSyncing(false);
        }
    };

    const handleActionClick = async (actionName) => {
        if (onExecuteActionProp) {
            return onExecuteActionProp(actionName);
        }
        if (!executeAction || !platformId) return;
        setInternalExecutingAction(actionName);
        try {
            await executeAction(platformId, actionName);
            showSuccess(`${formatActionLabel(actionName)} triggered successfully`);
            if (onRefresh) {
                await onRefresh();
            }
        } catch (err) {
            showError(`Failed to trigger ${formatActionLabel(actionName)}: ${err.message}`);
        } finally {
            setInternalExecutingAction(null);
        }
    };

    const formatTimestamp = (ts) => {
        if (!ts) return null;
        try {
            const d = new Date(ts);
            if (isNaN(d.getTime())) return String(ts);
            return d.toLocaleString();
        } catch {
            return String(ts);
        }
    };

    const statusTimestamp = platformState?.last_heartbeat || platformState?.modified || platformState?.created;

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <ServiceDetailHeader
                icon={Icon}
                iconClassName={iconClassName}
                title={selectedPlatform.title}
                status={platformState?.status || (platformState?.active ? 'active' : 'stopped')}
                titleBadges={headerBadges}
                instanceName={instanceName}
                projectLabel={projectLabel}
                onRefresh={onRefresh}
                isRefreshing={isRefreshing}
                onBack={onBack}
                metaContent={
                    <>
                        {headerMetaContent}
                        <span className="flex items-center gap-1.5 text-sm text-slate-500 font-mono shrink-0">
                            <Terminal size={14} /> {selectedPlatform.image}
                        </span>
                        {platformState?.message && (
                            <button
                                id="platform-service-status-details-btn"
                                type="button"
                                onClick={() => setIsStatusModalOpen(true)}
                                className="flex items-center gap-1.5 text-sm text-slate-400 bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700/80 px-2.5 py-0.5 rounded transition-colors cursor-pointer max-w-xs sm:max-w-sm md:max-w-md min-w-0 text-left border border-transparent hover:border-slate-300 dark:hover:border-slate-700"
                                title="Click to view status details"
                            >
                                {platformState.status === 'pending' || platformState.status === 'decommissioning' ? (
                                    <Loader2 size={14} className="text-blue-500 animate-spin shrink-0" />
                                ) : (
                                    <Activity size={14} className="text-blue-500 shrink-0" />
                                )}
                                <span className="truncate min-w-0">{platformState.message}</span>
                            </button>
                        )}
                    </>
                }
                extraActions={
                    (canSync || hasActionsDrawer) ? (
                        <div className="flex flex-wrap items-center gap-2">
                            {canSync && (
                                <button
                                    id="platform-service-sync-btn"
                                    type="button"
                                    onClick={handleSyncConfig}
                                    disabled={isSyncing}
                                    className={cn(
                                        "px-4 py-2 text-sm flex items-center gap-2 disabled:opacity-60",
                                        isOutdated
                                            ? "bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold rounded-xl transition-all"
                                            : "dxc-btn-secondary"
                                    )}
                                >
                                    <RefreshCw size={15} className={isSyncing ? 'animate-spin' : ''} />
                                    <span>{isSyncing ? 'Syncing...' : 'Sync Config'}</span>
                                </button>
                            )}
                            {hasActionsDrawer && (
                                <Drawer
                                    darkMode={darkMode}
                                    trigger={({ isOpen }) => (
                                        <button
                                            id="platform-service-actions-btn"
                                            className={cn(
                                                "dxc-btn-secondary px-4 py-2 text-sm flex items-center gap-2",
                                                isOpen && "bg-slate-100 dark:bg-slate-800"
                                            )}
                                        >
                                            <Zap size={15} className="text-blue-500" />
                                            <span>Actions</span>
                                        </button>
                                    )}
                                >
                                    <div className="flex flex-col min-w-[200px]">
                                        {hasExecuteActions && availableActions.map(action => (
                                            <button
                                                key={action}
                                                onClick={() => handleActionClick(action)}
                                                disabled={isExecutingAction === action}
                                                className="w-full text-left px-4 py-3 text-sm font-medium hover:bg-slate-100/50 dark:hover:bg-slate-800/50 transition-all flex items-center justify-between group first:rounded-t-lg last:rounded-b-lg border-b last:border-b-0 border-slate-100 dark:border-slate-800/50"
                                            >
                                                <span className="text-slate-700 dark:text-slate-300 group-hover:text-blue-500">{formatActionLabel(action)}</span>
                                                {isExecutingAction === action ? (
                                                    <Loader2 size={14} className="animate-spin text-blue-500" />
                                                ) : (
                                                    <Zap size={14} className="text-slate-400 group-hover:text-blue-500 opacity-60 group-hover:opacity-100 transition-all" />
                                                )}
                                            </button>
                                        ))}
                                        {canOpenArgoCd && (
                                            <a
                                                id="platform-service-argocd-link"
                                                href={argocdUrl}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                                className="w-full text-left px-4 py-3 text-sm font-medium hover:bg-slate-100/50 dark:hover:bg-slate-800/50 transition-all flex items-center justify-between group first:rounded-t-lg last:rounded-b-lg border-b last:border-b-0 border-slate-100 dark:border-slate-800/50"
                                            >
                                                <span className="text-slate-700 dark:text-slate-300 group-hover:text-blue-500">Open in ArgoCD</span>
                                                <ExternalLink size={14} className="text-slate-400 group-hover:text-blue-500 opacity-60 group-hover:opacity-100 transition-all" />
                                            </a>
                                        )}
                                    </div>
                                </Drawer>
                            )}
                        </div>
                    ) : null
                }
            />

            {isOutdated && (
                <div
                    id="platform-service-drift-alert"
                    role="alert"
                    className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-amber-900 dark:text-amber-200 animate-in fade-in duration-300"
                >
                    <div className="flex items-start sm:items-center gap-4">
                        <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                            <AlertTriangle size={22} />
                        </div>
                        <div>
                            <h4 className="text-sm font-bold uppercase tracking-wide text-amber-800 dark:text-amber-300">
                                Configuration Out of Sync
                            </h4>
                            <p className="text-sm text-amber-700 dark:text-amber-200/80 mt-0.5">
                                The live deployment on Kubernetes has drifted from the expected configuration or stack version. Sync to apply the latest configuration.
                            </p>
                            {driftPaths.length > 0 && (
                                <p className="text-xs font-mono text-amber-800/90 dark:text-amber-300/90 mt-1.5">
                                    Changed: {driftPaths.slice(0, 4).join(', ')}
                                    {driftPaths.length > 4 ? ` (+${driftPaths.length - 4} more)` : ''}
                                </p>
                            )}
                        </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                        {driftDetails.length > 0 && (
                            <button
                                id="platform-service-drift-details-btn"
                                type="button"
                                onClick={() => setIsDriftModalOpen(true)}
                                className="bg-amber-500/15 hover:bg-amber-500/25 text-amber-900 dark:text-amber-200 border border-amber-500/40 font-semibold px-4 py-2.5 rounded-xl text-xs flex items-center gap-2 shrink-0 transition-all"
                            >
                                <GitCompare size={14} />
                                <span>View Changes</span>
                            </button>
                        )}
                        {canSync && (
                            <button
                                id="alert-platform-service-sync-btn"
                                type="button"
                                onClick={handleSyncConfig}
                                disabled={isSyncing}
                                className="bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-700 dark:text-amber-400 font-bold px-5 py-2.5 rounded-xl text-xs flex items-center gap-2 shrink-0 transition-all disabled:opacity-60"
                            >
                                <RefreshCw size={14} className={isSyncing ? 'animate-spin' : ''} />
                                <span>{isSyncing ? 'Syncing...' : 'Sync Config'}</span>
                            </button>
                        )}
                    </div>
                </div>
            )}

            <ServiceViewTabs
                darkMode={darkMode}
                initialTab={initialTab}
                defaultTab={DEFAULT_SERVICE_TAB}
                tabs={[
                    ...(entityPath && platformId ? [{
                        id: 'overview',
                        label: 'Overview',
                        render: () => (
                            <ServiceOverviewTab
                                entityPath={entityPath}
                                platformId={platformId}
                                isActive={Boolean(platformState?.active)}
                                status={platformState?.status}
                                onDeploy={onToggleActive}
                                canDeploy={canExecute}
                                notDeployedTitle={notDeployedTitle}
                                notDeployedDescription={notDeployedDescription}
                                deployButtonText={deployButtonText}
                                headerContent={overviewHeaderContent}
                            />
                        ),
                    }] : []),
                    {
                        id: 'connect',
                        label: 'Connection & Access',
                        render: () => (
                            <ConnectionTab
                                isActive={platformState?.active}
                                onDeploy={onToggleActive}
                                canDeploy={canExecute}
                                notDeployedTitle={notDeployedTitle}
                                notDeployedDescription={notDeployedDescription}
                                deployButtonText={deployButtonText}
                                renderContent={renderConnectTab}
                            />
                        ),
                    },
                    ...extraTabs,
                    ...(canUpdate ? [{
                        id: 'configure',
                        label: 'Configuration',
                        render: ({ setActiveTab }) => (
                            <ConfigurationTab
                                darkMode={darkMode}
                                entityPath={entityPath}
                                initialData={selectedPlatform}
                                onCancel={() => setActiveTab(DEFAULT_SERVICE_TAB)}
                                onSuccess={async () => {
                                    await new Promise(resolve => setTimeout(resolve, 500));
                                    await fetchPlatforms();
                                    setActiveTab(DEFAULT_SERVICE_TAB);
                                }}
                            />
                        ),
                    }] : []),
                    ...(entityPath && platformId ? [{
                        id: 'versions',
                        label: 'Version History',
                        render: () => (
                            <VersionHistoryTab
                                darkMode={darkMode}
                                entityPath={entityPath}
                                platformId={platformId}
                                isActive={Boolean(platformState?.active)}
                                canUpdate={canUpdate}
                                onRollbackSuccess={async () => {
                                    if (fetchPlatforms) {
                                        await fetchPlatforms();
                                    }
                                    if (onRefresh) {
                                        await onRefresh();
                                    }
                                }}
                            />
                        ),
                    }] : []),
                    ...((canExecute || canDelete) ? [{
                        id: 'admin',
                        label: 'Administrative',
                        render: () => (
                            <AdministrativeTab
                                darkMode={darkMode}
                                resourceName={selectedPlatform?.name}
                                isActive={platformState?.active}
                                icon={Icon}
                                onDecommission={canExecute ? onDecommission : null}
                                decommissionWarningText={decommissionWarningText}
                                onDelete={canDelete ? onDelete : null}
                                deleteTitle={deleteTitle}
                                deleteWarningText={deleteWarningText}
                                deleteModalTitle={deleteModalTitle}
                                deleteButtonText={deleteButtonText}
                            />
                        ),
                    }] : []),
                ]}
            />
            {isStatusModalOpen && (
                <Modal
                    isOpen={isStatusModalOpen}
                    onClose={() => setIsStatusModalOpen(false)}
                    title="Service Status Details"
                    maxWidth="max-w-2xl"
                >
                    <div className="space-y-4">
                        <div className="flex flex-wrap items-center justify-between gap-3 p-3 bg-slate-50 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-800">
                            <div className="flex items-center gap-3">
                                <ServiceStatusBadge status={platformState?.status || (platformState?.active ? 'active' : 'stopped')} />
                                <span className="text-sm font-semibold text-slate-800 dark:text-white">
                                    {selectedPlatform.title}
                                </span>
                            </div>
                            {statusTimestamp && (
                                <div className="flex items-center gap-1.5 text-xs text-slate-500 font-mono">
                                    <Clock size={14} className="text-slate-400 shrink-0" />
                                    <span>Time set: {formatTimestamp(statusTimestamp)}</span>
                                </div>
                            )}
                        </div>

                        <div>
                            <div className="flex items-center justify-between mb-2">
                                <label className="text-xs uppercase tracking-wider font-semibold text-slate-500">
                                    Message
                                </label>
                                <button
                                    type="button"
                                    onClick={() => {
                                        if (platformState?.message) {
                                            navigator.clipboard.writeText(platformState.message);
                                            setCopied(true);
                                            setTimeout(() => setCopied(false), 2000);
                                        }
                                    }}
                                    className="flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200 transition-colors cursor-pointer"
                                    title="Copy message"
                                >
                                    {copied ? <Check size={13} className="text-emerald-500" /> : <Copy size={13} />}
                                    <span>{copied ? 'Copied' : 'Copy'}</span>
                                </button>
                            </div>
                            <div className="p-4 bg-slate-900 text-slate-100 rounded-xl font-mono text-sm border border-slate-800 whitespace-pre-wrap break-words max-h-96 overflow-y-auto selection:bg-blue-500 selection:text-white">
                                {platformState?.message}
                            </div>
                        </div>

                        <div className="flex justify-end gap-3 pt-2">
                            {canOpenArgoCd && (
                                <a
                                    id="platform-service-status-argocd-link"
                                    href={argocdUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="dxc-btn-primary px-4 py-2 text-sm inline-flex items-center gap-2"
                                >
                                    <span>Open in ArgoCD</span>
                                    <ExternalLink size={14} />
                                </a>
                            )}
                            <button
                                type="button"
                                onClick={() => setIsStatusModalOpen(false)}
                                className="dxc-btn-secondary px-5 py-2 text-sm"
                            >
                                CLOSE
                            </button>
                        </div>
                    </div>
                </Modal>
            )}

            <DriftDetailsModal
                isOpen={isDriftModalOpen}
                onClose={() => setIsDriftModalOpen(false)}
                driftDetails={driftDetails}
                title={`Configuration Drift Audit — ${instanceName}`}
                canSync={canSync}
                isSyncing={isSyncing}
                onSync={handleSyncConfig}
            />
        </div >
    );
};

export default PlatformServiceView;
