import React, { useState } from 'react';
import { Server, AlertTriangle, Edit2, Trash2, ChevronRight } from 'lucide-react';
import Modal from '../../components/Modal';
import DynamicForm from '../../components/DynamicForm';
import GenericListingView from '../../components/GenericListingView';
import { getStatusStyle } from '../../utils/statusStyles';
import { clusterNeedsIntegrationSync } from './coreIntegrations';

const ListingView = ({ context, clustersHook, onSelectCluster }) => {
    const { darkMode } = context;
    const { clusters, loading, deleteCluster, fetchClusters, getClusterState } = clustersHook;
    const [isEditModalOpen, setIsEditModalOpen] = useState(false);
    const [selectedClusterForEdit, setSelectedClusterForEdit] = useState(null);

    const renderSubtitle = (cluster, state) => {
        const { dot } = getStatusStyle(state.status);

        return (
            <div className="flex items-center gap-2">
                <div
                    className={`w-2.5 h-2.5 rounded-full ${dot}`}
                    title={`Status: ${state.status || 'unknown'}`}
                />
                <span>{cluster.type}</span>
            </div>
        );
    };

    const renderBadges = (cluster, state) => (
        state.k8s_version ? [{ text: state.k8s_version, variant: "dxc-badge-neutral" }] : []
    );

    const renderActions = (cluster, state, { onDelete, canUpdate, canDelete }) => (
        <React.Fragment>
            <div className="flex items-center gap-12">
                {clusterNeedsIntegrationSync(state) && (
                    <div
                        className="cluster-integration-alert flex items-center justify-center p-2 rounded-lg bg-amber-500/10 text-amber-500 border border-amber-500/20"
                        title="Core integrations need to be installed or updated. Open cluster to sync integrations."
                        aria-label="Core integrations need to be installed or updated"
                    >
                        <AlertTriangle size={18} />
                    </div>
                )}

                <div className="text-center">
                    <p className="text-base text-slate-500 uppercase font-bold mb-1">Nodes</p>
                    <p className="text-lg font-bold text-slate-900 dark:text-white">{state.node_count || 0}</p>
                </div>

                <div className="flex items-center gap-2">
                    {canUpdate && (
                        <button
                            onClick={(e) => {
                                e.stopPropagation();
                                setSelectedClusterForEdit(cluster);
                                setIsEditModalOpen(true);
                            }}
                            className="dxc-btn-icon"
                            title="Edit Cluster"
                            aria-label="Edit Cluster"
                        >
                            <Edit2 size={18} />
                        </button>
                    )}
                    {canDelete && onDelete && (
                        <button
                            onClick={(e) => onDelete(e, cluster)}
                            className="dxc-btn-icon-danger"
                            title="Delete Cluster"
                            aria-label="Delete Cluster"
                        >
                            <Trash2 size={18} />
                        </button>
                    )}
                    <div className="w-px h-8 bg-slate-200 dark:bg-slate-800 mx-2" />
                    <ChevronRight size={20} className="text-slate-300 dark:text-slate-600" />
                </div>
            </div>
        </React.Fragment>
    );

    return (
        <React.Fragment>
            <GenericListingView
                title="Kubernetes Clusters"
                description="Manage underlying infrastructure compute clusters."
                items={clusters}
                loading={loading}
                fetchItems={fetchClusters}
                deleteItem={deleteCluster}
                getItemState={getClusterState}
                onSelectItem={(cluster) => onSelectCluster(cluster.id)}
                icon={Server}
                entityPath="/k8s_clusters"
                createConfig={{
                    title: "Register New Cluster",
                    buttonText: "New Cluster",
                }}
                searchPlaceholder="Search clusters by title or description..."
                emptyState={{
                    title: "No clusters registered",
                    description: "Register a Kubernetes cluster to start deploying infrastructure.",
                    icon: <Server size={48} className="text-slate-700" />
                }}
                renderSubtitle={renderSubtitle}
                renderBadges={renderBadges}
                renderActions={renderActions}
                deleteModalConfig={{
                    title: "Delete Cluster",
                    message: "Are you sure you want to remove this cluster? Wait, ensure that no projects are actively referencing it!"
                }}
                darkMode={darkMode}
                searchFields={["title", "description"]}
            />

            <Modal
                isOpen={isEditModalOpen}
                onClose={() => {
                    setIsEditModalOpen(false);
                    setSelectedClusterForEdit(null);
                }}
                title="Edit Cluster"
                darkMode={darkMode}
            >
                {selectedClusterForEdit && (
                    <DynamicForm
                        entityPath="/k8s_clusters"
                        mode="edit"
                        initialData={selectedClusterForEdit}
                        darkMode={darkMode}
                        onSuccess={() => {
                            setIsEditModalOpen(false);
                            setSelectedClusterForEdit(null);
                            fetchClusters();
                        }}
                        onCancel={() => {
                            setIsEditModalOpen(false);
                            setSelectedClusterForEdit(null);
                        }}
                    />
                )}
            </Modal>
        </React.Fragment>
    );
};

export default ListingView;
