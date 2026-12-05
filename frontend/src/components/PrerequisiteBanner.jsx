/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, Briefcase, Rocket, Server } from 'lucide-react';

/**
 * Contextual prerequisite banner displayed on platform service pages when
 * no Projects (or underlying Kubernetes Clusters) exist yet.
 */
const PrerequisiteBanner = ({ projects = [], serviceLabel = 'this platform service' }) => {
    const navigate = useNavigate();

    if (projects.length > 0) {
        return null;
    }

    return (
        <div
            id="platform-prerequisite-banner"
            className="mb-6 p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
        >
            <div className="flex items-start gap-3.5">
                <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 shrink-0">
                    <AlertCircle size={20} />
                </div>
                <div>
                    <h3 className="text-base font-bold text-amber-900 dark:text-amber-300">
                        Setup Required Before Deploying {serviceLabel}
                    </h3>
                    <p className="text-sm text-slate-600 dark:text-slate-300 mt-1 leading-relaxed">
                        Platform services are deployed into a <strong>Project</strong> bound to a registered{' '}
                        <strong>Kubernetes Cluster</strong>. Register a cluster, sync its core integrations, and create a project first—or use the Quickstart Wizard.
                    </p>
                </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
                <button
                    id="prereq-clusters-btn"
                    type="button"
                    onClick={() => navigate('/k8s_clusters')}
                    className="dxc-btn-secondary px-3.5 py-2 text-sm font-semibold flex items-center gap-1.5"
                >
                    <Server size={15} />
                    1. K8s Clusters
                </button>
                <button
                    id="prereq-projects-btn"
                    type="button"
                    onClick={() => navigate('/projects')}
                    className="dxc-btn-secondary px-3.5 py-2 text-sm font-semibold flex items-center gap-1.5"
                >
                    <Briefcase size={15} />
                    2. Projects
                </button>
                <button
                    id="prereq-wizard-btn"
                    type="button"
                    onClick={() => navigate('/getting-started')}
                    className="dxc-btn-primary px-3.5 py-2 text-sm font-semibold flex items-center gap-1.5"
                >
                    <Rocket size={15} />
                    Quickstart Wizard
                </button>
            </div>
        </div>
    );
};

export default PrerequisiteBanner;
