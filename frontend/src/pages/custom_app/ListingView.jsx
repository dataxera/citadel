/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Box } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';
import PlatformListingSubtitle from '../../components/PlatformListingSubtitle';

const ListingView = ({ darkMode, selectedProject, projects = [], onSelectPlatform, customApp }) => {
    const { platforms, loading, fetchPlatforms, getPlatformState } = customApp;

    const renderSubtitle = (platform, state) => (
        <PlatformListingSubtitle platform={platform} state={state} projects={projects} />
    );

    const renderBadges = (platform, state) => {
        const badges = [];
        if (platform.container_url) {
            badges.push({ text: platform.container_url, variant: 'dxc-badge-neutral' });
        }
        if (state.message) {
            badges.push({ text: state.message, variant: 'dxc-badge-info' });
        }
        return badges;
    };

    return (
        <GenericListingView
            title="Custom Apps"
            description="Deploy any single-container web application with HTTP ingress and optional LoadBalancer"
            items={platforms}
            loading={loading}
            fetchItems={fetchPlatforms}
            getItemState={getPlatformState}
            onSelectItem={(platform) => onSelectPlatform(platform.id, 'connect')}
            onEditItem={(platform) => onSelectPlatform(platform.id, 'configure')}
            icon={Box}
            entityPath="/platform/custom-app"
            createConfig={{
                title: 'Deploy Custom App',
                buttonText: 'NEW CUSTOM APP',
            }}
            searchPlaceholder="Search Custom Apps..."
            emptyState={{
                title: 'No custom apps found',
                description: selectedProject
                    ? `No Custom Apps in ${selectedProject.name}.`
                    : 'Deploy your first single-container web application to get started.',
                icon: <Box size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            darkMode={darkMode}
            selectedProject={selectedProject}
        />
    );
};

export default ListingView;
