import React from 'react';
import { Database, ArrowRightLeft } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';
import PlatformListingSubtitle from '../../components/PlatformListingSubtitle';
import { cn } from '../../utils/cn';

const ListingView = ({
    darkMode,
    selectedProject,
    projects = [],
    pgsql,
    onSelectPlatform
}) => {
    const { platforms, loading, fetchPlatforms, getPlatformState } = pgsql;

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
                : platform.replica_source_host
                    ? `${platform.replica_source_host}:${platform.replica_source_port || 5432}`
                    : null;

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
                            'pgsql-listing-replica-source inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25',
                            platform.replica_source_id && 'hover:bg-amber-500/20 cursor-pointer transition-colors'
                        )}
                        title={
                            sourceCluster
                                ? `Replicating from ${sourceDisplay} (${sourceCluster.name}) — click to view source cluster`
                                : `Replicating from ${sourceDisplay}`
                        }
                    >
                        <ArrowRightLeft size={11} />
                        <span>
                            Replicating:{' '}
                            <span className="font-bold">{sourceDisplay}</span>
                            {sourceCluster?.name && sourceCluster?.title && sourceCluster.title !== sourceCluster.name && (
                                <span className="font-mono opacity-80 ml-1">({sourceCluster.name})</span>
                            )}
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
        if (state.message) {
            badges.push({ text: state.message, variant: 'dxc-badge-info' });
        }
        return badges;
    };

    return (
        <GenericListingView
            title="PostgreSQL Clusters"
            description="High-availability PostgreSQL managed on Kubernetes"
            items={platforms}
            loading={loading}
            fetchItems={fetchPlatforms}
            getItemState={getPlatformState}
            onSelectItem={(platform) => onSelectPlatform(platform.id)}
            icon={Database}
            entityPath="/platform/pgsql"
            createConfig={{
                title: "Provision PGSQL Cluster",
                buttonText: "New PostgreSQL",
                to: "/platform/pgsql/new",
            }}
            searchPlaceholder="Search PostgreSQL clusters..."
            emptyState={{
                title: "No clusters found",
                description: selectedProject ? `No PostgreSQL clusters in ${selectedProject.name}.` : 'Create your first PostgreSQL cluster to get started.',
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
