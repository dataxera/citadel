import React from 'react';
import { Server } from 'lucide-react';
import { useTrino } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const TrinoPage = () => (
    <PlatformResourcePage
        useResourceHook={useTrino}
        resourcePropName="trino"
        basePath="/platform/trino"
        ListingView={ListingView}
        ServiceView={ServiceView}
        icon={Server}
        listTitle="Trino Clusters"
        createTitle="Provision Trino Cluster"
        serviceLabel="Trino"
        notFoundTitle="Trino Cluster Not Found"
    />
);

export default TrinoPage;
