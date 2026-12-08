// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { useOutletContext, useMatch, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { GitBranch, CheckCircle2, XCircle } from 'lucide-react';
import { useGitRepos } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ProbeTestControls from '../../components/ProbeTestControls';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const GitReposPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch('/git-repos/new'));
    const gitReposHook = useGitRepos();
    const { showSuccess } = useNotification();
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const handleSelectRepo = (repo, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`/git-repos/${repo.id}${suffix}`);
    };

    const handleBack = () => {
        setTestResult(null);
        navigate('/git-repos');
    };

    const runCreateTestConnection = async (formData, probeProjectId = null) => {
        setTestingConnection(true);
        setTestResult(null);
        try {
            const payload = { ...formData };
            if (probeProjectId) {
                payload.probe_project_id = probeProjectId;
            }
            const result = await gitReposHook.testConnection(payload);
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
                title="New Git Repository Connection"
                description="Connect a Git repository for platform manifests and synchronization."
                breadcrumbParent="Git Repositories"
                icon={GitBranch}
                entityPath="/git_repos"
                initialData={{ project_id: selectedProject?.id }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    setTestResult(null);
                    await gitReposHook.fetchRepos?.();
                    navigate(created?.id ? `/git-repos/${created.id}` : '/git-repos');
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
        const repo = gitReposHook.repos.find((r) => String(r.id) === String(id));

        if (!repo) {
            if (gitReposHook.loading) {
                return <ResourceLoading message="Loading Git repository..." />;
            }
            return (
                <ResourceNotFound
                    title="Git Repository Not Found"
                    description="The requested Git repository connection could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                selectedProject={selectedProject}
                repo={repo}
                gitReposHook={gitReposHook}
                initialTab={searchParams.get('tab') || DEFAULT_SERVICE_TAB}
                onBack={handleBack}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            gitReposHook={gitReposHook}
            onSelectRepo={handleSelectRepo}
        />
    );
};

export default GitReposPage;
