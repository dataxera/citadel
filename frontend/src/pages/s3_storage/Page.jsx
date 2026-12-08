import React, { useState } from 'react';
import { useOutletContext, useParams, useNavigate, useMatch } from 'react-router-dom';
import { HardDrive, CheckCircle2, XCircle } from 'lucide-react';
import { useS3Storages } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const S3StoragePage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/s3-storages/new'));
    const s3Storages = useS3Storages();
    const { showSuccess } = useNotification();
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const handleSelectStorage = (storage) => {
        navigate(`/s3-storages/${storage.id}`);
    };

    const handleBack = () => {
        setTestResult(null);
        navigate('/s3-storages');
    };

    const runCreateTestConnection = async (formData, probeProjectId = null) => {
        setTestingConnection(true);
        setTestResult(null);
        try {
            const payload = { ...formData };
            if (probeProjectId) {
                payload.probe_project_id = probeProjectId;
            }
            const result = await s3Storages.testConnection(payload);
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
                title="New S3 Storage"
                description="Manage S3-compatible object storage connections for your data platform."
                breadcrumbParent="S3 Object Storage"
                icon={HardDrive}
                entityPath="/s3_storages"
                initialData={{
                    region: 'us-east-1',
                    project_id: selectedProject?.id,
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    setTestResult(null);
                    await s3Storages.fetchStorages?.();
                    navigate(created?.id ? `/s3-storages/${created.id}` : '/s3-storages');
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

    if (id) {
        const browsingStorage = s3Storages.storages.find(s => String(s.id) === String(id));

        if (!browsingStorage) {
            if (s3Storages.loading) {
                return <ResourceLoading message="Loading S3 storage..." />;
            }
            return (
                <ResourceNotFound
                    title="S3 Storage Not Found"
                    description="The requested S3 storage connection could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                browsingStorage={browsingStorage}
                onBack={handleBack}
                s3Storages={s3Storages}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            s3Storages={s3Storages}
            onSelectStorage={handleSelectStorage}
        />
    );
};

export default S3StoragePage;
