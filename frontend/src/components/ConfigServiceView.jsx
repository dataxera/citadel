// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { useOutletContext } from 'react-router-dom';
import { CheckCircle2, XCircle, Copy, Check } from 'lucide-react';
import { cn } from '../utils/cn';
import { useNotification } from '../providers/NotificationProvider';
import { useResourcePermissions } from '../hooks/usePermissions';
import ProbeTestControls from './ProbeTestControls';
import {
    ServiceViewTabs,
    DEFAULT_SERVICE_TAB,
    ServiceDetailHeader,
    ConfigurationTab,
} from './service_tabs';

/**
 * Displays a single key-value row inside a configuration overview PanelCard.
 */
export const ConfigKeyValueRow = ({ label, value, mono = false, emptyText = 'Not set', children }) => {
    const hasContent = children !== undefined && children !== null
        ? true
        : value !== undefined && value !== null && value !== '';

    return (
        <div className="flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-4 py-2.5 border-b border-slate-100 dark:border-slate-800/60 last:border-b-0 text-sm">
            <span className="sm:w-1/3 text-slate-500 dark:text-slate-400 font-medium shrink-0">
                {label}
            </span>
            <div className={cn(
                'flex-1 min-w-0 break-words',
                mono && 'font-mono text-xs sm:text-sm',
                hasContent ? 'text-slate-800 dark:text-slate-200' : 'text-slate-400 italic'
            )}>
                {children ?? (hasContent ? String(value) : emptyText)}
            </div>
        </div>
    );
};

/**
 * Displays a monospace value with an inline copy-to-clipboard button.
 */
export const ConfigCopyableValue = ({ value }) => {
    const [copied, setCopied] = useState(false);

    if (!value) return <span className="text-slate-400 italic">Not set</span>;

    const handleCopy = () => {
        navigator.clipboard?.writeText(String(value));
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
    };

    return (
        <div className="flex items-center gap-2 min-w-0">
            <span className="font-mono text-xs sm:text-sm break-all text-slate-800 dark:text-slate-200">
                {value}
            </span>
            <button
                type="button"
                onClick={handleCopy}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-blue-500 transition-colors shrink-0"
                title="Copy value"
            >
                {copied ? <Check size={14} className="text-emerald-500" /> : <Copy size={14} />}
            </button>
        </div>
    );
};

/**
 * Displays a masked status badge for encrypted secret fields.
 */
export const SecretStatusBadge = ({ isSet }) => (
    <span className={cn(
        'inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold',
        isSet
            ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20'
            : 'bg-slate-500/10 text-slate-500 dark:text-slate-400 border border-slate-500/20'
    )}>
        {isSet ? 'Configured (Redacted)' : 'Not configured'}
    </span>
);

/**
 * Shared detail page layout for configuration resources (S3, Git, Registry, LDAP, SMTP, SSH, Certs).
 * Mirrors PlatformServiceView with ServiceDetailHeader, ServiceViewTabs (Overview + Configuration),
 * permission-gated edit form, and optional ProbeTestControls.
 */
const ConfigServiceView = ({
    darkMode = true,
    item,
    entityPath,
    icon: Icon,
    iconClassName = 'text-blue-400',
    projects: projectsProp,
    selectedProject: selectedProjectProp,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
    metaContent,
    extraActions,
    overviewLabel = 'Overview',
    configurationTitle = 'Configuration',
    renderOverviewTab,
    onRefreshData,
    onTestConnection,
}) => {
    const outletContext = useOutletContext() || {};
    const projects = projectsProp ?? outletContext.projects ?? [];
    const selectedProject = selectedProjectProp ?? outletContext.selectedProject;
    const { showSuccess } = useNotification();

    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const { canUpdate } = useResourcePermissions(entityPath, {
        resourceId: item?.id,
    });

    if (!item) return null;

    const instanceName = item.name || `#${item.id}`;
    const title = item.title || item.name || `#${item.id}`;
    const project = projects.find((p) => String(p.id) === String(item.project_id));
    const projectLabel = project
        ? (project.title || project.name)
        : (item.project_id != null ? `Project #${item.project_id}` : null);

    const runTestConnection = async (formData, probeProjectId = null) => {
        if (!onTestConnection) return;
        setTestingConnection(true);
        setTestResult(null);
        try {
            const result = await onTestConnection(formData, probeProjectId);
            const successMsg = result?.message || 'Connection successful!';
            setTestResult({ success: true, message: successMsg });
            showSuccess(successMsg);
        } catch (err) {
            setTestResult({
                success: false,
                message: err.response?.data?.detail?.msg || err.message || 'Connection failed',
            });
        } finally {
            setTestingConnection(false);
        }
    };

    const testBanner = testResult ? (
        <div className={cn(
            'p-4 rounded-xl border flex items-center gap-3 text-sm font-bold',
            testResult.success
                ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600'
                : 'bg-rose-500/10 border-rose-500/20 text-rose-600'
        )}>
            {testResult.success ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
            <span>{testResult.message}</span>
        </div>
    ) : null;

    return (
        <div className="dxc-config-service-view space-y-8 animate-in fade-in duration-500">
            <ServiceDetailHeader
                icon={Icon}
                iconClassName={iconClassName}
                title={title}
                instanceName={instanceName}
                projectLabel={projectLabel}
                metaContent={metaContent}
                extraActions={extraActions}
                onBack={onBack}
            />

            <ServiceViewTabs
                darkMode={darkMode}
                initialTab={initialTab}
                defaultTab={DEFAULT_SERVICE_TAB}
                tabs={[
                    {
                        id: 'overview',
                        label: overviewLabel,
                        render: ({ setActiveTab }) => renderOverviewTab?.({ setActiveTab }),
                    },
                    ...(canUpdate ? [{
                        id: 'configure',
                        label: 'Configuration',
                        render: ({ setActiveTab }) => (
                            <ConfigurationTab
                                darkMode={darkMode}
                                entityPath={entityPath}
                                initialData={item}
                                title={configurationTitle}
                                onCancel={() => {
                                    setTestResult(null);
                                    setActiveTab(DEFAULT_SERVICE_TAB);
                                }}
                                onSuccess={async () => {
                                    setTestResult(null);
                                    if (onRefreshData) {
                                        await onRefreshData();
                                    }
                                    setActiveTab(DEFAULT_SERVICE_TAB);
                                }}
                                extraContent={testBanner}
                                renderExtraActions={onTestConnection ? (formData) => (
                                    <ProbeTestControls
                                        darkMode={darkMode}
                                        selectedProject={selectedProject}
                                        testingConnection={testingConnection}
                                        onTest={runTestConnection}
                                        formData={formData}
                                    />
                                ) : undefined}
                            />
                        ),
                    }] : []),
                ]}
            />
        </div>
    );
};

export default ConfigServiceView;
