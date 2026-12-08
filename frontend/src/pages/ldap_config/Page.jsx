import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate } from 'react-router-dom';
import { BookA, CheckCircle2, XCircle } from 'lucide-react';
import { useLdapConfigs } from '../../hooks/useResources';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';

const LdapConfigPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/ldap-configs/new'));
    const ldapConfigsHook = useLdapConfigs();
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
                onBack={() => {
                    setTestResult(null);
                    navigate('/ldap-configs');
                }}
                onSuccess={async () => {
                    setTestResult(null);
                    await ldapConfigsHook.fetchConfigs?.();
                    navigate('/ldap-configs');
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
            ldapConfigsHook={ldapConfigsHook}
        />
    );
};

export default LdapConfigPage;
