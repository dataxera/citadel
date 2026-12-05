import React, { useState } from 'react';
import { LogOut, Settings } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { cn } from '../utils/cn';
import { useAuth } from '../providers/AuthProvider';

import Drawer from './Drawer';

const UserProfilePanel = ({ user, darkMode, isCollapsed, onNavigate }) => {
    const { logout } = useAuth();
    const navigate = useNavigate();
    const [isOpen, setIsOpen] = useState(false);

    const handleUserSettingsClick = () => {
        setIsOpen(false);
        navigate('/user-settings');
        if (onNavigate) {
            onNavigate();
        }
    };

    return (
        <div className="p-4 border-t border-slate-200 dark:border-slate-800/50">
            <Drawer
                isOpen={isOpen}
                onOpenChange={setIsOpen}
                placement="top"
                darkMode={darkMode}
                activeBg={darkMode ? "bg-slate-900" : "bg-white"}
                className="w-full"
                trigger={
                    <div className={cn(
                        "w-full dxc-panel flex items-center gap-3 p-2",
                        isCollapsed && "justify-center p-0"
                    )}>
                        <div className="w-7 h-7 rounded-full bg-blue-600/20 flex items-center justify-center text-blue-400 text-xs font-bold border border-blue-500/30 shrink-0 relative z-10">
                            {user ? (user.display_name || user.name || user.email || 'U').substring(0, 2).toUpperCase() : 'U'}
                        </div>
                        {!isCollapsed && (
                            <div className="overflow-hidden text-left relative z-10">
                                <p className={cn(
                                    "text-sm font-semibold truncate",
                                    darkMode ? 'text-white' : 'text-slate-900'
                                )}>
                                    {user?.display_name || user?.name || user?.email || 'Guest User'}
                                </p>
                                {user?.email && (
                                    <p className="text-xs text-slate-500 dark:text-slate-400 truncate" title={user.email}>
                                        {user.email}
                                    </p>
                                )}
                            </div>
                        )}
                    </div>
                }
            >
                <div className="space-y-1">
                    <button
                        type="button"
                        onClick={handleUserSettingsClick}
                        title="User Settings"
                        className={cn(
                            "dxc-user-settings-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                            isCollapsed && "justify-center px-0",
                            darkMode
                                ? "text-slate-300 hover:text-white hover:bg-slate-800/80"
                                : "text-slate-700 hover:text-slate-900 hover:bg-slate-100"
                        )}
                    >
                        <Settings size={18} />
                        {!isCollapsed && <span>User Settings</span>}
                    </button>
                    <button
                        type="button"
                        onClick={logout}
                        title="Log Out"
                        className={cn(
                            "dxc-logout-btn w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-colors text-sm font-bold",
                            isCollapsed && "justify-center px-0",
                            darkMode
                                ? "text-slate-400 hover:text-rose-400 hover:bg-rose-500/10"
                                : "text-slate-600 hover:text-rose-600 hover:bg-rose-50"
                        )}
                    >
                        <LogOut size={18} />
                        {!isCollapsed && <span>Log Out</span>}
                    </button>
                </div>
            </Drawer>
        </div>
    );
};

export default UserProfilePanel;
