// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import axios from 'axios';
import { notifyFleetOverviewRefresh } from '../utils/fleetEvents';

const MUTATING_METHODS = new Set(['post', 'put', 'patch', 'delete']);
const FLEET_SCOPED_PATHS = ['/platform/', '/k8s_clusters', '/projects', '/system/'];

const shouldRefreshFleet = (config) => {
    const method = (config?.method || '').toLowerCase();
    if (!MUTATING_METHODS.has(method)) {
        return false;
    }
    const url = config?.url || '';
    return FLEET_SCOPED_PATHS.some((prefix) => url.includes(prefix));
};

const BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

const apiClient = axios.create({
    baseURL: BASE_URL,
    headers: {
        'Content-Type': 'application/json',
    },
});

// Add a request interceptor to attach the token
apiClient.interceptors.request.use(
    (config) => {
        const token = localStorage.getItem('citadel-token');
        if (token) {
            config.headers.Authorization = `Bearer ${token}`;
        }

        const project = localStorage.getItem('citadel-project');
        if (project) {
            try {
                const projectData = JSON.parse(project);
                if (projectData && projectData.id) {
                    config.headers['x-project-id'] = projectData.id;
                }
            } catch (e) {
                console.error("Failed to parse project from local storage", e);
            }
        }

        // Add cache buster to all GET requests
        if (config.method === 'get') {
            config.params = {
                ...config.params,
                _ts: Date.now()
            };
        }

        return config;
    },
    (error) => Promise.reject(error)
);

// Add a response interceptor to handle errors (e.g., 401 Unauthorized) and keep fleet alerts synced
apiClient.interceptors.response.use(
    (response) => {
        if (shouldRefreshFleet(response?.config)) {
            notifyFleetOverviewRefresh();
        }
        return response;
    },
    (error) => {
        if (error.response?.status === 401) {
            // Clear token and redirect to login if unauthorized
            localStorage.removeItem('citadel-token');
            if (window.location.pathname !== '/login') {
                window.location.href = '/login';
            }
        }
        return Promise.reject(error);
    }
);

export default apiClient;
