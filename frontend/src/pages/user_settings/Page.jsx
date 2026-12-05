/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React, { useState, useEffect } from 'react';
import { useOutletContext } from 'react-router-dom';
import { User, Key, Save, CheckCircle2, XCircle, Mail, Shield, Briefcase } from 'lucide-react';
import { cn } from '../../utils/cn';
import apiClient from '../../services/api';
import { useAuth } from '../../providers/AuthProvider';
import { useNotification } from '../../providers/NotificationProvider';
import { ServiceViewTabs } from '../../components/service_tabs';

const extractErrorMessage = (err, fallback) => {
    const detail = err?.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length > 0) {
        return detail[0]?.msg || fallback;
    }
    return err?.message || fallback;
};

const UserSettingsPage = () => {
    const { darkMode = true } = useOutletContext() || {};
    const { user, checkAuth } = useAuth();
    const { showSuccess, showError } = useNotification();

    const [displayName, setDisplayName] = useState(user?.display_name || '');
    const [title, setTitle] = useState(user?.title || '');
    const [savingProfile, setSavingProfile] = useState(false);
    const [profileError, setProfileError] = useState('');

    const [newPassword, setNewPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [savingPassword, setSavingPassword] = useState(false);
    const [passwordError, setPasswordError] = useState('');

    useEffect(() => {
        if (user) {
            setDisplayName(user.display_name || '');
            setTitle(user.title || '');
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [user?.id, user?.display_name, user?.title]);

    const handleProfileSubmit = async (e) => {
        e.preventDefault();
        setProfileError('');
        setSavingProfile(true);

        try {
            await apiClient.put('/auth/me', {
                display_name: displayName,
                title,
            });
            await checkAuth();
            showSuccess('Profile updated successfully');
        } catch (err) {
            const msg = extractErrorMessage(err, 'Failed to update profile.');
            setProfileError(msg);
            showError(msg);
        } finally {
            setSavingProfile(false);
        }
    };

    const handlePasswordSubmit = async (e) => {
        e.preventDefault();
        setPasswordError('');

        if (newPassword.length < 8) {
            setPasswordError('Password must be at least 8 characters long.');
            return;
        }
        if (newPassword !== confirmPassword) {
            setPasswordError('Passwords do not match.');
            return;
        }
        if (!user?.id) {
            setPasswordError('Unable to determine current user.');
            return;
        }

        setSavingPassword(true);
        try {
            await apiClient.post(`/users/${user.id}/_change_password`, {
                password: newPassword,
            });
            showSuccess('Password updated successfully');
            setNewPassword('');
            setConfirmPassword('');
        } catch (err) {
            const msg = extractErrorMessage(err, 'Failed to update password.');
            setPasswordError(msg);
            showError(msg);
        } finally {
            setSavingPassword(false);
        }
    };

    const profileTabContent = (
        <section className="dxc-panel animate-in fade-in slide-in-from-top-4 duration-500">
            <div
                className={cn(
                    'p-4 border-b flex items-center justify-between',
                    darkMode ? 'border-slate-800 bg-slate-950/30' : 'border-slate-200 bg-slate-50'
                )}
            >
                <div className="flex items-center gap-3">
                    <div className="p-2 bg-blue-500/10 text-blue-400 rounded-lg">
                        <User size={18} />
                    </div>
                    <div>
                        <h4 className="text-base font-bold tracking-wider leading-none text-slate-900 dark:text-white">
                            Profile Information
                        </h4>
                        <p className="text-xs text-slate-500 mt-1">
                            Update your display name and title shown across the platform.
                        </p>
                    </div>
                </div>
            </div>

            <div className="p-8">
                <form onSubmit={handleProfileSubmit} className="space-y-5">
                {profileError && (
                    <div className="p-4 rounded-xl border flex items-center gap-3 text-sm font-bold bg-rose-500/10 border-rose-500/20 text-rose-600 dark:text-rose-400">
                        <XCircle size={18} className="shrink-0" />
                        <span>{profileError}</span>
                    </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-username">
                            Username
                        </label>
                        <input
                            id="user-settings-username"
                            type="text"
                            value={user?.name || ''}
                            disabled
                            className="dxc-input opacity-60 cursor-not-allowed"
                        />
                    </div>
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-email">
                            Email
                        </label>
                        <input
                            id="user-settings-email"
                            type="email"
                            value={user?.email || ''}
                            disabled
                            className="dxc-input opacity-60 cursor-not-allowed"
                        />
                    </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-display-name">
                            Display Name
                        </label>
                        <input
                            id="user-settings-display-name"
                            type="text"
                            placeholder="Enter your display name"
                            value={displayName}
                            onChange={(e) => setDisplayName(e.target.value)}
                            className="dxc-input"
                        />
                    </div>
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-title">
                            Title
                        </label>
                        <input
                            id="user-settings-title"
                            type="text"
                            placeholder="Enter your title"
                            value={title}
                            onChange={(e) => setTitle(e.target.value)}
                            className="dxc-input"
                        />
                    </div>
                </div>

                <div className="flex justify-end pt-2">
                    <button
                        type="submit"
                        disabled={savingProfile}
                        className="dxc-btn-primary px-6 py-2.5 dxc-save-profile-btn"
                    >
                        <Save size={16} />
                        {savingProfile ? 'SAVING...' : 'SAVE PROFILE'}
                    </button>
                </div>
            </form>
            </div>
        </section>
    );

    const securityTabContent = (
        <section className="dxc-panel animate-in fade-in slide-in-from-top-4 duration-500">
            <div
                className={cn(
                    'p-4 border-b flex items-center justify-between',
                    darkMode ? 'border-slate-800 bg-slate-950/30' : 'border-slate-200 bg-slate-50'
                )}
            >
                <div className="flex items-center gap-3">
                    <div className="p-2 bg-amber-500/10 text-amber-400 rounded-lg">
                        <Key size={18} />
                    </div>
                    <div>
                        <h4 className="text-base font-bold tracking-wider leading-none text-slate-900 dark:text-white">
                            Change Password
                        </h4>
                        <p className="text-xs text-slate-500 mt-1">
                            Choose a strong password with at least 8 characters.
                        </p>
                    </div>
                </div>
            </div>

            <div className="p-8">
                <form onSubmit={handlePasswordSubmit} className="space-y-5">
                {passwordError && (
                    <div className="p-4 rounded-xl border flex items-center gap-3 text-sm font-bold bg-rose-500/10 border-rose-500/20 text-rose-600 dark:text-rose-400">
                        <XCircle size={18} className="shrink-0" />
                        <span>{passwordError}</span>
                    </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-new-password">
                            New Password
                        </label>
                        <input
                            id="user-settings-new-password"
                            type="password"
                            required
                            placeholder="Min 8 characters"
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            className="dxc-input"
                        />
                    </div>
                    <div className="space-y-2">
                        <label className="dxc-label" htmlFor="user-settings-confirm-password">
                            Confirm New Password
                        </label>
                        <input
                            id="user-settings-confirm-password"
                            type="password"
                            required
                            placeholder="Re-enter password"
                            value={confirmPassword}
                            onChange={(e) => setConfirmPassword(e.target.value)}
                            className="dxc-input"
                        />
                    </div>
                </div>

                <div className="flex justify-end pt-2">
                    <button
                        type="submit"
                        disabled={savingPassword}
                        className="dxc-btn-primary px-6 py-2.5 dxc-change-password-btn"
                    >
                        <CheckCircle2 size={16} />
                        {savingPassword ? 'SAVING...' : 'CHANGE PASSWORD'}
                    </button>
                </div>
            </form>
            </div>
        </section>
    );

    const headerTitle = user?.display_name || user?.name || 'User Settings';

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <div className="dxc-page-header">
                <div className="flex gap-4 items-center min-w-0">
                    <div className={cn('dxc-icon-box w-12 h-12 sm:w-16 sm:h-16 shrink-0 text-blue-400')}>
                        <User size={28} />
                    </div>
                    <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
                            <h2 className="text-2xl sm:text-3xl md:text-4xl font-bold tracking-tight text-slate-900 dark:text-white break-words">
                                {headerTitle}
                            </h2>
                            <span className={user?.is_superadmin ? 'dxc-badge-danger' : 'dxc-badge-info'}>
                                <Shield size={12} className="inline mr-1" />
                                {user?.is_superadmin ? 'SUPERADMIN' : 'USER'}
                            </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-3 mt-2">
                            {user?.name && (
                                <span
                                    className="dxc-instance-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold font-mono bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 shrink-0"
                                    title={`Username: ${user.name}`}
                                >
                                    <User size={12} />
                                    <span>{user.name}</span>
                                </span>
                            )}
                            {user?.title && (
                                <span
                                    className="dxc-project-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-500/10 text-slate-600 dark:text-slate-300 border border-slate-500/20 shrink-0"
                                    title={`Title: ${user.title}`}
                                >
                                    <Briefcase size={12} />
                                    <span>{user.title}</span>
                                </span>
                            )}
                            {user?.email && (
                                <span className="flex items-center gap-1.5 text-sm text-slate-500 font-mono shrink-0">
                                    <Mail size={14} /> {user.email}
                                </span>
                            )}
                        </div>
                    </div>
                </div>
            </div>

            <ServiceViewTabs
                darkMode={darkMode}
                defaultTab="profile"
                tabs={[
                    {
                        id: 'profile',
                        label: 'Profile',
                        content: profileTabContent,
                    },
                    {
                        id: 'security',
                        label: 'Security',
                        content: securityTabContent,
                    },
                ]}
            />
        </div>
    );
};

export default UserSettingsPage;
