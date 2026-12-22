import React, { createContext, useContext, useState, useEffect } from 'react';
import apiClient from '../services/api';

const AuthContext = createContext(null);

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => useContext(AuthContext);

export const AuthProvider = ({ children }) => {
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [brandName, setBrandName] = useState('Citadel');
    const [brandLogo, setBrandLogo] = useState('');
    const [brandBgColor, setBrandBgColor] = useState(null);
    const [edition, setEdition] = useState(null);
    const [featureFlags, setFeatureFlags] = useState({
        enable_doris_disaggregated: false,
    });

    const fetchEdition = async () => {
        /**
         * Fetch deployment edition ('community' | 'enterprise') and feature flags from /feature-flags.
         */
        try {
            const baseUrl = apiClient.defaults.baseURL || '/api/v1';
            const rootUrl = baseUrl.replace(/\/api\/v1\/?$/, '');
            const response = await fetch(`${rootUrl}/feature-flags`);
            if (response.ok) {
                const data = await response.json();
                if (data.edition) {
                    setEdition(data.edition);
                }
                setFeatureFlags({
                    enable_doris_disaggregated: Boolean(data.enable_doris_disaggregated),
                });
            }
        } catch (err) {
            console.error('Failed to fetch deployment edition:', err);
        }
    };

    const fetchBrand = async () => {
        try {
            const response = await apiClient.get('/_brand');
            if (response.data.name) {
                setBrandName(response.data.name);
            }
            if (response.data.logo) {
                setBrandLogo(response.data.logo);
            }
            if (response.data.bgcolor) {
                setBrandBgColor(response.data.bgcolor);
            }
        } catch (err) {
            console.error('Failed to fetch brand configuration:', err);
        }
    };

    const checkAuth = async () => {
        const token = localStorage.getItem('citadel-token');
        if (!token) {
            await fetchEdition();
            setLoading(false);
            setUser(null);
            return;
        }

        try {
            const [meResponse] = await Promise.all([
                apiClient.get('/auth/me'),
                fetchEdition(),
            ]);
            setUser(meResponse.data);
        } catch (err) {
            console.error('Auth check failed:', err);
            localStorage.removeItem('citadel-token');
            setUser(null);
            setError(err);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchBrand();
        checkAuth();
    }, []);

    const login = (redirectUrl = window.location.origin + '/callback') => {
        const baseUrl = apiClient.defaults.baseURL;
        window.location.href = `${baseUrl}/auth/login?redirect_url=${encodeURIComponent(redirectUrl)}`;
    };

    const handleCallback = async (code, redirectUrl) => {
        setLoading(true);
        try {
            const response = await apiClient.post(
                `/auth/callback?code=${encodeURIComponent(code)}&redirect_url=${encodeURIComponent(redirectUrl)}`
            );
            const data = response.data;
            if (data.requires_registration) {
                setLoading(false);
                return { status: 'registration_required', ...data };
            }
            const { access_token } = data;
            localStorage.setItem('citadel-token', access_token);
            await checkAuth();
            return { status: 'authenticated' };
        } catch (err) {
            console.error('Callback failed:', err);
            setError(err);
            setLoading(false);
            return { status: 'error' };
        }
    };

    const completeOidcRegistration = async (registrationToken, username) => {
        setLoading(true);
        setError(null);
        try {
            const response = await apiClient.post('/auth/oidc/register', {
                registration_token: registrationToken,
                username,
            });
            const { access_token } = response.data;
            localStorage.setItem('citadel-token', access_token);
            await checkAuth();
            return { success: true };
        } catch (err) {
            console.error('OIDC registration failed:', err);
            setError(err);
            setLoading(false);
            const detail = err.response?.data?.detail || 'Registration failed. Please try again.';
            return { success: false, detail };
        }
    };

    const loginLocal = async (username, password, email = null) => {
        setLoading(true);
        setError(null);
        try {
            const payload = {
                username,
                password,
            };
            if (email) {
                payload.email = email;
            }
            const response = await apiClient.post('/auth/login', payload);
            const { access_token } = response.data;
            localStorage.setItem('citadel-token', access_token);
            await checkAuth();
            return { success: true };
        } catch (err) {
            console.error('Local login failed:', err);
            setError(err);
            setLoading(false);
            const detail = err.response?.data?.detail;
            const message = typeof detail === 'string'
                ? detail
                : Array.isArray(detail) && detail.length > 0
                    ? detail[0]?.msg || 'Login failed. Please try again.'
                    : 'Invalid username or password.';
            return { success: false, detail: message };
        }
    };

    const acceptLicense = async () => {
        /**
         * Submit user's acceptance of the active software license and update user state.
         */
        const response = await apiClient.post('/auth/_accept-license');
        setUser(response.data);
        return response.data;
    };

    const logout = () => {
        localStorage.removeItem('citadel-token');
        setUser(null);
    };

    return (
        <AuthContext.Provider value={{ user, loading, error, login, loginLocal, logout, handleCallback, completeOidcRegistration, checkAuth, acceptLicense, edition, featureFlags, fetchEdition, brandName, brandLogo, brandBgColor, fetchBrand }}>
            {children}
        </AuthContext.Provider>
    );
};


