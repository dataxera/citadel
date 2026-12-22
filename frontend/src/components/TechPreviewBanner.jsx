/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { FlaskConical } from 'lucide-react';

/**
 * Banner displayed on a platform service's main listing page when that service
 * is marked as Tech Preview.
 */
const TechPreviewBanner = ({ serviceLabel = 'This service' }) => (
    <div
        id="platform-tech-preview-banner"
        role="status"
        className="tech-preview-banner mb-5 p-4 rounded-2xl bg-violet-500/10 border border-violet-500/30 flex items-start gap-3.5"
    >
        <div className="p-2 rounded-xl bg-violet-500/20 text-violet-600 dark:text-violet-300 shrink-0">
            <FlaskConical size={18} />
        </div>
        <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-bold uppercase tracking-wider bg-violet-500/20 text-violet-700 dark:text-violet-200 border border-violet-500/30">
                    Tech Preview
                </span>
                <h3 className="text-sm font-bold text-violet-900 dark:text-violet-200">
                    {serviceLabel} is in Tech Preview
                </h3>
            </div>
            <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 mt-1 leading-relaxed">
                Features, configuration schemas, and upgrade paths may change before general availability and are not yet recommended for production workloads.
            </p>
        </div>
    </div>
);

export default TechPreviewBanner;
