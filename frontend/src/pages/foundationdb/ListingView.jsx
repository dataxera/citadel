/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { HardDrive } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';
import PlatformListingSubtitle from '../../components/PlatformListingSubtitle';

const ListingView = ({ darkMode, selectedProject, projects = [], onSelectPlatform, foundationdb }) => {
    const { platforms, loading, fetchPlatforms, getPlatformState } = foundationdb;

    const renderSubtitle = (platform, state) => (
        <PlatformListingSubtitle platform={platform} state={state} projects={projects} />
    );

    const renderBadges = (platform, state) => {
        return state.message ? [{ text: state.message, variant: "dxc-badge-info" }] : [];
    };

    return (
        <GenericListingView
            title="FoundationDB"
            description="Distributed transactional key-value store for Doris decoupled metadata and stateful workloads"
            items={platforms}
            loading={loading}
            fetchItems={fetchPlatforms}
            getItemState={getPlatformState}
            onSelectItem={(platform) => onSelectPlatform(platform.id)}
            icon={HardDrive}
            entityPath="/platform/foundationdb"
            createConfig={{
                title: "Provision FoundationDB Cluster",
                buttonText: "New FoundationDB",
                to: "/platform/foundationdb/new",
            }}
            searchPlaceholder="Search FoundationDB clusters..."
            emptyState={{
                title: "No clusters found",
                description: selectedProject ? `No FoundationDB clusters in ${selectedProject.name}.` : 'Create your first FoundationDB cluster to get started.',
                icon: <HardDrive size={48} className="text-slate-700" />
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            darkMode={darkMode}
            selectedProject={selectedProject}
        />
    );
};

export default ListingView;
