import React from 'react';
import { Database } from 'lucide-react';
import { usePgSql } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const PgSqlPage = () => (
    <PlatformResourcePage
        useResourceHook={usePgSql}
        resourcePropName="pgsql"
        basePath="/platform/pgsql"
        ListingView={ListingView}
        ServiceView={ServiceView}
        icon={Database}
        listTitle="PostgreSQL Clusters"
        createTitle="Provision PGSQL Cluster"
        createDescription="High-availability PostgreSQL managed on Kubernetes"
        serviceLabel="PostgreSQL"
        notFoundTitle="PostgreSQL Cluster Not Found"
    />
);

export default PgSqlPage;
