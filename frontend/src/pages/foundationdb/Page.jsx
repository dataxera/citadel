/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { HardDrive } from 'lucide-react';
import { useFoundationDB } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const FoundationDBPage = () => (
    <PlatformResourcePage
        useResourceHook={useFoundationDB}
        resourcePropName="foundationdb"
        basePath="/platform/foundationdb"
        ListingView={ListingView}
        ServiceView={ServiceView}
        icon={HardDrive}
        listTitle="FoundationDB"
        createTitle="Provision FoundationDB Cluster"
        serviceLabel="FoundationDB"
        notFoundTitle="FoundationDB Cluster Not Found"
        techPreview
    />
);

export default FoundationDBPage;
