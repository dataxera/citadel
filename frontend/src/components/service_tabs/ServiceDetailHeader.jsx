// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Briefcase, RefreshCcw, Server } from 'lucide-react';
import { cn } from '../../utils/cn';
import { getStatusStyle } from '../../utils/statusStyles';

/**
 * Standardized status badge pill used in service detail headers.
 */
export const ServiceStatusBadge = ({ status }) => {
    const { badge } = getStatusStyle(status);
    return (
        <span className={cn(badge)}>
            {(status || 'unknown').toUpperCase()}
        </span>
    );
};

/**
 * Shared header banner for service detail views (PlatformServiceView, DataPlatforms, etc.).
 */
const ServiceDetailHeader = ({
    icon: Icon,
    iconClassName = 'text-blue-400',
    title,
    status,
    instanceName,
    projectLabel,
    metaContent,
    extraActions,
    onRefresh,
    isRefreshing = false,
    onBack,
    backLabel = 'BACK TO LIST',
}) => {
    return (
        <div className="dxc-page-header">
            <div className="flex gap-4 items-center min-w-0">
                <div className={cn('dxc-icon-box w-12 h-12 sm:w-16 sm:h-16 shrink-0', iconClassName)}>
                    {Icon && <Icon size={28} />}
                </div>
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2 sm:gap-3">
                        <h2 className="text-2xl sm:text-3xl md:text-4xl font-bold tracking-tight text-slate-900 dark:text-white break-words">
                            {title}
                        </h2>
                        {status && <ServiceStatusBadge status={status} />}
                    </div>
                    <div className="flex flex-wrap items-center gap-3 mt-2">
                        {instanceName && (
                            <span
                                className="dxc-instance-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold font-mono bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 shrink-0"
                                title={`Instance: ${instanceName}`}
                            >
                                <Server size={12} />
                                <span>{instanceName}</span>
                            </span>
                        )}
                        {projectLabel && (
                            <span
                                className="dxc-project-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/20 shrink-0"
                                title={`Project: ${projectLabel}`}
                            >
                                <Briefcase size={12} />
                                <span>{projectLabel}</span>
                            </span>
                        )}
                        {metaContent}
                    </div>
                </div>
            </div>
            <div className="flex flex-wrap gap-2 sm:gap-3 shrink-0">
                {extraActions}
                {onRefresh && (
                    <button
                        type="button"
                        onClick={onRefresh}
                        disabled={isRefreshing}
                        className="dxc-btn-secondary px-4 py-2 sm:px-6 sm:py-2.5 text-sm sm:text-base flex items-center gap-2"
                    >
                        <RefreshCcw size={16} className={isRefreshing ? 'animate-spin' : ''} />
                        {isRefreshing ? 'REFRESHING...' : 'REFRESH'}
                    </button>
                )}
                {onBack && (
                    <button
                        type="button"
                        onClick={onBack}
                        className="dxc-btn-secondary px-4 py-2 sm:px-6 sm:py-2.5 text-sm sm:text-base"
                    >
                        {backLabel}
                    </button>
                )}
            </div>
        </div>
    );
};

export default ServiceDetailHeader;
