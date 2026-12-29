/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { FlaskConical } from 'lucide-react';

/**
 * Compact pill badge displayed on listing pages for features or services in Tech Preview.
 */
const TechPreviewBanner = ({ serviceLabel }) => (
    <div className="mb-3 flex items-center">
        <span
            id="platform-tech-preview-banner"
            role="status"
            title={serviceLabel ? `${serviceLabel} is in Tech Preview` : 'Tech Preview'}
            className="tech-preview-banner inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wider bg-violet-500/15 text-violet-700 dark:text-violet-200 border border-violet-500/30"
        >
            <FlaskConical size={12} className="shrink-0" />
            Tech Preview
        </span>
    </div>
);

export default TechPreviewBanner;
