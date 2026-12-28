// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { RefreshCcw, ArrowRightLeft } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';
import PlatformListingSubtitle from '../../components/PlatformListingSubtitle';
import { cn } from '../../utils/cn';

const ListingView = ({
    darkMode,
    selectedProject,
    projects = [],
    kafka,
    onSelectPlatform
}) => {
    const { platforms, loading, fetchPlatforms, getPlatformState } = kafka;

    const getSourceCluster = (platform) => {
        if (!platform?.is_replica || !platform?.replica_source_id) return null;
        return (platforms || []).find((p) => String(p.id) === String(platform.replica_source_id)) || null;
    };

    const renderSubtitle = (platform, state) => {
        const sourceCluster = getSourceCluster(platform);
        const sourceDisplay = sourceCluster
            ? (sourceCluster.title || sourceCluster.name)
            : platform.replica_source_id
                ? `Cluster #${platform.replica_source_id}`
                : platform.replica_source_bootstrap || null;

        return (
            <div className="flex items-center gap-3 flex-wrap">
                <PlatformListingSubtitle platform={platform} state={state} projects={projects} />
                {platform.is_replica && sourceDisplay && (
                    <button
                        type="button"
                        onClick={(e) => {
                            if (platform.replica_source_id) {
                                e.stopPropagation();
                                onSelectPlatform(platform.replica_source_id);
                            }
                        }}
                        className={cn(
                            'kafka-listing-replica-source inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25',
                            platform.replica_source_id && 'hover:bg-amber-500/20 cursor-pointer transition-colors'
                        )}
                        title={
                            sourceCluster
                                ? `Replicating from ${sourceDisplay} (${sourceCluster.name}) — click to view source cluster`
                                : `Replicating from ${sourceDisplay}`
                        }
                    >
                        <ArrowRightLeft size={12} />
                        <span>
                            Replicating:{' '}
                            <span className="font-bold">{sourceDisplay}</span>
                        </span>
                    </button>
                )}
            </div>
        );
    };

    const renderBadges = (platform, state) => {
        const badges = [];
        if (platform.is_replica) {
            badges.push({ text: 'DR Replica', variant: 'dxc-badge-warning' });
        }
        if (platform.replica_count) {
            badges.push({ text: `${platform.replica_count} replica(s)`, variant: 'dxc-badge-info' });
        }
        if (platform.enable_loadbalancer) {
            badges.push({ text: 'LoadBalancer', variant: 'dxc-badge-accent' });
        }
        if (state.message) {
            badges.push({ text: state.message, variant: 'dxc-badge-info' });
        }
        return badges;
    };

    return (
        <GenericListingView
            title="Apache Kafka"
            description="Manage Apache Kafka event streaming clusters"
            items={platforms}
            loading={loading}
            fetchItems={fetchPlatforms}
            getItemState={getPlatformState}
            onSelectItem={(platform) => onSelectPlatform(platform.id)}
            icon={RefreshCcw}
            entityPath="/platform/kafka"
            createConfig={{
                title: 'Provision Apache Kafka',
                buttonText: 'New Kafka',
                to: '/platform/kafka/new',
            }}
            searchPlaceholder="Search Apache Kafka clusters..."
            emptyState={{
                title: 'No Apache Kafka clusters found',
                description: selectedProject ? `No Apache Kafka clusters in ${selectedProject.name}.` : 'Create your first Apache Kafka cluster to get started.',
                icon: <RefreshCcw size={48} className="text-slate-700" />
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            darkMode={darkMode}
            selectedProject={selectedProject}
        />
    );
};

export default ListingView;
