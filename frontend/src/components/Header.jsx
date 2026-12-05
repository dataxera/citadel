import React, { useState } from 'react';
import Drawer from './Drawer';
import {
    Shield,
    ShieldAlert,
    Sun,
    Moon,
    Briefcase,
    ChevronDown,
    LayoutGrid,
    Menu,
    HelpCircle,
    Search
} from 'lucide-react';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';
import QuickHelpDrawer from './QuickHelpDrawer';

const Header = ({ darkMode, setDarkMode, selectedProject, setSelectedProject, projects = [], onOpenMobileMenu, onOpenTour, onOpenCommandPalette }) => {
    const [showProjectDropdown, setShowProjectDropdown] = useState(false);
    const [showHelpDrawer, setShowHelpDrawer] = useState(false);
    const { user } = useAuth();

    const headerBg = darkMode ? "bg-[#08090b]/80 border-slate-800" : "bg-white/90 border-slate-200";

    return (
        <>
        <header className={cn(
            "h-16 border-b backdrop-blur-md sticky top-0 z-[60] flex items-center justify-between gap-2 sm:gap-4 px-4 sm:px-6 md:px-8 transition-colors duration-300",
            headerBg
        )}>
            <div className="flex items-center gap-2 sm:gap-4 min-w-0 flex-1">
                {onOpenMobileMenu && (
                    <button
                        type="button"
                        onClick={onOpenMobileMenu}
                        aria-label="Open navigation menu"
                        className={cn(
                            "p-2 rounded-lg border transition-all md:hidden shrink-0",
                            darkMode ? 'bg-slate-900 border-slate-800 text-slate-300 hover:bg-slate-800' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50 shadow-sm'
                        )}
                    >
                        <Menu size={18} />
                    </button>
                )}
                <Drawer
                    isOpen={showProjectDropdown}
                    onOpenChange={setShowProjectDropdown}
                    placement="bottom"
                    darkMode={darkMode}
                    activeBg={darkMode ? "bg-[#08090b]" : "bg-white"}
                    className="w-full max-w-[210px] sm:max-w-[300px] min-w-0"
                    trigger={
                        <div className="dxc-search-box flex items-center w-full min-w-0 px-2.5 sm:px-4">
                            <div className={cn(
                                "p-1 rounded mr-1.5 sm:mr-2 shrink-0",
                                !selectedProject ? 'bg-blue-500/20 text-blue-400' : 'bg-indigo-500/20 text-indigo-400'
                            )}>
                                <Briefcase size={14} />
                            </div>
                            <div className="flex-1 text-left min-w-0">
                                <p className={cn(
                                    "text-sm font-semibold truncate",
                                    darkMode ? 'text-white' : 'text-slate-900'
                                )}>
                                    <span className="hidden sm:inline text-slate-500 font-normal mr-2">Context:</span>
                                    {selectedProject?.title || 'All Projects'}
                                </p>
                            </div>
                            <ChevronDown size={14} className={cn(
                                "text-slate-500 transition-transform duration-200 ml-1 sm:ml-2 shrink-0",
                                showProjectDropdown ? "rotate-180" : ""
                            )} />
                        </div>
                    }
                >
                    <div className="flex flex-col gap-1">
                        <button
                            onClick={() => { setSelectedProject(null); setShowProjectDropdown(false); }}
                            className={cn(
                                "w-full flex items-center gap-3 p-3 text-base font-bold rounded-lg transition-all",
                                darkMode ? 'text-slate-400 hover:text-white hover:bg-slate-800' : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                            )}
                        >
                            <LayoutGrid size={16} /> Show All Projects
                        </button>
                        {projects.length > 0 && <div className={cn("h-px mx-2 my-1", darkMode ? "bg-slate-800" : "bg-slate-100")} />}
                        {projects.map(p => (
                            <button
                                key={p.id}
                                onClick={() => { setSelectedProject(p); setShowProjectDropdown(false); }}
                                className={cn(
                                    "w-full flex items-center gap-3 p-3 text-base rounded-lg transition-all",
                                    darkMode ? 'text-slate-400 hover:text-white hover:bg-slate-800' : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                                )}
                            >
                                <div className={cn(
                                    "w-2 h-2 rounded-full",
                                    selectedProject?.id === p.id ? 'bg-blue-400 ring-2 ring-blue-400/30' : 'bg-slate-400'
                                )} />
                                {p.title}
                            </button>
                        ))}
                    </div>
                </Drawer>
            </div>

            <div className="flex items-center gap-2 sm:gap-3 shrink-0">
                {onOpenCommandPalette && (
                    <button
                        id="header-command-palette-btn"
                        type="button"
                        onClick={onOpenCommandPalette}
                        title="Quick Jump (Ctrl+K)"
                        aria-label="Open quick navigation"
                        className={cn(
                            "min-h-[38px] px-3 py-1.5 rounded-lg border flex items-center gap-2 text-sm transition-all",
                            darkMode ? 'bg-slate-900 border-slate-800 text-slate-300 hover:bg-slate-800' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50 shadow-sm'
                        )}
                    >
                        <Search size={16} />
                        <span className="hidden lg:inline">Quick Jump</span>
                        <kbd className="hidden xl:inline-flex items-center px-1.5 py-0.5 text-xs font-mono rounded border border-slate-300 dark:border-slate-700 text-slate-500 dark:text-slate-400">
                            Ctrl+K
                        </kbd>
                    </button>
                )}
                {user && (
                    <div
                        id="user-role-indicator"
                        className={cn(
                            "dxc-role-indicator min-h-[38px] flex items-center gap-1.5 sm:gap-2 px-2.5 sm:px-3 py-1.5 rounded-lg border text-xs sm:text-sm font-bold tracking-wide",
                            user.is_superadmin
                                ? (darkMode
                                    ? "bg-rose-500/10 border-rose-500/30 text-rose-400"
                                    : "bg-rose-50 border-rose-200 text-rose-600")
                                : (darkMode
                                    ? "bg-blue-500/10 border-blue-500/30 text-blue-400"
                                    : "bg-blue-50 border-blue-200 text-blue-600")
                        )}
                        title={user.is_superadmin ? "Role Level: Superadmin (Full administrative access)" : "Role Level: Standard User"}
                    >
                        {user.is_superadmin ? <ShieldAlert size={15} /> : <Shield size={15} />}
                        <span className="hidden sm:inline">{user.is_superadmin ? 'Superadmin' : 'Standard User'}</span>
                    </div>
                )}
                <button
                    id="header-help-btn"
                    type="button"
                    onClick={() => setShowHelpDrawer(true)}
                    title="Quick Help & Getting Started"
                    aria-label="Open quick help"
                    className={cn(
                        "min-w-[38px] min-h-[38px] p-2 inline-flex items-center justify-center rounded-lg border transition-all",
                        darkMode ? 'bg-slate-900 border-slate-800 text-slate-300 hover:bg-slate-800' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50 shadow-sm'
                    )}
                >
                    <HelpCircle size={18} />
                </button>
                <button
                    id="theme-toggle-btn"
                    aria-label={darkMode ? "Switch to light mode" : "Switch to dark mode"}
                    onClick={() => setDarkMode(!darkMode)}
                    className={cn(
                        "min-w-[38px] min-h-[38px] p-2 inline-flex items-center justify-center rounded-lg border transition-all",
                        darkMode ? 'bg-slate-900 border-slate-800 text-amber-400 hover:bg-slate-800' : 'bg-white border-slate-200 text-blue-600 hover:bg-slate-50 shadow-sm'
                    )}
                >
                    {darkMode ? <Sun size={18} /> : <Moon size={18} />}
                </button>
            </div>
        </header>
        <QuickHelpDrawer
            isOpen={showHelpDrawer}
            onClose={() => setShowHelpDrawer(false)}
            darkMode={darkMode}
            onOpenTour={onOpenTour}
        />
        </>
    );
};

export default Header;
