// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useMemo, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Search,
    Monitor,
    Layers,
    Rocket,
    Server,
    Briefcase,
    Database,
    Boxes,
    Wind,
    RefreshCcw,
    Network,
    Activity,
    BarChart3,
    Box,
    ShieldCheck,
    Mail,
    HardDrive,
    Key,
    GitBranch,
    Users,
    ArrowUpCircle,
    User,
    X,
    CornerDownLeft,
} from 'lucide-react';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';

const BASE_COMMAND_ITEMS = [
    { name: 'Fleet Overview', to: '/', category: 'Overview', icon: Monitor, keywords: 'home dashboard health' },
    { name: 'Data Platforms', to: '/data-platforms', category: 'Overview', icon: Layers, keywords: 'suites blueprints' },
    { name: 'Quickstart Wizard', to: '/getting-started', category: 'Overview', icon: Rocket, keywords: 'wizard deploy start' },
    { name: 'Kubernetes Clusters', to: '/k8s-clusters', category: 'Environment', icon: Server, keywords: 'k8s k3s nodes' },
    { name: 'Projects', to: '/projects', category: 'Environment', icon: Briefcase, keywords: 'tenants namespaces' },
    { name: 'Database Sources', to: '/database-sources', category: 'Data Sources', icon: Database, keywords: 'connections' },
    { name: 'PostgreSQL', to: '/platform/pgsql', category: 'Infrastructure', icon: Database, keywords: 'pg cloudnativepg' },
    { name: 'FoundationDB', to: '/platform/foundationdb', category: 'Infrastructure', icon: HardDrive, keywords: 'fdb kv metadata', featureFlag: 'enable_doris_disaggregated' },
    { name: 'Apache Doris', to: '/platform/doris', category: 'Infrastructure', icon: Database, keywords: 'olap warehouse' },
    { name: 'Apache Doris (Disaggregated)', to: '/platform/doris-disaggregated', category: 'Infrastructure', icon: Database, keywords: 'olap warehouse decoupled fdb s3', featureFlag: 'enable_doris_disaggregated' },
    { name: 'Hive Metastore', to: '/platform/hive-metastore', category: 'Infrastructure', icon: Boxes, keywords: 'hms catalog' },
    { name: 'Trino', to: '/platform/trino', category: 'Infrastructure', icon: Wind, keywords: 'sql query' },
    { name: 'Apache Kafka', to: '/platform/kafka', category: 'Infrastructure', icon: RefreshCcw, keywords: 'streaming' },
    { name: 'Apache NiFi', to: '/platform/nifi', category: 'Infrastructure', icon: Network, keywords: 'flows ingestion' },
    { name: 'Apache Airflow', to: '/platform/airflow', category: 'Infrastructure', icon: Activity, keywords: 'dags workflows' },
    { name: 'Apache Superset', to: '/platform/superset', category: 'Infrastructure', icon: BarChart3, keywords: 'bi dashboards' },
    { name: 'Custom Apps', to: '/platform/custom-app', category: 'Infrastructure', icon: Box, keywords: 'apps' },
    { name: 'Stacks', to: '/stacks', category: 'Administration', icon: Layers, keywords: 'versions helm' },
    { name: 'LDAP Configs', to: '/ldap-configs', category: 'Integrations', icon: ShieldCheck, keywords: 'auth directory' },
    { name: 'SMTP Configs', to: '/smtp-configs', category: 'Integrations', icon: Mail, keywords: 'email' },
    { name: 'S3 Storages', to: '/s3-storages', category: 'Integrations', icon: HardDrive, keywords: 'object storage minio' },
    { name: 'SSH Keys', to: '/ssh-keys', category: 'Integrations', icon: Key, keywords: 'keys' },
    { name: 'Git Repositories', to: '/git-repos', category: 'Integrations', icon: GitBranch, keywords: 'git' },
    { name: 'Container Registry', to: '/container-registries', category: 'Integrations', icon: Layers, keywords: 'docker oci' },
    { name: 'Trusted Certificates', to: '/trusted-certs', category: 'Integrations', icon: ShieldCheck, keywords: 'tls ssl ca' },
    { name: 'User Settings', to: '/user-settings', category: 'Account', icon: User, keywords: 'profile password' },
];

const SUPERADMIN_COMMAND_ITEMS = [
    { name: 'Users', to: '/users', category: 'System', icon: Users, keywords: 'accounts roles' },
    { name: 'System Updates', to: '/system/updates', category: 'System', icon: ArrowUpCircle, keywords: 'upgrade version' },
];

/**
 * Global Command Palette modal (Cmd/Ctrl+K) for fast keyboard and pointer navigation across pages and projects.
 */
