/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate } from 'react-router-dom';
import { Layers, CheckCircle2, XCircle } from 'lucide-react';
import { useContainerRegistries } from '../../hooks/useResources';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';

const ContainerRegistriesPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/container-registries/new'));
    const registriesHook = useContainerRegistries();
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
            const result = await registriesHook.testConnection(payload);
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
                title="New Container Registry Connection"
                description="Connect a container registry for pulling custom application images."
                breadcrumbParent="Container Registries"
                icon={Layers}
                entityPath="/container_registries"
                initialData={{ project_id: selectedProject?.id }}
                darkMode={darkMode}
                onBack={() => {
                    setTestResult(null);
                    navigate('/container-registries');
                }}
                onSuccess={async () => {
                    setTestResult(null);
                    await registriesHook.fetchRegistries?.();
                    navigate('/container-registries');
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
                        "p-4 rounded-xl border flex items-center gap-3 text-sm font-bold",
                        testResult.success
                            ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600"
                            : "bg-rose-500/10 border-rose-500/20 text-rose-600"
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
            registriesHook={registriesHook}
        />
    );
};

export default ContainerRegistriesPage;
