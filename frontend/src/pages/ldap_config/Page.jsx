// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { BookA, CheckCircle2, XCircle } from 'lucide-react';
import { useLdapConfigs } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const LdapConfigPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch('/ldap-configs/new'));
    const ldapConfigsHook = useLdapConfigs();
    const { showSuccess } = useNotification();
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const handleSelectConfig = (config, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`/ldap-configs/${config.id}${suffix}`);
    };

    const handleBack = () => {
        setTestResult(null);
        navigate('/ldap-configs');
    };

    const runCreateTestConnection = async (formData, probeProjectId = null) => {
        setTestingConnection(true);
        setTestResult(null);
        try {
            const payload = { ...formData };
            if (probeProjectId) {
                payload.probe_project_id = probeProjectId;
            }
            const result = await ldapConfigsHook.testConnection(payload);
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
                title="New LDAP Config"
                description="Manage external LDAP / Active Directory authentication configurations."
                breadcrumbParent="LDAP Configurations"
                icon={BookA}
                entityPath="/ldap_configs"
                initialData={{
                    verify_ssl: true,
                    project_id: selectedProject?.id,
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    setTestResult(null);
                    await ldapConfigsHook.fetchConfigs?.();
                    navigate(created?.id ? `/ldap-configs/${created.id}` : '/ldap-configs');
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
        const config = ldapConfigsHook.configs.find((c) => String(c.id) === String(id));

        if (!config) {
            if (ldapConfigsHook.loading) {
                return <ResourceLoading message="Loading LDAP configuration..." />;
            }
            return (
                <ResourceNotFound
                    title="LDAP Configuration Not Found"
                    description="The requested LDAP configuration could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                selectedProject={selectedProject}
                config={config}
                ldapConfigsHook={ldapConfigsHook}
                initialTab={searchParams.get('tab') || DEFAULT_SERVICE_TAB}
                onBack={handleBack}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            ldapConfigsHook={ldapConfigsHook}
            onSelectConfig={handleSelectConfig}
        />
    );
};

export default LdapConfigPage;
