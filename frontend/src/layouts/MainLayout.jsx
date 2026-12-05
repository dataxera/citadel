import React, { useState, useEffect } from 'react';
import { Outlet } from 'react-router-dom';
import Sidebar from '../components/Sidebar';
import Header from '../components/Header';
import { cn } from '../utils/cn';
import { useProjects } from '../hooks/useResources';
import { NotificationProvider } from '../providers/NotificationProvider';
import GuidedTourModal from '../components/GuidedTourModal';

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
                    />

                    <main className="flex-1 min-w-0 p-4 sm:p-6 md:p-8 overflow-y-auto">
                        <Outlet key={`${selectedProject?.id || 'all'}-${refreshKey}`} context={{ darkMode, selectedProject, projects, refreshProjects: fetchProjects }} />
                    </main>

                    <footer className={cn(
                        "min-h-10 py-2 sm:py-0 border-t flex flex-wrap items-center justify-between gap-2 px-4 sm:px-8 z-40 transition-colors",
                        darkMode ? 'bg-[#0c0e12] border-slate-800' : 'bg-white border-slate-200'
                    )}>
                        <div className="flex gap-4 sm:gap-6 items-center">
                            <div className="flex items-center gap-2">
                                <div className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse shrink-0" />
                                <span className="text-xs sm:text-sm text-slate-500 font-bold uppercase tracking-widest">
                                    Orchestrator: Operational
                                </span>
                            </div>
                        </div>
                        <div className="text-xs sm:text-sm font-mono text-slate-500 flex gap-3 sm:gap-4">
                            <span>Nodes: 8</span>
                            <span className={darkMode ? 'border-slate-800' : 'border-slate-200'}>|</span>
                            <span>{darkMode ? 'Dark' : 'Light'} Mode Active</span>
                        </div>
                    </footer>
                </div>
            </div>
            <GuidedTourModal
                isOpen={isTourOpen}
                onClose={() => setIsTourOpen(false)}
                darkMode={darkMode}
            />
        </NotificationProvider>
    );
};

export default MainLayout;
