// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { cn } from '../utils/cn';

/**
 * Shared titled panel card primitive used across service tabs, connection blocks,
 * configuration, version history, and danger zone sections.
 */
const PanelCard = ({
    as = 'div',
    id,
    darkMode = true,
    icon: Icon,
    iconColorClass = 'text-emerald-500',
    iconBgClass = 'bg-emerald-500/10',
    title,
    subtitle,
    headerRight,
    variant = 'default',
    className,
    headerClassName,
    bodyClassName = 'p-4',
    children,
}) => {
    const isDanger = variant === 'danger';

    return React.createElement(
        as,
        {
            id,
            className: cn(
                'dxc-panel',
                isDanger && 'border-rose-500/20',
                className
            ),
        },
        <>
            <div
                className={cn(
                    'px-4 py-2.5 border-b flex items-center justify-between gap-4 flex-wrap',
                    isDanger
                        ? 'bg-rose-500/5 border-rose-500/10'
                        : darkMode
                            ? 'border-slate-800 bg-slate-950/30'
                            : 'border-slate-200 bg-slate-50',
                    headerClassName
                )}
            >
                <div className="flex items-center gap-2.5 min-w-0 flex-1">
                    {Icon && (
                        <div
                            className={cn(
                                'p-1.5 rounded-lg shrink-0',
                                isDanger ? 'bg-rose-500/10 text-rose-500' : cn(iconBgClass, iconColorClass)
                            )}
                        >
                            <Icon size={16} />
                        </div>
                    )}
                    <div className="min-w-0">
                        <h4
                            className={cn(
                                'text-sm font-semibold leading-none truncate',
                                isDanger ? 'text-rose-500' : 'text-slate-900 dark:text-white'
                            )}
                        >
                            {title}
                        </h4>
                        {subtitle && (
                            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate">
                                {subtitle}
                            </p>
                        )}
                    </div>
                </div>
                {headerRight && (
                    <div className="flex items-center gap-2 shrink-0">
                        {headerRight}
                    </div>
                )}
            </div>
            <div className={bodyClassName}>
                {children}
            </div>
        </>
    );
};

export default PanelCard;
