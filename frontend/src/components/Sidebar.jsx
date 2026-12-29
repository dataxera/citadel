// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { useState, useEffect, useMemo } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
    Monitor,
    Briefcase,
    Database,
    Wind,
    Layers,
    Activity,
    Archive,
    BarChart3,
    ShieldCheck,
    Server,
    HardDrive,
    ChevronLeft,
    ChevronRight,
    ChevronDown,
    Boxes,
    Box,
    Search,
    Key,
    GitBranch,
    RefreshCcw,
    Network,
    Users,
    Mail,
    X,
    ArrowUpCircle,
    Rocket,
} from 'lucide-react';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';
import { Tooltip } from './Tooltip';

const NAV_ITEMS = [
    { name: 'Fleet Overview', to: '/', icon: Monitor },
    { name: 'Data Platforms', to: '/data-platforms', icon: Layers },
    { name: 'Quickstart Wizard', to: '/getting-started', icon: Rocket },
];

const INTEGRATION_ITEMS = [
    { name: 'S3 Storages', to: '/s3-storages', icon: HardDrive },
    { name: 'Git Repositories', to: '/git-repos', icon: GitBranch },
    { name: 'Container Registry', to: '/container-registries', icon: Layers },
    { name: 'LDAP Configs', to: '/ldap-configs', icon: ShieldCheck },
    { name: 'SMTP Configs', to: '/smtp-configs', icon: Mail },
    { name: 'SSH Keys', to: '/ssh-keys', icon: Key },
    { name: 'Trusted Certificates', to: '/trusted-certs', icon: ShieldCheck },
];

const ADMIN_ITEMS = [
    { name: 'Stacks', to: '/stacks', icon: Layers },
];

const SUPERADMIN_ITEMS = [
    { name: 'Users', to: '/users', icon: Users },
    { name: 'Enterprise License', to: '/system/license', icon: Key },
    { name: 'System Updates', to: '/system/updates', icon: ArrowUpCircle },
];

const ENVIRONMENT_ITEMS = [
    { name: 'K8s Clusters', to: '/k8s-clusters', icon: Server },
    { name: 'Projects', to: '/projects', icon: Briefcase },
];

const BACKUP_ITEMS = [
    { name: 'PostgreSQL Backups', to: '/backup/pgsql', icon: Archive },
    { name: 'Doris Backups', to: '/backup/doris', icon: Archive },
    { name: 'NiFi Backups', to: '/backup/nifi', icon: Archive },
];

const DATA_SOURCE_ITEMS = [
    { name: 'Database Sources', to: '/database-sources', icon: Database },
];


const INFRA_ITEMS = [
    { name: 'PostgreSQL', to: '/platform/pgsql', icon: Database },
    { name: 'FoundationDB', to: '/platform/foundationdb', icon: HardDrive, featureFlag: 'enable_doris_disaggregated' },
    { name: 'Apache Doris', to: '/platform/doris', icon: Database },
    { name: 'Apache Doris (Disaggregated)', to: '/platform/doris-disaggregated', icon: Database, featureFlag: 'enable_doris_disaggregated' },
    { name: 'Hive Metastore', to: '/platform/hive-metastore', icon: Boxes },
    { name: 'Trino', to: '/platform/trino', icon: Wind },
    { name: 'Apache Kafka', to: '/platform/kafka', icon: RefreshCcw },
    { name: 'Apache NiFi', to: '/platform/nifi', icon: Network },
    { name: 'Apache Airflow', to: '/platform/airflow', icon: Activity },
    { name: 'Apache Superset', to: '/platform/superset', icon: BarChart3 },
    { name: 'Custom Apps', to: '/platform/custom-app', icon: Box },
];

