/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useCallback, useEffect, useState } from 'react';
import {
    Copy,
    Check,
    Download,
    KeyRound,
    Plus,
    Power,
    RefreshCw,
    ShieldCheck,
    Trash2,
    AlertTriangle,
} from 'lucide-react';
import apiClient from '../../services/api';
import DataTable from '../../components/DataTable';
import Modal from '../../components/Modal';
import PanelCard from '../../components/PanelCard';
import StatusBadge from '../../components/StatusBadge';
import { useNotification } from '../../providers/NotificationProvider';
import { cn } from '../../utils/cn';

const TTL_LABELS = {
    '24h': '24 hours',
    '7d': '7 days',
    '30d': '30 days',
    '90d': '90 days',
    never: 'Never expire',
};

/**
 * Project VPN tab for managing WireGuard-over-HTTPS/WSS access and peer devices.
 */
const ProjectVpnTab = ({ projectId, projectName, darkMode = true, onSyncIntegrations }) => {
    const { showNotification } = useNotification();
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState(null);
    const [saving, setSaving] = useState(false);
    const [vpnData, setVpnData] = useState(null);
    const [copiedKey, setCopiedKey] = useState(null);

    const [showAddModal, setShowAddModal] = useState(false);
    const [peerName, setPeerName] = useState('');
    const [peerTtl, setPeerTtl] = useState('30d');
    const [byoPublicKey, setByoPublicKey] = useState('');
    const [usePsk, setUsePsk] = useState(true);
    const [creatingPeer, setCreatingPeer] = useState(false);

    const [createdProfile, setCreatedProfile] = useState(null);
    const [guideOs, setGuideOs] = useState(() => {
        const ua = (typeof navigator !== 'undefined' ? navigator.userAgent : '').toLowerCase();
        if (ua.includes('mac')) return 'macos';
        if (ua.includes('win')) return 'windows';
        return 'linux';
    });

    const fetchVpn = useCallback(async () => {
        if (!projectId) return;
        try {
            setLoading(true);
            setLoadError(null);
            const res = await apiClient.get(`/projects/${projectId}/_vpn`);
            setVpnData(res.data);
        } catch (err) {
            const msg =
                err?.response?.data?.detail || 'Failed to load project VPN settings';
            setLoadError(msg);
            showNotification?.(msg, 'error');
        } finally {
            setLoading(false);
        }
    }, [projectId, showNotification]);

    useEffect(() => {
        fetchVpn();
    }, [fetchVpn]);

    const handleCopy = async (text, key) => {
        try {
            await navigator.clipboard.writeText(text);
            setCopiedKey(key);
            setTimeout(() => setCopiedKey(null), 2000);
        } catch {
            showNotification?.('Failed to copy to clipboard', 'error');
        }
    };

    const handleToggleEnabled = async () => {
        if (!vpnData?.can_manage) return;
        const nextEnabled = !vpnData?.config?.enabled;
        try {
            setSaving(true);
            await apiClient.put(`/projects/${projectId}/_vpn`, { enabled: nextEnabled });
            showNotification?.(
                nextEnabled
                    ? 'Project VPN enabled. Syncing project integrations...'
                    : 'Project VPN disabled. Syncing project integrations...',
                'success'
            );
            await onSyncIntegrations?.();
            await fetchVpn();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to update VPN configuration',
                'error'
            );
        } finally {
            setSaving(false);
        }
    };

    const handleToggleIsolation = async () => {
        if (!vpnData?.can_manage) return;
        const nextIsolate = !(vpnData?.config?.isolate_namespace ?? true);
        try {
            setSaving(true);
            await apiClient.put(`/projects/${projectId}/_vpn`, {
                isolate_namespace: nextIsolate,
            });
            showNotification?.('Updated namespace isolation policy. Syncing project integrations...', 'success');
            await onSyncIntegrations?.();
            await fetchVpn();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to update isolation setting',
                'error'
            );
        } finally {
            setSaving(false);
        }
    };

    const handleCreatePeer = async (e) => {
        e.preventDefault();
        if (!peerName.trim()) return;
        try {
            setCreatingPeer(true);
            const res = await apiClient.post(`/projects/${projectId}/_vpn/peers`, {
                name: peerName.trim(),
                ttl: peerTtl,
                public_key: byoPublicKey.trim() || null,
                use_preshared_key: usePsk,
            });
            setCreatedProfile(res.data);
            setShowAddModal(false);
            setPeerName('');
            setByoPublicKey('');
            setPeerTtl('30d');
            setUsePsk(true);
            await fetchVpn();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to create VPN peer',
                'error'
            );
        } finally {
            setCreatingPeer(false);
        }
    };

    const handleDownloadProfile = () => {
        if (!createdProfile?.profile_yaml) return;
        const blob = new Blob([createdProfile.profile_yaml], { type: 'application/x-yaml' });
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = createdProfile.filename || `${projectName}-vpn.citadel-vpn.yaml`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    };

    const handleTogglePeer = async (peer) => {
        try {
            await apiClient.patch(`/projects/${projectId}/_vpn/peers/${peer.id}`, {
                enabled: !peer.enabled,
            });
            showNotification?.(
                `Peer '${peer.name}' ${peer.enabled ? 'disabled' : 'enabled'}.`,
                'success'
            );
            await fetchVpn();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to update peer',
                'error'
            );
        }
    };

    const handleRevokePeer = async (peer) => {
        if (!window.confirm(`Revoke VPN peer '${peer.name}'? Active tunnels will disconnect immediately.`)) {
            return;
        }
        try {
            await apiClient.delete(`/projects/${projectId}/_vpn/peers/${peer.id}`);
            showNotification?.(`Peer '${peer.name}' revoked.`, 'success');
            await fetchVpn();
        } catch (err) {
            showNotification?.(
                err?.response?.data?.detail || 'Failed to revoke peer',
                'error'
            );
        }
    };

    const config = vpnData?.config || {};
    const peers = vpnData?.peers || [];
    const downloads = vpnData?.downloads || [];
    const canManage = Boolean(vpnData?.can_manage);

    const peerColumns = [
        {
            key: 'name',
            label: 'Device Name',
            render: (row) => (
                <span className="text-xs font-semibold">{row.name}</span>
            ),
        },
        {
            key: 'owner_username',
            label: 'Owner',
            render: (row) => (
                <span className="text-xs text-slate-400">{row.owner_username || '—'}</span>
            ),
        },
        {
            key: 'assigned_ip',
            label: 'Tunnel IP',
            render: (row) => (
                <code className="text-xs font-mono">{row.assigned_ip}/32</code>
            ),
        },
        {
            key: 'status',
            label: 'Status',
            render: (row) => <StatusBadge status={row.status} />,
        },
        {
            key: 'expires_at',
            label: 'Expires',
            render: (row) => (
                <span className="text-xs text-slate-400">
                    {row.expires_at ? new Date(row.expires_at).toLocaleDateString() : 'Never'}
                </span>
            ),
        },
        {
            key: 'last_handshake_at',
            label: 'Last Handshake',
            render: (row) => (
                <span className="text-xs text-slate-400">
                    {row.last_handshake_at
                        ? new Date(row.last_handshake_at).toLocaleString()
                        : '—'}
                </span>
            ),
        },
        {
            key: 'actions',
            label: 'Actions',
            align: 'right',
            render: (row) => (
                <div className="flex items-center justify-end gap-2">
                    <button
                        id={`project-vpn-peer-toggle-${row.id}`}
                        type="button"
                        className="dxc-btn-icon-sm"
                        title={row.enabled ? 'Disable peer' : 'Enable peer'}
                        onClick={() => handleTogglePeer(row)}
                    >
                        <Power size={14} />
                    </button>
                    <button
                        id={`project-vpn-peer-revoke-${row.id}`}
                        type="button"
                        className="dxc-btn-icon-sm text-rose-400 hover:text-rose-300"
                        title="Revoke peer"
                        onClick={() => handleRevokePeer(row)}
                    >
                        <Trash2 size={14} />
                    </button>
                </div>
            ),
        },
    ];

    if (loading && !vpnData) {
        return (
            <div className="text-sm text-slate-400 py-8 text-center">
                Loading project VPN configuration...
            </div>
        );
    }

    return (
        <div id="project-vpn-tab" className="space-y-5">
            {loadError && (
                <div
                    id="project-vpn-error-banner"
                    className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-400"
                >
                    <AlertTriangle size={16} className="shrink-0 mt-0.5" />
                    <span>{loadError}</span>
                </div>
            )}
            <PanelCard
                id="project-vpn-status-card"
                title="Project WireGuard VPN (HTTPS/WSS)"
                subtitle="Zero-port private tunnel routed through the cluster Envoy Gateway on TCP 443"
                icon={ShieldCheck}
                darkMode={darkMode}
                headerRight={
                    <div className="flex items-center gap-2">
                        <StatusBadge
                            status={config.enabled ? config.pod_status?.status || 'pending' : 'offline'}
                        />
                        <button
                            id="project-vpn-refresh-btn"
                            type="button"
                            className="dxc-btn-secondary px-4 py-2 whitespace-nowrap"
                            onClick={fetchVpn}
                        >
                            <RefreshCw size={14} />
                            Refresh
                        </button>
                        {canManage && (
                            <button
                                id="project-vpn-toggle-btn"
                                type="button"
                                disabled={saving}
                                className={cn(
                                    config.enabled ? 'dxc-btn-danger' : 'dxc-btn-primary',
                                    'px-4 py-2 whitespace-nowrap'
                                )}
                                onClick={handleToggleEnabled}
                            >
                                <Power size={14} />
                                {config.enabled ? 'Disable VPN' : 'Enable VPN'}
                            </button>
                        )}
                    </div>
                }
            >
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 text-sm">
                    <div className={cn('rounded-xl p-3 border', darkMode ? 'border-slate-800 bg-slate-900/40' : 'border-slate-200 bg-slate-50')}>
                        <div className="text-xs font-semibold text-slate-400 mb-1">WSS Endpoint</div>
                        <div className="flex items-center gap-2">
                            <code className="text-xs font-mono truncate">
                                {config.ingress_host ? `wss://${config.ingress_host}` : 'Requires ingress domain'}
                            </code>
                            {config.ingress_host && (
                                <button
                                    id="project-vpn-copy-host-btn"
                                    type="button"
                                    className="dxc-btn-icon-sm shrink-0"
                                    onClick={() => handleCopy(`wss://${config.ingress_host}`, 'host')}
                                >
                                    {copiedKey === 'host' ? <Check size={12} /> : <Copy size={12} />}
                                </button>
                            )}
                        </div>
                    </div>

                    <div className={cn('rounded-xl p-3 border', darkMode ? 'border-slate-800 bg-slate-900/40' : 'border-slate-200 bg-slate-50')}>
                        <div className="text-xs font-semibold text-slate-400 mb-1">Project VPN Subnet</div>
                        <code className="text-xs font-mono">
                            {config.vpn_subnet || 'Auto-assigned on enable'}
                        </code>
                    </div>

                    <div className={cn('rounded-xl p-3 border', darkMode ? 'border-slate-800 bg-slate-900/40' : 'border-slate-200 bg-slate-50')}>
                        <div className="text-xs font-semibold text-slate-400 mb-1">Transport Mode</div>
                        <span className="text-xs font-semibold uppercase">
                            {config.transport_mode || 'wss'} (TCP 443)
                        </span>
                    </div>

                    <div className={cn('rounded-xl p-3 border', darkMode ? 'border-slate-800 bg-slate-900/40' : 'border-slate-200 bg-slate-50')}>
                        <div className="text-xs font-semibold text-slate-400 mb-1">Namespace Isolation</div>
                        <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold">
                                {config.isolate_namespace ?? true ? 'Strict (Project + DNS)' : 'Cluster-wide'}
                            </span>
                            {canManage && config.enabled && (
                                <button
                                    id="project-vpn-toggle-isolation-btn"
                                    type="button"
                                    className="text-xs font-semibold text-indigo-400 hover:text-indigo-300"
                                    onClick={handleToggleIsolation}
                                >
                                    Toggle
                                </button>
                            )}
                        </div>
                    </div>
                </div>
            </PanelCard>

            <DataTable
                id="project-vpn-peers-table"
                title="VPN Peers"
                subtitle="Authorized developer devices for this project"
                icon={<KeyRound size={16} />}
                showCount
                rowKey={(row) => row.id}
                columns={peerColumns}
                rows={peers}
                paginated
                darkMode={darkMode}
                emptyMessage={
                    config.enabled
                        ? 'No VPN peers registered yet. Add a device to download its profile.'
                        : 'Enable VPN above and run Project Sync before adding peers.'
                }
                headerActions={
                    <button
                        id="project-vpn-add-peer-btn"
                        type="button"
                        disabled={!config.enabled}
                        className="dxc-btn-primary px-4 py-2 whitespace-nowrap"
                        onClick={() => setShowAddModal(true)}
                    >
                        <Plus size={14} />
                        Add Device Peer
                    </button>
                }
            />

            <PanelCard
                id="project-vpn-client-downloads-card"
                title="Connect from Your Machine"
                subtitle="Download the standalone client and follow the setup steps for your OS"
                icon={Download}
                darkMode={darkMode}
            >
                <div className={cn('rounded-xl p-4 border space-y-4', darkMode ? 'border-slate-800 bg-slate-950/60' : 'border-slate-200 bg-slate-50')}>
                    {(() => {
                        const samplePeer = peers[0]?.name || '<device>';
                        const profileFile = `${projectName}-${samplePeer}.citadel-vpn.yaml`;

                        const osGuides = {
                            linux: {
                                label: 'Linux',
                                osKey: 'linux',
                                steps: [
                                    {
                                        id: 'linux-extract',
                                        title: '1. Extract archive',
                                        desc: 'use citadel-vpn-linux-arm64.tar.gz on ARM64',
                                        cmd: 'tar -xzf citadel-vpn-linux-amd64.tar.gz',
                                    },
                                    {
                                        id: 'linux-up',
                                        title: '2a. Full VPN + Split-DNS',
                                        desc: 'recommended; auto-routes *.svc.cluster.local via resolvectl',
                                        cmd: `sudo ./citadel-vpn up ./${profileFile}`,
                                    },
                                    {
                                        id: 'linux-proxy',
                                        title: '2b. Rootless Proxy',
                                        desc: 'no sudo; SOCKS5 on 127.0.0.1:1080 + optional -L forward',
                                        cmd: `./citadel-vpn proxy -L 5432:<service>.${projectName}.svc.cluster.local:5432 ./${profileFile}`,
                                    },
                                ],
                            },
                            macos: {
                                label: 'macOS',
                                osKey: 'darwin',
                                steps: [
                                    {
                                        id: 'macos-extract',
                                        title: '1. Extract & clear quarantine',
                                        desc: 'use citadel-vpn-darwin-amd64.tar.gz on Intel Macs',
                                        cmd: 'tar -xzf citadel-vpn-darwin-arm64.tar.gz && xattr -d com.apple.quarantine ./citadel-vpn',
                                    },
                                    {
                                        id: 'macos-up',
                                        title: '2a. Full VPN + Split-DNS',
                                        desc: 'creates utun + /etc/resolver entries (cleaned up on Ctrl+C)',
                                        cmd: `sudo ./citadel-vpn up ./${profileFile}`,
                                    },
                                    {
                                        id: 'macos-proxy',
                                        title: '2b. Rootless Proxy',
                                        desc: 'no sudo; SOCKS5 on 127.0.0.1:1080 + optional -L forward',
                                        cmd: `./citadel-vpn proxy -L 5432:<service>.${projectName}.svc.cluster.local:5432 ./${profileFile}`,
                                    },
                                ],
                            },
                            windows: {
                                label: 'Windows',
                                osKey: 'windows',
                                steps: [
                                    {
                                        id: 'win-extract',
                                        title: '1. Extract archive',
                                        desc: 'includes citadel-vpn.exe and wintun.dll',
                                        cmd: 'Expand-Archive .\\citadel-vpn-windows-amd64.zip -DestinationPath .',
                                    },
                                    {
                                        id: 'win-up',
                                        title: '2a. Full VPN + Split-DNS (PowerShell as Administrator)',
                                        desc: 'uses bundled wintun.dll; configures NRPT rules',
                                        cmd: `.\\citadel-vpn.exe up .\\${profileFile}`,
                                    },
                                    {
                                        id: 'win-proxy',
                                        title: '2b. Rootless Proxy',
                                        desc: 'no Administrator required; SOCKS5 on 127.0.0.1:1080 + optional -L forward',
                                        cmd: `.\\citadel-vpn.exe proxy -L 5432:<service>.${projectName}.svc.cluster.local:5432 .\\${profileFile}`,
                                    },
                                ],
                            },
                        };

                        const currentGuide = osGuides[guideOs] || osGuides.linux;
                        const osDownloads = downloads.filter((item) => item.os === currentGuide.osKey);
                        return (
                            <>
                                <div
                                    id="project-vpn-os-tabs"
                                    className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60"
                                >
                                    {Object.entries(osGuides).map(([key, info]) => (
                                        <button
                                            key={key}
                                            id={`project-vpn-os-tab-${key}`}
                                            type="button"
                                            onClick={() => setGuideOs(key)}
                                            className={cn(
                                                'min-h-[30px] px-3 py-1 rounded-md text-xs font-semibold transition-all whitespace-nowrap',
                                                guideOs === key
                                                    ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                                                    : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'
                                            )}
                                        >
                                            {info.label}
                                        </button>
                                    ))}
                                </div>

                                {osDownloads.length > 0 && (
                                    <div className="flex flex-wrap gap-2">
                                        {osDownloads.map((item) => (
                                            <a
                                                key={item.filename}
                                                id={`project-vpn-download-${item.os}-${item.arch}`}
                                                href={`/downloads/${item.filename}`}
                                                download={item.filename}
                                                className="dxc-btn-primary px-4 py-2 whitespace-nowrap"
                                            >
                                                <Download size={14} />
                                                Download {item.label}
                                            </a>
                                        ))}
                                    </div>
                                )}

                                <div className="space-y-3">
                                    {currentGuide.steps.map((step) => (
                                        <div key={step.id} className="space-y-1">
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                                                    {step.title}
                                                    <span className="font-normal text-slate-500 dark:text-slate-400">
                                                        {' '}— {step.desc}
                                                    </span>
                                                </span>
                                                <button
                                                    id={`project-vpn-copy-${step.id}-btn`}
                                                    type="button"
                                                    className="dxc-btn-icon-sm shrink-0"
                                                    title="Copy command"
                                                    onClick={() => handleCopy(step.cmd, step.id)}
                                                >
                                                    {copiedKey === step.id ? <Check size={12} /> : <Copy size={12} />}
                                                </button>
                                            </div>
                                            <code
                                                className={cn(
                                                    'block text-xs font-mono rounded-lg px-3 py-2 border overflow-x-auto whitespace-nowrap',
                                                    darkMode
                                                        ? 'border-slate-800 bg-slate-900 text-slate-200'
                                                        : 'border-slate-200 bg-white text-slate-800'
                                                )}
                                            >
                                                {step.cmd}
                                            </code>
                                        </div>
                                    ))}
                                </div>
                            </>
                        );
                    })()}
                </div>
            </PanelCard>

            <Modal
                isOpen={showAddModal}
                title="Add VPN Device Peer"
                onClose={() => setShowAddModal(false)}
                maxWidth="max-w-lg"
            >
                    <form onSubmit={handleCreatePeer} className="space-y-4">
                        <div>
                            <label htmlFor="project-vpn-peer-name-input" className="dxc-label">
                                Device Name
                            </label>
                            <input
                                id="project-vpn-peer-name-input"
                                type="text"
                                required
                                placeholder="e.g. dev-laptop"
                                className="dxc-input w-full"
                                value={peerName}
                                onChange={(e) => setPeerName(e.target.value)}
                            />
                        </div>

                        <div>
                            <label htmlFor="project-vpn-peer-ttl-select" className="dxc-label">
                                Expiration (TTL)
                            </label>
                            <select
                                id="project-vpn-peer-ttl-select"
                                className="dxc-input w-full"
                                value={peerTtl}
                                onChange={(e) => setPeerTtl(e.target.value)}
                            >
                                {(vpnData?.ttl_presets || ['24h', '7d', '30d', '90d', 'never']).map(
                                    (preset) => (
                                        <option key={preset} value={preset}>
                                            {TTL_LABELS[preset] || preset}
                                        </option>
                                    )
                                )}
                            </select>
                        </div>

                        <div>
                            <label htmlFor="project-vpn-peer-pubkey-input" className="dxc-label">
                                WireGuard Public Key (Optional — Bring Your Own Key)
                            </label>
                            <input
                                id="project-vpn-peer-pubkey-input"
                                type="text"
                                placeholder="Leave blank to generate a one-time keypair"
                                className="dxc-input w-full font-mono text-xs"
                                value={byoPublicKey}
                                onChange={(e) => setByoPublicKey(e.target.value)}
                            />
                        </div>

                        <label className="flex items-center gap-2 text-sm cursor-pointer">
                            <input
                                id="project-vpn-peer-psk-checkbox"
                                type="checkbox"
                                checked={usePsk}
                                onChange={(e) => setUsePsk(e.target.checked)}
                            />
                            Enable WireGuard preshared key (recommended)
                        </label>

                        <div className="flex justify-end gap-2 pt-2">
                            <button
                                id="project-vpn-cancel-peer-btn"
                                type="button"
                                className="dxc-btn-secondary px-4 py-2 whitespace-nowrap"
                                onClick={() => setShowAddModal(false)}
                            >
                                Cancel
                            </button>
                            <button
                                id="project-vpn-submit-peer-btn"
                                type="submit"
                                disabled={creatingPeer}
                                className="dxc-btn-primary px-4 py-2 whitespace-nowrap"
                            >
                                {creatingPeer ? 'Creating...' : 'Create Peer'}
                            </button>
                        </div>
                    </form>
                </Modal>

            <Modal
                isOpen={Boolean(createdProfile)}
                title="Download VPN Profile (Shown Once)"
                onClose={() => setCreatedProfile(null)}
                maxWidth="max-w-2xl"
            >
                    <div className="space-y-4">
                        <div className="flex items-start gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                            <AlertTriangle size={16} className="shrink-0 mt-0.5" />
                            <span>
                                Save this profile now. The client private key and bearer token are
                                never stored on Citadel and cannot be shown again.
                            </span>
                        </div>

                        <pre
                            id="project-vpn-profile-yaml-preview"
                            className={cn(
                                'rounded-xl border p-3 text-xs font-mono overflow-auto max-h-72',
                                darkMode
                                    ? 'border-slate-800 bg-slate-950 text-slate-200'
                                    : 'border-slate-200 bg-slate-50 text-slate-800'
                            )}
                        >
                            {createdProfile?.profile_yaml}
                        </pre>

                        <div className="flex justify-end gap-2">
                            <button
                                id="project-vpn-copy-profile-btn"
                                type="button"
                                className="dxc-btn-secondary px-4 py-2 whitespace-nowrap"
                                onClick={() =>
                                    handleCopy(createdProfile?.profile_yaml || '', 'profile')
                                }
                            >
                                {copiedKey === 'profile' ? <Check size={14} /> : <Copy size={14} />}
                                {copiedKey === 'profile' ? 'Copied' : 'Copy YAML'}
                            </button>
                            <button
                                id="project-vpn-download-profile-btn"
                                type="button"
                                className="dxc-btn-primary px-4 py-2 whitespace-nowrap"
                                onClick={handleDownloadProfile}
                            >
                                <Download size={14} />
                                Download {createdProfile?.filename}
                            </button>
                        </div>
                    </div>
                </Modal>
        </div>
    );
};

export default ProjectVpnTab;
