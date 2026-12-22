/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Database } from 'lucide-react';
import { useDorisDisaggregated } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const DorisDisaggregatedPage = () => (
    <PlatformResourcePage
        useResourceHook={useDorisDisaggregated}
        resourcePropName="doris"
        basePath="/platform/doris-disaggregated"
        ListingView={ListingView}
        ServiceView={ServiceView}
        icon={Database}
        listTitle="Apache Doris (Disaggregated)"
        createTitle="Provision Disaggregated Doris Cluster"
        serviceLabel="Apache Doris (Disaggregated)"
        notFoundTitle="Apache Doris (Disaggregated) Cluster Not Found"
        techPreview
    />
);

export default DorisDisaggregatedPage;