const CommandPalette = ({ isOpen, onClose, darkMode, projects = [], onSelectProject }) => {
    const navigate = useNavigate();
    const { user, featureFlags } = useAuth();
    const [query, setQuery] = useState('');
    const [activeIndex, setActiveIndex] = useState(0);
    const inputRef = useRef(null);

    const allItems = useMemo(() => {
        const visibleBase = BASE_COMMAND_ITEMS.filter(
            (item) => !item.featureFlag || Boolean(featureFlags?.[item.featureFlag])
        );
        const nav = user?.is_superadmin
            ? [...visibleBase, ...SUPERADMIN_COMMAND_ITEMS]
            : visibleBase;

        const projectItems = projects.map((p) => ({
            name: `Switch Project: ${p.title || p.name}`,
            category: 'Project Context',
            icon: Briefcase,
            keywords: `${p.name} ${p.title || ''} project`,
            action: () => onSelectProject?.(p),
        }));

        if (projects.length > 0) {
            projectItems.unshift({
                name: 'Switch Project: All Projects',
                category: 'Project Context',
                icon: Briefcase,
                keywords: 'all projects reset context',
                action: () => onSelectProject?.(null),
            });
        }

        return [...nav, ...projectItems];
    }, [user?.is_superadmin, featureFlags, projects, onSelectProject]);

    const filtered = useMemo(() => {
        const q = query.trim().toLowerCase();
        if (!q) return allItems;
        return allItems.filter(
            (item) =>
                item.name.toLowerCase().includes(q) ||
                item.category.toLowerCase().includes(q) ||
                item.keywords.toLowerCase().includes(q)
        );
    }, [allItems, query]);

    useEffect(() => {
        if (isOpen) {
            const timer = setTimeout(() => inputRef.current?.focus(), 20);
            return () => clearTimeout(timer);
        }
    }, [isOpen]);

    if (!isOpen) return null;

    const handleClose = () => {
        setQuery('');
        setActiveIndex(0);
        onClose();
    };

    const handleSelect = (item) => {
        if (item.action) {
            item.action();
        } else if (item.to) {
            navigate(item.to);
        }
        handleClose();
    };

    const handleKeyDown = (e) => {
        if (e.key === 'Escape') {
            e.preventDefault();
            handleClose();
        } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            setActiveIndex((prev) => (filtered.length > 0 ? (prev + 1) % filtered.length : 0));
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setActiveIndex((prev) => (filtered.length > 0 ? (prev - 1 + filtered.length) % filtered.length : 0));
        } else if (e.key === 'Enter' && filtered[activeIndex]) {
            e.preventDefault();
            handleSelect(filtered[activeIndex]);
        }
    };

    return (
        <div
            className="fixed inset-0 z-[100] flex items-start justify-center pt-[10vh] px-4 bg-black/60 backdrop-blur-sm"
            onClick={handleClose}
            role="dialog"
            aria-modal="true"
            aria-label="Quick navigation command palette"
        >
            <div
                className={cn(
                    'w-full max-w-xl rounded-2xl border shadow-2xl overflow-hidden',
                    darkMode ? 'bg-[#0c0e12] border-slate-800 text-slate-100' : 'bg-white border-slate-200 text-slate-900'
                )}
                onClick={(e) => e.stopPropagation()}
                onKeyDown={handleKeyDown}
            >
                <div className={cn(
                    'flex items-center gap-3 px-4 py-3.5 border-b',
                    darkMode ? 'border-slate-800' : 'border-slate-200'
                )}>
                    <Search size={18} className="text-slate-400 shrink-0" />
                    <input
                        ref={inputRef}
                        id="command-palette-input"
                        type="text"
                        value={query}
                        onChange={(e) => {
                            setQuery(e.target.value);
                            setActiveIndex(0);
                        }}
                        placeholder="Jump to a service, page, or project..."
                        className="flex-1 bg-transparent text-base outline-none placeholder:text-slate-400"
                    />
                    <button
                        type="button"
                        onClick={handleClose}
                        aria-label="Close quick navigation"
                        className="min-w-[36px] min-h-[36px] inline-flex items-center justify-center rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                    >
                        <X size={18} />
                    </button>
                </div>

                <div className="max-h-[55vh] overflow-y-auto p-2 space-y-1">
                    {filtered.length === 0 ? (
                        <div className="py-8 text-center text-sm text-slate-500">
                            No matching pages or projects found.
                        </div>
                    ) : (
                        filtered.map((item, idx) => {
                            const Icon = item.icon;
                            const isSelected = idx === activeIndex;
                            return (
                                <button
                                    key={`${item.category}-${item.name}`}
                                    type="button"
                                    onClick={() => handleSelect(item)}
                                    onMouseEnter={() => setActiveIndex(idx)}
                                    className={cn(
                                        'w-full min-h-[42px] flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl text-left transition-colors',
                                        isSelected
                                            ? 'bg-blue-600/15 text-blue-600 dark:text-blue-400'
                                            : 'hover:bg-slate-100 dark:hover:bg-slate-800/70 text-slate-700 dark:text-slate-200'
                                    )}
                                >
                                    <div className="flex items-center gap-3 min-w-0">
                                        <Icon size={18} className="shrink-0 opacity-80" />
                                        <span className="font-medium text-sm sm:text-base truncate">{item.name}</span>
                                    </div>
                                    <div className="flex items-center gap-2 shrink-0">
                                        <span className="text-xs px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                                            {item.category}
                                        </span>
                                        {isSelected && <CornerDownLeft size={14} className="opacity-70" />}
                                    </div>
                                </button>
                            );
                        })
                    )}
                </div>

                <div className={cn(
                    'px-4 py-2.5 border-t text-xs flex items-center justify-between text-slate-500',
                    darkMode ? 'border-slate-800 bg-slate-900/40' : 'border-slate-200 bg-slate-50'
                )}>
                    <span>Use ↑↓ to navigate, Enter to open</span>
                    <span>Esc to close</span>
                </div>
            </div>
        </div>
    );
};

export default CommandPalette;
