/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { ArrowLeft, Plus } from 'lucide-react';
import { cn } from '../utils/cn';
import DynamicForm from './DynamicForm';
import PanelCard from './PanelCard';
import { ResourceLoading, ResourceNotFound } from './ResourceRouteState';
import { useResourcePermissions } from '../hooks/usePermissions';

/**
 * Full-page container for creating a new resource, replacing floating modals
 * so complex and multi-section create forms have ample layout space.
 */
const ResourceCreatePage = ({
    title,
    description,
    breadcrumbParent = 'All Items',
    icon: Icon = Plus,
    iconClassName = 'text-blue-400',
    entityPath,
    initialData,
    darkMode = true,
    onBack,
    onSuccess,
    renderExtraActions,
    extraContent,
    banner,
    fieldsetLayout = 'tabs',
    canCreate,
    backLabel = 'Back',
    formTitle = 'Configuration',
    formSubtitle,
    children,
}) => {
    const shouldCheckPerms = canCreate === undefined && Boolean(entityPath);
    const { canCreate: resolvedCanCreate, loading: permsLoading } = useResourcePermissions(entityPath, {
        enabled: shouldCheckPerms,
    });
    const effectiveCanCreate = canCreate !== undefined
        ? canCreate
        : (entityPath ? resolvedCanCreate : true);

    if (shouldCheckPerms && permsLoading) {
        return <ResourceLoading message="Checking permissions..." />;
    }

    if (!effectiveCanCreate) {
        return (
            <ResourceNotFound
                title="Permission Denied"
                description="You do not have permission to create this resource."
                onBack={onBack}
                backLabel={backLabel}
            />
        );
    }

    return (
        <div className="dxc-create-page space-y-5 animate-in fade-in slide-in-from-bottom-2 duration-300">
            <div className="space-y-2">
                {onBack && (
                    <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs sm:text-sm text-slate-500 dark:text-slate-400">
                        <button
                            type="button"
                            onClick={onBack}
                            className="inline-flex items-center gap-1.5 min-h-[32px] px-2 -ml-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-blue-500 transition-colors font-medium"
                        >
                            <ArrowLeft size={14} />
                            <span>{breadcrumbParent}</span>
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
                            <h2 className="text-lg sm:text-xl font-bold tracking-tight text-slate-900 dark:text-white break-words">
                                {title}
                            </h2>
                            {description && (
                                <p className="text-slate-500 dark:text-slate-400 mt-0.5 text-sm">
                                    {description}
                                </p>
                            )}
                        </div>
                    </div>
                    {onBack && (
                        <div className="flex items-center gap-2 shrink-0">
                            <button
                                type="button"
                                onClick={onBack}
                                className="dxc-btn-secondary px-4 py-2 text-sm flex items-center gap-1.5"
                            >
                                <ArrowLeft size={15} />
                                {backLabel}
                            </button>
                        </div>
                    )}
                </div>
            </div>

            {banner}

            <PanelCard
                darkMode={darkMode}
                icon={Icon}
                iconColorClass={iconClassName}
                iconBgClass="bg-blue-500/10"
                title={formTitle}
                subtitle={formSubtitle}
                bodyClassName="p-5 sm:p-6"
            >
                <div className="space-y-5">
                    {extraContent}
                    {children || (
                        <DynamicForm
                            entityPath={entityPath}
                            mode="create"
                            initialData={initialData}
                            darkMode={darkMode}
                            fieldsetLayout={fieldsetLayout}
                            onSuccess={onSuccess}
                            onCancel={onBack}
                            renderExtraActions={renderExtraActions}
                        />
                    )}
                </div>
            </PanelCard>
        </div>
    );
};

export default ResourceCreatePage;
