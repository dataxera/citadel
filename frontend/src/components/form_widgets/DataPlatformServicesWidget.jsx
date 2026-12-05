/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useNavigate } from 'react-router-dom';
import { ExternalLink, Layers } from 'lucide-react';
import { cn } from '../../utils/cn';

/**
 * Read-only structured widget for rendering the list of services
 * belonging to a deployed DataPlatform in DynamicForm.
 */
const DataPlatformServicesWidget = ({ value, darkMode }) => {
    const navigate = useNavigate();
    const services = Array.isArray(value) ? value : [];

    if (services.length === 0) {
        return (
            <div
                className={cn(
                    'p-4 rounded-xl border text-sm text-slate-500',
                    darkMode ? 'bg-slate-950/60 border-slate-800' : 'bg-slate-50 border-slate-200'
                )}
            >
                No services attached to this Data Platform.
            </div>
        );
    }

    return (
        <div
            className={cn(
                'rounded-xl border divide-y',
                darkMode
                    ? 'bg-slate-950/60 border-slate-800 divide-slate-800'
                    : 'bg-slate-50 border-slate-200 divide-slate-200'
            )}
        >
            {services.map((svc, idx) => (
                <div
                    key={`${svc.step_key || svc.service_key}-${svc.id ?? idx}`}
                    className="px-4 py-3 flex flex-wrap items-center justify-between gap-3"
                >
                    <div className="flex items-center gap-3 min-w-0">
                        <span className="w-7 h-7 rounded-lg bg-blue-500/15 text-blue-500 text-xs font-bold flex items-center justify-center shrink-0">
                            {idx + 1}
                        </span>
                        <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-sm font-bold text-slate-900 dark:text-white">
                                    {svc.title || svc.name}
                                </span>
                                {svc.label && (
                                    <span className="dxc-badge dxc-badge-neutral text-xs">
                                        {svc.label}
                                    </span>
                                )}
                            </div>
                            <div className="text-xs font-mono text-slate-500 truncate">
                                {svc.name}
                            </div>
                        </div>
                    </div>

                    {svc.route ? (
                        <button
                            type="button"
                            onClick={() => navigate(svc.route)}
                            className="text-xs font-semibold text-blue-500 hover:text-blue-600 inline-flex items-center gap-1 shrink-0"
                        >
                            Open Service
                            <ExternalLink size={13} />
                        </button>
                    ) : (
                        <Layers size={14} className="text-slate-400 shrink-0" />
                    )}
                </div>
            ))}
        </div>
    );
};

export default DataPlatformServicesWidget;