const Sidebar = ({ darkMode, isCollapsed, toggleSidebar, isMobileOpen = false, onCloseMobile, onNavItemClick, platformAlerts = {} }) => {
    const { user, brandName, brandLogo, brandBgColor, edition, featureFlags } = useAuth();
    const location = useLocation();
    const sidebarBg = darkMode ? "bg-[#0c0e12]" : "bg-white";
    const borderCol = darkMode ? "border-slate-800" : "border-slate-200";
    const effectiveCollapsed = isCollapsed && !isMobileOpen;
    const [navFilter, setNavFilter] = useState('');
    const [collapsedSections, setCollapsedSections] = useState(() => {
        try {
            const saved = localStorage.getItem('citadel-sidebar-sections');
            return saved ? JSON.parse(saved) : { Administration: true };
        } catch {
            return { Administration: true };
        }
    });

    useEffect(() => {
        localStorage.setItem('citadel-sidebar-sections', JSON.stringify(collapsedSections));
    }, [collapsedSections]);

    const toggleSection = (sectionName) => {
        setCollapsedSections((prev) => ({ ...prev, [sectionName]: !prev[sectionName] }));
    };

    const handleClick = (to) => {
        if (location.pathname === to) {
            onNavItemClick?.();
        }
        onCloseMobile?.();
    };

    const adminAndSuperadminItems = useMemo(() => {
        return user?.is_superadmin ? [...ADMIN_ITEMS, ...SUPERADMIN_ITEMS] : ADMIN_ITEMS;
    }, [user?.is_superadmin]);

    const visibleInfraItems = useMemo(() => {
        return INFRA_ITEMS.filter((item) => !item.featureFlag || Boolean(featureFlags?.[item.featureFlag]));
    }, [featureFlags]);

    const sections = useMemo(() => ([
        { title: 'Environment', items: ENVIRONMENT_ITEMS },
        { title: 'Data Sources', items: DATA_SOURCE_ITEMS },
        { title: 'Infrastructure', items: visibleInfraItems },
        { title: 'Backups', items: BACKUP_ITEMS },
        { title: 'Integrations', items: INTEGRATION_ITEMS },
        { title: 'Administration', items: adminAndSuperadminItems },
    ]), [adminAndSuperadminItems, visibleInfraItems]);

    const filterQuery = navFilter.trim().toLowerCase();

    const renderNavItem = (item) => {
        const Icon = item.icon;
        const alertInfo = platformAlerts?.[item.to];
        const alertCount = alertInfo?.count || 0;
        const isCritical = alertInfo?.severity === 'critical';
        const tooltipLabel = alertCount > 0
            ? `${item.name} (${alertCount} ${alertCount === 1 ? 'alert' : 'alerts'})`
            : item.name;

        return (
            <Tooltip key={item.to} content={tooltipLabel} disabled={!effectiveCollapsed} side="right">
                <NavLink
                    to={item.to}
                    onClick={() => handleClick(item.to)}
                    className={({ isActive }) => cn(
                        "dxc-nav-item relative flex items-center transition-all duration-200 min-h-[38px]",
                        effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-1.5 rounded-lg gap-2.5",
                        isActive
                            ? 'bg-blue-600/10 text-blue-500 dark:text-blue-400 border border-blue-500/20 font-semibold'
                            : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                    )}
                >
                    <Icon size={18} className="shrink-0" />
                    {!effectiveCollapsed && (
                        <>
                            <span className="whitespace-nowrap overflow-hidden truncate text-sm flex-1">{item.name}</span>
                            {alertCount > 0 && (
                                <span
                                    aria-label={`${alertCount} ${alertCount === 1 ? 'alert' : 'alerts'}`}
                                    className={cn(
                                        "sidebar-alert-pill shrink-0 inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full text-xs font-bold tabular-nums border",
                                        isCritical
                                            ? "bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/30"
                                            : "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30"
                                    )}
                                >
                                    {alertCount}
                                </span>
                            )}
                        </>
                    )}
                    {effectiveCollapsed && alertCount > 0 && (
                        <span
                            aria-label={`${alertCount} ${alertCount === 1 ? 'alert' : 'alerts'}`}
                            className={cn(
                                "sidebar-alert-pill absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full text-xs font-bold tabular-nums flex items-center justify-center text-white shadow-sm",
                                isCritical ? "bg-red-500" : "bg-amber-500"
                            )}
                        >
                            {alertCount > 99 ? '99+' : alertCount}
                        </span>
                    )}
                </NavLink>
            </Tooltip>
        );
    };

    return (
        <>
            {isMobileOpen && (
                <div
                    className="fixed inset-0 bg-black/60 backdrop-blur-sm z-[65] md:hidden"
                    onClick={onCloseMobile}
                    aria-hidden="true"
                />
            )}
            <aside className={cn(
                "border-r flex flex-col fixed h-full z-[70] transition-all duration-300 ease-in-out",
                isMobileOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0",
                effectiveCollapsed ? "w-full sm:w-[266px] md:w-20" : "w-full sm:w-[266px]",
                sidebarBg,
                borderCol
            )}>
            <div className={cn("h-16 border-b flex items-center transition-all duration-300",
                borderCol,
                effectiveCollapsed ? "justify-between px-6 md:justify-center md:px-0" : "px-5 gap-3 justify-between"
            )}>
                <div className="flex items-center gap-3 min-w-0">
                    <div 
                        className="w-9 h-9 bg-blue-600 rounded-xl border border-slate-200/80 dark:border-white/10 flex items-center justify-center shrink-0 shadow-md shadow-blue-600/15 overflow-hidden"
                        style={brandBgColor ? { backgroundColor: brandBgColor, boxShadow: `0 6px 14px -3px ${brandBgColor}26` } : {}}
                    >
                        {brandLogo ? (
                            <div 
                                className="w-7 h-7 text-white flex items-center justify-center svg-container [&>svg]:w-full [&>svg]:h-full [&>svg]:stroke-current" 
                                dangerouslySetInnerHTML={{ __html: brandLogo }} 
                            />
                        ) : (
                            <Layers className="text-white" size={22} />
                        )}
                    </div>
                    {!effectiveCollapsed && (
                        <div className="flex items-center gap-2 min-w-0">
                            <h1 className={cn(
                                "text-xl font-bold tracking-tight whitespace-nowrap overflow-hidden transition-opacity duration-300",
                                darkMode ? 'text-white' : 'text-slate-900'
                            )}>
                                {brandName}
                            </h1>
                            {edition && (
                                <span
                                    id="sidebar-edition-badge"
                                    title={edition === 'enterprise' ? 'Enterprise Edition' : 'Community Edition'}
                                    className={cn(
                                        "px-1.5 py-0.5 rounded-md text-xs font-bold uppercase tracking-wider shrink-0 border",
                                        edition === 'enterprise'
                                            ? "bg-amber-500/15 text-amber-600 dark:text-amber-300 border-amber-500/30"
                                            : "bg-blue-500/15 text-blue-600 dark:text-blue-300 border-blue-500/30"
                                    )}
                                >
                                    {edition === 'enterprise' ? 'EE' : 'CE'}
                                </span>
                            )}
                        </div>
                    )}
                </div>
                {onCloseMobile && (
                    <button
                        type="button"
                        onClick={onCloseMobile}
                        aria-label="Close navigation menu"
                        className="min-w-[38px] min-h-[38px] p-2 inline-flex items-center justify-center rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 md:hidden shrink-0"
                    >
                        <X size={20} />
                    </button>
                )}
            </div>


            {/* Desktop Toggle Button */}
            <button
                onClick={toggleSidebar}
                aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                className="hidden md:flex absolute -right-4 top-[14px] w-9 h-9 rounded-full border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 items-center justify-center text-slate-600 dark:text-slate-400 hover:text-blue-500 hover:border-blue-500 transition-colors z-50 shadow-sm"
            >
                {isCollapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
            </button>

            <nav className="flex-1 p-4 space-y-1 overflow-y-auto overflow-x-hidden">
                {!effectiveCollapsed && (
                    <div className="mb-3">
                        <div className={cn(
                            "flex items-center gap-2 px-3 py-2 rounded-xl border text-sm transition-colors",
                            darkMode ? "bg-slate-900/60 border-slate-800 text-slate-200" : "bg-slate-50 border-slate-200 text-slate-800"
                        )}>
                            <Search size={15} className="text-slate-400 shrink-0" />
                            <input
                                id="sidebar-nav-filter"
                                type="text"
                                value={navFilter}
                                onChange={(e) => setNavFilter(e.target.value)}
                                placeholder="Filter menu..."
                                aria-label="Filter navigation menu"
                                className="w-full bg-transparent outline-none text-sm placeholder:text-slate-400"
                            />
                            {navFilter && (
                                <button
                                    type="button"
                                    onClick={() => setNavFilter('')}
                                    aria-label="Clear menu filter"
                                    className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                                >
                                    <X size={14} />
                                </button>
                            )}
                        </div>
                    </div>
                )}

                {NAV_ITEMS.filter((item) => !filterQuery || item.name.toLowerCase().includes(filterQuery)).map(renderNavItem)}

                {sections.map((section) => {
                    const visibleItems = section.items.filter(
                        (item) => !filterQuery || item.name.toLowerCase().includes(filterQuery)
                    );
                    if (visibleItems.length === 0) return null;

                    const hasActiveItem = section.items.some((item) => location.pathname.startsWith(item.to));
                    const isSectionOpen = filterQuery ? true : (hasActiveItem || !collapsedSections[section.title]);
                    const sectionAlertCount = section.items.reduce(
                        (sum, item) => sum + (platformAlerts?.[item.to]?.count || 0),
                        0
                    );
                    const sectionHasCritical = section.items.some(
                        (item) => platformAlerts?.[item.to]?.severity === 'critical'
                    );

                    return (
                        <div key={section.title}>
                            <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-3 flex justify-center" : "pt-3 pb-1")}>
                                {effectiveCollapsed ? (
                                    <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                                ) : (
                                    <button
                                        type="button"
                                        onClick={() => toggleSection(section.title)}
                                        aria-expanded={isSectionOpen}
                                        className="w-full min-h-[34px] px-3 py-1.5 rounded-lg flex items-center justify-between text-xs font-bold uppercase tracking-[0.14em] text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800/60 transition-colors"
                                    >
                                        <span>{section.title}</span>
                                        <span className="flex items-center gap-1.5">
                                            {!isSectionOpen && sectionAlertCount > 0 && (
                                                <span
                                                    aria-label={`${sectionAlertCount} ${sectionAlertCount === 1 ? 'alert' : 'alerts'}`}
                                                    className={cn(
                                                        "sidebar-section-alert-pill inline-flex items-center justify-center min-w-[18px] h-4 px-1.5 rounded-full text-xs font-bold tabular-nums border tracking-normal",
                                                        sectionHasCritical
                                                            ? "bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/30"
                                                            : "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30"
                                                    )}
                                                >
                                                    {sectionAlertCount}
                                                </span>
                                            )}
                                            <ChevronDown
                                                size={14}
                                                className={cn("transition-transform duration-200", isSectionOpen ? "" : "-rotate-90")}
                                            />
                                        </span>
                                    </button>
                                )}
                            </div>
                            {(effectiveCollapsed || isSectionOpen) && visibleItems.map(renderNavItem)}
                        </div>
                    );
                })}
            </nav>
        </aside>
        </>
    );
};

export default Sidebar;
