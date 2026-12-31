/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

export const FLEET_OVERVIEW_REFRESH_EVENT = 'citadel:fleet-overview-refresh';
export const FLEET_OVERVIEW_DATA_EVENT = 'citadel:fleet-overview-data';

/**
 * Notify listeners (sidebar badges & Fleet Overview page) to re-fetch /fleet/_overview.
 */
export const notifyFleetOverviewRefresh = () => {
    if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent(FLEET_OVERVIEW_REFRESH_EVENT));
    }
};

/**
 * Broadcast a freshly fetched /fleet/_overview payload so sidebar and main page share identical state.
 *
 * @param {Object|null} data - The fleet overview response payload.
 * @param {number|string|null} projectId - Project ID scope used for the fetch.
 */
export const broadcastFleetOverviewData = (data, projectId = null) => {
    if (typeof window !== 'undefined') {
        window.dispatchEvent(
            new CustomEvent(FLEET_OVERVIEW_DATA_EVENT, {
                detail: { data: data || null, projectId: projectId ?? null },
            })
        );
    }
};
