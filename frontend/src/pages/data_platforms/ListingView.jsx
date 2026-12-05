/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Briefcase, Layers, Rocket } from 'lucide-react';
import apiClient from '../../services/api';
import GenericListingView from '../../components/GenericListingView';

/**
 * Listing view for deployed Data Platforms using the standard GenericListingView template.
 */
const ListingView = ({ darkMode, selectedProject, projects = [], onSelectPlatform }) => {
    const navigate = useNavigate();
    const [items, setItems] = useState([]);
    const [loading, setLoading] = useState(true);

    const fetchItems = useCallback(async () => {
        setLoading(true);
        try {
            const headers = selectedProject?.id
                ? { 'X-Project-ID': String(selectedProject.id) }
                : {};
            const res = await apiClient.get('/data-platforms', { headers });
            setItems(res.data?.data || []);
        } catch (err) {
            console.error('Failed to load data platforms:', err);
        } finally {
            setLoading(false);
        }
    }, [selectedProject?.id]);

    useEffect(() => {
        fetchItems();
    }, [fetchItems]);

    const deleteItem = async (id, typedName) => {
        await apiClient.delete(`/data-platforms/${id}`, {
            headers: { 'X-RESOURCE-NAME': typedName },
        });
    };

    const renderSubtitle = (item) => {
        const project = projects.find((p) => String(p.id) === String(item.project_id));
        const serviceCount = (item.services || []).length;
        return (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500 mt-1">
                <span className="font-mono">{item.name}</span>
                {project && (
                    <span className="inline-flex items-center gap-1">
                        <Briefcase size={14} className="text-slate-400" />
                        {project.title || project.name}
                    </span>
                )}
                <span>Blueprint: {item.blueprint_id}</span>
                <span>{serviceCount} {serviceCount === 1 ? 'service' : 'services'}</span>
            </div>
        );
    };

    const renderBadges = (item) => [
        {
            text: (item.size_preset || 'dev').toUpperCase(),
            variant: 'dxc-badge-info',
        },
    ];

    return (
        <GenericListingView
            title="Data Platforms"
            description="Unified view of deployed data platform suites and their services"
            items={items}
            loading={loading}
            fetchItems={fetchItems}
            deleteItem={deleteItem}
            onSelectItem={(item) => onSelectPlatform(item.id)}
            icon={Layers}
            entityPath="/data-platforms"
            createConfig={{
                buttonText: 'New Data Platform',
                onClick: () => navigate('/getting-started'),
            }}
            searchPlaceholder="Search data platforms..."
            emptyState={{
                title: 'No data platforms found',
                description: selectedProject
                    ? `No data platforms in ${selectedProject.name}.`
                    : 'Deploy your first data platform using the Quickstart Wizard.',
                icon: <Layers size={48} className="text-slate-700" />,
                children: (
                    <button
                        type="button"
                        onClick={() => navigate('/getting-started')}
                        className="dxc-btn-primary px-5 py-2.5 mt-4 inline-flex items-center gap-2"
                    >
                        <Rocket size={16} />
                        LAUNCH QUICKSTART WIZARD
                    </button>
                ),
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            darkMode={darkMode}
            selectedProject={selectedProject}
        />
    );
};

export default ListingView;
