/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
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
        notFoundTitle="Custom App Deployment Not Found"
    />
);

export default CustomAppPage;
