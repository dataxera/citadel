// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { GitBranch } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ListingView = ({
    darkMode,
    selectedProject,
    gitReposHook,
    onSelectRepo,
}) => {
    const { repos, loading, deleteRepo, fetchRepos } = gitReposHook;

    const renderSubtitle = (repo) => (
        <span>{repo.url}</span>
    );

    const renderBadges = (repo) => {
        const urlLower = (repo.url || '').toLowerCase();
        const isSsh = urlLower.startsWith('git@') || urlLower.startsWith('ssh://') || urlLower.startsWith('git+ssh://');
        const hasCreds = repo.username || repo.password || repo.ssh_key_id;
        const authText = isSsh || repo.ssh_key_id ? 'SSH' : (hasCreds ? 'HTTP' : 'NONE');
        return [
            { text: authText, variant: 'dxc-badge-neutral' },
        ];
    };

    return (
        <GenericListingView
            title="Git Repositories"
            description="Manage secure connections to external Git repositories for DAG and configuration synchronization."
            items={repos}
            loading={loading}
            fetchItems={fetchRepos}
            deleteItem={deleteRepo}
            onSelectItem={(repo) => onSelectRepo(repo)}
            onEditItem={(repo) => onSelectRepo(repo, 'configure')}
            icon={GitBranch}
            entityPath="/git_repos"
            createConfig={{
                title: 'New Git Repository Connection',
                buttonText: 'New Git Repo',
                to: '/git-repos/new',
            }}
            searchPlaceholder="Search Git repositories..."
            emptyState={{
                title: 'No Git Repository connections found',
                description: 'Create your first Git repository connection to get started.',
                icon: <GitBranch size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            deleteModalConfig={{
                title: 'Delete Git Repository Connection',
                message: 'Are you sure you want to delete this Git repository connection? Platforms pulling files from it will no longer be able to synchronize.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title', 'url']}
        />
    );
};

export default ListingView;
