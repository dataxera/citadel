/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Database, RotateCcw } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';
import PlatformListingSubtitle from '../../components/PlatformListingSubtitle';

const ListingView = ({ darkMode, selectedProject, projects = [], onSelectPlatform, doris }) => {
    const { platforms, loading, fetchPlatforms, getPlatformState } = doris;

    const getSourceCluster = (platform) => {
        if (!platform?.restored_from_id) return null;
        return (platforms || []).find((p) => String(p.id) === String(platform.restored_from_id)) || null;
    };

    const renderSubtitle = (platform, state) => {
        const sourceCluster = getSourceCluster(platform);
        const sourceDisplay = sourceCluster
            ? (sourceCluster.title || sourceCluster.name)
            : platform.restored_from_id
                ? `Cluster #${platform.restored_from_id}`
                : null;

        return (
            <div className="flex items-center gap-3 flex-wrap">
                <PlatformListingSubtitle platform={platform} state={state} projects={projects} />
                {platform.restored_from_id && sourceDisplay && (
                    <button
                        type="button"
                        onClick={(e) => {
                            e.stopPropagation();
                            onSelectPlatform(platform.restored_from_id);
                        }}
                        className="doris-listing-restored-source inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-700 dark:text-cyan-300 border border-cyan-500/25 cursor-pointer transition-colors"
                    >
                        <RotateCcw size={11} />
                        <span>Restored from <span className="font-bold">{sourceDisplay}</span></span>
                    </button>
                )}
            </div>
        );
    };

    const renderBadges = (platform, state) => {
        const badges = [];
        if (state.message) {
            badges.push({ text: state.message, variant: 'dxc-badge-info' });
        }
        return badges;
    };

    return (
        <GenericListingView
            title="Apache Doris"
            description="Real-time analytical database and MPP data warehouse (coupled FE + BE)"
            items={platforms}
            loading={loading}
            fetchItems={fetchPlatforms}
            getItemState={getPlatformState}
            onSelectItem={(platform) => onSelectPlatform(platform.id)}
            icon={Database}
            entityPath="/platform/doris"
            createConfig={{
                title: "Provision Doris Cluster",
                buttonText: "New Doris",
                to: "/platform/doris/new",
            }}
            searchPlaceholder="Search Doris clusters..."
            emptyState={{
                title: "No clusters found",
                description: selectedProject ? `No Doris clusters in ${selectedProject.name}.` : 'Create your first Doris cluster to get started.',
                icon: <Database size={48} className="text-slate-700" />
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            darkMode={darkMode}
            selectedProject={selectedProject}
        />
    );
};

export default ListingView;
