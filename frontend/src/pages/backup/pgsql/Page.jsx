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
import PgSqlBackupRepositoryView from './RepositoryView';

const BASE_PATH = '/backup/pgsql';

const PgSqlBackupPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/backup/pgsql/new'));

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

    const handleBack = () => navigate('/backup/pgsql');

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="New PostgreSQL Backup Repository"
                description="Configure a global S3 repository storing CNPG Barman backups, schedules, and cross-project restores."
                breadcrumbParent="PostgreSQL Backups"
                icon={Archive}
                entityPath={BASE_PATH}
                initialData={{
                    retention_policy: '30d',
                    encryption: '',
                }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    await fetchRepos();
                    navigate(created?.id ? `/backup/pgsql/${created.id}` : '/backup/pgsql');
                }}
            />
        );
    }

    if (id) {
        return (
            <div className="space-y-4">
                <button
                    type="button"
                    onClick={handleBack}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
                >
                    <ArrowLeft size={14} /> Back to PostgreSQL Backup Repositories
                </button>
                <PgSqlBackupRepositoryView repoId={Number(id)} darkMode={darkMode} />
            </div>
        );
    }

    return (
        <>
            <TechPreviewBanner serviceLabel="PostgreSQL Backups" />
            <GenericListingView
                title="PostgreSQL Backups"
                description="Manage global S3 repositories storing CNPG Barman backups, schedules, and cross-project restores."
                items={repos}
                loading={loading}
                fetchItems={fetchRepos}
                deleteItem={deleteRepo}
                onSelectItem={(repo) => navigate(`/backup/pgsql/${repo.id}`)}
                onEditItem={(repo) => navigate(`/backup/pgsql/${repo.id}`)}
                icon={Archive}
                entityPath={BASE_PATH}
                createConfig={{
                    title: 'New PostgreSQL Backup Repository',
                    buttonText: 'New Repository',
                    to: '/backup/pgsql/new',
                }}
                searchPlaceholder="Search repositories..."
                emptyState={{
                    title: 'No backup repositories found',
                    description: 'Create your first PostgreSQL backup repository to manage schedules, manual backups, and restores.',
                    icon: <Archive size={48} className="text-slate-700" />,
                }}
                renderSubtitle={(repo) => (
                    <span className="font-mono">{repo.backup_destination}</span>
                )}
                renderBadges={(repo) => [
                    { text: repo.retention_policy || '30d', variant: 'dxc-badge-neutral' },
                    ...(repo.encryption ? [{ text: repo.encryption, variant: 'dxc-badge-neutral' }] : []),
                ]}
                deleteModalConfig={{
                    title: 'Delete PostgreSQL Backup Repository',
                    message: 'Are you sure you want to delete this backup repository? Existing S3 backup objects will not be deleted, but Citadel schedule and record metadata will be removed.',
                }}
                darkMode={darkMode}
                selectedProject={selectedProject}
                searchFields={['name', 'title', 'backup_destination']}
            />
        </>
    );
};

export default PgSqlBackupPage;
