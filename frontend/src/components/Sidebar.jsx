// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import { NavLink, useLocation } from 'react-router-dom';
import {
    Monitor,
    Briefcase,
    Library,
    Database,
    Wind,
    Layers,
    Activity,
    BarChart3,
    LayoutGrid,
    Settings,
    ShieldCheck,
    Server,
    Cloud,
    HardDrive,
    ChevronLeft,
    ChevronRight,
    Boxes,
    Box,
    Globe,
    Search,
    Key,
    GitBranch,
    RefreshCcw,
    Network,
    Users,
    Mail,
    X,
    ArrowUpCircle,
} from 'lucide-react';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';
import { Tooltip } from './Tooltip';
import UserProfilePanel from './UserProfilePanel';

const NAV_ITEMS = [
    { name: 'Fleet Overview', to: '/', icon: Monitor },
];

const ADMIN_ITEMS = [
    { name: 'Users', to: '/users', icon: Users },
    { name: 'System Updates', to: '/system/updates', icon: ArrowUpCircle },
];

const ENVIRONMENT_ITEMS = [
    { name: 'K8s Clusters', to: '/k8s_clusters', icon: Server },
    { name: 'LDAP Configs', to: '/ldap-configs', icon: ShieldCheck },
    { name: 'SMTP Configs', to: '/smtp-configs', icon: Mail },
    { name: 'Projects', to: '/projects', icon: Briefcase },
    { name: 'Stacks', to: '/stacks', icon: Layers },
];

const DATA_SOURCE_ITEMS = [
    { name: 'Database Sources', to: '/database-sources', icon: Database },
];

const CONNECTIVITY_ITEMS = [
    { name: 'S3 Storages', to: '/s3-storages', icon: HardDrive },
    { name: 'SSH Keys', to: '/ssh-keys', icon: Key },
    { name: 'Git Repositories', to: '/git-repos', icon: GitBranch },
    { name: 'Container Registry', to: '/container-registries', icon: Layers },
    { name: 'Trusted Certificates', to: '/trusted-certs', icon: ShieldCheck },
];


const INFRA_ITEMS = [
    { name: 'PostgreSQL', to: '/platform/pgsql', icon: Database },
    { name: 'Apache Doris', to: '/platform/doris', icon: Database },
    { name: 'Hive Metastore', to: '/platform/hive-metastore', icon: Boxes },
    { name: 'Trino', to: '/platform/trino', icon: Wind },
    { name: 'Apache Kafka', to: '/platform/kafka', icon: RefreshCcw },
    { name: 'Apache NiFi', to: '/platform/nifi', icon: Network },
    { name: 'Apache Airflow', to: '/platform/airflow', icon: Activity },
    { name: 'Apache Superset', to: '/platform/superset', icon: BarChart3 },
    { name: 'Custom Apps', to: '/platform/custom-app', icon: Box },
];

