/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useOutletContext, useParams, useNavigate, useSearchParams, useMatch } from 'react-router-dom';
import { ResourceLoading, ResourceNotFound } from './ResourceRouteState';
import { DEFAULT_SERVICE_TAB } from './service_tabs';
import PrerequisiteBanner from './PrerequisiteBanner';
import TechPreviewBanner from './TechPreviewBanner';
import ResourceCreatePage from './ResourceCreatePage';

/**
 * Shared route controller for platform service pages that separates the listing view
 * (`basePath`), the create page (`basePath/new`), and the individual deployment view (`basePath/:id`).
 */
const PlatformResourcePage = (props) => {
    const {
        useResourceHook,
        resourcePropName,
        basePath,
        entityPath = basePath,
        ListingView,
        ServiceView,
        CreateView,
        icon,
        listTitle = 'All Items',
        createTitle = 'Create Deployment',
        createDescription,
        notFoundTitle = 'Deployment Not Found',
        notFoundDescription = 'The requested deployment could not be found or may have been deleted.',
        techPreview = false,
    } = props;
    const { darkMode, selectedProject, projects = [] } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch(`${basePath}/new`));
    const resource = useResourceHook();

    const handleSelectPlatform = (platformId, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`${basePath}/${platformId}${suffix}`);
    };

    const handleBack = () => {
        navigate(basePath);
    };

    const handleCreateSuccess = async (created) => {
        if (resource.fetchPlatforms) {
            await resource.fetchPlatforms();
        }
        if (created?.id) {
            navigate(`${basePath}/${created.id}`);
        } else {
            navigate(basePath);
        }
    };

    if (isCreateRoute) {
        if (CreateView) {
            const createProps = {
                darkMode,
                selectedProject,
                projects,
                onBack: handleBack,
                onSuccess: handleCreateSuccess,
                [resourcePropName]: resource,
            };
            return <CreateView {...createProps} />;
        }

        return (
            <ResourceCreatePage
                title={createTitle}
                description={createDescription}
                breadcrumbParent={listTitle}
                icon={icon}
                entityPath={entityPath}
                initialData={{ project_id: selectedProject?.id }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={handleCreateSuccess}
                banner={<PrerequisiteBanner projects={projects} serviceLabel={props.serviceLabel || 'this service'} />}
            />
        );
    }

    if (id) {
        const selectedPlatform = resource.platforms.find(p => String(p.id) === String(id));

        if (!selectedPlatform) {
            if (resource.loading) {
                return <ResourceLoading message="Loading deployment..." />;
            }
            return (
                <ResourceNotFound
                    title={notFoundTitle}
                    description={notFoundDescription}
                    onBack={handleBack}
                />
            );
        }

        const serviceProps = {
            darkMode,
            selectedPlatformId: selectedPlatform.id,
            selectedPlatform,
            projects,
            onBack: handleBack,
            initialTab: searchParams.get('tab') || DEFAULT_SERVICE_TAB,
            [resourcePropName]: resource,
        };

        return <ServiceView {...serviceProps} />;
    }

    const listingProps = {
        darkMode,
        selectedProject,
        projects,
        onSelectPlatform: handleSelectPlatform,
        [resourcePropName]: resource,
    };

    return (
        <>
            <PrerequisiteBanner projects={projects} serviceLabel={props.serviceLabel || 'this service'} />
            {techPreview && (
                <TechPreviewBanner serviceLabel={props.serviceLabel || listTitle} />
            )}
            <ListingView {...listingProps} />
        </>
    );
};

export default PlatformResourcePage;
