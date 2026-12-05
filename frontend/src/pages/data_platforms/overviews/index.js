/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import GenericDataPlatformOverview from './GenericDataPlatformOverview';

/**
 * Registry mapping specific blueprint IDs to custom overview components.
 * Falls back to GenericDataPlatformOverview when no custom layout is registered.
 */
const DATA_PLATFORM_OVERVIEW_REGISTRY = {
    // Future per-blueprint custom overviews can be registered here, e.g.:
    // 'lakehouse-starter': LakehouseOverview,
};

export const getDataPlatformOverviewComponent = (blueprintId) =>
    DATA_PLATFORM_OVERVIEW_REGISTRY[blueprintId] || GenericDataPlatformOverview;

export default DATA_PLATFORM_OVERVIEW_REGISTRY;
