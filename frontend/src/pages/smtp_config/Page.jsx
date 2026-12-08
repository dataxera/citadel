// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate } from 'react-router-dom';
import { Mail, CheckCircle2, XCircle } from 'lucide-react';
import { useSmtpConfigs } from '../../hooks/useResources';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';

const SmtpConfigPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/smtp-configs/new'));
    const smtpConfigsHook = useSmtpConfigs();
    const { showSuccess } = useNotification();
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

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
                onBack={() => {
                    setTestResult(null);
                    navigate('/smtp-configs');
                }}
                onSuccess={async () => {
                    setTestResult(null);
                    await smtpConfigsHook.fetchConfigs?.();
                    navigate('/smtp-configs');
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

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            smtpConfigsHook={smtpConfigsHook}
        />
    );
};

export default SmtpConfigPage;
