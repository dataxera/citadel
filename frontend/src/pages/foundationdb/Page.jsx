/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Link } from 'react-router-dom';
import { HardDrive } from 'lucide-react';
import { useAuth } from '../../providers/AuthProvider';
import { useFoundationDB } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const FoundationDBPage = () => {
    const { featureFlags } = useAuth();

    if (!featureFlags?.enable_doris_disaggregated) {
        return (
            <div id="foundationdb-feature-disabled" className="p-8 max-w-xl mx-auto text-center space-y-4">
                <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">
                    FoundationDB Is Disabled
                </h1>
                <p className="text-sm text-slate-600 dark:text-slate-400">
                    Enable the <code className="font-mono">CITADEL_ENABLE_DORIS_DISAGGREGATED</code> feature flag to access FoundationDB clusters.
                </p>
                <Link
                    to="/"
                    className="inline-flex items-center px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
                >
                    Back to Fleet Overview
                </Link>
            </div>
        );
    }

    return (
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
};

export default FoundationDBPage;
