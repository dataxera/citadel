import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Outlet, Link } from 'react-router-dom';
import { AlertTriangle } from 'lucide-react';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';
import { useProjects } from '../hooks/useResources';
import { useVisibilityPolling } from '../hooks/useStatePolling';
import apiClient from '../services/api';
import { NotificationProvider } from '../providers/NotificationProvider';
import GuidedTourModal from '../components/GuidedTourModal';
import CommandPalette from '../components/CommandPalette';
import {
    FLEET_OVERVIEW_DATA_EVENT,
    FLEET_OVERVIEW_REFRESH_EVENT,
    broadcastFleetOverviewData,
} from '../utils/fleetEvents';

const SIDEBAR_ALERT_POLL_INTERVAL_MS = 10000;

const MainLayout = () => {
    const [darkMode, setDarkMode] = useState(() => {
        const saved = localStorage.getItem('citadel-dark-mode');
        return saved !== null ? JSON.parse(saved) : true;
    });
    const [selectedProject, setSelectedProject] = useState(() => {
        const saved = localStorage.getItem('citadel-project');
        try {
            return saved ? JSON.parse(saved) : null;
        } catch (e) {
            console.error("Failed to parse project from local storage", e);
            return null;
        }
    });

    // Add sidebar collapse state
    const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(() => {
        const saved = localStorage.getItem('citadel-sidebar-collapsed');
        return saved !== null ? JSON.parse(saved) : false;
    });

    const [refreshKey, setRefreshKey] = useState(0);
    const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
    const [isTourOpen, setIsTourOpen] = useState(false);
    const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);

    useEffect(() => {
        const handleGlobalKeyDown = (e) => {
            if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
                e.preventDefault();
                setIsCommandPaletteOpen((prev) => !prev);
            }
        };
        window.addEventListener('keydown', handleGlobalKeyDown);
        return () => window.removeEventListener('keydown', handleGlobalKeyDown);
    }, []);

    useEffect(() => {
        localStorage.setItem('citadel-dark-mode', JSON.stringify(darkMode));
        if (darkMode) {
            document.documentElement.classList.add('dark');
        } else {
            document.documentElement.classList.remove('dark');
        }
    }, [darkMode]);

    useEffect(() => {
        localStorage.setItem('citadel-sidebar-collapsed', JSON.stringify(isSidebarCollapsed));
    }, [isSidebarCollapsed]);

    useEffect(() => {
        const mediaQuery = window.matchMedia('(min-width: 768px)');
        const handleMediaChange = (e) => {
            if (e.matches) {
                setIsMobileSidebarOpen(false);
            }
        };
        mediaQuery.addEventListener('change', handleMediaChange);
        return () => mediaQuery.removeEventListener('change', handleMediaChange);
    }, []);

    const { user, edition } = useAuth();
    const { projects, fetchProjects } = useProjects();
    const [fleetOverview, setFleetOverview] = useState(null);
    const [licenseWarning, setLicenseWarning] = useState(null);
    const selectedProjectId = selectedProject?.id;

    useEffect(() => {
        if (edition !== 'enterprise' || !user?.is_superadmin) {
            return;
        }
        let cancelled = false;
        apiClient.get('/system/license')
            .then((res) => {
                if (cancelled) return;
                const st = res?.data?.status;
                if (st && st !== 'active') {
                    setLicenseWarning(res.data);
                } else {
                    setLicenseWarning(null);
                }
            })
            .catch(() => {
                // Ignore banner fetch errors
            });
        return () => {
            cancelled = true;
        };
    }, [edition, user?.is_superadmin]);

    const activeLicenseWarning =
        edition === 'enterprise' && user?.is_superadmin ? licenseWarning : null;

    const fetchPlatformAlerts = useCallback(async () => {
        try {
            const params = {};
            if (selectedProjectId) {
                params.project_id = selectedProjectId;
            }
            const res = await apiClient.get('/fleet/_overview', { params });
            const payload = res?.data?.data || null;
            setFleetOverview(payload);
            broadcastFleetOverviewData(payload, selectedProjectId ?? null);
        } catch {
            // Silently ignore sidebar badge polling errors so navigation remains uninterrupted
        }
    }, [selectedProjectId]);

    useVisibilityPolling(fetchPlatformAlerts, true, SIDEBAR_ALERT_POLL_INTERVAL_MS);

    useEffect(() => {
        let timerId = null;
        const handleRefresh = () => {
            if (timerId) {
                clearTimeout(timerId);
            }
            timerId = setTimeout(() => {
                fetchPlatformAlerts();
            }, 250);
        };
        const handleData = (event) => {
            const detail = event?.detail;
            if (!detail) return;
            const currentScope = selectedProjectId ?? null;
            if (detail.projectId === currentScope) {
                setFleetOverview(detail.data);
            }
        };
        window.addEventListener(FLEET_OVERVIEW_REFRESH_EVENT, handleRefresh);
        window.addEventListener(FLEET_OVERVIEW_DATA_EVENT, handleData);
        return () => {
            if (timerId) {
                clearTimeout(timerId);
            }
            window.removeEventListener(FLEET_OVERVIEW_REFRESH_EVENT, handleRefresh);
            window.removeEventListener(FLEET_OVERVIEW_DATA_EVENT, handleData);
        };
    }, [fetchPlatformAlerts, selectedProjectId]);

    const platformAlerts = useMemo(() => {
        const map = {};
        const platforms = fleetOverview?.platforms || [];
        for (const pf of platforms) {
            const criticalCount = (pf.error || 0) + (pf.offline || 0);
            const pendingCount = pf.pending || 0;
            const totalAlerts = criticalCount + pendingCount;
            if (totalAlerts > 0 && pf.route) {
                map[pf.route] = {
                    count: totalAlerts,
                    severity: criticalCount > 0 ? 'critical' : 'warning',
                };
            }
        }

        const actionsRequired = fleetOverview?.actions_required || [];
        const clusterActions = actionsRequired.filter(
            (a) =>
                a.category === 'cluster' ||
                a.category === 'node' ||
                a.category === 'alert' ||
                (a.category === 'integration_sync' && a.target_route?.startsWith('/k8s_clusters'))
        );
        if (clusterActions.length > 0) {
            map['/k8s-clusters'] = {
                count: clusterActions.length,
                severity: clusterActions.some((a) => a.severity === 'critical') ? 'critical' : 'warning',
            };
        }

        const projectActions = actionsRequired.filter(
            (a) => a.category === 'integration_sync' && a.target_route?.startsWith('/projects')
        );
        if (projectActions.length > 0) {
            map['/projects'] = {
                count: projectActions.length,
                severity: projectActions.some((a) => a.severity === 'critical') ? 'critical' : 'warning',
            };
        }

        const licenseActions = actionsRequired.filter(
            (a) => a.category === 'license'
        );
        if (licenseActions.length > 0 && user?.is_superadmin) {
            map['/system/license'] = {
                count: licenseActions.length,
                severity: licenseActions.some((a) => a.severity === 'critical') ? 'critical' : 'warning',
            };
        }

        const systemUpdateActions = actionsRequired.filter(
            (a) => a.category === 'system_update'
        );
        if (systemUpdateActions.length > 0 && user?.is_superadmin) {
            map['/system/updates'] = {
                count: systemUpdateActions.length,
                severity: systemUpdateActions.some((a) => a.severity === 'critical') ? 'critical' : 'warning',
            };
        }

        return map;
    }, [fleetOverview, user?.is_superadmin]);

    const handleProjectChange = (project) => {
        setSelectedProject(project);
        if (project) {
            localStorage.setItem('citadel-project', JSON.stringify(project));
        } else {
            localStorage.removeItem('citadel-project');
        }
    };

    const triggerRefresh = () => {
        setRefreshKey(prev => prev + 1);
    };

    // Toggle function
    const toggleSidebar = () => setIsSidebarCollapsed(prev => !prev);

    return (
        <NotificationProvider>
            <div className="dxc-layout-root">
                <Sidebar
                    darkMode={darkMode}
                    isCollapsed={isSidebarCollapsed}
                    toggleSidebar={toggleSidebar}
                    isMobileOpen={isMobileSidebarOpen}
                    onCloseMobile={() => setIsMobileSidebarOpen(false)}
                    onNavItemClick={triggerRefresh}
                    platformAlerts={platformAlerts}
                />

                <div className={cn(
                    "flex-1 min-w-0 w-full flex flex-col transition-all duration-300 ease-in-out ml-0",
                    isSidebarCollapsed ? "md:ml-20" : "md:ml-[266px]"
                )}>
                    <Header
                        darkMode={darkMode}
                        setDarkMode={setDarkMode}
                        selectedProject={selectedProject}
                        setSelectedProject={handleProjectChange}
                        projects={projects}
                        onOpenMobileMenu={() => setIsMobileSidebarOpen(true)}
                        onOpenTour={() => setIsTourOpen(true)}
                        onOpenCommandPalette={() => setIsCommandPaletteOpen(true)}
                    />

                    <main className="flex-1 min-w-0 p-4 sm:p-5 md:p-6 overflow-y-auto">
                        {activeLicenseWarning && (
                            <div
                                id="enterprise-license-banner"
                                role="alert"
                                className="mb-4 rounded-xl bg-amber-500/10 border border-amber-500/30 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-sm text-amber-900 dark:text-amber-200"
                            >
                                <div className="flex items-center gap-2.5">
                                    <AlertTriangle size={18} className="text-amber-600 dark:text-amber-400 shrink-0" />
                                    <span>
                                        {activeLicenseWarning.status === 'missing'
                                            ? 'No Enterprise License is installed for this deployment.'
                                            : activeLicenseWarning.status === 'expiring_soon'
                                                ? `Your Enterprise License expires in ${activeLicenseWarning.days_remaining} day(s).`
                                                : `Enterprise License status: ${activeLicenseWarning.status}.`}
                                    </span>
                                </div>
                                <Link
                                    to="/system/license"
                                    className="px-3 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-800 dark:text-amber-300 font-medium text-xs transition-colors"
                                >
                                    Manage License
                                </Link>
                            </div>
                        )}
                        <Outlet key={`${selectedProject?.id || 'all'}-${refreshKey}`} context={{ darkMode, selectedProject, setSelectedProject: handleProjectChange, projects, refreshProjects: fetchProjects }} />
                    </main>
                </div>
            </div>
            <GuidedTourModal
                isOpen={isTourOpen}
                onClose={() => setIsTourOpen(false)}
                darkMode={darkMode}
            />
            <CommandPalette
                isOpen={isCommandPaletteOpen}
                onClose={() => setIsCommandPaletteOpen(false)}
                darkMode={darkMode}
                projects={projects}
                onSelectProject={handleProjectChange}
            />
        </NotificationProvider>
    );
};

export default MainLayout;
