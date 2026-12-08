// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { Zap } from 'lucide-react';
import DynamicForm from '../DynamicForm';
import PanelCard from '../PanelCard';

/**
 * Common "Configuration" tab for service views.
 * Wraps DynamicForm in edit mode inside a standard panel layout.
 */
const ConfigurationTab = ({
    darkMode = true,
    entityPath,
    initialData,
    title = 'Configuration',
    icon = Zap,
    onCancel,
    onSuccess,
    extraContent = null,
    renderExtraActions,
}) => (
    <PanelCard
        darkMode={darkMode}
        icon={icon}
        iconColorClass="text-indigo-400"
        iconBgClass="bg-indigo-500/10"
        title={title}
        className="dxc-configuration-tab animate-in fade-in slide-in-from-top-4 duration-500"
        bodyClassName="px-5 py-4 space-y-4"
    >
        {extraContent}
        <DynamicForm
            entityPath={entityPath}
            mode="edit"
            initialData={initialData}
            darkMode={darkMode}
            onCancel={onCancel}
            onSuccess={onSuccess}
            renderExtraActions={renderExtraActions}
        />
    </PanelCard>
);

export default ConfigurationTab;
