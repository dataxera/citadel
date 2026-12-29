// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback } from 'react';
import {
    useOutletContext,
    useParams,
    useNavigate,
    useMatch,
} from 'react-router-dom';
import { Archive, ArrowLeft } from 'lucide-react';
import api from '../../../services/api';
import GenericListingView from '../../../components/GenericListingView';
import ResourceCreatePage from '../../../components/ResourceCreatePage';
import TechPreviewBanner from '../../../components/TechPreviewBanner';
import NifiBackupRepositoryView from './RepositoryView';

const BASE_PATH = '/backup/nifi';

/**
 * Page component routing between the NiFi backup repository list, create form, and detail view.
 */
const NifiBackupPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/backup/nifi/new'));

    const [repos, setRepos] = useState([]);
    const [loading, setLoading] = useState(false);

    const fetchRepos = useCallback(async () => {
        setLoading(true);
        try {
            const resp = await api.get(BASE_PATH);
            setRepos(resp.data?.data || []);
        } catch {
            setRepos([]);
        } finally {
            setLoading(false);
        }
    }, []);

    const deleteRepo = useCallback(async (repoId) => {
        await api.delete(`${BASE_PATH}/${repoId}`);
        await fetchRepos();
    }, [fetchRepos]);

    useEffect(() => {
        if (!id && !isCreateRoute) {
            fetchRepos();
        }
    }, [id, isCreateRoute, fetchRepos]);

    const handleBack = () => navigate('/backup/nifi');

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="New NiFi Backup Repository"
                description="Configure a global S3 repository storing Apache NiFi flow snapshot backups, schedules, and non-destructive restores."
                breadcrumbParent="NiFi Backups"
                icon={Archive}
                entityPath={BASE_PATH}
                initialData={{
                    retention_policy: '30d',
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    await fetchRepos();
                    navigate(created?.id ? `/backup/nifi/${created.id}` : '/backup/nifi');
                }}
            />
        );
    }

    if (id) {
        return (
            <div className="space-y-4">
                <button
                    type="button"
                    id="nifi-backup-back-btn"
                    onClick={handleBack}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
                >
                    <ArrowLeft size={14} /> Back to NiFi Backup Repositories
                </button>
                <NifiBackupRepositoryView repoId={Number(id)} darkMode={darkMode} />
            </div>
        );
    }

    return (
        <>
            <TechPreviewBanner serviceLabel="NiFi Backups" />
            <GenericListingView
                title="NiFi Backups"
                description="Manage global S3 repositories storing Apache NiFi flow snapshot backups, schedules, and restores."
                items={repos}
                loading={loading}
                fetchItems={fetchRepos}
                deleteItem={deleteRepo}
                onSelectItem={(repo) => navigate(`/backup/nifi/${repo.id}`)}
                onEditItem={(repo) => navigate(`/backup/nifi/${repo.id}`)}
                icon={Archive}
                entityPath={BASE_PATH}
                createConfig={{
                    title: 'New NiFi Backup Repository',
                    buttonText: 'New Repository',
                    to: '/backup/nifi/new',
                }}
                searchPlaceholder="Search repositories..."
                emptyState={{
                    title: 'No backup repositories found',
                    description: 'Create your first NiFi backup repository to manage flow snapshots, schedules, and restores.',
                    icon: <Archive size={48} className="text-slate-700" />,
                }}
                renderSubtitle={(repo) => (
                    <span className="font-mono">{repo.backup_destination}</span>
                )}
                renderBadges={(repo) => [
                    { text: repo.retention_policy || '30d', variant: 'dxc-badge-neutral' },
                    { text: 'flow.json.gz', variant: 'dxc-badge-neutral' },
                ]}
                deleteModalConfig={{
                    title: 'Delete NiFi Backup Repository',
                    message: 'Are you sure you want to delete this backup repository? Existing S3 flow snapshots will not be deleted, but Citadel schedule and record metadata will be removed.',
                }}
                darkMode={darkMode}
                selectedProject={selectedProject}
                searchFields={['name', 'title', 'backup_destination']}
            />
        </>
    );
};

export default NifiBackupPage;
