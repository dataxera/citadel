/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Link } from 'react-router-dom';
import { Database } from 'lucide-react';
import { useAuth } from '../../providers/AuthProvider';
import { useDorisDisaggregated } from '../../hooks/useResources';
import PlatformResourcePage from '../../components/PlatformResourcePage';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const DorisDisaggregatedPage = () => {
    const { featureFlags } = useAuth();

    if (!featureFlags?.enable_doris_disaggregated) {
        return (
            <div id="doris-disaggregated-feature-disabled" className="p-8 max-w-xl mx-auto text-center space-y-4">
                <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">
                    Apache Doris (Disaggregated) Is Disabled
                </h1>
                <p className="text-sm text-slate-600 dark:text-slate-400">
                    Enable the <code className="font-mono">CITADEL_ENABLE_DORIS_DISAGGREGATED</code> feature flag to access disaggregated Doris clusters.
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
};

export default DorisDisaggregatedPage;
