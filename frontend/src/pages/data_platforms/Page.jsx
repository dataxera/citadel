/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useNavigate, useOutletContext, useParams } from 'react-router-dom';
import ListingView from './ListingView';
import DetailView from './DetailView';

/**
 * Route controller for /data-platforms and /data-platforms/:id.
 */
const DataPlatformsPage = () => {
    const { darkMode, selectedProject, projects = [] } = useOutletContext() || {};
    const { id } = useParams();
    const navigate = useNavigate();

    if (id) {
        return (
            <DetailView
                platformId={id}
                onBack={() => navigate('/data-platforms')}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            projects={projects}
            onSelectPlatform={(platformId) => navigate(`/data-platforms/${platformId}`)}
        />
    );
};

export default DataPlatformsPage;
