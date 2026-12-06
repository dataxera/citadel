import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { Outlet } from 'react-router-dom';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import { cn } from '../utils/cn';
import { useProjects } from '../hooks/useResources';
import { useVisibilityPolling } from '../hooks/useStatePolling';
import apiClient from '../services/api';
import { NotificationProvider } from '../providers/NotificationProvider';
import GuidedTourModal from '../components/GuidedTourModal';
import CommandPalette from '../components/CommandPalette';

const SIDEBAR_ALERT_POLL_INTERVAL_MS = 30000;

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

    const { projects, fetchProjects } = useProjects();
    const [fleetOverview, setFleetOverview] = useState(null);
    const selectedProjectId = selectedProject?.id;

    const fetchPlatformAlerts = useCallback(async () => {
        try {
            const params = {};
            if (selectedProjectId) {
                params.project_id = selectedProjectId;
            }
            const res = await apiClient.get('/fleet/_overview', { params });
            setFleetOverview(res?.data?.data || null);
        } catch {
            // Silently ignore sidebar badge polling errors so navigation remains uninterrupted
        }
    }, [selectedProjectId]);

    useVisibilityPolling(fetchPlatformAlerts, true, SIDEBAR_ALERT_POLL_INTERVAL_MS);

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

        return map;
    }, [fleetOverview]);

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
