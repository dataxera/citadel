import React, { useState } from 'react';
import { ChevronDown, HelpCircle, LogOut, Moon, Settings, Shield, ShieldAlert, Sun } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';

import Drawer from './Drawer';

const UserProfilePanel = ({ user, darkMode, setDarkMode, onOpenHelp, onNavigate }) => {
    const { logout } = useAuth();
    const navigate = useNavigate();
    const [isOpen, setIsOpen] = useState(false);

    const displayName = user?.display_name || user?.name || user?.username || user?.email || 'Guest User';
    const initials = displayName.substring(0, 2).toUpperCase();

    const handleUserSettingsClick = () => {
        setIsOpen(false);
        navigate('/user-settings');
        if (onNavigate) {
            onNavigate();
        }
    };

    const handleHelpClick = () => {
        setIsOpen(false);
        if (onOpenHelp) {
            onOpenHelp();
        }
    };

    const handleThemeToggle = () => {
        if (setDarkMode) {
            setDarkMode(!darkMode);
        }
    };

    return (
        <Drawer
            isOpen={isOpen}
            onOpenChange={setIsOpen}
            placement="bottom"
            align="right"
            darkMode={darkMode}
            activeBg={darkMode ? "bg-[#08090b]" : "bg-white"}
            className="shrink-0"
            trigger={
                <button
                    id="user-menu-trigger"
                    type="button"
                    aria-label="Open user menu"
                    aria-expanded={isOpen}
                    className={cn(
                        "dxc-panel min-h-[38px] flex items-center gap-2 p-1 sm:px-2.5 sm:py-1.5 rounded-xl border transition-colors",
                        darkMode
                            ? "bg-slate-900 border-slate-800 hover:bg-slate-800"
                            : "bg-white border-slate-200 hover:bg-slate-50 shadow-sm"
                    )}
                >
                    <div className="w-7 h-7 rounded-full bg-blue-600/20 flex items-center justify-center text-blue-400 text-xs font-bold border border-blue-500/30 shrink-0 relative z-10">
                        {initials}
                    </div>
                    <div className="hidden sm:flex items-center gap-1.5 max-w-[140px] md:max-w-[180px] relative z-10">
                        <span className={cn(
                            "text-sm font-semibold truncate",
                            darkMode ? 'text-white' : 'text-slate-900'
                        )}>
                            {displayName}
                        </span>
                        <ChevronDown
                            size={14}
                            className={cn(
                                "text-slate-500 transition-transform duration-200 shrink-0",
                                isOpen ? "rotate-180" : ""
                            )}
                        />
                    </div>
                </button>
            }
        >
            <div className="min-w-[220px] sm:min-w-[240px] space-y-1 p-1">
                <div className={cn(
                    "px-3 py-2 border-b mb-1",
                    darkMode ? "border-slate-800/80" : "border-slate-100"
                )}>
                    <p className={cn(
                        "text-sm font-semibold truncate",
                        darkMode ? "text-white" : "text-slate-900"
                    )}>
                        {displayName}
                    </p>
                    {user?.email && (
                        <p className="text-xs text-slate-500 dark:text-slate-400 truncate" title={user.email}>
                            {user.email}
                        </p>
                    )}
                    {user && (
                        <div
                            className={cn(
                                "sm:hidden mt-2 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs font-bold tracking-wide",
                                user.is_superadmin
                                    ? (darkMode
                                        ? "bg-rose-500/10 border-rose-500/30 text-rose-400"
                                        : "bg-rose-50 border-rose-200 text-rose-600")
                                    : (darkMode
                                        ? "bg-blue-500/10 border-blue-500/30 text-blue-400"
                                        : "bg-blue-50 border-blue-200 text-blue-600")
                            )}
                        >
                            {user.is_superadmin ? <ShieldAlert size={13} /> : <Shield size={13} />}
                            <span>{user.is_superadmin ? 'Superadmin' : 'Standard User'}</span>
                        </div>
                    )}
                </div>

                <button
                    type="button"
                    onClick={handleUserSettingsClick}
                    title="User Settings"
                    className={cn(
                        "dxc-user-settings-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                        darkMode
                            ? "text-slate-300 hover:text-white hover:bg-slate-800/80"
                            : "text-slate-700 hover:text-slate-900 hover:bg-slate-100"
                    )}
                >
                    <Settings size={18} />
                    <span>User Settings</span>
                </button>

                {onOpenHelp && (
                    <button
                        id="header-help-btn"
                        type="button"
                        onClick={handleHelpClick}
                        title="Quick Help & Getting Started"
                        aria-label="Open quick help"
                        className={cn(
                            "dxc-user-help-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                            darkMode
                                ? "text-slate-300 hover:text-white hover:bg-slate-800/80"
                                : "text-slate-700 hover:text-slate-900 hover:bg-slate-100"
                        )}
                    >
                        <HelpCircle size={18} />
                        <span>Quick Help</span>
                    </button>
                )}

                {setDarkMode && (
                    <button
                        id="theme-toggle-btn"
                        type="button"
                        onClick={handleThemeToggle}
                        aria-label={darkMode ? "Switch to light mode" : "Switch to dark mode"}
                        className={cn(
                            "dxc-user-theme-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                            darkMode
                                ? "text-slate-300 hover:text-white hover:bg-slate-800/80"
                                : "text-slate-700 hover:text-slate-900 hover:bg-slate-100"
                        )}
                    >
                        {darkMode ? <Sun size={18} className="text-amber-400" /> : <Moon size={18} className="text-blue-600" />}
                        <span>{darkMode ? "Light Mode" : "Dark Mode"}</span>
                    </button>
                )}

                <div className={cn("h-px my-1", darkMode ? "bg-slate-800/80" : "bg-slate-100")} />

                <button
                    type="button"
                    onClick={logout}
                    title="Log Out"
                    className={cn(
                        "dxc-logout-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                        darkMode
                            ? "text-slate-400 hover:text-rose-400 hover:bg-rose-500/10"
                            : "text-slate-600 hover:text-rose-600 hover:bg-rose-50"
                    )}
                >
                    <LogOut size={18} />
                    <span>Log Out</span>
                </button>
            </div>
        </Drawer>
    );
};

export default UserProfilePanel;