const Sidebar = ({ darkMode, isCollapsed, toggleSidebar, isMobileOpen = false, onCloseMobile, onNavItemClick }) => {
    const { user, brandName, brandLogo, brandBgColor } = useAuth();
    const location = useLocation();
    const sidebarBg = darkMode ? "bg-[#0c0e12]" : "bg-white";
    const borderCol = darkMode ? "border-slate-800" : "border-slate-200";
    const effectiveCollapsed = isCollapsed && !isMobileOpen;

    const handleClick = (to) => {
        if (location.pathname === to) {
            onNavItemClick?.();
        }
        onCloseMobile?.();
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
                effectiveCollapsed ? "w-[266px] md:w-20" : "w-[266px]",
                sidebarBg,
                borderCol
            )}>
            <div className={cn("h-[81px] border-b flex items-center transition-all duration-300",
                borderCol,
                effectiveCollapsed ? "justify-between px-6 md:justify-center md:px-0" : "px-6 gap-3 justify-between"
            )}>
                <div className="flex items-center gap-3 min-w-0">
                    <div 
                        className="w-12 h-12 bg-blue-600 rounded-xl flex items-center justify-center shrink-0 shadow-lg shadow-blue-600/20 overflow-hidden"
                        style={brandBgColor ? { backgroundColor: brandBgColor, boxShadow: `0 10px 15px -3px ${brandBgColor}33` } : {}}
                    >
                        {brandLogo ? (
                            <div 
                                className="w-9 h-9 text-white flex items-center justify-center svg-container [&>svg]:w-full [&>svg]:h-full [&>svg]:stroke-current" 
                                dangerouslySetInnerHTML={{ __html: brandLogo }} 
                            />
                        ) : (
                            <Layers className="text-white" size={28} />
                        )}
                    </div>
                    {!effectiveCollapsed && (
                        <h1 className={cn(
                            "text-[1.65rem] font-bold tracking-tight whitespace-nowrap overflow-hidden transition-opacity duration-300",
                            darkMode ? 'text-white' : 'text-slate-900'
                        )}>
                            {brandName}
                        </h1>
                    )}
                </div>
                {onCloseMobile && (
                    <button
                        type="button"
                        onClick={onCloseMobile}
                        aria-label="Close navigation menu"
                        className="p-2 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 md:hidden shrink-0"
                    >
                        <X size={20} />
                    </button>
                )}
            </div>


            {/* Desktop Toggle Button */}
            <button
                onClick={toggleSidebar}
                aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                className={cn(
                    "hidden md:flex absolute -right-4 top-[28px] w-8 h-8 rounded-full border bg-white dark:bg-slate-900 items-center justify-center text-slate-500 hover:text-blue-500 transition-colors z-50 shadow-sm",
                    darkMode ? "border-slate-700" : "border-slate-200"
                )}
            >
                {isCollapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
            </button>

            <nav className="flex-1 p-4 space-y-1 overflow-y-auto overflow-x-hidden">
                {NAV_ITEMS.map((item) => (
                    <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                        <NavLink
                            to={item.to}
                            onClick={() => handleClick(item.to)}
                            className={({ isActive }) => cn(
                                "dxc-nav-item flex items-center transition-all duration-200",
                                effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                isActive
                                    ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                    : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                            )}
                        >
                            <item.icon size={20} className="shrink-0" />
                            {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                        </NavLink>
                    </Tooltip>
                ))}

                {/* Environment Section */}
                <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-4 flex justify-center" : "pt-2 pb-2")}>
                    {effectiveCollapsed ? (
                        <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                    ) : (
                        <div className="dxc-sidebar-section">Environment</div>
                    )}
                </div>

                {ENVIRONMENT_ITEMS.map((item) => (
                    <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                        <NavLink
                            to={item.to}
                            onClick={() => handleClick(item.to)}
                            className={({ isActive }) => cn(
                                "dxc-nav-item flex items-center transition-all duration-200",
                                effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                isActive
                                    ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                    : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                            )}
                        >
                            <item.icon size={20} className="shrink-0" />
                            {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                        </NavLink>
                    </Tooltip>
                ))}

                {/* Connectivity Section */}
                <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-4 flex justify-center" : "pt-2 pb-2")}>
                    {effectiveCollapsed ? (
                        <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                    ) : (
                        <div className="dxc-sidebar-section">Connectivity</div>
                    )}
                </div>

                {CONNECTIVITY_ITEMS.map((item) => (
                    <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                        <NavLink
                            to={item.to}
                            onClick={() => handleClick(item.to)}
                            className={({ isActive }) => cn(
                                "dxc-nav-item flex items-center transition-all duration-200",
                                effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                isActive
                                    ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                    : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                            )}
                        >
                            <item.icon size={20} className="shrink-0" />
                            {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                        </NavLink>
                    </Tooltip>
                ))}

                {/* Data Sources Section */}
                <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-4 flex justify-center" : "pt-2 pb-2")}>
                    {effectiveCollapsed ? (
                        <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                    ) : (
                        <div className="dxc-sidebar-section">Data Sources</div>
                    )}
                </div>

                {DATA_SOURCE_ITEMS.map((item) => (
                    <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                        <NavLink
                            to={item.to}
                            onClick={() => handleClick(item.to)}
                            className={({ isActive }) => cn(
                                "dxc-nav-item flex items-center transition-all duration-200",
                                effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                isActive
                                    ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                    : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                            )}
                        >
                            <item.icon size={20} className="shrink-0" />
                            {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                        </NavLink>
                    </Tooltip>
                ))}

                {/* Infrastructure Section */}
                <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-4 flex justify-center" : "pt-6 pb-2")}>
                    {effectiveCollapsed ? (
                        <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                    ) : (
                        <div className="dxc-sidebar-section">Infrastructure</div>
                    )}
                </div>

                {INFRA_ITEMS.map((item) => (
                    <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                        <NavLink
                            to={item.to}
                            onClick={() => handleClick(item.to)}
                            className={({ isActive }) => cn(
                                "dxc-nav-item flex items-center transition-all duration-200",
                                effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                isActive
                                    ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                    : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                            )}
                        >
                            <item.icon size={20} className="shrink-0" />
                            {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                        </NavLink>
                    </Tooltip>
                ))}

                {user?.is_superadmin && (
                    <>
                        {/* Administration Section */}
                        <div className={cn("transition-all duration-300", effectiveCollapsed ? "py-4 flex justify-center" : "pt-6 pb-2")}>
                            {effectiveCollapsed ? (
                                <div className="w-8 h-px bg-slate-200 dark:bg-slate-800" />
                            ) : (
                                <div className="dxc-sidebar-section">Administration</div>
                            )}
                        </div>

                        {ADMIN_ITEMS.map((item) => (
                            <Tooltip key={item.to} content={item.name} disabled={!effectiveCollapsed} side="right">
                                <NavLink
                                    to={item.to}
                                    onClick={() => handleClick(item.to)}
                                    className={({ isActive }) => cn(
                                        "dxc-nav-item flex items-center transition-all duration-200",
                                        effectiveCollapsed ? "justify-center p-2 rounded-lg" : "px-3 py-2 rounded-lg gap-3",
                                        isActive
                                            ? 'bg-blue-600/10 text-blue-400 border border-blue-500/20'
                                            : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 border border-transparent'
                                    )}
                                >
                                    <item.icon size={20} className="shrink-0" />
                                    {!effectiveCollapsed && <span className="whitespace-nowrap overflow-hidden">{item.name}</span>}
                                </NavLink>
                            </Tooltip>
                        ))}
                    </>
                )}
            </nav>

            <UserProfilePanel
                user={user}
                darkMode={darkMode}
                isCollapsed={effectiveCollapsed}
                onNavigate={onCloseMobile}
            />
        </aside>
        </>
    );
};

export default Sidebar;
