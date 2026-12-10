/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React, { useState, useEffect, useCallback } from 'react';
import {
    Key,
    Plus,
    Copy,
    Check,
    Trash2,
    Shield,
    AlertTriangle,
    Terminal,
    Lock,
} from 'lucide-react';
import apiClient from '../../services/api';
import { useNotification } from '../../providers/NotificationProvider';
import PanelCard from '../../components/PanelCard';
import { cn } from '../../utils/cn';

const EXPIRY_OPTIONS = [
    { label: 'Never expires', value: '' },
    { label: '30 days', value: '30' },
    { label: '90 days', value: '90' },
    { label: '1 year', value: '365' },
];

const extractErrorMessage = (err, fallback) => {
    const detail = err?.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length > 0) {
        return detail[0]?.msg || fallback;
    }
    return err?.message || fallback;
};

const formatDate = (iso) => {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleDateString(undefined, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
        });
    } catch {
        return iso;
    }
};

const ApiKeysTab = ({ darkMode = true }) => {
    const { showSuccess, showError } = useNotification();

    const [keys, setKeys] = useState([]);
    const [loading, setLoading] = useState(true);
    const [name, setName] = useState('');
    const [readOnly, setReadOnly] = useState(false);
    const [expiryDays, setExpiryDays] = useState('');
    const [creating, setCreating] = useState(false);
    const [revealedKey, setRevealedKey] = useState(null);
    const [copiedKey, setCopiedKey] = useState(false);
    const [copiedSnippet, setCopiedSnippet] = useState(false);

    const fetchKeys = useCallback(async () => {
        setLoading(true);
        try {
            const resp = await apiClient.get('/api-keys');
            setKeys(resp?.data?.data || []);
        } catch (err) {
            showError(extractErrorMessage(err, 'Failed to load API keys.'));
        } finally {
            setLoading(false);
        }
    }, [showError]);

    useEffect(() => {
        fetchKeys();
    }, [fetchKeys]);

    const handleCreate = async (e) => {
        e.preventDefault();
        const trimmed = name.trim();
        if (!trimmed) {
            showError('API key name is required.');
            return;
        }

        let expires_at = null;
        if (expiryDays) {
            const d = new Date();
            d.setDate(d.getDate() + Number(expiryDays));
            expires_at = d.toISOString();
        }

        setCreating(true);
        try {
            const resp = await apiClient.post('/api-keys', {
                name: trimmed,
                read_only: readOnly,
                expires_at,
            });
            const created = resp?.data?.data;
            setRevealedKey(created);
            setName('');
            setReadOnly(false);
            setExpiryDays('');
            showSuccess('API key created. Copy it now — it will not be shown again.');
            await fetchKeys();
        } catch (err) {
            showError(extractErrorMessage(err, 'Failed to create API key.'));
        } finally {
            setCreating(false);
        }
    };

    const handleToggleActive = async (key) => {
        try {
            await apiClient.put(`/api-keys/${key.id}`, {
                is_active: !key.is_active,
            });
            showSuccess(key.is_active ? 'API key revoked' : 'API key re-enabled');
            await fetchKeys();
        } catch (err) {
            showError(extractErrorMessage(err, 'Failed to update API key.'));
        }
    };

    const handleDelete = async (key) => {
        try {
            await apiClient.delete(`/api-keys/${key.id}`);
            if (revealedKey?.id === key.id) {
                setRevealedKey(null);
            }
            showSuccess('API key deleted');
            await fetchKeys();
        } catch (err) {
            showError(extractErrorMessage(err, 'Failed to delete API key.'));
        }
    };

    const handleCopy = async (text, setter) => {
        try {
            await navigator.clipboard.writeText(text);
            setter(true);
            setTimeout(() => setter(false), 2000);
        } catch {
            showError('Failed to copy to clipboard.');
        }
    };

    const origin =
        typeof window !== 'undefined' ? window.location.origin : 'https://citadel.local';
    const mcpUrl = `${origin}/api/v1/mcp`;
    const mcpConfigSnippet = JSON.stringify(
        {
            mcpServers: {
                citadel: {
                    type: 'http',
                    url: mcpUrl,
                    headers: {
                        Authorization: `Bearer ${revealedKey?.api_key || '<YOUR_API_KEY>'}`,
                    },
                },
            },
        },
        null,
        2
    );

    return (
        <div className="space-y-5">
            {revealedKey?.api_key && (
                <div
                    role="alert"
                    className={cn(
                        'dxc-api-key-reveal-banner rounded-xl border p-4 space-y-3',
                        darkMode
                            ? 'bg-amber-500/10 border-amber-500/30 text-amber-200'
                            : 'bg-amber-50 border-amber-300 text-amber-900'
                    )}
                >
                    <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-2 font-semibold text-sm">
                            <AlertTriangle size={16} className="shrink-0 text-amber-400" />
                            <span>
                                Copy your new API key for <strong>{revealedKey.name}</strong> now.
                                It will not be shown again.
                            </span>
                        </div>
                        <button
                            type="button"
                            onClick={() => setRevealedKey(null)}
                            className="text-xs underline opacity-80 hover:opacity-100"
                        >
                            Dismiss
                        </button>
                    </div>
                    <div className="flex items-center gap-2">
                        <code className="dxc-revealed-api-key flex-1 px-3 py-2 rounded-lg bg-slate-950/60 text-emerald-300 font-mono text-xs break-all select-all">
                            {revealedKey.api_key}
                        </code>
                        <button
                            type="button"
                            onClick={() => handleCopy(revealedKey.api_key, setCopiedKey)}
                            className="dxc-copy-api-key-btn dxc-btn-secondary px-3 py-2 text-xs flex items-center gap-1.5 shrink-0"
                        >
                            {copiedKey ? <Check size={14} /> : <Copy size={14} />}
                            {copiedKey ? 'COPIED' : 'COPY'}
                        </button>
                    </div>
                </div>
            )}

            <PanelCard
                title="Create API Key"
                icon={Key}
                iconColor="text-blue-400"
                darkMode={darkMode}
            >
                <form onSubmit={handleCreate} className="space-y-4">
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
                        <div>
                            <label className="dxc-label" htmlFor="api-key-name-input">
                                Key Name
                            </label>
                            <input
                                id="api-key-name-input"
                                type="text"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                placeholder="e.g. claude-desktop"
                                maxLength={64}
                                className="dxc-input"
                            />
                        </div>
                        <div>
                            <label className="dxc-label" htmlFor="api-key-expiry-select">
                                Expiration
                            </label>
                            <select
                                id="api-key-expiry-select"
                                value={expiryDays}
                                onChange={(e) => setExpiryDays(e.target.value)}
                                className="dxc-input"
                            >
                                {EXPIRY_OPTIONS.map((opt) => (
                                    <option key={opt.value} value={opt.value}>
                                        {opt.label}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <div className="flex items-center justify-between gap-4">
                            <label className="inline-flex items-center gap-2 text-sm text-slate-300 cursor-pointer">
                                <input
                                    id="api-key-readonly-checkbox"
                                    type="checkbox"
                                    checked={readOnly}
                                    onChange={(e) => setReadOnly(e.target.checked)}
                                    className="rounded border-slate-600"
                                />
                                <span>Read-only</span>
                            </label>
                            <button
                                type="submit"
                                disabled={creating}
                                className="dxc-btn-primary dxc-create-api-key-btn px-5 py-2.5 flex items-center gap-2"
                            >
                                <Plus size={16} />
                                {creating ? 'CREATING...' : 'CREATE KEY'}
                            </button>
                        </div>
                    </div>
                </form>
            </PanelCard>

            <PanelCard
                title="Your API Keys"
                icon={Shield}
                iconColor="text-emerald-400"
                darkMode={darkMode}
            >
                {loading ? (
                    <p className="text-sm text-slate-400">Loading API keys...</p>
                ) : keys.length === 0 ? (
                    <p className="text-sm text-slate-400">
                        No API keys created yet. Create one above to connect MCP clients or automate
                        Citadel API calls.
                    </p>
                ) : (
                    <div className="space-y-2.5">
                        {keys.map((k) => (
                            <div
                                key={k.id}
                                className={cn(
                                    'dxc-api-key-card flex flex-wrap items-center justify-between gap-3 p-3.5 rounded-xl border',
                                    darkMode
                                        ? 'bg-slate-900/50 border-slate-800'
                                        : 'bg-slate-50 border-slate-200'
                                )}
                            >
                                <div className="space-y-1 min-w-0">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <span className="font-semibold text-sm text-slate-900 dark:text-white">
                                            {k.name}
                                        </span>
                                        <code className="text-xs font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                                            {k.key_prefix}...
                                        </code>
                                        {k.read_only && (
                                            <span className="dxc-badge-info inline-flex items-center gap-1 text-xs">
                                                <Lock size={11} /> READ-ONLY
                                            </span>
                                        )}
                                        <span
                                            className={
                                                k.is_active ? 'dxc-badge-success' : 'dxc-badge-danger'
                                            }
                                        >
                                            {k.is_active ? 'ACTIVE' : 'REVOKED'}
                                        </span>
                                    </div>
                                    <div className="text-xs text-slate-400 flex flex-wrap gap-3">
                                        <span>Created: {formatDate(k.created)}</span>
                                        <span>Expires: {formatDate(k.expires_at)}</span>
                                        <span>Last used: {formatDate(k.last_used_at)}</span>
                                    </div>
                                </div>
                                <div className="flex items-center gap-2">
                                    <button
                                        type="button"
                                        onClick={() => handleToggleActive(k)}
                                        className="dxc-toggle-api-key-btn dxc-btn-secondary px-3 py-1.5 text-xs"
                                    >
                                        {k.is_active ? 'REVOKE' : 'ENABLE'}
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => handleDelete(k)}
                                        aria-label={`Delete API key ${k.name}`}
                                        className="dxc-delete-api-key-btn p-2 rounded-lg text-rose-400 hover:bg-rose-500/10 transition-colors"
                                    >
                                        <Trash2 size={15} />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </div>
                )}
            </PanelCard>

            <PanelCard
                title="MCP Client Configuration"
                icon={Terminal}
                iconColor="text-purple-400"
                darkMode={darkMode}
            >
                <div className="space-y-3">
                    <p className="text-xs text-slate-400">
                        Connect MCP-compatible clients (Claude Desktop, Cursor, VS Code, Claude Code)
                        using Streamable HTTP at <code className="font-mono text-slate-300">{mcpUrl}</code>.
                    </p>
                    <div className="relative">
                        <pre className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 text-xs font-mono text-slate-200 overflow-x-auto">
                            {mcpConfigSnippet}
                        </pre>
                        <button
                            type="button"
                            onClick={() => handleCopy(mcpConfigSnippet, setCopiedSnippet)}
                            className="dxc-copy-mcp-snippet-btn absolute top-2.5 right-2.5 dxc-btn-secondary px-2.5 py-1 text-xs flex items-center gap-1"
                        >
                            {copiedSnippet ? <Check size={13} /> : <Copy size={13} />}
                            {copiedSnippet ? 'COPIED' : 'COPY'}
                        </button>
                    </div>
                </div>
            </PanelCard>
        </div>
    );
};

export default ApiKeysTab;
