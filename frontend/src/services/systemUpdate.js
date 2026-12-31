// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import apiClient from './api';

export const systemUpdateApi = {
    async getStatus() {
        const resp = await apiClient.get('/system/updates/status');
        return resp.data?.data;
    },

    async checkNow() {
        const resp = await apiClient.post('/system/updates/_check');
        return resp.data?.data;
    },

    async triggerUpgrade(targetVersion) {
        const resp = await apiClient.post('/system/updates/_upgrade', {
            target_version: targetVersion,
        });
        return resp.data?.data;
    },

    async getJobLogs(jobName) {
        const resp = await apiClient.get(`/system/updates/jobs/${encodeURIComponent(jobName)}/logs`);
        return resp.data?.data;
    },

    async getChangelog(version) {
        const resp = await apiClient.get('/system/updates/changelog', {
            params: { version },
        });
        return resp.data?.data;
    },
};
