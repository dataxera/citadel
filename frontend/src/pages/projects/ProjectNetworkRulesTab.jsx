/*
SPDX-FileCopyrightText: Copyright © 2027 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useState } from 'react';
import {
    AlertTriangle,
    Check,
    ChevronDown,
    ChevronRight,
    Copy,
    Globe,
    Layers,
    Pencil,
    Plus,
    Power,
    RefreshCw,
    ShieldAlert,
    ShieldCheck,
    Trash2,
} from 'lucide-react';
import apiClient from '../../services/api';
import DataTable from '../../components/DataTable';
import Modal from '../../components/Modal';
import PanelCard from '../../components/PanelCard';
import StatusBadge from '../../components/StatusBadge';
import { useNotification } from '../../providers/NotificationProvider';
import { cn } from '../../utils/cn';

const PROTOCOLS = ['ANY', 'TCP', 'UDP', 'SCTP'];

const LIVE_STATUS_MAP = {
    online: { status: 'online', label: 'Applied' },
    offline: { status: 'offline', label: 'Not Applied' },
    error: { status: 'error', label: 'Error' },
    unknown: { status: 'pending', label: 'Unknown' },
};

/**
 * Render a single YAML scalar value with light/dark syntax-highlighting spans.
 */
const renderYamlValue = (rawValue) => {
    const trimmed = rawValue.trim();
    if (!trimmed) return rawValue;

    const leading = rawValue.slice(0, rawValue.indexOf(trimmed));
    let cls = 'text-emerald-700 dark:text-emerald-300';

    if (trimmed === '{}' || trimmed === '[]') {
        cls = 'text-slate-500 dark:text-slate-400';
    } else if (/^(true|false|null|~)$/i.test(trimmed)) {
        cls = 'text-purple-700 dark:text-purple-300 font-semibold';
    } else if (/^-?\d+(\.\d+)?$/.test(trimmed)) {
        cls = 'text-amber-700 dark:text-amber-300';
    } else if (/^["'].*["']$/.test(trimmed)) {
        cls = 'text-emerald-700 dark:text-emerald-300';
    }

    return (
        <>
            {leading}
            <span className={cls}>{trimmed}</span>
        </>
    );
};

/**
 * Render a YAML string as React nodes with safe syntax highlighting (no dangerouslySetInnerHTML).
 */
const renderHighlightedYaml = (yamlText) => {
    const lines = yamlText.split('\n');
    return lines.map((line, idx) => {
        const trimmed = line.trimStart();
        const indent = line.slice(0, line.length - trimmed.length);

        if (trimmed.startsWith('#')) {
            return (
                <div key={idx} className="leading-5">
                    {indent}
                    <span className="italic text-slate-500 dark:text-slate-400">{trimmed}</span>
                </div>
            );
        }

        const listPrefixMatch = trimmed.match(/^(-\s+)(.*)$/);
        const listPrefix = listPrefixMatch ? listPrefixMatch[1] : '';
        const rest = listPrefixMatch ? listPrefixMatch[2] : trimmed;

        const kvMatch = rest.match(/^([A-Za-z0-9_./-]+)(:)(\s.*)?$/);
        if (kvMatch) {
            const [, key, colon, value = ''] = kvMatch;
            return (
                <div key={idx} className="leading-5">
                    {indent}
                    {listPrefix && (
                        <span className="text-slate-500 dark:text-slate-400">{listPrefix}</span>
                    )}
                    <span className="font-semibold text-blue-700 dark:text-sky-300">{key}</span>
                    <span className="text-slate-500 dark:text-slate-400">{colon}</span>
                    {value ? renderYamlValue(value) : null}
                </div>
            );
        }

        if (listPrefix) {
            return (
                <div key={idx} className="leading-5">
                    {indent}
                    <span className="text-slate-500 dark:text-slate-400">{listPrefix}</span>
                    {renderYamlValue(rest)}
                </div>
            );
        }

        return (
            <div key={idx} className="leading-5">
                {line || ' '}
            </div>
        );
    });
};

/**
 * Project Network Rules tab for default namespace ingress isolation
 * and whitelisting Citadel project or custom Kubernetes namespaces.
 */
const ProjectNetworkRulesTab = ({ projectId, darkMode = true }) => {
    const { showNotification } = useNotification();
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState(null);
    const [saving, setSaving] = useState(false);
    const [applying, setApplying] = useState(false);
    const [data, setData] = useState(null);

    const [showDisableModal, setShowDisableModal] = useState(false);
    const [showRuleModal, setShowRuleModal] = useState(false);
    const [editingRule, setEditingRule] = useState(null);

    const [sourceType, setSourceType] = useState('project');
    const [sourceProjectId, setSourceProjectId] = useState('');
    const [sourceNamespace, setSourceNamespace] = useState('');
    const [protocol, setProtocol] = useState('ANY');
    const [port, setPort] = useState('');
    const [description, setDescription] = useState('');
    const [formError, setFormError] = useState(null);
    const [submittingRule, setSubmittingRule] = useState(false);

    const [showYamlPreview, setShowYamlPreview] = useState(false);
    const [copiedYaml, setCopiedYaml] = useState(false);

    const fetchRules = useCallback(async () => {
        if (!projectId) return;
        try {
            setLoading(true);
            setLoadError(null);
            const res = await apiClient.get(`/projects/${projectId}/_network-rules`);
            setData(res.data);
        } catch (err) {
            const msg =
                err?.response?.data?.detail || 'Failed to load project network rules';
            setLoadError(msg);
            showNotification?.(msg, 'error');
        } finally {
            setLoading(false);
        }
    }, [projectId, showNotification]);

    useEffect(() => {
        fetchRules();
    }, [fetchRules]);

    const config = data?.config || {};
    const rules = data?.rules || [];
    const availableProjects = data?.available_projects || [];
    const systemNamespaces = config.system_namespaces || [];
    const liveStatus = data?.live_status || { status: 'unknown', message: '' };
    const canManage = Boolean(data?.can_manage);
    const isIsolated = config.isolate_namespaces ?? true;
    const allowSystem = config.allow_system_namespaces ?? true;
    const activeRulesCount = rules.filter((r) => r.enabled).length;

    const handleApplyNow = async () => {
        if (!canManage) return;
        try {
            setApplying(true);
            const res = await apiClient.post(`/projects/${projectId}/_network-rules/_apply`);
            const ok = Boolean(res.data?.applied);
            showNotification?.(
                res.data?.message || (ok ? 'Network policy applied.' : 'Failed to apply network policy.'),
                ok ? 'success' : 'warning'
            );
            await fetchRules();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to apply network policy',
                'error'
            );
        } finally {
            setApplying(false);
        }
    };

    const handleUpdateConfig = async (updates) => {
        if (!canManage) return;
        try {
            setSaving(true);
            const res = await apiClient.put(
                `/projects/${projectId}/_network-rules/config`,
                updates
            );
            const ok = Boolean(res.data?.applied);
            showNotification?.(
                res.data?.message || 'Network isolation settings updated.',
                ok ? 'success' : 'warning'
            );
            setShowDisableModal(false);
            await fetchRules();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to update network isolation settings',
                'error'
            );
        } finally {
            setSaving(false);
        }
    };

    const openAddModal = () => {
        setEditingRule(null);
        setSourceType('project');
        setSourceProjectId(availableProjects.length > 0 ? String(availableProjects[0].id) : '');
        setSourceNamespace('');
        setProtocol('ANY');
        setPort('');
        setDescription('');
        setFormError(null);
        setShowRuleModal(true);
    };

    const openEditModal = (rule) => {
        setEditingRule(rule);
        setSourceType(rule.source_type || 'custom');
        setSourceProjectId(rule.source_project_id ? String(rule.source_project_id) : '');
        setSourceNamespace(rule.source_namespace || '');
        setProtocol(rule.protocol || 'ANY');
        setPort(rule.port != null ? String(rule.port) : '');
        setDescription(rule.description || '');
        setFormError(null);
        setShowRuleModal(true);
    };

    const handleSubmitRule = async (e) => {
        e.preventDefault();
        setFormError(null);

        let parsedPort = null;
        if (port.trim() !== '') {
            const num = Number(port.trim());
            if (!Number.isInteger(num) || num < 1 || num > 65535) {
                setFormError('Port must be an integer between 1 and 65535.');
                return;
            }
            parsedPort = num;
        }

        try {
            setSubmittingRule(true);
            if (editingRule) {
                const res = await apiClient.patch(
                    `/projects/${projectId}/_network-rules/${editingRule.id}`,
                    {
                        protocol,
                        port: parsedPort,
                        clear_port: parsedPort === null,
                        description: description.trim(),
                    }
                );
                const ok = Boolean(res.data?.applied);
                showNotification?.(
                    res.data?.message || 'Whitelist rule updated.',
                    ok ? 'success' : 'warning'
                );
            } else {
                const payload = {
                    protocol,
                    port: parsedPort,
                    description: description.trim(),
                };
                if (sourceType === 'project') {
                    if (!sourceProjectId) {
                        setFormError('Please select a Citadel project.');
                        return;
                    }
                    payload.source_project_id = Number(sourceProjectId);
                } else {
                    if (!sourceNamespace.trim()) {
                        setFormError('Please enter a Kubernetes namespace name.');
                        return;
                    }
                    payload.source_namespace = sourceNamespace.trim().toLowerCase();
                }

                const res = await apiClient.post(
                    `/projects/${projectId}/_network-rules`,
                    payload
                );
                const ok = Boolean(res.data?.applied);
                const meshWarning =
                    res.data?.mesh_validation?.connected === null
                        ? ` (${res.data.mesh_validation.reason})`
                        : '';
                showNotification?.(
                    `${res.data?.message || 'Whitelist rule added.'}${meshWarning}`,
                    ok && !meshWarning ? 'success' : 'warning'
                );
            }
            setShowRuleModal(false);
            await fetchRules();
        } catch (err) {
            const detail =
                err?.response?.data?.detail || 'Failed to save network rule';
            setFormError(typeof detail === 'string' ? detail : JSON.stringify(detail));
        } finally {
            setSubmittingRule(false);
        }
    };

    const handleToggleRule = async (rule) => {
        if (!canManage) return;
        try {
            const res = await apiClient.patch(
                `/projects/${projectId}/_network-rules/${rule.id}`,
                { enabled: !rule.enabled }
            );
            const ok = Boolean(res.data?.applied);
            showNotification?.(
                res.data?.message ||
                    `Rule for '${rule.source_namespace}' ${rule.enabled ? 'disabled' : 'enabled'}.`,
                ok ? 'success' : 'warning'
            );
            await fetchRules();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to update rule status',
                'error'
            );
        }
    };

    const handleDeleteRule = async (rule) => {
        if (!canManage) return;
        try {
            const res = await apiClient.delete(
                `/projects/${projectId}/_network-rules/${rule.id}`
            );
            const ok = Boolean(res.data?.applied);
            showNotification?.(
                res.data?.message || `Removed whitelist rule for '${rule.source_namespace}'.`,
                ok ? 'success' : 'warning'
            );
            await fetchRules();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to delete network rule',
                'error'
            );
        }
    };

    const handleCopyYaml = async () => {
        const yamlText = data?.effective_policy_yaml || '';
        if (!yamlText) return;
        try {
            await navigator.clipboard.writeText(yamlText);
            setCopiedYaml(true);
            setTimeout(() => setCopiedYaml(false), 2000);
        } catch {
            showNotification?.('Failed to copy policy YAML to clipboard', 'error');
        }
    };

    const selectedProjectOption = availableProjects.find(
        (p) => String(p.id) === String(sourceProjectId)
    );

    const liveBadgeInfo = LIVE_STATUS_MAP[liveStatus.status] || LIVE_STATUS_MAP.unknown;

    const columns = [
        {
            key: 'source',
            label: 'Source',
            render: (row) => (
                <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-xs">
                        {row.source_type === 'project'
                            ? row.source_project_title || row.source_project_name || 'Citadel Project'
                            : 'Custom Namespace'}
                    </span>
                    {row.is_cross_cluster ? (
                        <span
                            className={cn(
                                'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold',
                                darkMode
                                    ? 'bg-indigo-500/15 text-indigo-300 border border-indigo-500/30'
                                    : 'bg-indigo-50 text-indigo-700 border border-indigo-200'
                            )}
                        >
                            <Globe size={12} />
                            {row.source_cluster_name || 'Remote'} · Cilium
                        </span>
                    ) : row.source_type === 'custom' ? (
                        <span
                            className={cn(
                                'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold',
                                darkMode
                                    ? 'bg-slate-700/70 text-slate-300 border border-slate-600'
                                    : 'bg-slate-100 text-slate-700 border border-slate-200'
                            )}
                        >
                            <Layers size={12} />
                            External
                        </span>
                    ) : null}
                </div>
            ),
        },
        {
            key: 'source_namespace',
            label: 'Namespace',
            render: (row) => (
                <span className="font-mono text-xs">{row.source_namespace}</span>
            ),
        },
        {
            key: 'port',
            label: 'Protocol / Port',
            render: (row) => (
                <span className="font-mono text-xs">
                    {row.port != null ? `${row.protocol}/${row.port}` : `${row.protocol} (All ports)`}
                </span>
            ),
        },
        {
            key: 'description',
            label: 'Description',
            render: (row) => (
                <span className={cn('text-xs', darkMode ? 'text-slate-300' : 'text-slate-600')}>
                    {row.description || '—'}
                </span>
            ),
        },
        {
            key: 'enabled',
            label: 'Status',
            render: (row) => (
                <StatusBadge
                    status={row.enabled ? 'online' : 'offline'}
                    label={row.enabled ? 'Enabled' : 'Disabled'}
                />
            ),
        },
        ...(canManage
            ? [
                  {
                      key: 'actions',
                      label: 'Actions',
                      align: 'right',
                      render: (row) => (
                          <div className="inline-flex items-center justify-end gap-1.5">
                              <button
                                  type="button"
                                  id={`project-network-rule-toggle-${row.id}`}
                                  onClick={() => handleToggleRule(row)}
                                  className="dxc-btn-icon-sm"
                                  title={row.enabled ? 'Disable rule' : 'Enable rule'}
                              >
                                  <Power size={14} />
                              </button>
                              <button
                                  type="button"
                                  id={`project-network-rule-edit-${row.id}`}
                                  onClick={() => openEditModal(row)}
                                  className="dxc-btn-icon-sm"
                                  title="Edit rule"
                              >
                                  <Pencil size={14} />
                              </button>
                              <button
                                  type="button"
                                  id={`project-network-rule-delete-${row.id}`}
                                  onClick={() => handleDeleteRule(row)}
                                  className="dxc-btn-icon-sm text-rose-600 hover:text-rose-700 dark:text-rose-400 dark:hover:text-rose-300"
                                  title="Delete rule"
                              >
                                  <Trash2 size={14} />
                              </button>
                          </div>
                      ),
                  },
              ]
            : []),
    ];

    if (loading && !data) {
        return (
            <div
                id="project-network-rules-loading"
                className="p-6 text-sm text-slate-600 dark:text-slate-400"
            >
                Loading project network rules...
            </div>
        );
    }

    return (
        <div id="project-network-rules-tab" className="space-y-5">
            {loadError && (
                <div
                    id="project-network-rules-error-banner"
                    className="flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300"
                >
                    <AlertTriangle size={16} />
                    <span>{loadError}</span>
                </div>
            )}

            <PanelCard
                id="project-network-rules-status-card"
                darkMode={darkMode}
                title="Namespace Firewall & Isolation"
                subtitle="Ingress-only Kubernetes NetworkPolicy blocking connections from other namespaces unless whitelisted. Requires a NetworkPolicy-enforcing CNI (e.g. Cilium or Calico)."
                icon={isIsolated ? ShieldCheck : ShieldAlert}
                headerRight={
                    <div className="flex flex-wrap items-center gap-2">
                        <button
                            type="button"
                            id="project-network-rules-refresh-btn"
                            onClick={fetchRules}
                            disabled={loading}
                            className="dxc-btn-secondary inline-flex items-center gap-2 min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
                            <span>Refresh</span>
                        </button>
                        {canManage && (
                            <>
                                <button
                                    type="button"
                                    id="project-network-rules-apply-btn"
                                    onClick={handleApplyNow}
                                    disabled={applying}
                                    className="dxc-btn-secondary inline-flex items-center gap-2 min-h-[38px] px-4 py-2 whitespace-nowrap"
                                >
                                    <ShieldCheck size={14} />
                                    <span>{applying ? 'Applying...' : 'Apply Now'}</span>
                                </button>
                                <button
                                    type="button"
                                    id="project-network-rules-toggle-isolation-btn"
                                    onClick={() => {
                                        if (isIsolated) {
                                            setShowDisableModal(true);
                                        } else {
                                            handleUpdateConfig({ isolate_namespaces: true });
                                        }
                                    }}
                                    disabled={saving}
                                    className={cn(
                                        'inline-flex items-center gap-2 min-h-[38px] px-4 py-2 whitespace-nowrap',
                                        isIsolated ? 'dxc-btn-danger' : 'dxc-btn-primary'
                                    )}
                                >
                                    <Power size={14} />
                                    <span>
                                        {isIsolated ? 'Disable Isolation' : 'Enable Isolation'}
                                    </span>
                                </button>
                            </>
                        )}
                    </div>
                }
            >
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                    <div className="space-y-1">
                        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                            Isolation Mode
                        </div>
                        <div>
                            <StatusBadge
                                status={isIsolated ? 'online' : 'warning'}
                                label={isIsolated ? 'Isolated (Ingress Deny)' : 'Open (Unrestricted)'}
                            />
                        </div>
                    </div>

                    <div className="space-y-1">
                        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                            Target Namespace
                        </div>
                        <div className="font-mono text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {config.namespace || '—'}
                        </div>
                    </div>

                    <div className="space-y-1">
                        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                            Cluster Sync Status
                        </div>
                        <div className="flex items-center gap-2">
                            <StatusBadge
                                status={liveBadgeInfo.status}
                                label={liveBadgeInfo.label}
                            />
                        </div>
                    </div>

                    <div className="space-y-1">
                        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                            Whitelisted Sources
                        </div>
                        <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {activeRulesCount} active / {rules.length} total
                        </div>
                    </div>
                </div>
            </PanelCard>

            <DataTable
                id="project-network-rules-table"
                title="Whitelisted Namespaces"
                subtitle="Source Citadel projects (same cluster or Cilium ClusterMesh) and custom namespaces permitted to connect to this project."
                icon={<Layers size={16} />}
                showCount
                darkMode={darkMode}
                columns={columns}
                rows={rules}
                rowKey={(row) => row.id}
                paginated
                emptyTitle="No whitelisted namespaces"
                emptyMessage={
                    isIsolated
                        ? 'Default namespace isolation is active. Only pods in this namespace and core system namespaces can connect.'
                        : 'Namespace isolation is currently disabled.'
                }
                headerActions={
                    canManage ? (
                        <button
                            type="button"
                            id="project-network-rules-add-btn"
                            onClick={openAddModal}
                            className="dxc-btn-primary inline-flex items-center gap-2 min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            <Plus size={16} />
                            <span>Allow Namespace</span>
                        </button>
                    ) : null
                }
            />

            <PanelCard
                id="project-network-rules-system-card"
                darkMode={darkMode}
                title="Built-in System Allowances & Policy Preview"
                subtitle="Core cluster namespaces allowed by default so ingress, monitoring, DNS, and operators continue working."
                headerRight={
                    canManage ? (
                        <button
                            type="button"
                            id="project-network-rules-toggle-system-btn"
                            onClick={() =>
                                handleUpdateConfig({ allow_system_namespaces: !allowSystem })
                            }
                            disabled={saving}
                            className="dxc-btn-secondary inline-flex items-center gap-2 min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            <span>
                                {allowSystem ? 'Allow System: On' : 'Allow System: Off'}
                            </span>
                        </button>
                    ) : null
                }
            >
                <div className="space-y-4">
                    <div className="flex flex-wrap gap-2">
                        {systemNamespaces.map((ns) => (
                            <span
                                key={ns}
                                className={cn(
                                    'px-2.5 py-0.5 rounded-full text-xs font-mono font-semibold border',
                                    allowSystem
                                        ? darkMode
                                            ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                                            : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                        : darkMode
                                          ? 'bg-slate-800 text-slate-400 border-slate-700 line-through'
                                          : 'bg-slate-100 text-slate-500 border-slate-200 line-through'
                                )}
                            >
                                {ns}
                            </span>
                        ))}
                    </div>

                    <div className="border-t border-slate-200 dark:border-slate-700/40 pt-3">
                        <div className="flex items-center justify-between">
                            <button
                                type="button"
                                id="project-network-rules-yaml-toggle-btn"
                                onClick={() => setShowYamlPreview((prev) => !prev)}
                                className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-600 hover:text-blue-700 dark:text-sky-400 dark:hover:text-sky-300"
                            >
                                {showYamlPreview ? (
                                    <ChevronDown size={14} />
                                ) : (
                                    <ChevronRight size={14} />
                                )}
                                <span>
                                    {showYamlPreview ? 'Hide' : 'Show'} Rendered NetworkPolicy YAML
                                </span>
                            </button>
                            {showYamlPreview && data?.effective_policy_yaml && (
                                <button
                                    type="button"
                                    id="project-network-rules-copy-yaml-btn"
                                    onClick={handleCopyYaml}
                                    className="dxc-btn-secondary inline-flex items-center gap-1.5 text-xs px-3 py-1.5 whitespace-nowrap"
                                >
                                    {copiedYaml ? <Check size={12} /> : <Copy size={12} />}
                                    <span>{copiedYaml ? 'Copied' : 'Copy YAML'}</span>
                                </button>
                            )}
                        </div>
                        {showYamlPreview && (
                            <pre
                                id="project-network-rules-yaml-preview"
                                className={cn(
                                    'mt-3 overflow-x-auto rounded-xl border p-4 text-xs font-mono',
                                    darkMode
                                        ? 'bg-slate-950/70 border-slate-800 text-slate-200'
                                        : 'bg-slate-50 border-slate-200 text-slate-800'
                                )}
                            >
                                <code>
                                    {renderHighlightedYaml(
                                        data?.effective_policy_yaml ||
                                            '# Namespace isolation is disabled — no NetworkPolicy generated.'
                                    )}
                                </code>
                            </pre>
                        )}
                    </div>
                </div>
            </PanelCard>

            {/* Add / Edit Rule Modal */}
            <Modal
                isOpen={showRuleModal}
                onClose={() => setShowRuleModal(false)}
                title={editingRule ? 'Edit Whitelist Rule' : 'Allow Namespace'}
                darkMode={darkMode}
            >
                <form
                    id="project-network-rule-form"
                    onSubmit={handleSubmitRule}
                    className="space-y-4"
                >
                    {formError && (
                        <div
                            id="project-network-rule-form-error"
                            className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2.5 text-xs text-rose-700 dark:text-rose-300"
                        >
                            <AlertTriangle size={14} className="mt-0.5 shrink-0" />
                            <span>{formError}</span>
                        </div>
                    )}

                    {!editingRule ? (
                        <>
                            <div className="space-y-1.5">
                                <label className="dxc-label block">Source Type</label>
                                <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-100 dark:bg-slate-800/60 p-1 gap-1">
                                    <button
                                        type="button"
                                        id="project-network-rule-type-project"
                                        onClick={() => setSourceType('project')}
                                        className={cn(
                                            'min-h-[32px] px-3.5 py-1 text-xs font-semibold rounded-lg transition-colors whitespace-nowrap',
                                            sourceType === 'project'
                                                ? 'bg-white dark:bg-sky-500/20 text-blue-700 dark:text-sky-300 shadow-sm'
                                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                                        )}
                                    >
                                        Citadel Project
                                    </button>
                                    <button
                                        type="button"
                                        id="project-network-rule-type-custom"
                                        onClick={() => setSourceType('custom')}
                                        className={cn(
                                            'min-h-[32px] px-3.5 py-1 text-xs font-semibold rounded-lg transition-colors whitespace-nowrap',
                                            sourceType === 'custom'
                                                ? 'bg-white dark:bg-sky-500/20 text-blue-700 dark:text-sky-300 shadow-sm'
                                                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                                        )}
                                    >
                                        Custom Namespace
                                    </button>
                                </div>
                            </div>

                            {sourceType === 'project' ? (
                                <div className="space-y-1.5">
                                    <label
                                        htmlFor="project-network-rule-source-project"
                                        className="dxc-label block"
                                    >
                                        Source Project
                                    </label>
                                    <select
                                        id="project-network-rule-source-project"
                                        value={sourceProjectId}
                                        onChange={(e) => setSourceProjectId(e.target.value)}
                                        className="dxc-input w-full h-[42px] px-3.5"
                                    >
                                        {availableProjects.length === 0 && (
                                            <option value="">No other projects available</option>
                                        )}
                                        {availableProjects.map((p) => (
                                            <option key={p.id} value={p.id}>
                                                {p.title} ({p.k8s_namespace}) —{' '}
                                                {p.k8s_cluster_name || 'No cluster'}
                                                {p.is_same_cluster ? '' : ' [Cross-cluster · Cilium]'}
                                            </option>
                                        ))}
                                    </select>
                                    {selectedProjectOption && !selectedProjectOption.is_same_cluster && (
                                        <p className="text-xs text-indigo-700 dark:text-indigo-300">
                                            Cross-cluster rule: Cilium ClusterMesh connectivity will be validated before saving.
                                        </p>
                                    )}
                                </div>
                            ) : (
                                <div className="space-y-1.5">
                                    <label
                                        htmlFor="project-network-rule-source-namespace"
                                        className="dxc-label block"
                                    >
                                        Kubernetes Namespace
                                    </label>
                                    <input
                                        id="project-network-rule-source-namespace"
                                        type="text"
                                        value={sourceNamespace}
                                        onChange={(e) => setSourceNamespace(e.target.value)}
                                        placeholder="e.g. external-bi"
                                        className="dxc-input w-full h-[42px] px-3.5 font-mono"
                                    />
                                    <p className="text-xs text-slate-600 dark:text-slate-400">
                                        Lowercase alphanumeric characters and hyphens only (RFC 1123 DNS label).
                                    </p>
                                </div>
                            )}
                        </>
                    ) : (
                        <div className="space-y-1">
                            <div className="dxc-label block">Source Namespace</div>
                            <div className="font-mono text-sm font-semibold text-slate-900 dark:text-slate-100">
                                {editingRule.source_namespace}
                            </div>
                        </div>
                    )}

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div className="space-y-1.5">
                            <label htmlFor="project-network-rule-protocol" className="dxc-label block">
                                Protocol
                            </label>
                            <select
                                id="project-network-rule-protocol"
                                value={protocol}
                                onChange={(e) => setProtocol(e.target.value)}
                                className="dxc-input w-full h-[42px] px-3.5"
                            >
                                {PROTOCOLS.map((proto) => (
                                    <option key={proto} value={proto}>
                                        {proto}
                                    </option>
                                ))}
                            </select>
                        </div>

                        <div className="space-y-1.5">
                            <label htmlFor="project-network-rule-port" className="dxc-label block">
                                Port (optional)
                            </label>
                            <input
                                id="project-network-rule-port"
                                type="number"
                                min={1}
                                max={65535}
                                value={port}
                                onChange={(e) => setPort(e.target.value)}
                                placeholder="All ports"
                                className="dxc-input w-full h-[42px] px-3.5 font-mono"
                            />
                        </div>
                    </div>

                    <div className="space-y-1.5">
                        <label htmlFor="project-network-rule-description" className="dxc-label block">
                            Description (optional)
                        </label>
                        <input
                            id="project-network-rule-description"
                            type="text"
                            maxLength={255}
                            value={description}
                            onChange={(e) => setDescription(e.target.value)}
                            placeholder="e.g. Allow BI workspace to query Trino"
                            className="dxc-input w-full h-[42px] px-3.5"
                        />
                    </div>

                    <div className="flex items-center justify-end gap-2 pt-2">
                        <button
                            type="button"
                            id="project-network-rule-cancel-btn"
                            onClick={() => setShowRuleModal(false)}
                            className="dxc-btn-secondary min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            Cancel
                        </button>
                        <button
                            type="submit"
                            id="project-network-rule-submit-btn"
                            disabled={submittingRule}
                            className="dxc-btn-primary min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            {submittingRule
                                ? 'Saving...'
                                : editingRule
                                  ? 'Save Changes'
                                  : 'Allow Namespace'}
                        </button>
                    </div>
                </form>
            </Modal>

            {/* Confirm Disable Isolation Modal */}
            <Modal
                isOpen={showDisableModal}
                onClose={() => setShowDisableModal(false)}
                title="Disable Namespace Isolation?"
                darkMode={darkMode}
            >
                <div className="space-y-4 text-sm text-slate-700 dark:text-slate-300">
                    <p>
                        Disabling namespace isolation will remove the{' '}
                        <code className="font-mono text-xs">{config.policy_name}</code>{' '}
                        NetworkPolicy from namespace{' '}
                        <code className="font-mono text-xs">{config.namespace}</code>. Any pod in
                        any namespace will be allowed to initiate connections to this project.
                    </p>
                    <div className="flex items-center justify-end gap-2 pt-2">
                        <button
                            type="button"
                            id="project-network-rules-disable-cancel-btn"
                            onClick={() => setShowDisableModal(false)}
                            className="dxc-btn-secondary min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            Cancel
                        </button>
                        <button
                            type="button"
                            id="project-network-rules-disable-confirm-btn"
                            disabled={saving}
                            onClick={() => handleUpdateConfig({ isolate_namespaces: false })}
                            className="dxc-btn-danger min-h-[38px] px-4 py-2 whitespace-nowrap"
                        >
                            {saving ? 'Disabling...' : 'Disable Isolation'}
                        </button>
                    </div>
                </div>
            </Modal>
        </div>
    );
};

export default ProjectNetworkRulesTab;
