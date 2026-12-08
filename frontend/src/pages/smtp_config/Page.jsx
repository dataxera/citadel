// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Mail, CheckCircle2, XCircle } from 'lucide-react';
import { useSmtpConfigs } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const SmtpConfigPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch('/smtp-configs/new'));
    const smtpConfigsHook = useSmtpConfigs();
    const { showSuccess } = useNotification();
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const handleSelectConfig = (config, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`/smtp-configs/${config.id}${suffix}`);
    };

    const handleBack = () => {
        setTestResult(null);
        navigate('/smtp-configs');
    };

    const runCreateTestConnection = async (formData, probeProjectId = null) => {
        setTestingConnection(true);
        setTestResult(null);
        try {
            const payload = { ...formData };
            if (probeProjectId) {
                payload.probe_project_id = probeProjectId;
            }
            const result = await smtpConfigsHook.testConnection(payload);
            const successMsg = result.message || 'Connection successful!';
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

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="New SMTP Config"
                description="Manage SMTP server configurations for email notifications."
                breadcrumbParent="SMTP Configurations"
                icon={Mail}
                entityPath="/smtp_configs"
                initialData={{
                    port: 587,
                    encryption: 'starttls',
                    verify_ssl: true,
                    project_id: selectedProject?.id,
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    setTestResult(null);
                    await smtpConfigsHook.fetchConfigs?.();
                    navigate(created?.id ? `/smtp-configs/${created.id}` : '/smtp-configs');
                }}
                renderExtraActions={(formData) => (
                    <ProbeTestControls
                        darkMode={darkMode}
                        selectedProject={selectedProject}
                        testingConnection={testingConnection}
                        onTest={runCreateTestConnection}
                        formData={formData}
                    />
                )}
                extraContent={testResult && (
                    <div className={cn(
                        'p-4 rounded-xl border flex items-center gap-3 text-sm font-bold',
                        testResult.success
                            ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600'
                            : 'bg-rose-500/10 border-rose-500/20 text-rose-600',
                    )}>
                        {testResult.success ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
                        {testResult.message}
                    </div>
                )}
            />
        );
    }

    if (id) {
        const config = smtpConfigsHook.configs.find((c) => String(c.id) === String(id));

        if (!config) {
            if (smtpConfigsHook.loading) {
                return <ResourceLoading message="Loading SMTP configuration..." />;
            }
            return (
                <ResourceNotFound
                    title="SMTP Configuration Not Found"
                    description="The requested SMTP configuration could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                selectedProject={selectedProject}
                config={config}
                smtpConfigsHook={smtpConfigsHook}
                initialTab={searchParams.get('tab') || DEFAULT_SERVICE_TAB}
                onBack={handleBack}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            smtpConfigsHook={smtpConfigsHook}
            onSelectConfig={handleSelectConfig}
        />
    );
};

export default SmtpConfigPage;
