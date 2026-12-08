import React from 'react';
import { useOutletContext, useParams, useNavigate, useMatch } from 'react-router-dom';
import { Briefcase } from 'lucide-react';
import { useProjects } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const ProjectsPage = () => {
    const context = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/projects/new'));
    const projectsHook = useProjects();

    const handleSelectProject = (projectId) => {
        navigate(`/projects/${projectId}`);
    };

    const handleBack = () => {
        navigate('/projects');
    };

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="Create New Project"
                description="Tenant management and resource isolation."
                breadcrumbParent="Project Registry"
                icon={Briefcase}
                entityPath="/projects"
                darkMode={context?.darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    await projectsHook.fetchProjects?.();
                    context?.refreshProjects?.();
                    navigate(created?.id ? `/projects/${created.id}` : '/projects');
                }}
            />
        );
    }

    if (id) {
        const selectedProject = projectsHook.projects.find(p => String(p.id) === String(id));

        if (!selectedProject) {
            if (projectsHook.loading) {
                return <ResourceLoading message="Loading project..." />;
            }
            return (
                <ResourceNotFound
                    title="Project Not Found"
                    description="The requested project could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                context={context}
                selectedProjectId={selectedProject.id}
                selectedProject={selectedProject}
                onBack={handleBack}
                projectsHook={projectsHook}
            />
        );
    }

    return (
        <ListingView
            context={context}
            projectsHook={projectsHook}
            onSelectProject={handleSelectProject}
        />
    );
};

export default ProjectsPage;
