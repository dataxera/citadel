/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React from 'react';
import { useOutletContext, useMatch, useNavigate } from 'react-router-dom';
import { Users } from 'lucide-react';
import { useUsers } from '../../hooks/useResources';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import ListingView from './ListingView';

const UsersPage = () => {
    const { darkMode } = useOutletContext();
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch('/users/new'));
    const usersHook = useUsers();

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="Create Local User"
                description="Manage local users, administrators, credentials, and permissions for the management platform."
                breadcrumbParent="Local User Management"
                icon={Users}
                entityPath="/users"
                initialData={{
                    is_active: true,
                    is_superadmin: false,
                }}
                darkMode={darkMode}
                onBack={() => navigate('/users')}
                onSuccess={async () => {
                    await usersHook.fetchUsers?.();
                    navigate('/users');
                }}
            />
        );
    }

    return (
        <ListingView
            darkMode={darkMode}
            usersHook={usersHook}
        />
    );
};

export default UsersPage;
