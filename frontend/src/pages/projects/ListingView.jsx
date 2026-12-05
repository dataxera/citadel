import React, { useState } from 'react';
import { Briefcase, AlertTriangle, Edit2, Trash2, ChevronRight } from 'lucide-react';
import Modal from '../../components/Modal';
import DynamicForm from '../../components/DynamicForm';
import GenericListingView from '../../components/GenericListingView';
import { useK8sClusters } from '../../hooks/useResources';
import { projectNeedsIntegrationSync } from './projectIntegrations';

const ListingView = ({ context, projectsHook, onSelectProject }) => {
    const { darkMode, refreshProjects } = context;
    const { projects, loading, deleteProject, fetchProjects, getProjectState } = projectsHook;
    const { clusters } = useK8sClusters();
    const [isEditModalOpen, setIsEditModalOpen] = useState(false);
    const [selectedProjectForEdit, setSelectedProjectForEdit] = useState(null);

    const renderSubtitle = (proj) => (
        <span>{proj.description}</span>
    );

    const renderBadges = (proj) => (
        proj.k8s_cluster_id ? [
            {
                text: clusters.find(c => c.id === proj.k8s_cluster_id)?.title || `Cluster ID: ${proj.k8s_cluster_id}`,
                variant: "dxc-badge-neutral"
            }
        ] : []
    );

    const renderActions = (proj, state, { onDelete, canUpdate, canDelete }) => {
        const resourceCount = (state.pgsql || 0) + (state.trino || 0) + (state.airflow || 0);

        return (
            <div className="flex items-center gap-12">
                {projectNeedsIntegrationSync(proj, state) && (
                    <div
                        className="project-integration-alert flex items-center justify-center p-2 rounded-lg bg-amber-500/10 text-amber-500 border border-amber-500/20"
                        title="Project integrations need to be installed or updated. Open project to sync integrations."
                        aria-label="Project integrations need to be installed or updated"
                    >
                        <AlertTriangle size={18} />
                    </div>
                )}

                <div className="text-center">
                    <p className="text-base text-slate-500 uppercase font-bold mb-1">Resources</p>
                    <p className="text-lg font-bold text-slate-900 dark:text-white">{resourceCount}</p>
                </div>

                <div className="flex items-center gap-2">
                    {canUpdate && (
                        <button
                            onClick={(e) => {
                                e.stopPropagation();
                                setSelectedProjectForEdit(proj);
                                setIsEditModalOpen(true);
                            }}
                            className="dxc-btn-icon p-2"
                            title="Edit"
                        >
                            <Edit2 size={18} />
                        </button>
                    )}
                    {canDelete && onDelete && (
                        <button
                            onClick={(e) => onDelete(e, proj)}
                            className="dxc-btn-icon-danger p-2"
                            title="Delete"
                        >
                            <Trash2 size={18} />
                        </button>
                    )}
                    <div className="w-px h-8 bg-slate-200 dark:bg-slate-800 mx-2" />
                    <ChevronRight size={20} className="text-slate-300 dark:text-slate-600" />
                </div>
            </div>
        );
    };

    return (
        <React.Fragment>
            <GenericListingView
                title="Project Registry"
                description="Tenant management and resource isolation."
                items={projects}
                loading={loading}
                fetchItems={fetchProjects}
                deleteItem={async (id, typedName) => {
                    await deleteProject(id, typedName);
                    refreshProjects?.();
                }}
                getItemState={getProjectState}
                onSelectItem={(proj) => onSelectProject(proj.id)}
                icon={Briefcase}
                entityPath="/projects"
                createConfig={{
                    title: "Create New Project",
                    buttonText: "New Project",
                    onSuccess: () => {
                        refreshProjects?.();
                    }
                }}
                searchPlaceholder="Search projects by title or description..."
                emptyState={{
                    title: "No projects found",
                    description: "Create a new project to start managing resources.",
                    icon: <Briefcase size={48} className="text-slate-700" />
                }}
                renderSubtitle={renderSubtitle}
                renderBadges={renderBadges}
                renderActions={renderActions}
                deleteModalConfig={{
                    title: "Delete Project",
                    message: "Are you sure you want to delete this project? All associated resources will be permanently removed."
                }}
                darkMode={darkMode}
                searchFields={["title", "description"]}
            />

            <Modal
                isOpen={isEditModalOpen}
                onClose={() => {
                    setIsEditModalOpen(false);
                    setSelectedProjectForEdit(null);
                }}
                title="Edit Project"
                darkMode={darkMode}
            >
                {selectedProjectForEdit && (
                    <DynamicForm
                        entityPath="/projects"
                        mode="edit"
                        initialData={selectedProjectForEdit}
                        darkMode={darkMode}
                        onSuccess={() => {
                            setIsEditModalOpen(false);
                            setSelectedProjectForEdit(null);
                            fetchProjects();
                            refreshProjects?.();
                        }}
                        onCancel={() => {
                            setIsEditModalOpen(false);
                            setSelectedProjectForEdit(null);
                        }}
                    />
                )}
            </Modal>
        </React.Fragment>
    );
};

export default ListingView;
