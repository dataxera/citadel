/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { cn } from '../utils/cn';
import { getStatusStyle } from '../utils/statusStyles';

/**
 * Shared semantic status badge pill powered by getStatusStyle.
 *
 * @param {object} props
 * @param {string} [props.status] - Raw status string (e.g. 'online', 'active', 'pending', 'error').
 * @param {string} [props.label] - Optional custom label; defaults to uppercase status or 'UNKNOWN'.
 * @param {boolean} [props.showDot] - Whether to render a small colored status dot before the label.
 * @param {string} [props.className] - Additional CSS classes.
 */
const StatusBadge = ({ status, label, showDot = false, className }) => {
    const { badge, dot } = getStatusStyle(status);
    const displayLabel = label ?? (status || 'unknown').toUpperCase();

    return (
        <span className={cn(badge, showDot && 'gap-1.5', className)}>
            {showDot && <span className={cn('w-1.5 h-1.5 rounded-full shrink-0', dot)} />}
            {displayLabel}
        </span>
    );
};

export default StatusBadge;
