// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { ArrowLeft, Briefcase, RefreshCcw, Server } from 'lucide-react';
import { cn } from '../../utils/cn';
import StatusBadge from '../StatusBadge';

/**
 * Standardized status badge pill used in service detail headers.
 */
export const ServiceStatusBadge = ({ status }) => <StatusBadge status={status} />;

/**
 * Shared header banner for service detail views (PlatformServiceView, DataPlatforms, etc.).
 */
const ServiceDetailHeader = ({
    icon: Icon,
    iconClassName = 'text-blue-400',
    title,
    status,
    titleBadges,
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
        <div className="space-y-2">
            {onBack && (
                <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs sm:text-sm text-slate-500 dark:text-slate-400">
                    <button
                        type="button"
                        onClick={onBack}
                        className="inline-flex items-center gap-1.5 min-h-[32px] px-2 -ml-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-blue-500 transition-colors font-medium"
                    >
                        <ArrowLeft size={14} />
                        <span>All Items</span>
                    </button>
                    <span aria-hidden="true">/</span>
                    <span className="font-semibold text-slate-700 dark:text-slate-200 truncate">{title}</span>
                </nav>
            )}
            <div className="dxc-page-header">
            <div className="flex gap-3 items-center min-w-0">
                <div className={cn('dxc-icon-box w-10 h-10 shrink-0', iconClassName)}>
                    {Icon && <Icon size={20} />}
                </div>
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
                        <h2 className="text-lg sm:text-xl font-bold tracking-tight text-slate-900 dark:text-white break-words">
                            {title}
                        </h2>
                        {status && <ServiceStatusBadge status={status} />}
                        {titleBadges}
                    </div>
                    <div className="flex flex-wrap items-center gap-2.5 mt-1.5">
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
                        className="dxc-btn-secondary px-4 py-2 text-sm flex items-center gap-2"
                    >
                        <RefreshCcw size={15} className={isRefreshing ? 'animate-spin' : ''} />
                        {isRefreshing ? 'Refreshing...' : 'Refresh'}
                    </button>
                )}
                {onBack && (
                    <button
                        type="button"
                        onClick={onBack}
                        className="dxc-btn-secondary px-4 py-2 text-sm"
                    >
                        {backLabel === 'BACK TO LIST' ? 'Back to List' : backLabel}
                    </button>
                )}
            </div>
        </div>
        </div>
    );
};

export default ServiceDetailHeader;
