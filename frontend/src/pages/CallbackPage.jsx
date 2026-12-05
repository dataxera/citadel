// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../providers/AuthProvider';
import { UserCheck, Loader2, Info } from 'lucide-react';

const CallbackPage = () => {
    const [searchParams] = useSearchParams();
    const { handleCallback, completeOidcRegistration } = useAuth();
    const navigate = useNavigate();
    const processed = useRef(false);

    const [registrationData, setRegistrationData] = useState(null);
    const [username, setUsername] = useState('');
    const [error, setError] = useState(null);
    const [submitting, setSubmitting] = useState(false);

    useEffect(() => {
        if (processed.current) return;

        const code = searchParams.get('code');
        const redirectUrl = window.location.origin + '/callback';

        if (code) {
            processed.current = true;
            handleCallback(code, redirectUrl).then((result) => {
                if (result?.status === 'authenticated') {
                    navigate('/');
                } else if (result?.status === 'registration_required') {
                    setRegistrationData(result);
                    setUsername(result.suggested_username || '');
                } else {
                    navigate('/login?error=callback_failed');
                }
            });
        } else {
            navigate('/login');
        }
    }, [searchParams, handleCallback, navigate]);

    const handleRegisterSubmit = async (e) => {
        /**
         * Submit the user-chosen username to complete first-time OIDC registration.
         */
        e.preventDefault();
        if (!registrationData?.registration_token) return;
        setError(null);
        setSubmitting(true);
        try {
            const result = await completeOidcRegistration(
                registrationData.registration_token,
                username.trim()
            );
            if (result.success) {
                navigate('/');
            } else {
                setError(result.detail);
            }
        } finally {
            setSubmitting(false);
        }
    };

    if (registrationData) {
        return (
            <div className="min-h-screen bg-[#08090b] flex flex-col items-center justify-center p-8 overflow-hidden relative">
                <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[800px] h-[800px] bg-blue-600/10 rounded-full blur-[120px] pointer-events-none" />
                <div className="w-full max-w-md relative z-10">
                    <div className="bg-slate-900/40 border border-slate-800/60 p-10 rounded-[40px] shadow-2xl backdrop-blur-xl">
                        <h2 className="text-3xl font-bold text-white mb-2 text-center">Complete Registration</h2>
                        <p className="text-slate-400 text-sm text-center mb-6">
                            Signed in as <span className="text-slate-200 font-medium">{registrationData.email}</span>
                        </p>

                        {registrationData.is_first_user && (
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
                        )}

                        <form onSubmit={handleRegisterSubmit} className="space-y-4" id="oidc-register-form">
                            <div>
                                <label
                                    htmlFor="oidc-register-username"
                                    className="block text-sm font-medium text-slate-300 mb-2"
                                >
                                    Choose a Username
                                </label>
                                <input
                                    id="oidc-register-username"
                                    type="text"
                                    placeholder="Username"
                                    value={username}
                                    onChange={(e) => setUsername(e.target.value)}
                                    className="w-full bg-slate-800/60 border border-slate-700/60 text-white placeholder-slate-500 px-4 py-3.5 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/50 focus:border-blue-500/50 transition-all"
                                    required
                                    disabled={submitting}
                                />
                                {registrationData.suggested_username && (
                                    <p className="mt-2 text-xs text-slate-500">
                                        Recommended from SSO profile: <span className="text-slate-400">{registrationData.suggested_username}</span>
                                    </p>
                                )}
                            </div>

                            {error && (
                                <p id="oidc-register-error" className="text-red-400 text-sm text-center">{error}</p>
                            )}

                            <button
                                id="oidc-register-submit"
                                type="submit"
                                disabled={submitting || !username.trim()}
                                className="w-full bg-blue-600 hover:bg-blue-500 text-white font-bold py-4 rounded-2xl flex items-center justify-center gap-3 transition-all active:scale-[0.98] shadow-lg shadow-blue-600/20 disabled:opacity-60 disabled:cursor-not-allowed"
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
                                    id="oidc-register-cancel"
                                    type="button"
                                    onClick={() => navigate('/login')}
                                    className="text-slate-400 hover:text-slate-300 text-sm transition-colors"
                                >
                                    Back to Sign In
                                </button>
                            </div>
                        </form>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-[#08090b] flex flex-col items-center justify-center">
            <div className="w-12 h-12 border-4 border-indigo-500 border-t-transparent rounded-full animate-spin mb-4" />
            <p className="text-slate-500 font-medium animate-pulse">Processing login...</p>
        </div>
    );
};

export default CallbackPage;
