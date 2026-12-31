/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Box } from 'lucide-react';
import { useCustomApp } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const CustomAppPage = () => (
    <PlatformResourcePage
        useResourceHook={useCustomApp}
        resourcePropName="customApp"
        basePath="/platform/custom-app"
        ListingView={ListingView}
        ServiceView={ServiceView}
        icon={Box}
        listTitle="Custom Apps"
        createTitle="Deploy Custom App"
        serviceLabel="Custom App"
        notFoundTitle="Custom App Deployment Not Found"
        techPreview
    />
);

export default CustomAppPage;
