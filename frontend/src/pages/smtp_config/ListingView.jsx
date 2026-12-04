// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { Mail, Radio, CheckCircle2, XCircle } from 'lucide-react';
import Modal from '../../components/Modal';
import DynamicForm from '../../components/DynamicForm';
import GenericListingView from '../../components/GenericListingView';
import { cn } from '../../utils/cn';
import { useNotification } from '../../providers/NotificationProvider';

const ENCRYPTION_LABELS = {
    none: 'Plain',
    starttls: 'STARTTLS',
    tls: 'SSL/TLS',
};

const ListingView = ({
    darkMode,
    selectedProject,
    smtpConfigsHook,
}) => {
    const { configs, loading, deleteConfig, fetchConfigs, testConnection } = smtpConfigsHook;
    const { showSuccess } = useNotification();

    const [editItem, setEditItem] = useState(null);
    const [testResult, setTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const runTestConnection = async (formData) => {
        setTestingConnection(true);
        setTestResult(null);
        try {
            const result = await testConnection({
                ...formData,
                config_id: editItem?.id,
            });
            const successMsg = result.message || 'Connection successful!';
            setTestResult({
                success: true,
                message: successMsg,
            });
            showSuccess(successMsg);
        } catch (err) {
            setTestResult({
                success: false,
                message: err.response?.data?.detail?.msg || err.message || 'Connection failed',
            });
        } finally {
            setTestingConnection(false);
        }
    };

    const renderSubtitle = (config) => (
        <span>{config.host}:{config.port} ({config.from_email})</span>
    );

    const renderBadges = (config) => ([
        {
            text: ENCRYPTION_LABELS[config.encryption] || (config.encryption || 'STARTTLS').toUpperCase(),
            variant: 'dxc-badge-neutral',
        },
    ]);

    return (
        <>
            <GenericListingView
                title="SMTP Configuration"
                description="Manage SMTP mail server connections for sending notifications and alerts across platforms."
                items={configs}
                loading={loading}
                fetchItems={fetchConfigs}
                deleteItem={deleteConfig}
                onSelectItem={(config) => setEditItem(config)}
                onEditItem={(config) => setEditItem(config)}
                icon={Mail}
                entityPath="/smtp_configs"
                createConfig={{
                    title: 'New SMTP Config',
                    buttonText: 'NEW CONFIG',
                    initialData: {
                        port: 587,
                        encryption: 'starttls',
                        verify_ssl: true,
                    },
                    onClose: () => setTestResult(null),
                    renderExtraActions: (formData) => (
                        <button
                            type="button"
                            onClick={() => runTestConnection(formData)}
                            disabled={testingConnection}
                            className="dxc-btn-secondary px-6 py-4"
                        >
                            {testingConnection ? <Radio className="animate-pulse" size={18} /> : <Radio size={18} />}
                            TEST CONNECTION
                        </button>
                    ),
                    extraContent: testResult && (
                        <div className={cn(
                            'p-4 rounded-xl border flex items-center gap-3 text-sm font-bold',
                            testResult.success
                                ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600'
                                : 'bg-rose-500/10 border-rose-500/20 text-rose-600',
                        )}
                        >
                            {testResult.success ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
                            {testResult.message}
                        </div>
                    ),
                }}
                searchPlaceholder="Search SMTP configs..."
                emptyState={{
                    title: 'No SMTP configurations found',
                    description: 'Create your first SMTP configuration to enable email notifications.',
                    icon: <Mail size={48} className="text-slate-700" />,
                }}
                renderSubtitle={renderSubtitle}
                renderBadges={renderBadges}
                deleteModalConfig={{
                    title: 'Delete SMTP Configuration',
                    message: 'Are you sure you want to delete this SMTP configuration? Platforms relying on it will no longer be able to send emails.',
                }}
                darkMode={darkMode}
                selectedProject={selectedProject}
                searchFields={['name', 'title', 'host', 'from_email']}
            />

            <Modal
                isOpen={!!editItem}
                onClose={() => {
                    setEditItem(null);
                    setTestResult(null);
                }}
                title="Edit SMTP Config"
                darkMode={darkMode}
            >
                <div className="space-y-4">
                    {testResult && (
                        <div className={cn(
                            'p-4 rounded-xl border flex items-center gap-3 text-sm font-bold',
                            testResult.success
                                ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-600'
                                : 'bg-rose-500/10 border-rose-500/20 text-rose-600',
                        )}
                        >
                            {testResult.success ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
                            {testResult.message}
                        </div>
                    )}
                    {editItem && (
                        <DynamicForm
                            entityPath="/smtp_configs"
                            mode="edit"
                            darkMode={darkMode}
                            initialData={editItem}
                            onSuccess={() => {
                                fetchConfigs();
                                setEditItem(null);
                            }}
                            onCancel={() => setEditItem(null)}
                            renderExtraActions={(formData) => (
                                <button
                                    type="button"
                                    onClick={() => runTestConnection(formData)}
                                    disabled={testingConnection}
                                    className="dxc-btn-secondary px-6 py-4"
                                >
                                    {testingConnection ? <Radio className="animate-pulse" size={18} /> : <Radio size={18} />}
                                    TEST CONNECTION
                                </button>
                            )}
                        />
                    )}
                </div>
            </Modal>
        </>
    );
};

export default ListingView;
