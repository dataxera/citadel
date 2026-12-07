// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../providers/AuthProvider';
import { Layers, Rocket, LogIn, Loader2, WifiOff, RefreshCw, Info, UserCheck, Eye, EyeOff } from 'lucide-react';
import apiClient from '../services/api';

const LoginPage = () => {
    const { login, loginLocal, brandName, brandLogo, brandBgColor, fetchBrand, edition: contextEdition } = useAuth();
    const navigate = useNavigate();
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [email, setEmail] = useState('');
    const [showFirstUserSetup, setShowFirstUserSetup] = useState(false);
    const [showPassword, setShowPassword] = useState(false);
    const [error, setError] = useState(null);
    const [submitting, setSubmitting] = useState(false);
    const [oidcEnabled, setOidcEnabled] = useState(null);
    const [showLocalLogin, setShowLocalLogin] = useState(false);
    const [hasUsers, setHasUsers] = useState(true);
    const [connectionError, setConnectionError] = useState(false);
    const [retrying, setRetrying] = useState(false);
    const [edition, setEdition] = useState(null);
    const isCheckingRef = useRef(false);

    const fetchFeatureFlags = useCallback(async () => {
        /**
         * Fetch backend feature flags and brand configuration, updating connection error state on failure.
         */
        if (isCheckingRef.current) {
            return;
        }
        isCheckingRef.current = true;
        setRetrying(true);
        try {
            const baseUrl = apiClient.defaults.baseURL;
            const rootUrl = baseUrl.replace(/\/api\/v1\/?$/, '');
            const response = await fetch(`${rootUrl}/feature-flags`);
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }
            const data = await response.json();
            const enabled = data.oidc_enabled ?? false;
            setOidcEnabled(enabled);
            setShowLocalLogin(!enabled);
            setHasUsers(data.has_users ?? true);
            if (data.edition) {
                setEdition(data.edition);
            }
            setConnectionError(false);
            // Immediately load/refresh the brand config on successful connection
            fetchBrand();
        } catch (err) {
            console.error('Failed to fetch feature flags:', err);
            setOidcEnabled(false);
            setShowLocalLogin(true);
            setConnectionError(true);
        } finally {
            isCheckingRef.current = false;
            setRetrying(false);
        }
    }, [fetchBrand]);

    useEffect(() => {
        /**
         * Fetch feature flags and brand settings from the backend when the login page mounts.
         */
        fetchFeatureFlags();
        fetchBrand();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        /**
         * Periodically check backend availability while in a connection error state.
         */
        if (!connectionError) {
            return undefined;
        }

        const intervalId = setInterval(() => {
            if (document.visibilityState === 'visible') {
                fetchFeatureFlags();
            }
        }, 5000);

        const handleVisibilityChange = () => {
            if (document.visibilityState === 'visible') {
                fetchFeatureFlags();
            }
        };

        document.addEventListener('visibilitychange', handleVisibilityChange);
        return () => {
            clearInterval(intervalId);
            document.removeEventListener('visibilitychange', handleVisibilityChange);
        };
    }, [connectionError, fetchFeatureFlags]);



    const handleLocalLogin = async (e) => {
        /**
         * Handle local username/password login submission, prompting for email on first user setup.
         */
        e.preventDefault();
        setError(null);

        if (!hasUsers) {
            if (!username.trim() || !password) {
                setError('Username and password are required.');
                return;
            }
            setShowFirstUserSetup(true);
            return;
        }

        setSubmitting(true);
        try {
            const result = await loginLocal(username, password);
            if (result.success) {
                navigate('/');
            } else {
                setError(result.detail || 'Invalid username or password.');
            }
        } catch (err) {
            console.error(err);
            setError('Login failed. Please try again.');
        } finally {
            setSubmitting(false);
        }
    };

    const handleFirstUserRegister = async (e) => {
        /**
         * Submit the user-provided email along with username and password to create the first admin user.
         */
        e.preventDefault();
        setError(null);
        setSubmitting(true);
        try {
            const result = await loginLocal(username.trim(), password, email.trim());
            if (result.success) {
                navigate('/');
            } else {
                setError(result.detail || 'Registration failed. Please try again.');
            }
        } catch (err) {
            console.error(err);
            setError('Registration failed. Please try again.');
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="min-h-screen bg-[#08090b] flex flex-col items-center justify-center p-8 overflow-hidden relative">
            {/* Background decoration */}
            <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[800px] h-[800px] bg-blue-600/10 rounded-full blur-[120px] pointer-events-none" />
            <div className="absolute top-1/4 left-1/4 w-[400px] h-[400px] bg-indigo-600/10 rounded-full blur-[100px] pointer-events-none" />

            <div className="w-full max-w-md relative z-10">
                {!connectionError && !showFirstUserSetup && (
                    <div className="text-center mb-6 animate-in fade-in slide-in-from-bottom-4 duration-700">
                        <div 
                            className="w-16 h-16 sm:w-[72px] sm:h-[72px] bg-blue-600 rounded-[20px] flex items-center justify-center shadow-2xl shadow-blue-600/40 mx-auto mb-3.5 overflow-hidden"
                            style={brandBgColor ? { backgroundColor: brandBgColor, boxShadow: `0 20px 40px -12px ${brandBgColor}66` } : {}}
                        >
                            {brandLogo ? (
                                <div 
                                    className="w-11 h-11 sm:w-12 sm:h-12 text-white flex items-center justify-center svg-container [&>svg]:w-full [&>svg]:h-full [&>svg]:stroke-current" 
                                    dangerouslySetInnerHTML={{ __html: brandLogo }} 
                                />
                            ) : (
                                <Layers className="text-white" size={34} />
                            )}
                        </div>

                        <div className="flex items-center justify-center gap-2 mb-1.5">
                            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-white">{brandName}</h1>
                            {(edition || contextEdition) && (
                                <span
                                    id="login-edition-badge"
                                    title={(edition || contextEdition) === 'enterprise' ? 'Enterprise Edition' : 'Community Edition'}
                                    className={
                                        (edition || contextEdition) === 'enterprise'
                                            ? 'px-2 py-0.5 rounded-lg text-xs font-bold uppercase tracking-wider bg-amber-500/15 text-amber-300 border border-amber-500/30'
                                            : 'px-2 py-0.5 rounded-lg text-xs font-bold uppercase tracking-wider bg-blue-500/15 text-blue-300 border border-blue-500/30'
                                    }
                                >
                                    {(edition || contextEdition) === 'enterprise' ? 'EE' : 'CE'}
                                </span>
                            )}
                        </div>
                        <p className="text-slate-400 text-xs sm:text-sm">Unified control plane for data & AI platforms.</p>
                    </div>
                )}


                <div className="bg-slate-900/40 border border-slate-800/60 p-6 sm:p-8 rounded-[32px] shadow-2xl backdrop-blur-xl animate-in fade-in slide-in-from-bottom-8 duration-1000 delay-150">
                    {showFirstUserSetup ? (
                        <div id="first-user-registration-card">
                            <h2 className="text-xl sm:text-2xl font-bold text-white mb-2 text-center">Complete Registration</h2>
                            <p className="text-slate-400 text-sm text-center mb-6">
                                Setting up account for <span className="text-slate-200 font-medium">{username.trim()}</span>
                            </p>

                            <div
                                id="first-user-admin-alert"
                                role="alert"
                                className="mb-6 bg-amber-500/10 border border-amber-500/30 rounded-2xl p-4 flex items-start gap-3 text-left"
                            >
                                <Info size={20} className="text-amber-400 shrink-0 mt-0.5" />
                                <p className="text-sm text-amber-200/90 leading-relaxed">
                                    Welcome! Since this is a new installation, your account will be set up as the administrator.
                                </p>
                            </div>

                            <form onSubmit={handleFirstUserRegister} className="space-y-4" id="first-user-register-form">
                                <div>
                                    <label
                                        htmlFor="first-user-email"
                                        className="block text-sm font-medium text-slate-300 mb-2"
                                    >
                                        Email Address
                                    </label>
                                    <input
                                        id="first-user-email"
                                        type="email"
                                        placeholder="admin@example.com"
                                        value={email}
                                        onChange={(e) => setEmail(e.target.value)}
                                        className="w-full bg-slate-800/60 border border-slate-700/60 text-white text-sm placeholder-slate-500 px-4 py-2.5 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/50 focus:border-blue-500/50 transition-all"
                                        required
                                        disabled={submitting}
                                        autoFocus
                                    />
                                </div>

                                {error && (
                                    <p id="first-user-register-error" className="text-red-400 text-sm text-center">{error}</p>
                                )}

                                <button
                                    id="first-user-register-submit"
                                    type="submit"
                                    disabled={submitting || !email.trim()}
                                    className="w-full bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold py-3 rounded-xl flex items-center justify-center gap-2.5 transition-all active:scale-[0.98] shadow-lg shadow-blue-600/20 disabled:opacity-60 disabled:cursor-not-allowed"
                                >
                                    {submitting ? (
                                        <Loader2 size={18} className="animate-spin" />
                                    ) : (
                                        <UserCheck size={18} />
                                    )}
                                    {submitting ? 'CREATING ACCOUNT...' : 'CONTINUE'}
                                </button>

                                <div className="text-center pt-2">
                                    <button
                                        id="first-user-register-cancel"
                                        type="button"
                                        onClick={() => {
                                            setShowFirstUserSetup(false);
                                            setError(null);
                                        }}
                                        disabled={submitting}
                                        className="text-slate-400 hover:text-slate-300 text-sm transition-colors"
                                    >
                                        Back to Sign In
                                    </button>
                                </div>
                            </form>
                        </div>
                    ) : connectionError ? (
                        <div className="flex flex-col items-center justify-center text-center py-6">
                            <div className="w-16 h-16 bg-red-500/10 border border-red-500/30 rounded-2xl flex items-center justify-center text-red-500 mb-6 animate-pulse">
                                <WifiOff size={32} />
                            </div>
                            <h2 className="text-lg sm:text-xl font-bold text-white mb-3">Unable to Connect</h2>
                            <p className="text-slate-400 text-sm max-w-sm mb-8 leading-relaxed">
                                Could not establish a connection to the backend API. Please check if the server is running — retrying automatically.
                            </p>
                            <button
                                id="retry-connection-button"
                                onClick={fetchFeatureFlags}
                                disabled={retrying}
                                className="w-full bg-slate-800 hover:bg-slate-700 border border-slate-700/60 text-white text-sm font-semibold py-3 rounded-xl flex items-center justify-center gap-2.5 transition-all active:scale-[0.98] group disabled:opacity-70"
                            >
                                <RefreshCw size={18} className={retrying ? 'animate-spin' : 'group-hover:rotate-180 transition-transform duration-500'} />
                                {retrying ? 'CHECKING CONNECTION...' : 'RETRY CONNECTION'}
                            </button>
                        </div>
                    ) : (
                        <>
                            <h2 className="text-lg sm:text-xl font-bold text-white mb-5 text-center">Welcome back</h2>

                            {!hasUsers && (
                                <div
                                    id="first-user-setup-alert"
                                    role="alert"
                                    className="mb-6 bg-amber-500/10 border border-amber-500/30 rounded-2xl p-4 flex items-start gap-3 text-left"
                                >
                                    <Info size={20} className="text-amber-400 shrink-0 mt-0.5" />
                                    <div className="text-sm text-amber-200/90 leading-relaxed">
                                        <p className="font-semibold text-amber-300 mb-1">Initial Setup</p>
                                        <p>
                                            No accounts have been set up yet. Sign in with any username and password
                                            {oidcEnabled ? ' (or via SSO)' : ''} to create the administrator account.
                                        </p>
                                    </div>
                                </div>
                            )}

                            {showLocalLogin ? (
                                <>
                                    {/* Local login form */}
                                    <form onSubmit={handleLocalLogin} className="space-y-4 mb-6" id="local-login-form">
                                        <div>
                                            <label htmlFor="login-username" className="block text-sm font-medium text-slate-300 mb-1.5">
                                                Username
                                            </label>
                                            <input
                                                id="login-username"
                                                type="text"
                                                placeholder="Enter your username"
                                                value={username}
                                                onChange={(e) => setUsername(e.target.value)}
                                                className="w-full bg-slate-800/60 border border-slate-700/60 text-white text-sm placeholder-slate-400 px-4 py-2.5 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/50 focus:border-blue-500/50 transition-all"
                                                required
                                                disabled={submitting}
                                            />
                                        </div>
                                        <div>
                                            <label htmlFor="login-password" className="block text-sm font-medium text-slate-300 mb-1.5">
                                                Password
                                            </label>
                                            <div className="relative">
                                                <input
                                                    id="login-password"
                                                    type={showPassword ? 'text' : 'password'}
                                                    placeholder="Enter your password"
                                                    value={password}
                                                    onChange={(e) => setPassword(e.target.value)}
                                                    className="w-full bg-slate-800/60 border border-slate-700/60 text-white text-sm placeholder-slate-400 pl-4 pr-12 py-2.5 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/50 focus:border-blue-500/50 transition-all"
                                                    required
                                                    disabled={submitting}
                                                />
                                                <button
                                                    type="button"
                                                    onClick={() => setShowPassword((prev) => !prev)}
                                                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                                                    className="absolute right-2 top-1/2 -translate-y-1/2 min-w-[36px] min-h-[36px] inline-flex items-center justify-center rounded-lg text-slate-400 hover:text-white hover:bg-slate-700/60 transition-colors"
                                                >
                                                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                                                </button>
                                            </div>
                                        </div>

                                        {error && (
                                            <p id="login-error" className="text-red-400 text-sm text-center">{error}</p>
                                        )}

                                        <button
                                            id="login-submit"
                                            type="submit"
                                            disabled={submitting}
                                            className="w-full bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold py-3 rounded-xl flex items-center justify-center gap-2.5 transition-all active:scale-[0.98] shadow-lg shadow-blue-600/20 group disabled:opacity-60 disabled:cursor-not-allowed"
                                        >
                                            {submitting ? (
                                                <Loader2 size={18} className="animate-spin" />
                                            ) : (
                                                <LogIn size={18} className="group-hover:translate-x-1 transition-transform" />
                                            )}
                                            {submitting ? 'SIGNING IN...' : 'SIGN IN'}
                                        </button>
                                    </form>

                                    {oidcEnabled && (
                                        <div className="text-center">
                                            <button
                                                id="switch-to-sso-button"
                                                type="button"
                                                onClick={() => setShowLocalLogin(false)}
                                                className="w-full min-h-[42px] px-4 py-2.5 rounded-xl border border-slate-700/60 bg-slate-800/40 hover:bg-slate-800 text-blue-400 hover:text-blue-300 text-sm font-medium transition-colors"
                                            >
                                                Back to SSO Sign In
                                            </button>
                                        </div>
                                    )}
                                </>
                            ) : (
                                oidcEnabled && (
                                    <>
                                        <button
                                            id="oidc-login-button"
                                            onClick={() => login()}
                                            className="w-full bg-slate-800/60 hover:bg-slate-700/60 border border-slate-700/60 text-white text-sm font-semibold py-3 rounded-xl flex items-center justify-center gap-2.5 transition-all active:scale-[0.98] group mb-3"
                                        >
                                            <Rocket size={18} className="group-hover:translate-x-1 group-hover:-translate-y-1 transition-transform" />
                                            CONTINUE WITH SSO
                                        </button>

                                        <div className="text-center">
                                            <button
                                                id="switch-to-local-button"
                                                type="button"
                                                onClick={() => setShowLocalLogin(true)}
                                                className="w-full min-h-[42px] px-4 py-2.5 rounded-xl border border-slate-700/60 bg-slate-800/30 hover:bg-slate-800 text-blue-400 hover:text-blue-300 text-sm font-medium transition-colors"
                                            >
                                                Sign in with username/password
                                            </button>
                                        </div>
                                    </>
                                )
                            )}

                            <div className="mt-6 flex items-center justify-center gap-4">
                                <div className="h-px flex-1 bg-slate-800" />
                                <span className="text-xs text-slate-600 font-bold uppercase tracking-widest">Secure session</span>
                                <div className="h-px flex-1 bg-slate-800" />
                            </div>

                            <p className="mt-4 text-xs text-slate-500 text-center leading-relaxed">
                                By continuing, you agree to our Terms of Service<br />and Privacy Policy.
                            </p>
                        </>
                    )}
                </div>

            </div>
        </div>
    );
};

export default LoginPage;
